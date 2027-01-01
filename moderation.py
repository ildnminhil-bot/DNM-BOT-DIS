"""
Cog Quản lý (Moderation): AutoMod (từ tục, link mời Discord, spam, tag hàng loạt),
hệ thống cảnh cáo (warn), mute, kick, ban, dọn tin nhắn, slowmode, nhật ký mod,
báo cáo vi phạm, log tin nhắn bị xóa/sửa.

Điểm an toàn so với bản cũ: mọi lệnh xử lý thành viên đều kiểm tra PHÂN CẤP ROLE
(người dùng lệnh phải có role cao hơn đối tượng, và bot cũng phải cao hơn), nên
mod cấp thấp không thể mượn quyền của bot để xử người cao hơn mình.
"""
import collections
import datetime
import json
import re
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

import config
import ui
import db
import helpers
from helpers import deny, has_perm, is_owner, respond

# ---------------- Từ cấm: chửi bậy thông dụng (không dấu + có dấu) ----------------
BAD_WORDS = {
    # Việt không dấu (lưu ý: bỏ các từ dễ bắt oan như "dm"=direct message,
    # "dien"=giao dien, "du"=du lich, "lon"=lon nuoc, "thoi", "hoi", "khung")
    "vcl", "vl", "vkl", "dkm", "dcm", "dit", "đjt", "cak",
    "lol", "loz", "cmn", "cc", "cl", "ngu", "oc",
    "sida", "xaml", "con di", "concho", "thang cho", "me may",
    "bo may", "chung may", "fuckyou", "ditme", "ditba", "lonte",
    # Việt có dấu
    "địt", "đm", "đéo", "cặc", "lồn", "đĩ", "điếm", "chó", "chết tiệt",
    "khốn", "khốn nạn", "súc vật", "thằng ngu", "con điên", "bẩn",
    # Anh
    "fuck", "shit", "bitch", "bastard", "asshole", "dick", "pussy",
    "whore", "slut", "cunt", "nigger", "faggot", "retard",
}

SCOLD_MESSAGES = [
    "🧼 **{user}** ơi, miệng nhà bình lắm chút đi! Kem này coi như chưa thấy gì.",
    "😤 **{user}** vừa thốt ra từ cấm đấy. Lần này cảnh cáo, lần sau là có kèm đấy nhé!",
    "🚫 **{user}**! Từ này không được phép ở đây. Uống nước lọc súc miệng đi rồi quay lại.",
    "🧹 **{user}** bị dọn dẹp lời nói bốc mùi. Lần sau giữ cái miệng ra mà nói nhé.",
]

WARN_JOKES = [
    "Một lần cảnh cáo dành cho **{user}**. Cố giữ nếp sống đẹp nhé~ 🎁",
    "**{user}** nhận thêm 1 vết đen. Tổng cộng {count} lần rồi đấy! 😏",
    "Cảnh cáo thứ {count} cho **{user}**. Server này có luật, đều có kèm hết.",
]

DEFAULTS = {**config.AUTOMOD_DEFAULTS, "logmsg": False}
FEATURE_LABELS = {
    "profanity": "Lọc từ tục",
    "invites": "Chặn link mời Discord",
    "spam": "Chống spam",
    "mentions": "Chặn tag hàng loạt",
    "logmsg": "Ghi log tin nhắn xóa/sửa",
}
INVITE_RE = re.compile(r"(?:discord(?:app)?\.com/invite|discord\.gg|dsc\.gg)/[A-Za-z0-9-]+", re.I)


def normalize(text: str) -> str:
    """Chuẩn hóa chuỗi: thường, bỏ dấu câu, gom khoảng trắng."""
    t = text.lower()
    t = re.sub(r"[.,!?;:'\"\(\)\[\]\{\}@#$%^&*~`<>/\\|_+=-]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def compile_words(words) -> "re.Pattern | None":
    norm = sorted({normalize(w) for w in words if normalize(w)}, key=len, reverse=True)
    if not norm:
        return None
    return re.compile(r"\b(?:" + "|".join(re.escape(w) for w in norm) + r")\b")


_BAD_RE = compile_words(BAD_WORDS)


def find_bad_words(text: str, extra=None):
    """Trả về danh sách từ cấm tìm thấy (khớp theo cụm từ).
    `extra`: danh sách từ riêng của server (list/set chữ) hoặc regex đã biên dịch sẵn."""
    t = normalize(text)
    found = {m.group(0) for m in _BAD_RE.finditer(t)}
    if extra is not None:
        rx = extra if hasattr(extra, "finditer") else compile_words(extra)
        if rx is not None:
            found |= {m.group(0) for m in rx.finditer(t)}
    return sorted(found)


class Moderation(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._cfg: dict = {}              # guild_id -> cấu hình AutoMod
        self._custom: dict = {}           # guild_id -> (danh sách từ riêng, regex)
        self._recent = collections.defaultdict(collections.deque)  # (guild, user) -> [(thời gian, hash nội dung)]
        self._relay: dict = {}            # user_id (người nhận /dm) -> (id mod, hạn, tên server)
        self._bot_deleted: set = set()    # id tin do bot tự xóa (khỏi log 2 lần)

    async def cog_load(self):
        self.cleanup_recent.start()

    def cog_unload(self):
        self.cleanup_recent.cancel()

    @commands.Cog.listener()
    async def on_db_restored(self):
        self._cfg.clear()
        self._custom.clear()

    @tasks.loop(minutes=10)
    async def cleanup_recent(self):
        now = time.time()
        for key in list(self._recent):
            dq = self._recent[key]
            while dq and now - dq[0][0] > 30:
                dq.popleft()
            if not dq:
                self._recent.pop(key, None)

    # ---------------- Chuyển tiếp trả lời /dm ----------------
    def set_relay(self, target_id: int, sender_id: int, guild_name: str):
        now = time.time()
        self._relay = {k: v for k, v in self._relay.items() if v[1] > now}
        self._relay[target_id] = (sender_id, now + config.DM_RELAY_SECONDS, guild_name)

    async def handle_dm_reply(self, message: discord.Message) -> bool:
        """Người nhận /dm trả lời trong DM trong thời hạn -> chuyển cho người đã nhắn, True nếu đã xử lý."""
        entry = self._relay.get(message.author.id)
        if entry is None:
            return False
        sender_id, expires, guild_name = entry
        if expires <= time.time():
            self._relay.pop(message.author.id, None)
            return False
        embed = discord.Embed(title=f"💬 {message.author.display_name} trả lời tin /dm của bạn",
                              description=(message.content or "*(không có chữ)*")[:3500], color=discord.Color.blurple(),
                              timestamp=discord.utils.utcnow())
        embed.set_footer(text=f"Từ {message.author} • {guild_name}")
        if message.attachments:
            embed.add_field(name="Đính kèm", value="\n".join(a.url for a in message.attachments)[:1000], inline=False)
        try:
            target = self.bot.get_user(sender_id) or await self.bot.fetch_user(sender_id)
            await target.send(embed=embed)
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            await helpers.safe_react(message, "❌")
            return True
        await helpers.safe_react(message, "✅")
        return True

    # ---------------- Cấu hình ----------------
    async def get_cfg(self, guild_id: int) -> dict:
        cfg = self._cfg.get(guild_id)
        if cfg is None:
            cfg = dict(DEFAULTS)
            raw = await db.get_kv(guild_id, "automod")
            if raw:
                try:
                    cfg.update({k: bool(v) for k, v in json.loads(raw).items() if k in DEFAULTS})
                except (ValueError, TypeError, AttributeError):
                    pass
            self._cfg[guild_id] = cfg
        return cfg

    async def set_cfg(self, guild_id: int, key: str, value: bool):
        cfg = await self.get_cfg(guild_id)
        cfg[key] = value
        await db.set_kv(guild_id, "automod", json.dumps(cfg))

    async def get_custom(self, guild_id: int):
        entry = self._custom.get(guild_id)
        if entry is None:
            words = []
            raw = await db.get_kv(guild_id, "badwords_custom")
            if raw:
                try:
                    words = [str(w) for w in json.loads(raw)]
                except (ValueError, TypeError):
                    words = []
            entry = (words, compile_words(words))
            self._custom[guild_id] = entry
        return entry

    async def text_is_profane(self, guild_id: int, text: str) -> bool:
        """Cog khác (vd nối từ) dùng để hỏi: đoạn chữ này có bị bộ lọc từ tục chặn không."""
        cfg = await self.get_cfg(guild_id)
        if not cfg["profanity"]:
            return False
        _words, rx = await self.get_custom(guild_id)
        return bool(find_bad_words(text, rx))

    # ---------------- Nhật ký ----------------
    async def log(self, guild: discord.Guild, embed: discord.Embed):
        channel = await helpers.resolve_channel(guild, "modlog")
        if channel is not None:
            try:
                await channel.send(embed=embed)
            except (discord.Forbidden, discord.HTTPException):
                pass

    async def log_action(self, guild, title: str, color: discord.Color, target: str, moderator: str,
                         reason: str = "", extra: str = ""):
        embed = discord.Embed(title=title, color=color, timestamp=discord.utils.utcnow())
        embed.add_field(name="Đối tượng", value=target, inline=True)
        embed.add_field(name="Bởi", value=moderator, inline=True)
        if extra:
            embed.add_field(name="Chi tiết", value=extra, inline=True)
        if reason:
            embed.add_field(name="Lý do", value=reason[:1000], inline=False)
        await self.log(guild, embed)

    # ---------------- Cảnh cáo (dùng chung cho /warn, AutoMod, DM chủ bot) ----------------
    async def issue_warn(self, guild, member, reason: str, moderator: str, channel=None,
                         escalate: bool = False, notify: bool = True) -> int:
        count = await db.add_warn(guild.id, member.id, f"[{time.strftime('%d/%m %H:%M')}] {reason}")
        await self.log_action(guild, "⚠️ Cảnh cáo", discord.Color.yellow(), member.mention, moderator, reason,
                              extra=f"Tổng: {count}")
        if notify:
            try:
                await member.send(f"⚠️ Bạn bị cảnh cáo ở **{guild.name}** (tổng {count} cảnh cáo). Lý do: *{reason}*")
            except (discord.Forbidden, discord.HTTPException):
                pass
        if escalate and count >= 3 and count % 3 == 0:  # đủ 3 lần -> mute 10 phút
            try:
                await member.timeout(datetime.timedelta(minutes=10), reason="Đủ 3 lần cảnh cáo")
                if channel is not None:
                    await channel.send(f"🔇 {member.mention} đủ 3 cảnh cáo, bị tắt tiếng 10 phút. Ngồi suy ngẫm đi!")
            except (discord.Forbidden, discord.HTTPException):
                pass
        return count

    # ---------------- AutoMod ----------------
    async def _delete(self, message: discord.Message) -> bool:
        self._bot_deleted.add(message.id)
        if len(self._bot_deleted) > 500:
            self._bot_deleted.clear()
            self._bot_deleted.add(message.id)
        try:
            await message.delete()
            return True
        except (discord.Forbidden, discord.NotFound):
            return False

    def _is_spam(self, message: discord.Message) -> bool:
        now = time.time()
        dq = self._recent[(message.guild.id, message.author.id)]
        dq.append((now, hash(message.content.strip().lower())))
        while dq and now - dq[0][0] > 20:
            dq.popleft()
        in_window = sum(1 for t, _h in dq if now - t <= config.SPAM_WINDOW)
        same = sum(1 for _t, h in dq if h == dq[-1][1]) if message.content.strip() else 0
        return in_window >= config.SPAM_MAX_MESSAGES or same >= config.SPAM_DUPLICATES

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or not isinstance(message.author, discord.Member):
            return
        if is_owner(message.author.id):
            return
        # Người có quyền quản lý tin nhắn được miễn
        perms = message.channel.permissions_for(message.author)
        if perms.manage_messages or perms.administrator:
            return
        cfg = await self.get_cfg(message.guild.id)

        if cfg["profanity"] and message.content:
            _words, rx = await self.get_custom(message.guild.id)
            found = find_bad_words(message.content, rx)
            if found:
                await self._on_profanity(message, found)
                return
        if cfg["invites"] and INVITE_RE.search(message.content or ""):
            if await self._delete(message):
                await message.channel.send(
                    f"🔗 {message.author.mention} server này không cho gửi link mời Discord nhé!", delete_after=10)
                await self.log_action(message.guild, "🔗 AutoMod: link mời", discord.Color.orange(),
                                      message.author.mention, "AutoMod", extra=f"Kênh: {message.channel.mention}")
            return
        if cfg["mentions"] and len(message.mentions) + len(message.role_mentions) >= config.MAX_MENTIONS:
            if await self._delete(message):
                await message.channel.send(
                    f"📢 {message.author.mention} đừng tag hàng loạt nha!", delete_after=10)
                await self.log_action(message.guild, "📢 AutoMod: tag hàng loạt", discord.Color.orange(),
                                      message.author.mention, "AutoMod", extra=f"Kênh: {message.channel.mention}")
            return
        if cfg["spam"] and self._is_spam(message):
            self._recent.pop((message.guild.id, message.author.id), None)
            await self._delete(message)
            try:
                await message.author.timeout(datetime.timedelta(minutes=config.SPAM_TIMEOUT_MINUTES), reason="AutoMod: spam")
                await message.channel.send(
                    f"🔇 {message.author.mention} spam nhanh quá, tắt tiếng {config.SPAM_TIMEOUT_MINUTES} phút cho hạ nhiệt!",
                    delete_after=15)
            except (discord.Forbidden, discord.HTTPException):
                await message.channel.send(f"⚠️ {message.author.mention} đừng spam nhé!", delete_after=10)
            await self.log_action(message.guild, "🚨 AutoMod: spam", discord.Color.red(),
                                  message.author.mention, "AutoMod", extra=f"Kênh: {message.channel.mention}")

    async def _on_profanity(self, message: discord.Message, found: list):
        if not await self._delete(message):
            return
        scold = SCOLD_MESSAGES[message.author.id % len(SCOLD_MESSAGES)]
        await message.channel.send(scold.format(user=message.author.mention), delete_after=15)
        # Chỉ xóa tin + nhắc nhở. KHÔNG tự ghi cảnh cáo / tự mute: admin tự quyết bằng /warn, /mute
        await self.log_action(message.guild, "🧼 AutoMod: từ cấm", discord.Color.orange(), message.author.mention,
                              "AutoMod", extra=f"Từ: {', '.join(found)}")

    # ---------------- Log tin nhắn xóa / sửa ----------------
    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if message.guild is None or message.author.bot:
            return
        if message.id in self._bot_deleted:
            self._bot_deleted.discard(message.id)
            return
        if not (await self.get_cfg(message.guild.id))["logmsg"]:
            return
        if not message.content and not message.attachments:
            return
        embed = discord.Embed(title="🗑️ Tin nhắn bị xóa", color=discord.Color.dark_grey(), timestamp=discord.utils.utcnow())
        embed.add_field(name="Tác giả", value=f"{message.author.mention} (`{message.author.id}`)", inline=True)
        embed.add_field(name="Kênh", value=message.channel.mention, inline=True)
        if message.content:
            embed.add_field(name="Nội dung", value=message.content[:1000], inline=False)
        if message.attachments:
            embed.add_field(name="Đính kèm", value="\n".join(a.filename for a in message.attachments)[:500], inline=False)
        await self.log(message.guild, embed)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if after.guild is None or after.author.bot or before.content == after.content:
            return
        if not (await self.get_cfg(after.guild.id))["logmsg"]:
            return
        embed = discord.Embed(title="✏️ Tin nhắn được sửa", color=discord.Color.light_grey(), timestamp=discord.utils.utcnow())
        embed.add_field(name="Tác giả", value=f"{after.author.mention} (`{after.author.id}`)", inline=True)
        embed.add_field(name="Kênh", value=f"{after.channel.mention} • [đến tin]({after.jump_url})", inline=True)
        embed.add_field(name="Trước", value=(before.content or "—")[:1000], inline=False)
        embed.add_field(name="Sau", value=(after.content or "—")[:1000], inline=False)
        await self.log(after.guild, embed)

    # ==================== Lệnh: cảnh cáo ====================
    @app_commands.command(name="warn", description="Cảnh cáo một thành viên (chỉ ghi hồ sơ, không tự động phạt).")
    @app_commands.describe(user="Người bị cảnh cáo", ly_do="Lý do")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    @app_commands.rename(ly_do="reason")
    async def warn(self, interaction: discord.Interaction, user: discord.Member, ly_do: str = "Không rõ"):
        if not has_perm(interaction.user, "moderate_members"):
            return await deny(interaction, "Bạn không có quyền cảnh cáo người khác 😑")
        block = helpers.target_block_reason(interaction.guild, interaction.user, user)
        if block:
            return await deny(interaction, f"🚫 {block}")
        await interaction.response.defer()
        count = await self.issue_warn(interaction.guild, user, ly_do, interaction.user.mention)
        joke = WARN_JOKES[count % len(WARN_JOKES)]
        await interaction.followup.send(f"⚠️ {joke.format(user=user.mention, count=count)}\n📋 Lý do: *{ly_do}*")

    @app_commands.command(name="warns", description="Xem hồ sơ cảnh cáo của thành viên.")
    @app_commands.describe(user="Thành viên cần xem (mặc định: chính bạn)")
    @app_commands.guild_only()
    async def warns(self, interaction: discord.Interaction, user: discord.Member = None):
        target = user or interaction.user
        if target.id != interaction.user.id and not has_perm(interaction.user, "moderate_members"):
            return await deny(interaction, "Chỉ mod mới xem được hồ sơ của người khác 😉")
        rows = await db.get_warns(interaction.guild.id, target.id)
        if not rows:
            return await respond(interaction, f"✨ **{target.display_name}** trong veo như pha lê, chưa có cảnh cáo nào.")
        embed = discord.Embed(title=f"⚠️ Hồ sơ cảnh cáo - {target.display_name}", color=discord.Color.orange())
        embed.add_field(name="Tổng số", value=str(len(rows)), inline=True)
        lines = "\n".join(f"`#{r['id']}` {r['reason']}" for r in rows[-10:])
        embed.add_field(name="Lịch sử (10 gần nhất)", value=lines[:1000], inline=False)
        embed.set_footer(text="Mod xóa 1 cảnh cáo bằng /unwarn")
        await respond(interaction, embed=embed)

    @app_commands.command(name="unwarn", description="Xóa 1 cảnh cáo theo số #ID (xem trong /warns).")
    @app_commands.describe(user="Thành viên", warn_id="Số ID của cảnh cáo (ví dụ 12)")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def unwarn(self, interaction: discord.Interaction, user: discord.Member, warn_id: int):
        if not has_perm(interaction.user, "moderate_members"):
            return await deny(interaction)
        ok = await db.delete_warn(interaction.guild.id, user.id, warn_id)
        if not ok:
            return await respond(interaction, "Không tìm thấy cảnh cáo này của thành viên đó.", ephemeral=True)
        await self.log_action(interaction.guild, "✅ Xóa 1 cảnh cáo", discord.Color.green(), user.mention,
                              interaction.user.mention, extra=f"#{warn_id}")
        await respond(interaction, f"✅ Đã xóa cảnh cáo `#{warn_id}` của **{user.display_name}**.")

    @app_commands.command(name="clearwarns", description="Xóa hết cảnh cáo của thành viên.")
    @app_commands.describe(user="Thành viên cần xóa sạch cảnh cáo")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def clearwarns(self, interaction: discord.Interaction, user: discord.Member):
        if not has_perm(interaction.user, "moderate_members"):
            return await deny(interaction)
        await db.clear_warns(interaction.guild.id, user.id)
        await self.log_action(interaction.guild, "🧹 Xóa hết cảnh cáo", discord.Color.green(), user.mention, interaction.user.mention)
        await respond(interaction, f"🧹 Đã xóa sạch vết nhơ của **{user.display_name}**. Sống tốt nhé!")

    # ==================== Lệnh: mute / kick / ban ====================
    @app_commands.command(name="mute", description="Tắt tiếng thành viên trong một số phút.")
    @app_commands.describe(user="Người bị mute", phut="Số phút (mặc định 10, tối đa 40320 = 28 ngày)", ly_do="Lý do")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    @app_commands.rename(phut="minutes", ly_do="reason")
    async def mute(self, interaction: discord.Interaction, user: discord.Member, phut: int = 10, ly_do: str = "Không rõ"):
        if not has_perm(interaction.user, "moderate_members"):
            return await deny(interaction, "Bạn không có quyền mute ai hết 😑")
        if phut < 1 or phut > 40320:
            return await deny(interaction, "Số phút hợp lệ: 1 - 40320 (28 ngày).")
        block = helpers.target_block_reason(interaction.guild, interaction.user, user)
        if block:
            return await deny(interaction, f"🚫 {block}")
        try:
            await user.timeout(datetime.timedelta(minutes=phut), reason=f"{interaction.user}: {ly_do}")
        except discord.Forbidden:
            return await deny(interaction, "Mình không đủ quyền để mute người này.")
        await self.log_action(interaction.guild, "🔇 Mute", discord.Color.dark_orange(), user.mention,
                              interaction.user.mention, ly_do, extra=helpers.fmt_duration(phut * 60))
        await respond(interaction, f"🔇 {user.mention} bị tắt tiếng **{helpers.fmt_duration(phut * 60)}**. Lý do: *{ly_do}*")

    @app_commands.command(name="unmute", description="Mở tắt tiếng cho thành viên.")
    @app_commands.describe(user="Người được mở mute")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def unmute(self, interaction: discord.Interaction, user: discord.Member):
        if not has_perm(interaction.user, "moderate_members"):
            return await deny(interaction)
        try:
            await user.timeout(None, reason=f"{interaction.user}: mở mute")
        except discord.Forbidden:
            return await deny(interaction, "Mình không đủ quyền.")
        await self.log_action(interaction.guild, "🔊 Unmute", discord.Color.green(), user.mention, interaction.user.mention)
        await respond(interaction, f"🔊 {user.mention} được nói lại rồi. Nói nhẹ thôi nhé!")

    @app_commands.command(name="kick", description="Đuổi thành viên ra khỏi server.")
    @app_commands.describe(user="Người bị kick", ly_do="Lý do")
    @app_commands.default_permissions(kick_members=True)
    @app_commands.guild_only()
    @app_commands.rename(ly_do="reason")
    async def kick(self, interaction: discord.Interaction, user: discord.Member, ly_do: str = "Không rõ"):
        if not has_perm(interaction.user, "kick_members"):
            return await deny(interaction, "Bạn không có quyền kick 😑")
        block = helpers.target_block_reason(interaction.guild, interaction.user, user)
        if block:
            return await deny(interaction, f"🚫 {block}")
        await interaction.response.defer()
        try:
            await user.send(f"👢 Bạn đã bị đuổi khỏi server **{interaction.guild.name}**. Lý do: *{ly_do}*")
        except (discord.Forbidden, discord.HTTPException):
            pass
        try:
            await user.kick(reason=f"{interaction.user}: {ly_do}")
        except discord.Forbidden:
            return await interaction.followup.send("Mình không đủ quyền kick người này.", ephemeral=True)
        await self.log_action(interaction.guild, "👢 Kick", discord.Color.orange(), f"{user} (`{user.id}`)",
                              interaction.user.mention, ly_do)
        await interaction.followup.send(f"👢 **{user.display_name}** đã bay màu khỏi server. Lý do: *{ly_do}*")

    @app_commands.command(name="ban", description="Cấm thành viên vĩnh viễn.")
    @app_commands.describe(user="Người bị ban", ly_do="Lý do", xoa_tin_nhan_ngay="Xóa tin nhắn của họ trong bao nhiêu ngày (0-7)")
    @app_commands.default_permissions(ban_members=True)
    @app_commands.guild_only()
    @app_commands.rename(ly_do="reason", xoa_tin_nhan_ngay="delete_days")
    async def ban(self, interaction: discord.Interaction, user: discord.Member, ly_do: str = "Không rõ",
                  xoa_tin_nhan_ngay: int = 0):
        if not has_perm(interaction.user, "ban_members"):
            return await deny(interaction, "Bạn không có quyền ban 😑")
        block = helpers.target_block_reason(interaction.guild, interaction.user, user)
        if block:
            return await deny(interaction, f"🚫 {block}")
        await interaction.response.defer()
        try:
            await user.send(f"🔨 Bạn đã bị cấm khỏi server **{interaction.guild.name}**. Lý do: *{ly_do}*")
        except (discord.Forbidden, discord.HTTPException):
            pass
        days = max(0, min(7, xoa_tin_nhan_ngay))
        try:
            await interaction.guild.ban(user, reason=f"{interaction.user}: {ly_do}", delete_message_seconds=days * 86400)
        except discord.Forbidden:
            return await interaction.followup.send("Mình không đủ quyền ban người này.", ephemeral=True)
        await self.log_action(interaction.guild, "🔨 Ban", discord.Color.red(), f"{user} (`{user.id}`)",
                              interaction.user.mention, ly_do)
        await interaction.followup.send(f"🔨 **{user.display_name}** đã nhận bánh mì chiên. Lý do: *{ly_do}*")

    @app_commands.command(name="unban", description="Gỡ cấm cho người dùng (theo ID, xem bằng /banlist).")
    @app_commands.describe(user_id="ID người dùng cần gỡ cấm")
    @app_commands.default_permissions(ban_members=True)
    @app_commands.guild_only()
    async def unban(self, interaction: discord.Interaction, user_id: str):
        if not has_perm(interaction.user, "ban_members"):
            return await deny(interaction)
        uid = helpers.parse_user_id(user_id)
        if uid is None:
            return await deny(interaction, "User ID phải là một dãy số (bật Developer Mode rồi Copy ID).")
        try:
            await interaction.guild.unban(discord.Object(id=uid), reason=f"{interaction.user}: gỡ cấm")
        except discord.NotFound:
            return await deny(interaction, "Người này không có trong danh sách cấm.")
        except discord.Forbidden:
            return await deny(interaction, "Mình không đủ quyền.")
        await self.log_action(interaction.guild, "🔓 Gỡ cấm", discord.Color.green(), f"ID `{uid}`", interaction.user.mention)
        await respond(interaction, f"🔓 Đã gỡ cấm cho ID `{uid}`. Lần sau đừng nhé!")

    # ==================== Lệnh: dọn dẹp ====================
    @app_commands.command(name="purge", description="Dọn tin nhắn gần đây trong kênh (có thể lọc theo người / bot / từ khóa).")
    @app_commands.describe(so_luong="Quét bao nhiêu tin gần nhất (1-100)", user="Chỉ xóa tin của người này",
                           chi_bot="Chỉ xóa tin của bot", chua_tu="Chỉ xóa tin có chứa từ này")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.guild_only()
    @app_commands.rename(so_luong="amount", chi_bot="bots_only", chua_tu="contains")
    async def purge(self, interaction: discord.Interaction, so_luong: int, user: discord.Member = None,
                    chi_bot: bool = False, chua_tu: str = None):
        if not has_perm(interaction.user, "manage_messages"):
            return await deny(interaction, "Không có quyền dọn dẹp 🧹❌")
        if so_luong < 1 or so_luong > 100:
            return await deny(interaction, "Số lượng hợp lệ: 1 - 100.")
        keyword = chua_tu.lower() if chua_tu else None

        def check(m: discord.Message) -> bool:
            if m.pinned:
                return False
            if user is not None and m.author.id != user.id:
                return False
            if chi_bot and not m.author.bot:
                return False
            if keyword and keyword not in (m.content or "").lower():
                return False
            return True

        await interaction.response.defer(ephemeral=True)
        try:
            deleted = await interaction.channel.purge(limit=so_luong, check=check,
                                                      before=getattr(interaction, "purge_before", None))
        except discord.Forbidden:
            return await interaction.followup.send("Mình thiếu quyền Manage Messages / Read History ở kênh này.")
        await self.log_action(interaction.guild, "🧹 Dọn tin nhắn", discord.Color.blue(), interaction.channel.mention,
                              interaction.user.mention, extra=f"{len(deleted)} tin")
        await interaction.followup.send(f"🧹 Đã dọn **{len(deleted)}** tin nhắn. Sạch bóng luôn! (không xóa tin ghim)")

    @app_commands.command(name="slowmode", description="Đặt chế độ chậm cho kênh (giây).")
    @app_commands.describe(giay="Số giây giữa 2 tin (0 = tắt, tối đa 21600)")
    @app_commands.default_permissions(manage_channels=True)
    @app_commands.guild_only()
    @app_commands.rename(giay="seconds")
    async def slowmode(self, interaction: discord.Interaction, giay: int):
        if not has_perm(interaction.user, "manage_channels"):
            return await deny(interaction)
        giay = max(0, min(21600, giay))
        try:
            await interaction.channel.edit(slowmode_delay=giay, reason=f"{interaction.user}: slowmode")
        except discord.Forbidden:
            return await deny(interaction, "Mình không có quyền chỉnh kênh này.")
        msg = f"🐌 Slowmode: **{giay} giây**/tin nhắn." if giay else "🚀 Đã tắt slowmode."
        await respond(interaction, msg)

    @app_commands.command(name="dm", description="Nhắn riêng đến thành viên (Admin/Mod).")
    @app_commands.describe(user="Người nhận", noi_dung="Nội dung tin nhắn")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.guild_only()
    @app_commands.rename(noi_dung="content")
    async def dm(self, interaction: discord.Interaction, user: discord.Member, noi_dung: str):
        if not has_perm(interaction.user, "manage_messages"):
            return await deny(interaction, "Lệnh này dành cho admin/mod thôi nhé 😉")
        try:
            await user.send(f"📩 **Tin nhắn từ {interaction.guild.name}** (từ {interaction.user.display_name}):\n{noi_dung}\n"
                            f"*Bạn có thể trả lời ngay tại đây trong {config.DM_RELAY_SECONDS} giây, mình sẽ chuyển cho người gửi.*")
            self.set_relay(user.id, interaction.user.id, interaction.guild.name)
            await respond(interaction, f"📨 Đã gửi tin nhắn riêng cho **{user.display_name}**. Nếu họ trả lời trong {config.DM_RELAY_SECONDS} giây, "
                                       "mình sẽ chuyển lời nhắn đó cho bạn (qua DM).", ephemeral=True)
        except (discord.Forbidden, discord.HTTPException):
            await respond(interaction, "Người này tắt DM, không gửi được.", ephemeral=True)

    @app_commands.command(name="setmodlog", description="Đặt kênh nhật ký điều hành (mod log).")
    @app_commands.describe(kenh="Kênh nhận nhật ký")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    @app_commands.rename(kenh="channel")
    async def setmodlog(self, interaction: discord.Interaction, kenh: discord.TextChannel):
        if not has_perm(interaction.user, "manage_guild"):
            return await deny(interaction, "Cần quyền quản lý server 🙅")
        await db.set_channel(interaction.guild.id, "modlog", kenh.id)
        helpers.invalidate_channel_cache(interaction.guild.id, "modlog")
        await respond(interaction, f"📋 Mod log sẽ được gửi vào {kenh.mention}.")

    @app_commands.command(name="report", description="Báo cáo 1 thành viên vi phạm cho ban quản trị (ẩn danh với người bị báo).")
    @app_commands.describe(user="Người vi phạm", ly_do="Chuyện gì đã xảy ra?")
    @app_commands.checks.cooldown(1, 60.0, key=lambda i: i.user.id)
    @app_commands.guild_only()
    @app_commands.rename(ly_do="reason")
    async def baocao(self, interaction: discord.Interaction, user: discord.Member, ly_do: str):
        channel = await helpers.resolve_channel(interaction.guild, "modlog")
        if channel is None:
            return await deny(interaction, "Server chưa đặt kênh mod-log nên mình không chuyển báo cáo đi được. Nhắn thẳng ban quản trị nhé.")
        embed = discord.Embed(title="🚩 Báo cáo vi phạm", color=discord.Color.red(), timestamp=discord.utils.utcnow())
        embed.add_field(name="Người bị báo", value=f"{user.mention} (`{user.id}`)", inline=True)
        embed.add_field(name="Người báo", value=interaction.user.mention, inline=True)
        embed.add_field(name="Kênh", value=interaction.channel.mention if interaction.channel else "?", inline=True)
        embed.add_field(name="Nội dung", value=ly_do[:1000], inline=False)
        try:
            await channel.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException):
            return await deny(interaction, "Mình không gửi được vào kênh mod-log.")
        await respond(interaction, "✅ Đã chuyển báo cáo cho ban quản trị. Cảm ơn bạn!", ephemeral=True)

    # ==================== Lệnh: AutoMod ====================
    @app_commands.command(name="automod", description="Xem / bật / tắt các tính năng tự động kiểm duyệt.")
    @app_commands.describe(tinh_nang="Tính năng cần đổi (bỏ trống = xem tất cả)", bat="Bật (True) hay tắt (False)")
    @app_commands.choices(tinh_nang=[app_commands.Choice(name=v, value=k) for k, v in FEATURE_LABELS.items()])
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    @app_commands.rename(tinh_nang="feature", bat="enabled")
    async def automod(self, interaction: discord.Interaction, tinh_nang: app_commands.Choice[str] = None, bat: bool = None):
        if not has_perm(interaction.user, "manage_guild"):
            return await deny(interaction, "Cần quyền quản lý server 🙅")
        if tinh_nang is not None and bat is not None:
            await self.set_cfg(interaction.guild.id, tinh_nang.value, bat)
        cfg = await self.get_cfg(interaction.guild.id)
        await ui.send(interaction, self._automod_view(interaction.user.id, cfg), embed=self._automod_embed(cfg))

    def _automod_embed(self, cfg) -> discord.Embed:
        lines = [f"{'🟢' if cfg[k] else '🔴'} **{label}**" for k, label in FEATURE_LABELS.items()]
        embed = discord.Embed(title="🛡️ Cấu hình AutoMod", description="\n".join(lines), color=discord.Color.blurple())
        embed.set_footer(text="Bấm nút để bật/tắt · Thêm từ cấm riêng: /badwords")
        return embed

    def _automod_view(self, author_id: int, cfg) -> ui.AuthorView:
        view = ui.AuthorView(author_id)
        for key, label in FEATURE_LABELS.items():
            async def toggle(i, key=key):
                if not has_perm(i.user, "manage_guild"):
                    return await i.response.send_message("Cần quyền quản lý server 🙅", ephemeral=True)
                current = await self.get_cfg(i.guild.id)
                await self.set_cfg(i.guild.id, key, not current[key])
                new = await self.get_cfg(i.guild.id)
                fresh = self._automod_view(author_id, new)
                fresh.message = view.message
                view.stop()
                await i.response.edit_message(embed=self._automod_embed(new), view=fresh)
            view.button(label, toggle, emoji="🟢" if cfg[key] else "🔴",
                        style=discord.ButtonStyle.success if cfg[key] else discord.ButtonStyle.secondary)
        return view

    @app_commands.command(name="badwords", description="Quản lý danh sách từ cấm riêng của server.")
    @app_commands.describe(hanh_dong="Việc cần làm", tu="Từ / cụm từ (không cần khi xem)")
    @app_commands.choices(hanh_dong=[
        app_commands.Choice(name="Thêm từ cấm", value="them"),
        app_commands.Choice(name="Xóa từ cấm", value="xoa"),
        app_commands.Choice(name="Xem danh sách", value="xem"),
    ])
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    @app_commands.rename(hanh_dong="action", tu="word")
    async def tucam(self, interaction: discord.Interaction, hanh_dong: app_commands.Choice[str], tu: str = None):
        if not has_perm(interaction.user, "manage_guild"):
            return await deny(interaction, "Cần quyền quản lý server 🙅")
        gid = interaction.guild.id
        words, _rx = await self.get_custom(gid)
        action = hanh_dong.value
        if action == "xem":
            body = ", ".join(f"`{w}`" for w in words) or "Chưa có từ nào (đang dùng danh sách mặc định của bot)."
            return await respond(interaction, f"📕 **Từ cấm riêng của server:**\n{body}", ephemeral=True)
        word = normalize(tu or "")
        if not word or len(word) > 40:
            return await deny(interaction, "Cần nhập `word` (tối đa 40 ký tự).")
        if action == "them":
            if word in words:
                return await respond(interaction, "Từ này đã có trong danh sách rồi.", ephemeral=True)
            if len(words) >= 200:
                return await deny(interaction, "Tối đa 200 từ cấm riêng.")
            words = words + [word]
            msg = f"✅ Đã thêm `{word}` vào từ cấm."
        else:
            if word not in words:
                return await respond(interaction, "Từ này không có trong danh sách riêng.", ephemeral=True)
            words = [w for w in words if w != word]
            msg = f"🗑️ Đã bỏ `{word}` khỏi từ cấm."
        await db.set_kv(gid, "badwords_custom", json.dumps(words, ensure_ascii=False))
        self._custom.pop(gid, None)
        await respond(interaction, msg, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Moderation(bot))

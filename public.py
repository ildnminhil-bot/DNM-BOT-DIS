"""
Cog Public (v8): tính năng cho bot công khai ở nhiều server.
- Tự giới thiệu khi vào server mới (kèm nút Hỗ trợ / Mời bot, cảnh báo nếu thiếu quyền).
- Mã mời server hỗ trợ: bot tự tạo & lưu mã vĩnh viễn từ SUPPORT_GUILD_ID -> /support.
- /invite, /about, /feedback, /privacy, /changelog, /setup (cài đặt nhanh), /deletedata.
- Danh sách chặn (server / người dùng) do chủ bot quản lý bằng DM; áp dụng cho mọi lệnh slash.
- Đếm lượt dùng lệnh, báo chủ bot khi bot vào / rời server, cập nhật trạng thái "N server".
"""
import asyncio
import json
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

import config
import db
import helpers
import persist
from helpers import deny, has_perm, is_owner, respond

REQUIRED_PERMS = (
    ("view_channel", "Xem kênh"), ("send_messages", "Gửi tin nhắn"), ("embed_links", "Nhúng liên kết"),
    ("read_message_history", "Đọc lịch sử"), ("add_reactions", "Thêm reaction"),
    ("manage_messages", "Quản lý tin nhắn (AutoMod, purge)"), ("manage_roles", "Quản lý role"),
    ("moderate_members", "Timeout thành viên"), ("kick_members", "Kick"), ("ban_members", "Ban"),
    ("manage_channels", "Quản lý kênh (/lock, /setup)"),
)
CHANGELOG = (
    "**v8.0** — Bot công khai: tự giới thiệu khi vào server, `/setup`, `/support`, `/invite`, `/about`, `/feedback`, giveaway, todo, "
    "chặn người/server xấu, `/deletedata`.\n"
    "**v7.1** — Sửa lỗi Gemini (tự chọn model còn sống), `/ask` `/translate` `/summarize` `/rewrite` `/explain`, `/calc`.\n"
    "**v7.0** — Nối từ có kiểm tra nghĩa, AutoMod tùy chọn, level, chào mừng, quản lý server nâng cao."
)
PRIVACY = (
    "**Bot lưu những gì?**\n"
    "• Cấu hình server bạn đặt (kênh chức năng, role tự nhận, chào mừng, AutoMod, từ cấm riêng).\n"
    "• Hồ sơ cảnh cáo, điểm nối từ, XP/level, nhắc nhở, danh sách việc cần làm bạn tự tạo.\n"
    "• Khi bạn chat với AI: **12 tin nhắn gần nhất** của bạn trong kênh đó để bot nhớ ngữ cảnh. "
    "Nội dung gửi cho Gemini (Google) để tạo câu trả lời.\n\n"
    "**Bot KHÔNG** đọc DM của bạn với người khác, không bán dữ liệu, không lưu mật khẩu hay thông tin thanh toán.\n\n"
    "**Xóa dữ liệu:** `/clear` `/reset` xóa dữ liệu AI của riêng bạn · quản trị viên dùng `/deletedata` để xóa toàn bộ dữ liệu của server "
    "(hoặc chỉ cần kick bot rồi dùng lệnh này trước khi rời).\n"
    "Khiếu nại / hỏi thêm: `/support`."
)
TIPS_INTRO = (
    "🚀 **Bắt đầu nhanh**\n"
    "1️⃣ Quản trị viên gõ **`/setup`** để bot tự tạo các kênh thông-báo, nối-từ, mod-log.\n"
    "2️⃣ Gõ **`/help`** để xem toàn bộ lệnh (menu chọn theo nhóm).\n"
    "3️⃣ Nhắc **@tên_bot** để chat với AI.\n"
    "🗣️ Không nhớ tên lệnh? Gõ **@tên_bot !việc muốn làm**.\n"
    "4️⃣ Muốn bảo vệ server? **`/automod`** (mặc định tắt, bạn tự bật những gì cần)."
)


def invite_url(client_id: int) -> str:
    return (f"https://discord.com/oauth2/authorize?client_id={client_id}"
            f"&permissions={config.INVITE_PERMISSIONS}&scope=bot%20applications.commands")


def link_view(links) -> discord.ui.View:
    """Hàng nút liên kết. links: [(nhãn, url), ...] (bỏ qua mục không có url)."""
    view = discord.ui.View(timeout=None)
    for label, url in links:
        if url:
            view.add_item(discord.ui.Button(label=label, url=url, style=discord.ButtonStyle.link))
    return view


def missing_perms(guild: discord.Guild) -> list:
    me = guild.me
    if me is None:
        return []
    perms = me.guild_permissions
    if perms.administrator:
        return []
    return [label for attr, label in REQUIRED_PERMS if not getattr(perms, attr, True)]


class ConfirmDeleteView(discord.ui.View):
    def __init__(self, user_id: int):
        super().__init__(timeout=30)
        self.user_id, self.confirmed = user_id, False
        yes = discord.ui.Button(label="Xóa vĩnh viễn", style=discord.ButtonStyle.danger, emoji="🗑️")
        no = discord.ui.Button(label="Hủy", style=discord.ButtonStyle.secondary)
        yes.callback, no.callback = self._yes, self._no
        self.add_item(yes)
        self.add_item(no)

    async def _gate(self, interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("Nút này không phải của bạn 😅", ephemeral=True)
            return False
        return True

    async def _yes(self, interaction):
        if await self._gate(interaction):
            self.confirmed = True
            self.stop()
            await interaction.response.defer()

    async def _no(self, interaction):
        if await self._gate(interaction):
            self.stop()
            await interaction.response.defer()


_SEND_KEYS = ("embed", "embeds", "file", "files", "view", "allowed_mentions", "delete_after",
              "silent", "suppress_embeds", "tts")


class _Anon:
    """Trả lời lệnh / bằng tin nhắn thường để không hiện ai đã dùng lệnh.
    Người gọi chỉ thấy "đang nghĩ..." (riêng tư) rồi nó biến mất."""

    def __init__(self, interaction):
        self.i = interaction
        self.response, self.followup = interaction.response, interaction.followup
        self.placeholder = False   # đang còn dòng "đang nghĩ..." riêng tư
        self.private = False       # lệnh chủ động defer(ephemeral=True)

    async def post(self, content, kwargs):
        kw = {k: v for k, v in kwargs.items()
              if k in _SEND_KEYS and v is not None and v is not discord.utils.MISSING}
        if not self.i.permissions.mention_everyone:
            # đăng bằng tin thường thì không được để người không có quyền mượn bot ping @everyone
            old = kw.get("allowed_mentions")
            kw["allowed_mentions"] = discord.AllowedMentions(
                everyone=False, roles=False, users=old.users if old else True)
        try:
            msg = await self.i.channel.send(None if content is discord.utils.MISSING else content, **kw)
        except discord.HTTPException as e:
            print(f"[AN DANH] không đăng được, trả lời riêng: {e}")
            self.placeholder = False
            kwargs = {k: v for k, v in kwargs.items() if k not in ("ephemeral", "wait", "delete_after")}
            return await self.followup.send(content, ephemeral=True, wait=True, **kwargs)
        self.i._original_response = msg   # để original_response() trả đúng tin này
        if self.placeholder:
            self.placeholder = False
            try:
                await self.i.delete_original_response()
            except discord.HTTPException:
                pass
        return msg


class _AnonResponse:
    def __init__(self, anon):
        self.anon = anon

    def __getattr__(self, name):   # is_done, send_modal, edit_message... giữ nguyên
        return getattr(self.anon.response, name)

    async def defer(self, *, ephemeral=False, thinking=False):
        self.anon.private, self.anon.placeholder = ephemeral, True
        await self.anon.response.defer(ephemeral=True, thinking=True)

    async def send_message(self, content=None, **kwargs):
        if kwargs.get("ephemeral"):
            return await self.anon.response.send_message(content, **kwargs)
        self.anon.placeholder = True
        await self.anon.response.defer(ephemeral=True, thinking=True)
        return await self.anon.post(content, kwargs)


class _AnonFollowup:
    def __init__(self, anon):
        self.anon = anon

    def __getattr__(self, name):
        return getattr(self.anon.followup, name)

    async def send(self, content=discord.utils.MISSING, **kwargs):
        if kwargs.get("ephemeral") or self.anon.private:
            kwargs["ephemeral"] = True
            self.anon.placeholder = False
            return await self.anon.followup.send(content, **kwargs)
        return await self.anon.post(content, kwargs)


def make_anonymous(interaction) -> None:
    if not (config.ANONYMOUS_COMMANDS and isinstance(interaction, discord.Interaction)):
        return
    if interaction.type is not discord.InteractionType.application_command or interaction.guild is None:
        return
    channel = interaction.channel
    if channel is None:
        return
    bot_perms = interaction.app_permissions
    can_send = (bot_perms.send_messages_in_threads if isinstance(channel, discord.Thread)
                else bot_perms.send_messages)
    if not (can_send and bot_perms.view_channel and interaction.permissions.send_messages):
        return   # thiếu quyền: giữ cách trả lời bình thường
    anon = _Anon(interaction)
    interaction._cs_response, interaction._cs_followup = _AnonResponse(anon), _AnonFollowup(anon)
    # ẩn với thành viên, nhưng log Render vẫn ghi để truy khi có người phá
    print(f"[LENH] user={interaction.user.id} /{getattr(interaction.command, 'qualified_name', '?')} kênh={channel.id}")


class Public(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._block = {"users": {}, "guilds": {}}
        self._usage: dict = {}
        self._invite_lock = asyncio.Lock()
        self._invite_checked = 0.0
        self._ready_done = False

    # ---------------- vòng đời ----------------
    async def cog_load(self):
        await self._load_block()
        self.bot.tree.interaction_check = self._tree_check
        self.flush_usage.start()
        self.refresh_presence.start()

    def cog_unload(self):
        self.flush_usage.cancel()
        self.refresh_presence.cancel()

    @commands.Cog.listener()
    async def on_db_restored(self):
        await self._load_block()

    @commands.Cog.listener()
    async def on_ready(self):
        if self._ready_done:
            return
        self._ready_done = True
        for guild in list(self.bot.guilds):            # rời các server đã bị chặn lúc bot offline
            if guild.id in self._block["guilds"]:
                await self._leave_blocked(guild)
        url = await self.get_support_invite()
        print(f"[SUPPORT] Mã mời hỗ trợ: {url or 'CHƯA CÓ (bot chưa ở server hỗ trợ hoặc thiếu quyền Create Invite)'}")

    @tasks.loop(minutes=30)
    async def refresh_presence(self):
        if self.bot.is_ready():
            await self.bot.apply_presence()

    @tasks.loop(minutes=5)
    async def flush_usage(self):
        await self._flush_usage()

    @refresh_presence.before_loop
    @flush_usage.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    # ---------------- danh sách chặn ----------------
    async def _load_block(self):
        data = {"users": {}, "guilds": {}}
        raw = await db.get_kv(0, "blacklist")
        if raw:
            try:
                obj = json.loads(raw)
                for k in data:
                    data[k] = {int(i): str(r) for i, r in obj.get(k, {}).items()}
            except (ValueError, TypeError, AttributeError):
                pass
        self._block = data

    async def _save_block(self):
        await db.set_kv(0, "blacklist", json.dumps({k: {str(i): r for i, r in v.items()} for k, v in self._block.items()}))

    def is_blacklisted(self, user_id=None, guild_id=None) -> bool:
        return (user_id in self._block["users"]) or (guild_id in self._block["guilds"])

    async def block(self, kind: str, target_id: int, reason: str = "") -> None:
        self._block["users" if kind == "user" else "guilds"][target_id] = reason or "không nêu lý do"
        await self._save_block()
        if kind == "guild":
            guild = self.bot.get_guild(target_id)
            if guild is not None:
                await self._leave_blocked(guild)

    async def unblock(self, kind: str, target_id: int) -> bool:
        removed = self._block["users" if kind == "user" else "guilds"].pop(target_id, None)
        await self._save_block()
        return removed is not None

    def block_list(self) -> dict:
        return self._block

    async def _leave_blocked(self, guild: discord.Guild):
        try:
            await guild.leave()
        except discord.HTTPException:
            pass

    async def _tree_check(self, interaction: discord.Interaction) -> bool:
        if not is_owner(interaction.user.id) and self.is_blacklisted(interaction.user.id, interaction.guild_id):
            raise app_commands.CheckFailure("blacklisted")
        make_anonymous(interaction)
        return True

    async def leave_guild(self, guild_id: int) -> str:
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            return ""
        name = guild.name
        await guild.leave()
        return name

    # ---------------- đếm lượt dùng lệnh ----------------
    @commands.Cog.listener()
    async def on_app_command_completion(self, interaction: discord.Interaction, command):
        name = getattr(command, "qualified_name", None) or getattr(command, "name", "?")
        self._usage[name] = self._usage.get(name, 0) + 1

    async def _flush_usage(self):
        if not self._usage:
            return
        pending, self._usage = self._usage, {}
        try:
            stored = json.loads(await db.get_kv(0, "cmd_usage") or "{}")
        except ValueError:
            stored = {}
        for k, v in pending.items():
            stored[k] = int(stored.get(k, 0)) + v
        await db.set_kv(0, "cmd_usage", json.dumps(stored))

    async def usage_top(self, n: int = 15) -> list:
        await self._flush_usage()
        try:
            stored = json.loads(await db.get_kv(0, "cmd_usage") or "{}")
        except ValueError:
            stored = {}
        return sorted(stored.items(), key=lambda kv: kv[1], reverse=True)[:n]

    # ---------------- mã mời server hỗ trợ ----------------
    async def get_support_invite(self, force: bool = False):
        """Trả về URL mời server hỗ trợ (tạo mới nếu chưa có / mã cũ hết hạn). Không có -> dùng SUPPORT_INVITE_URL hoặc None."""
        async with self._invite_lock:
            code = await db.get_kv(0, "support_invite")
            if code and not force:
                if time.time() - self._invite_checked < 3600:
                    return f"https://discord.gg/{code}"
                try:
                    await self.bot.fetch_invite(code)
                    self._invite_checked = time.time()
                    return f"https://discord.gg/{code}"
                except discord.NotFound:
                    pass                                  # mã đã bị xóa -> tạo lại
                except discord.HTTPException:
                    return f"https://discord.gg/{code}"   # lỗi mạng thoáng qua: giữ mã cũ
            guild = self.bot.get_guild(config.SUPPORT_GUILD_ID) if config.SUPPORT_GUILD_ID else None
            if guild is not None and guild.me is not None:
                candidates = [guild.system_channel, guild.rules_channel, *guild.text_channels]
                seen = set()
                for ch in candidates:
                    if ch is None or ch.id in seen:
                        continue
                    seen.add(ch.id)
                    if not ch.permissions_for(guild.me).create_instant_invite:
                        continue
                    try:
                        inv = await ch.create_invite(max_age=0, max_uses=0, unique=False, reason="Mã mời hỗ trợ của bot")
                    except (discord.Forbidden, discord.HTTPException):
                        continue
                    await db.set_kv(0, "support_invite", inv.code)
                    self._invite_checked = time.time()
                    return f"https://discord.gg/{inv.code}"
            return config.SUPPORT_INVITE_URL or None

    async def _links(self):
        return [("Server hỗ trợ", await self.get_support_invite()), ("Mời bot", invite_url(self.bot.user.id))]

    # ---------------- vào / rời server ----------------
    async def _notify(self, text: str):
        owner = self.bot.get_cog("OwnerDM")
        if config.NOTIFY_GUILD_EVENTS and owner is not None:
            await owner._notify_owners(text)

    def _pick_channel(self, guild: discord.Guild):
        me = guild.me
        order = [guild.system_channel, *guild.text_channels]
        for ch in order:
            if ch is None:
                continue
            p = ch.permissions_for(me)
            if p.send_messages and p.embed_links:
                return ch
        for ch in guild.text_channels:
            if ch.permissions_for(me).send_messages:
                return ch
        return None

    def intro_embed(self, guild: discord.Guild) -> discord.Embed:
        embed = discord.Embed(
            title=f"Xin chào {guild.name}! 👋",
            description=("Cảm ơn bạn đã thêm mình! Mình là **bot AI tiếng Việt** (chạy Gemini) kèm bộ công cụ quản lý server, "
                         "nối từ, level, giveaway và nhiều thứ khác.\n\n" + TIPS_INTRO),
            color=discord.Color.blurple(),
        )
        embed.add_field(name="🛡️ Quản lý", value="warn · mute · kick · ban · purge · lock · AutoMod · log", inline=True)
        embed.add_field(name="🧠 AI", value="chat · `/ask` · `/translate` · `/summarize` · `/explain`", inline=True)
        embed.add_field(name="🎮 Vui", value="nối từ · level · giveaway · `/rps` · `/ship`", inline=True)
        miss = missing_perms(guild)
        if miss:
            embed.add_field(name="⚠️ Mình đang thiếu quyền", value=", ".join(miss)[:1000] +
                            "\nVào Cài đặt server → Vai trò → role của bot để bật thêm, nếu bạn muốn dùng đủ tính năng.", inline=False)
        embed.set_footer(text=f"{config.BOT_VERSION} • /support nếu cần giúp đỡ")
        return embed

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild):
        if guild.id in self._block["guilds"]:
            await self._leave_blocked(guild)
            await self._notify(f"🚫 Đã tự rời server bị chặn **{guild.name}** (`{guild.id}`).")
            return
        channel = self._pick_channel(guild)
        if channel is not None:
            try:
                await channel.send(embed=self.intro_embed(guild), view=link_view(await self._links()))
            except (discord.Forbidden, discord.HTTPException):
                pass
        await self._notify(
            f"➕ Vào server **{guild.name}** (`{guild.id}`) · {guild.member_count} thành viên · chủ: <@{guild.owner_id}>\n"
            f"Tổng: **{len(self.bot.guilds)}** server")
        await self.bot.apply_presence()

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild):
        await self._notify(f"➖ Rời server **{guild.name}** (`{guild.id}`) · {guild.member_count} thành viên\n"
                           f"Còn lại: **{len(self.bot.guilds)}** server\n"
                           "(Dữ liệu server vẫn được giữ phòng khi mời lại; quản trị viên có thể xóa bằng `/deletedata`.)")
        await self.bot.apply_presence()

    # ==================== Lệnh ====================
    async def send_support(self, interaction: discord.Interaction):
        url = await self.get_support_invite()
        if not url:
            return await respond(interaction, f"🛠️ Cần giúp đỡ? Liên hệ trực tiếp: **{config.SUPPORT_CONTACT}**", ephemeral=True)
        embed = discord.Embed(title="🛠️ Server hỗ trợ", color=discord.Color.green(),
                              description=("Vào server hỗ trợ để hỏi đáp, báo lỗi, góp ý hoặc khiếu nại.\n"
                                           f"Mã mời: **{url}**\n(Chạm giữ vào mã để sao chép)"))
        embed.set_footer(text=f"Hoặc liên hệ trực tiếp: {config.SUPPORT_CONTACT}")
        await respond(interaction, embed=embed, view=link_view([("Tham gia server hỗ trợ", url)]))

    @app_commands.command(name="support", description="Nhận mã mời vào server hỗ trợ của bot.")
    async def hotro(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await self.send_support(interaction)

    @app_commands.command(name="invite", description="Lấy link mời bot vào server của bạn.")
    async def invite(self, interaction: discord.Interaction):
        url = invite_url(self.bot.user.id)
        embed = discord.Embed(title="➕ Mời bot", description="Bấm nút bên dưới để thêm mình vào server của bạn.", color=discord.Color.blurple())
        await respond(interaction, embed=embed, view=link_view([("Mời bot", url), ("Server hỗ trợ", await self.get_support_invite())]))

    @app_commands.command(name="about", description="Giới thiệu về bot.")
    async def about(self, interaction: discord.Interaction):
        guilds = self.bot.guilds
        embed = discord.Embed(
            title=f"🤖 {self.bot.user.name} {config.BOT_VERSION}",
            description="Bot AI tiếng Việt (Gemini) kèm công cụ quản lý server, nối từ có kiểm tra nghĩa, level, giveaway và tiện ích.",
            color=discord.Color.blurple())
        embed.add_field(name="Server", value=f"{len(guilds):,}", inline=True)
        embed.add_field(name="Thành viên", value=f"~{sum(g.member_count or 0 for g in guilds):,}", inline=True)
        embed.add_field(name="Độ trễ", value=f"{round(self.bot.latency * 1000)}ms", inline=True)
        embed.add_field(name="Hoạt động", value=helpers.fmt_duration(time.time() - self.bot.start_time), inline=True)
        embed.add_field(name="Lệnh /", value=str(len(self.bot.tree.get_commands())), inline=True)
        embed.add_field(name="Liên hệ", value=config.SUPPORT_CONTACT, inline=True)
        embed.set_footer(text="Dùng /help để xem lệnh • /privacy để biết bot lưu gì")
        await respond(interaction, embed=embed, view=link_view(await self._links()))

    @app_commands.command(name="changelog", description="Xem những thay đổi gần đây của bot.")
    async def changelog(self, interaction: discord.Interaction):
        await respond(interaction, embed=discord.Embed(title="📜 Có gì mới?", description=CHANGELOG, color=discord.Color.gold()))

    @app_commands.command(name="privacy", description="Bot lưu dữ liệu gì và cách xóa.")
    async def privacy(self, interaction: discord.Interaction):
        await respond(interaction, embed=discord.Embed(title="🔒 Quyền riêng tư", description=PRIVACY, color=discord.Color.dark_teal()), ephemeral=True)

    @app_commands.command(name="feedback", description="Gửi góp ý / báo lỗi trực tiếp cho chủ bot.")
    @app_commands.describe(loai="Loại phản hồi", noi_dung="Nội dung (càng chi tiết càng tốt)")
    @app_commands.choices(loai=[app_commands.Choice(name="Góp ý tính năng", value="gopy"),
                                app_commands.Choice(name="Báo lỗi", value="baoloi"),
                                app_commands.Choice(name="Khác", value="khac")])
    @app_commands.checks.cooldown(1, 120.0, key=lambda i: i.user.id)
    @app_commands.rename(loai="type", noi_dung="content")
    async def feedback(self, interaction: discord.Interaction, loai: app_commands.Choice[str],
                       noi_dung: app_commands.Range[str, 10, 1000]):
        owner = self.bot.get_cog("OwnerDM")
        if owner is None or not config.OWNER_IDS:
            return await deny(interaction, "Chủ bot chưa cấu hình nhận phản hồi. Dùng `/support` để vào server hỗ trợ nhé.")
        embed = discord.Embed(title=f"📬 {loai.name}", description=noi_dung, color=discord.Color.orange(), timestamp=discord.utils.utcnow())
        embed.add_field(name="Từ", value=f"{interaction.user} (`{interaction.user.id}`)", inline=True)
        if interaction.guild:
            embed.add_field(name="Server", value=f"{interaction.guild.name} (`{interaction.guild.id}`)", inline=True)
        await owner._notify_owners(None, embed=embed)
        await respond(interaction, "✅ Đã gửi cho chủ bot, cảm ơn bạn nhiều! 💌", ephemeral=True)

    # ---------------- cài đặt nhanh ----------------
    @app_commands.command(name="setup", description="Cài đặt nhanh: tự tạo kênh thông-báo, nối-từ, mod-log và gán cho bot.")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def setup_cmd(self, interaction: discord.Interaction):
        if not has_perm(interaction.user, "manage_guild"):
            return await deny(interaction, "Cần quyền quản lý server 🙅")
        guild = interaction.guild
        if not guild.me.guild_permissions.manage_channels:
            return await deny(interaction, "Mình cần quyền **Quản lý kênh** để tạo kênh. Hãy cấp quyền rồi chạy lại `/setup`, "
                                           "hoặc tự đặt kênh bằng `/setchannel`.")
        await interaction.response.defer()
        me_ow = discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True, read_message_history=True)
        plan = (("announce", "thông-báo", {guild.default_role: discord.PermissionOverwrite(send_messages=False), guild.me: me_ow}),
                ("wordchain", "nối-từ", {}),
                ("modlog", "mod-log", {guild.default_role: discord.PermissionOverwrite(view_channel=False), guild.me: me_ow}))
        lines = []
        for key, name, overwrites in plan:
            existing = await helpers.resolve_channel(guild, key)
            if existing is not None:
                await db.set_channel(guild.id, key, existing.id)
                helpers.invalidate_channel_cache(guild.id, key)
                lines.append(f"✅ {existing.mention} — dùng kênh có sẵn")
                continue
            try:
                ch = await guild.create_text_channel(name, overwrites=overwrites, reason=f"/setup bởi {interaction.user}")
            except (discord.Forbidden, discord.HTTPException):
                lines.append(f"❌ Không tạo được kênh `{name}`")
                continue
            await db.set_channel(guild.id, key, ch.id)
            helpers.invalidate_channel_cache(guild.id, key)
            lines.append(f"🆕 {ch.mention} — đã tạo" + (" (chỉ quản trị xem được)" if key == "modlog" else ""))
            if key == "wordchain":
                try:
                    await ch.send("🔤 **Nối từ bắt đầu!** Gõ một từ **2 tiếng có nghĩa**, người sau nối bằng tiếng cuối. Dùng `/wordchain status` để xem tiến độ.")
                except discord.HTTPException:
                    pass
        embed = discord.Embed(title="⚙️ Cài đặt nhanh xong", description="\n".join(lines), color=discord.Color.green())
        embed.add_field(name="Bước tiếp theo", value=("`/welcome_set` chào thành viên mới · `/autorole` role tự cấp · `/role_panel` bảng nhận role\n"
                                                      "`/automod` bật bảo vệ · `/help` xem mọi lệnh"), inline=False)
        miss = missing_perms(guild)
        if miss:
            embed.add_field(name="⚠️ Bot còn thiếu quyền", value=", ".join(miss)[:900], inline=False)
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="deletedata", description="Xóa TOÀN BỘ dữ liệu bot đã lưu cho server này (không hoàn tác).")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def xoadulieu(self, interaction: discord.Interaction):
        if not (interaction.user.id == interaction.guild.owner_id or has_perm(interaction.user, "administrator")):
            return await deny(interaction, "Chỉ chủ server / quản trị viên mới dùng được lệnh này 🙅")
        view = ConfirmDeleteView(interaction.user.id)
        await respond(interaction, ("⚠️ **Xóa toàn bộ dữ liệu bot của server này?** Gồm cảnh cáo, cấu hình kênh, role tự nhận, điểm nối từ, "
                                    "level, từ cấm riêng, giveaway... **Không thể hoàn tác.**"), view=view, ephemeral=True)
        await view.wait()
        if not view.confirmed:
            return await interaction.edit_original_response(content="Đã hủy, dữ liệu vẫn nguyên vẹn 👍", view=None)
        removed = await db.delete_guild_data(interaction.guild.id, [c.id for c in interaction.guild.text_channels])
        helpers.invalidate_channel_cache(interaction.guild.id)
        self.bot.dispatch("db_restored")   # các cog nạp lại bộ nhớ đệm
        total = sum(removed.values())
        await interaction.edit_original_response(content=f"🗑️ Đã xóa **{total}** mục dữ liệu của server. Bạn có thể `/setup` để bắt đầu lại.", view=None)
        try:   # sao lưu lại ngay, để lần khôi phục sau không làm sống lại dữ liệu vừa xóa
            await persist.send_backup(self.bot, "Sao lưu sau khi xóa dữ liệu server")
        except Exception as e:  # noqa: BLE001
            print(f"[BACKUP] {type(e).__name__}: {e}")


async def setup(bot: commands.Bot):
    await bot.add_cog(Public(bot))

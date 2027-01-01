"""
Cog Channels: mỗi chức năng gắn với 1 kênh riêng trong server.

- #nhận-role : bảng chọn role bằng nút bấm, người dùng tự bấm để nhận/bỏ role.
- #nối-từ    : trò chơi nối từ tiếng Việt. TỪ PHẢI CÓ NGHĨA RÕ RÀNG mới được tính
               (xem wordcheck.py: từ điển local -> cache -> Gemini).
- /setchannel   : admin chỉ định kênh cho từng chức năng (nếu không, bot tự dò theo TÊN kênh).

Việc đăng thông báo KHÔNG còn là lệnh slash: chủ bot nhắn riêng (DM) cho bot
`thông báo: "..."` -> xem cogs/owner.py.
"""
import asyncio
import json
import random

import discord
from discord import app_commands
from discord.ext import commands

import config
import ui
import db
import helpers
import wordcheck
from helpers import has_perm, is_owner

MILESTONES = (10, 25, 50, 100, 200, 300, 500, 1000)


# ==================== Bảng chọn role (self-role) ====================
class SelfRoleView(discord.ui.View):
    def __init__(self, roles: list):
        super().__init__(timeout=None)
        for entry in roles[:25]:
            role_id = entry["role_id"]
            label = (entry.get("label") or "Role")[:80]
            emoji = entry.get("emoji") or None
            button = discord.ui.Button(
                label=label,
                emoji=emoji,
                style=discord.ButtonStyle.secondary,
                custom_id=f"selfrole:{role_id}",
            )
            button.callback = self._make_callback(role_id)
            self.add_item(button)

    def _make_callback(self, role_id: int):
        async def callback(interaction: discord.Interaction):
            guild = interaction.guild
            role = guild.get_role(role_id) if guild else None
            if role is None:
                await interaction.response.send_message("Role này không còn tồn tại nữa 😕", ephemeral=True)
                return
            # Chặn leo thang đặc quyền: role quản trị không bao giờ được tự nhận qua nút
            if helpers.role_is_dangerous(role):
                await interaction.response.send_message(
                    "Role này có quyền quản trị nên không thể tự nhận qua bảng chọn 🚫", ephemeral=True
                )
                return
            member = interaction.user
            try:
                if role in member.roles:
                    await member.remove_roles(role, reason="Tự bỏ role qua bảng chọn")
                    await interaction.response.send_message(f"➖ Đã gỡ role **{role.name}**.", ephemeral=True)
                else:
                    await member.add_roles(role, reason="Tự nhận role qua bảng chọn")
                    await interaction.response.send_message(f"➕ Đã thêm role **{role.name}**.", ephemeral=True)
            except discord.Forbidden:
                await interaction.response.send_message(
                    "Bot không đủ quyền gán role này (role của bot phải xếp cao hơn role đó trong danh sách role).",
                    ephemeral=True,
                )

        return callback


class Channels(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.checker = wordcheck.WordChecker()
        # (guild_id, channel_id) -> {"last_word", "last_user", "length"}  (cache RAM, gốc nằm trong DB)
        self.wordchain_state: dict = {}
        self._locks: dict = {}           # mỗi kênh 1 khoá: xử lý lần lượt từng từ, tránh tranh nhau
        self._blocked_until: dict = {}   # user_id -> thời điểm được thử lại sau khi nhập sai
        self._views_restored = False

    async def cog_load(self):
        count = await asyncio.to_thread(self.checker.load_file)
        print(f"[NOITU] Đã nạp {count} từ từ file từ điển")

    @commands.Cog.listener()
    async def on_db_restored(self):
        self.wordchain_state.clear()
        helpers.invalidate_channel_cache()

    # Khôi phục các "persistent view" (bảng chọn role) sau khi bot restart,
    # phải chờ tới khi có dữ liệu guild nên làm ở on_ready, chỉ 1 lần.
    @commands.Cog.listener()
    async def on_ready(self):
        if self._views_restored:
            return
        self._views_restored = True
        for guild in self.bot.guilds:
            raw = await db.get_kv(guild.id, "selfrole_panel")
            if not raw or ":" not in raw:
                continue
            _channel_id_s, message_id_s = raw.split(":", 1)
            try:
                message_id = int(message_id_s)
            except ValueError:
                continue
            roles = await db.list_self_roles(guild.id)
            if not roles:
                continue
            self.bot.add_view(SelfRoleView(roles), message_id=message_id)

    # ---------------- /setchannel ----------------
    @app_commands.command(name="setchannel", description="Chỉ định kênh dùng cho một chức năng của bot.")
    @app_commands.describe(loai="Chức năng cần gán kênh", kenh="Kênh sẽ dùng cho chức năng này")
    @app_commands.choices(
        loai=[app_commands.Choice(name=config.CHANNEL_KEY_LABELS[k], value=k) for k in config.CHANNEL_KEYS]
    )
    @app_commands.guild_only()
    @app_commands.rename(loai="type", kenh="channel")
    async def setkenh(self, interaction: discord.Interaction, loai: app_commands.Choice[str] = None, kenh: discord.TextChannel = None):
        if not has_perm(interaction.user, "manage_guild"):
            await interaction.response.send_message("Cần quyền Manage Server để đặt kênh 🙅", ephemeral=True)
            return
        if loai is None or kenh is None:
            await self._channel_menu(interaction, loai.value if loai else None, kenh)
            return
        await db.set_channel(interaction.guild_id, loai.value, kenh.id)
        helpers.invalidate_channel_cache(interaction.guild_id, loai.value)
        await interaction.response.send_message(f"✅ Đã gán **{loai.name}** cho kênh {kenh.mention}.")

    @app_commands.command(name="removechannel", description="Bỏ cài đặt kênh thủ công (bot sẽ tự dò theo tên kênh).")
    @app_commands.describe(loai="Chức năng cần bỏ cài đặt")
    @app_commands.choices(
        loai=[app_commands.Choice(name=config.CHANNEL_KEY_LABELS[k], value=k) for k in config.CHANNEL_KEYS]
    )
    @app_commands.guild_only()
    @app_commands.rename(loai="type")
    async def xoakenh(self, interaction: discord.Interaction, loai: app_commands.Choice[str] = None):
        if not has_perm(interaction.user, "manage_guild"):
            await interaction.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
            return
        if loai is None:
            view = ui.AuthorView(interaction.user.id)

            async def pick(i, key, label):
                if not has_perm(i.user, "manage_guild"):
                    return await i.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
                await db.delete_channel(i.guild_id, key)
                helpers.invalidate_channel_cache(i.guild_id, key)
                view.stop()
                await i.response.edit_message(content=f"🗑️ Đã bỏ cài đặt kênh **{label}**.", view=None)

            view.select("Bỏ cài đặt chức năng nào?", [(k, config.CHANNEL_KEY_LABELS[k]) for k in config.CHANNEL_KEYS], pick)
            await ui.send(interaction, view)
            return
        await db.delete_channel(interaction.guild_id, loai.value)
        helpers.invalidate_channel_cache(interaction.guild_id, loai.value)
        await interaction.response.send_message(f"🗑️ Đã bỏ cài đặt kênh **{loai.name}**.")

    async def _channel_menu(self, interaction, key, channel):
        """Chọn chức năng và kênh bằng menu; đủ cả hai thì lưu."""
        view = ui.AuthorView(interaction.user.id)
        state = {"key": key, "channel": channel.id if channel else None}

        async def save_if_ready(i):
            if not has_perm(i.user, "manage_guild"):
                return await i.response.send_message("Cần quyền Manage Server để đặt kênh 🙅", ephemeral=True)
            if state["key"] is None or state["channel"] is None:
                return await i.response.defer()
            await db.set_channel(i.guild_id, state["key"], state["channel"])
            helpers.invalidate_channel_cache(i.guild_id, state["key"])
            view.stop()
            await i.response.edit_message(
                content=f"✅ Đã gán **{config.CHANNEL_KEY_LABELS[state['key']]}** cho kênh <#{state['channel']}>.", view=None)

        if key is None:
            async def pick_key(i, value, _label):
                state["key"] = value
                await save_if_ready(i)
            view.select("1. Chọn chức năng...", [(k, config.CHANNEL_KEY_LABELS[k]) for k in config.CHANNEL_KEYS], pick_key)
        if channel is None:
            box = discord.ui.ChannelSelect(placeholder="2. Chọn kênh...", channel_types=[discord.ChannelType.text])

            async def pick_channel(i):
                state["channel"] = box.values[0].id
                await save_if_ready(i)
            box.callback = pick_channel
            view.add_item(box)
        await ui.send(interaction, view, "📌 Thiết lập kênh:")

    # ---------------- Nhận role ----------------
    async def _post_or_refresh_panel(self, guild: discord.Guild) -> str:
        channel = await helpers.resolve_channel(guild, "selfrole")
        if channel is None:
            return "Chưa tìm thấy kênh nhận role. Dùng `/setchannel` để chỉ định, hoặc đặt tên kênh là `nhận-role`."
        roles = await db.list_self_roles(guild.id)
        if not roles:
            return "Chưa có role nào để chọn. Dùng `/role_add` để thêm trước."

        view = SelfRoleView(roles)
        raw = await db.get_kv(guild.id, "selfrole_panel")
        old_message = None
        if raw and ":" in raw:
            old_channel_id_s, old_message_id_s = raw.split(":", 1)
            try:
                old_channel = guild.get_channel(int(old_channel_id_s))
                if old_channel is not None:
                    old_message = await old_channel.fetch_message(int(old_message_id_s))
            except (discord.NotFound, discord.Forbidden, ValueError):
                old_message = None

        text = "📌 **Bấm nút bên dưới để tự nhận / bỏ role!**"
        if old_message is not None and old_message.channel.id == channel.id:
            await old_message.edit(content=text, view=view)
            self.bot.add_view(view, message_id=old_message.id)
            return f"✅ Đã cập nhật bảng chọn role trong {channel.mention}."

        if old_message is not None:
            try:
                await old_message.delete()
            except (discord.NotFound, discord.Forbidden):
                pass
        new_message = await channel.send(text, view=view)
        await db.set_kv(guild.id, "selfrole_panel", f"{channel.id}:{new_message.id}")
        self.bot.add_view(view, message_id=new_message.id)
        return f"✅ Đã đăng bảng chọn role trong {channel.mention}."

    @app_commands.command(name="role_add", description="Thêm 1 role vào bảng tự nhận role.")
    @app_commands.describe(role="Role cần thêm", ten="Tên hiển thị trên nút (tùy chọn)", emoji="Emoji cho nút (tùy chọn)")
    @app_commands.guild_only()
    @app_commands.rename(ten="name")
    async def role_them(self, interaction: discord.Interaction, role: discord.Role, ten: str = None, emoji: str = None):
        if not has_perm(interaction.user, "manage_roles"):
            await interaction.response.send_message("Cần quyền Manage Roles 🙅", ephemeral=True)
            return
        reason = helpers.role_block_reason(interaction.guild, interaction.user, role)
        if reason is None and helpers.role_is_dangerous(role):
            reason = "Role này có quyền quản trị nên không được đưa vào bảng tự nhận (ai cũng bấm nhận được)."
        if reason:
            await interaction.response.send_message(f"🚫 {reason}", ephemeral=True)
            return
        existing = await db.list_self_roles(interaction.guild_id)
        if len(existing) >= 25 and role.id not in {r["role_id"] for r in existing}:
            await interaction.response.send_message("Bảng chọn role tối đa 25 role (giới hạn của Discord).", ephemeral=True)
            return
        await interaction.response.defer()
        await db.add_self_role(interaction.guild_id, role.id, ten or role.name, emoji)
        msg = await self._post_or_refresh_panel(interaction.guild)
        await interaction.followup.send(f"✅ Đã thêm role **{role.name}**.\n{msg}")

    @app_commands.command(name="role_remove", description="Xóa 1 role khỏi bảng tự nhận role.")
    @app_commands.describe(role="Role cần xóa khỏi bảng chọn")
    @app_commands.guild_only()
    async def role_xoa(self, interaction: discord.Interaction, role: discord.Role):
        if not has_perm(interaction.user, "manage_roles"):
            await interaction.response.send_message("Cần quyền Manage Roles 🙅", ephemeral=True)
            return
        await interaction.response.defer()
        await db.remove_self_role(interaction.guild_id, role.id)
        msg = await self._post_or_refresh_panel(interaction.guild)
        await interaction.followup.send(f"🗑️ Đã xóa role **{role.name}** khỏi bảng chọn.\n{msg}")

    @app_commands.command(name="role_panel", description="Đăng lại (hoặc cập nhật) bảng tự nhận role.")
    @app_commands.guild_only()
    async def role_panel(self, interaction: discord.Interaction):
        if not has_perm(interaction.user, "manage_roles"):
            await interaction.response.send_message("Cần quyền Manage Roles 🙅", ephemeral=True)
            return
        await interaction.response.defer()
        msg = await self._post_or_refresh_panel(interaction.guild)
        await interaction.followup.send(msg)

    # ==================== NỐI TỪ ====================
    async def _load_state(self, guild_id: int, channel_id: int) -> dict:
        key = (guild_id, channel_id)
        if key in self.wordchain_state:
            return self.wordchain_state[key]
        state = {"last_word": None, "last_user": None, "length": 0}
        raw = await db.get_kv(guild_id, f"wc:{channel_id}")
        if raw:
            try:
                data = json.loads(raw)
                for k in state:
                    if k in data:
                        state[k] = data[k]
            except (ValueError, TypeError):
                pass
        self.wordchain_state[key] = state
        return state

    async def _save_state(self, guild_id: int, channel_id: int, state: dict):
        self.wordchain_state[(guild_id, channel_id)] = state
        await db.set_kv(guild_id, f"wc:{channel_id}", json.dumps(state, ensure_ascii=False))

    async def _record(self, guild_id: int, channel_id: int) -> int:
        raw = await db.get_kv(guild_id, f"wc_record:{channel_id}")
        return int(raw) if raw and raw.isdigit() else 0

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        content = message.content.strip()
        if not content or content.startswith(("/", "!")):
            return
        # Rẻ nhất trước: không đúng 2 cụm chữ => coi là chat thường, bỏ qua
        if not wordcheck.is_two_tokens(content) or not wordcheck.is_wellformed(content):
            return
        channel = await helpers.resolve_channel(message.guild, "wordchain")
        if channel is None or message.channel.id != channel.id:
            return

        lock = self._locks.setdefault((message.guild.id, message.channel.id), asyncio.Lock())
        async with lock:
            await self._handle_word(message, wordcheck.normalize_word(content))

    async def _handle_word(self, message: discord.Message, word: str):
        guild_id, channel_id, user_id = message.guild.id, message.channel.id, message.author.id
        state = await self._load_state(guild_id, channel_id)
        syllables = word.split(" ")

        # 1. Phải đổi người chơi
        if state["last_user"] == user_id and state["last_word"] is not None:
            await helpers.safe_react(message, "⛔")
            await helpers.safe_reply(message, "Phải chờ người khác nối tiếp đã nhé, chưa tới lượt bạn lại!", delete_after=8)
            return

        # 2. Tiếng đầu phải trùng tiếng cuối của từ trước
        if state["last_word"] is not None:
            need = state["last_word"].split(" ")[-1]
            if syllables[0] != need:
                await helpers.safe_react(message, "❌")
                await helpers.safe_reply(
                    message, f"Từ phải bắt đầu bằng **{need}** (tiếng cuối của từ trước) chứ!", delete_after=8
                )
                return

        # 3. Không lặp từ đã dùng
        if await db.is_word_used(guild_id, channel_id, word):
            await helpers.safe_react(message, "♻️")
            await helpers.safe_reply(message, "Từ này dùng rồi, tìm từ khác đi!", delete_after=8)
            return

        # 4. Từ tục: để bộ lọc của cog Moderation xử lý, nối từ bỏ qua
        mod = self.bot.get_cog("Moderation")
        if mod is not None and await mod.text_is_profane(guild_id, word):
            return

        # 5. Chống spam thử từ liên tục (mỗi lần thử sai phải chờ vài giây)
        loop_time = asyncio.get_running_loop().time()
        if self._blocked_until.get(user_id, 0) > loop_time:
            await helpers.safe_react(message, "⏳")
            return

        # 6. Từ có nghĩa rõ ràng không?
        verdict = await self.checker.check(guild_id, word)
        if verdict.valid is None:
            print(f"[NOITU] Không kiểm tra được '{word}': {verdict.error}")
            self._blocked_until[user_id] = loop_time + config.WORDCHAIN_RETRY_COOLDOWN
            await helpers.safe_react(message, "⚠️")
            await helpers.safe_reply(
                message,
                "🤖 Mình chưa kiểm tra được nghĩa của từ này (AI đang bận). Bạn thử lại sau vài giây nhé, chưa tính lượt!",
                delete_after=10,
            )
            return
        if not verdict.valid:
            self._blocked_until[user_id] = loop_time + config.WORDCHAIN_RETRY_COOLDOWN
            await helpers.safe_react(message, "🚫")
            why = f" ({verdict.meaning})" if verdict.meaning else ""
            await helpers.safe_reply(
                message, f"**{word}** không phải từ có nghĩa rõ ràng{why}. Thử từ khác nhé!", delete_after=12
            )
            return

        # 7. Hợp lệ -> tính điểm
        await db.add_used_word(guild_id, channel_id, word)
        await db.add_wordchain_score(guild_id, user_id, 1)
        length = state["length"] + 1
        await self._save_state(guild_id, channel_id, {"last_word": word, "last_user": user_id, "length": length})
        self._blocked_until.pop(user_id, None)
        await helpers.safe_react(message, "✅")

        if config.WORDCHAIN_SHOW_MEANING and verdict.meaning and verdict.source in ("ai", "cache", "admin"):
            await helpers.safe_reply(
                message, f"📖 *{verdict.meaning}* — từ tiếp theo bắt đầu bằng **{syllables[-1]}**", delete_after=15
            )
        if length > await self._record(guild_id, channel_id):
            await db.set_kv(guild_id, f"wc_record:{channel_id}", str(length))
        if length in MILESTONES:
            try:
                await message.channel.send(f"🔥 Chuỗi nối từ đã đạt **{length}** từ! Giữ vững phong độ nha cả nhà!")
            except (discord.Forbidden, discord.HTTPException):
                pass

    # ---------------- Lệnh nối từ ----------------
    async def _wordchain_channel_or_reply(self, interaction: discord.Interaction):
        channel = await helpers.resolve_channel(interaction.guild, "wordchain")
        if channel is None:
            await interaction.response.send_message(
                "Chưa tìm thấy kênh nối từ. Dùng `/setchannel` để chỉ định, hoặc đặt tên kênh là `nối-từ`.", ephemeral=True
            )
        return channel

    noitu_group = app_commands.Group(name="wordchain", description="Nối từ: trạng thái, xếp hạng, kiểm tra từ, gợi ý.", guild_only=True)

    @noitu_group.command(name="reset", description="Reset ván nối từ hiện tại (xóa từ đã dùng, chơi lại từ đầu).")
    async def noitu_reset(self, interaction: discord.Interaction):
        if not has_perm(interaction.user, "manage_messages"):
            await interaction.response.send_message("Cần quyền Manage Messages 🙅", ephemeral=True)
            return
        channel = await self._wordchain_channel_or_reply(interaction)
        if channel is None:
            return
        state = await self._load_state(interaction.guild_id, channel.id)
        old_len = state["length"]
        await db.reset_wordchain(interaction.guild_id, channel.id)
        await db.delete_kv(interaction.guild_id, f"wc:{channel.id}")
        self.wordchain_state.pop((interaction.guild_id, channel.id), None)
        extra = f" Ván vừa rồi dài **{old_len}** từ." if old_len else ""
        await interaction.response.send_message(
            f"🔄 Đã reset ván nối từ trong {channel.mention}.{extra} Ai nối từ đầu tiên nào!"
        )

    @noitu_group.command(name="leaderboard", description="Xem bảng xếp hạng nối từ của server.")
    async def noitu_bxh(self, interaction: discord.Interaction):
        top = await db.get_wordchain_leaderboard(interaction.guild_id, limit=10)
        if not top:
            await interaction.response.send_message("Chưa ai ghi điểm nối từ cả, chơi ngay trong kênh nối-từ đi!")
            return
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        lines = [f"{medals.get(i, f'**{i}.**')} <@{row['user_id']}> — {row['score']} điểm" for i, row in enumerate(top, 1)]
        embed = discord.Embed(title="🔤 Bảng xếp hạng Nối từ", description="\n".join(lines), color=discord.Color.teal())
        await interaction.response.send_message(embed=embed)

    @noitu_group.command(name="status", description="Xem từ hiện tại và tiếng cần nối trong ván nối từ.")
    async def noitu_trangthai(self, interaction: discord.Interaction):
        channel = await self._wordchain_channel_or_reply(interaction)
        if channel is None:
            return
        state = await self._load_state(interaction.guild_id, channel.id)
        record = await self._record(interaction.guild_id, channel.id)
        if state["last_word"] is None:
            desc = f"Chưa có từ nào trong ván này. Ai cũng có thể mở màn bằng 1 từ 2 tiếng có nghĩa ở {channel.mention}!"
        else:
            need = state["last_word"].split(" ")[-1]
            desc = (
                f"Từ hiện tại: **{state['last_word']}** (bởi <@{state['last_user']}>)\n"
                f"Từ tiếp theo phải bắt đầu bằng: **{need}**\n"
                f"Độ dài chuỗi: **{state['length']}** từ"
            )
        embed = discord.Embed(title="🔤 Trạng thái nối từ", description=desc, color=discord.Color.teal())
        embed.set_footer(text=f"Kỷ lục chuỗi: {record} từ")
        await interaction.response.send_message(embed=embed)

    @noitu_group.command(name="check", description="Kiểm tra 1 từ 2 tiếng có nghĩa rõ ràng không.")
    @app_commands.describe(tu="Từ 2 tiếng cần kiểm tra, ví dụ: học sinh")
    @app_commands.checks.cooldown(1, 5.0, key=lambda i: i.user.id)
    @app_commands.rename(tu="word")
    async def noitu_kiemtra(self, interaction: discord.Interaction, tu: str):
        if not wordcheck.is_wellformed(tu):
            await interaction.response.send_message("Từ phải gồm đúng **2 tiếng**, chỉ có chữ cái tiếng Việt.", ephemeral=True)
            return
        await interaction.response.defer()
        word = wordcheck.normalize_word(tu)
        verdict = await self.checker.check(interaction.guild_id, word)
        if verdict.valid is None:
            await interaction.followup.send("🤖 Mình chưa kiểm tra được lúc này (AI đang bận), thử lại sau nhé.")
        elif verdict.valid:
            extra = f"\n📖 *{verdict.meaning}*" if verdict.meaning else ""
            await interaction.followup.send(f"✅ **{word}** hợp lệ.{extra}")
        else:
            extra = f"\n💬 *{verdict.meaning}*" if verdict.meaning else ""
            await interaction.followup.send(f"🚫 **{word}** không có nghĩa rõ ràng.{extra}")

    @noitu_group.command(name="hint", description="Nhờ bot gợi ý từ để nối tiếp.")
    @app_commands.checks.cooldown(1, 30.0, key=lambda i: i.user.id)
    async def noitu_goiy(self, interaction: discord.Interaction):
        channel = await self._wordchain_channel_or_reply(interaction)
        if channel is None:
            return
        state = await self._load_state(interaction.guild_id, channel.id)
        await interaction.response.defer()
        if state["last_word"] is None:
            starters = random.sample(sorted(self.checker.file_words), k=min(3, len(self.checker.file_words)))
            text = "Chưa có từ nào, mở màn bằng gì cũng được! Ví dụ: " + ", ".join(f"**{w}**" for w in starters)
        else:
            need = state["last_word"].split(" ")[-1]
            words = await self.checker.suggest(interaction.guild_id, channel.id, need, 3)
            if words:
                text = f"💡 Gợi ý nối tiếp **{need}**: " + ", ".join(f"**{w}**" for w in words) + "\n*(AI gợi ý, chưa chắc 100%)*"
            else:
                text = f"😅 Mình bí rồi, chưa nghĩ ra từ nào bắt đầu bằng **{need}**. Tự thử vận may đi!"
        await interaction.followup.send(text)

    @noitu_group.command(name="dictionary", description="Admin: cho phép/cấm 1 từ riêng cho server, xem danh sách ghi đè.")
    @app_commands.describe(hanh_dong="Việc cần làm", tu="Từ 2 tiếng (không cần khi xem danh sách)", y_nghia="Giải nghĩa ngắn (tùy chọn)")
    @app_commands.choices(hanh_dong=[
        app_commands.Choice(name="Cho phép từ", value="them"),
        app_commands.Choice(name="Cấm từ", value="cam"),
        app_commands.Choice(name="Xóa ghi đè (về mặc định)", value="xoa"),
        app_commands.Choice(name="Xem danh sách ghi đè", value="xem"),
    ])
    @app_commands.rename(hanh_dong="action", tu="word", y_nghia="meaning")
    async def noitu_tudien(self, interaction: discord.Interaction, hanh_dong: app_commands.Choice[str],
                           tu: str = None, y_nghia: str = None):
        if not has_perm(interaction.user, "manage_messages"):
            await interaction.response.send_message("Cần quyền Manage Messages 🙅", ephemeral=True)
            return
        gid = interaction.guild_id
        action = hanh_dong.value
        if action == "xem":
            rows = [r for r in await db.list_words(gid, 40) if r["source"] == "admin"]
            if not rows:
                await interaction.response.send_message("Server chưa có từ nào bị ghi đè.", ephemeral=True)
                return
            lines = [f"{'✅' if r['valid'] else '🚫'} {r['word']}" for r in rows[:40]]
            await interaction.response.send_message("**Từ do admin ghi đè:**\n" + "\n".join(lines), ephemeral=True)
            return
        if not tu or not wordcheck.is_wellformed(tu):
            await interaction.response.send_message("Cần nhập `word` gồm đúng **2 tiếng** chữ cái tiếng Việt.", ephemeral=True)
            return
        word = wordcheck.normalize_word(tu)
        if action == "xoa":
            removed = await db.delete_word(gid, word)
            msg = f"🗑️ Đã xóa ghi đè của **{word}**." if removed else f"**{word}** chưa bị ghi đè."
        else:
            valid = action == "them"
            await db.set_word(gid, word, valid, (y_nghia or "")[:200] or ("Admin đã cho phép từ này." if valid else "Admin đã cấm từ này."), "admin")
            msg = f"✅ Đã cho phép **{word}**." if valid else f"🚫 Đã cấm **{word}**."
        await interaction.response.send_message(msg)


async def setup(bot: commands.Bot):
    await bot.add_cog(Channels(bot))

"""
Cog Channels: moi chuc nang gan voi 1 kenh rieng trong server.

- #thong-bao : lenh /thongbao de chu bot (hoac admin, tuy cau hinh) ra lenh,
  bot se tu dang thong bao vao kenh nay (khong can admin phai tu tay vao kenh
  do go).
- #nhan-role : bang chon role bang nut bam, nguoi dung tu bam de nhan/bo role.
- #noi-tu   : tro choi noi tu tieng Viet, bot tu theo doi tin nhan trong kenh
  va cham diem.

Dung chung 1 lenh /setkenh de admin chi dinh kenh nao dung cho chuc nang nao
(neu khong chi dinh, bot tu do theo TEN kenh - xem config.DEFAULT_CHANNEL_NAMES).
"""
import asyncio
import unicodedata

import discord
from discord import app_commands
from discord.ext import commands

import config
import db


def is_owner(user_id: int) -> bool:
    return user_id in config.OWNER_IDS


def can_manage_channels(member: discord.Member) -> bool:
    return is_owner(member.id) or member.guild_permissions.manage_guild


def can_manage_roles(member: discord.Member) -> bool:
    return is_owner(member.id) or member.guild_permissions.manage_roles


def can_announce(member: discord.Member) -> bool:
    if is_owner(member.id):
        return True
    if config.ANNOUNCE_PERMISSION == "owner_admin":
        return member.guild_permissions.manage_guild or member.guild_permissions.manage_messages
    return False


def _strip_accents(text: str) -> str:
    norm = unicodedata.normalize("NFD", text)
    return "".join(c for c in norm if unicodedata.category(c) != "Mn")


async def resolve_channel(guild: discord.Guild, key: str) -> discord.TextChannel | None:
    """Tim kenh cho 1 chuc nang: uu tien /setkenh da luu, neu khong co thi do
    theo ten kenh trong config.DEFAULT_CHANNEL_NAMES (khong phan biet dau)."""
    saved_id = await db.get_channel_id(guild.id, key)
    if saved_id:
        channel = guild.get_channel(saved_id)
        if isinstance(channel, discord.TextChannel):
            return channel
    candidates = {_strip_accents(n).lower() for n in config.DEFAULT_CHANNEL_NAMES.get(key, ())}
    for channel in guild.text_channels:
        if _strip_accents(channel.name).lower() in candidates:
            return channel
    return None


# ==================== Bang chon role (self-role) ====================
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
        # (guild_id, channel_id) -> {"last_word": str|None, "last_user": int|None}
        self.wordchain_state: dict = {}
        self._views_restored = False

    async def cog_load(self):
        pass

    # Khoi phuc cac "persistent view" (bang chon role) sau khi bot restart,
    # phai cho toi khi co du lieu guild (cho nen lam o on_ready, chi 1 lan).
    @commands.Cog.listener()
    async def on_ready(self):
        if self._views_restored:
            return
        self._views_restored = True
        for guild in self.bot.guilds:
            raw = await db.get_kv(guild.id, "selfrole_panel")
            if not raw or ":" not in raw:
                continue
            channel_id_s, message_id_s = raw.split(":", 1)
            try:
                message_id = int(message_id_s)
            except ValueError:
                continue
            roles = await db.list_self_roles(guild.id)
            if not roles:
                continue
            view = SelfRoleView(roles)
            self.bot.add_view(view, message_id=message_id)

    # ---------------- /setkenh ----------------
    @app_commands.command(name="setkenh", description="Chi dinh kenh dung cho 1 chuc nang (thong bao / nhan role / noi tu).")
    @app_commands.describe(loai="Chuc nang can gan kenh", kenh="Kenh se dung cho chuc nang nay")
    @app_commands.choices(
        loai=[app_commands.Choice(name=config.CHANNEL_KEY_LABELS[k], value=k) for k in config.CHANNEL_KEYS]
    )
    async def setkenh(self, interaction: discord.Interaction, loai: app_commands.Choice[str], kenh: discord.TextChannel):
        if not can_manage_channels(interaction.user):
            await interaction.response.send_message("Cần quyền Manage Server (hoặc là chủ bot) để đặt kênh 🙅", ephemeral=True)
            return
        await db.set_channel(interaction.guild_id, loai.value, kenh.id)
        await interaction.response.send_message(f"✅ Đã gán **{loai.name}** cho kênh {kenh.mention}.")

    # ---------------- Thong bao ----------------
    @app_commands.command(name="thongbao", description="Dang thong bao vao kenh thong-bao da cau hinh.")
    @app_commands.describe(
        tieu_de="Tieu de thong bao",
        noi_dung="Noi dung thong bao",
        anh="Anh dinh kem (tuy chon)",
        ping_role="Role can tag kem thong bao (tuy chon)",
    )
    async def thongbao(
        self,
        interaction: discord.Interaction,
        tieu_de: str,
        noi_dung: str,
        anh: discord.Attachment = None,
        ping_role: discord.Role = None,
    ):
        if not can_announce(interaction.user):
            await interaction.response.send_message("Bạn không có quyền dùng lệnh thông báo 😑", ephemeral=True)
            return
        channel = await resolve_channel(interaction.guild, "announce")
        if channel is None:
            await interaction.response.send_message(
                "Chưa tìm thấy kênh thông báo. Dùng `/setkenh` để chỉ định, hoặc đặt tên kênh là `thông-báo`.",
                ephemeral=True,
            )
            return
        embed = discord.Embed(title=tieu_de, description=noi_dung, color=discord.Color.blurple())
        embed.set_footer(text=f"Thông báo bởi {interaction.user.display_name}")
        embed.timestamp = discord.utils.utcnow()
        if anh is not None:
            embed.set_image(url=anh.url)
        content = ping_role.mention if ping_role else None
        allowed = discord.AllowedMentions(roles=True) if ping_role else discord.AllowedMentions.none()
        try:
            await channel.send(content=content, embed=embed, allowed_mentions=allowed)
        except discord.Forbidden:
            await interaction.response.send_message("Bot không có quyền gửi tin nhắn vào kênh đó.", ephemeral=True)
            return
        await interaction.response.send_message(f"📢 Đã đăng thông báo vào {channel.mention}.", ephemeral=True)

    # ---------------- Nhan role ----------------
    async def _post_or_refresh_panel(self, guild: discord.Guild) -> str:
        channel = await resolve_channel(guild, "selfrole")
        if channel is None:
            return (
                "Chưa tìm thấy kênh nhận role. Dùng `/setkenh` để chỉ định, hoặc đặt tên kênh là `nhận-role`."
            )
        roles = await db.list_self_roles(guild.id)
        if not roles:
            return "Chưa có role nào để chọn. Dùng `/role_them` để thêm trước."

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

    @app_commands.command(name="role_them", description="Them 1 role vao bang tu nhan role.")
    @app_commands.describe(role="Role can them", ten="Ten hien thi tren nut (tuy chon)", emoji="Emoji cho nut (tuy chon)")
    async def role_them(self, interaction: discord.Interaction, role: discord.Role, ten: str = None, emoji: str = None):
        if not can_manage_roles(interaction.user):
            await interaction.response.send_message("Cần quyền Manage Roles (hoặc là chủ bot) 🙅", ephemeral=True)
            return
        existing = await db.list_self_roles(interaction.guild_id)
        if len(existing) >= 25 and role.id not in {r["role_id"] for r in existing}:
            await interaction.response.send_message("Bảng chọn role tối đa 25 role (giới hạn của Discord).", ephemeral=True)
            return
        await db.add_self_role(interaction.guild_id, role.id, ten or role.name, emoji)
        msg = await self._post_or_refresh_panel(interaction.guild)
        await interaction.response.send_message(f"✅ Đã thêm role **{role.name}**.\n{msg}")

    @app_commands.command(name="role_xoa", description="Xoa 1 role khoi bang tu nhan role.")
    @app_commands.describe(role="Role can xoa khoi bang chon")
    async def role_xoa(self, interaction: discord.Interaction, role: discord.Role):
        if not can_manage_roles(interaction.user):
            await interaction.response.send_message("Cần quyền Manage Roles (hoặc là chủ bot) 🙅", ephemeral=True)
            return
        await db.remove_self_role(interaction.guild_id, role.id)
        msg = await self._post_or_refresh_panel(interaction.guild)
        await interaction.response.send_message(f"🗑️ Đã xoá role **{role.name}** khỏi bảng chọn.\n{msg}")

    @app_commands.command(name="role_panel", description="Dang lai (hoac cap nhat) bang tu nhan role trong kenh nhan-role.")
    async def role_panel(self, interaction: discord.Interaction):
        if not can_manage_roles(interaction.user):
            await interaction.response.send_message("Cần quyền Manage Roles (hoặc là chủ bot) 🙅", ephemeral=True)
            return
        await interaction.response.defer()
        msg = await self._post_or_refresh_panel(interaction.guild)
        await interaction.followup.send(msg)

    # ---------------- Noi tu ----------------
    @staticmethod
    def _split_syllables(text: str):
        return [w for w in text.strip().split() if w]

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        channel = await resolve_channel(message.guild, "wordchain")
        if channel is None or message.channel.id != channel.id:
            return
        if message.content.startswith(("/", "!")):
            return

        syllables = self._split_syllables(message.content)
        if len(syllables) != 2:
            return  # khong dung dinh dang "tu 2 tieng" -> coi nhu chat thuong, bo qua

        word_norm = " ".join(s.lower() for s in syllables)
        key = (message.guild.id, message.channel.id)
        state = self.wordchain_state.get(key, {"last_word": None, "last_user": None})

        if state["last_user"] == message.author.id and state["last_word"] is not None:
            await message.add_reaction("⛔")
            await message.reply("Phải chờ người khác nối tiếp đã nhé, chưa tới lượt bạn lại!", mention_author=False, delete_after=8)
            return

        if await db.is_word_used(message.guild.id, message.channel.id, word_norm):
            await message.add_reaction("♻️")
            await message.reply("Từ này dùng rồi, tìm từ khác đi!", mention_author=False, delete_after=8)
            return

        if state["last_word"] is not None:
            last_syllable = state["last_word"].split(" ")[-1]
            first_syllable = syllables[0].lower()
            if first_syllable != last_syllable:
                await message.add_reaction("❌")
                await message.reply(
                    f"Từ phải bắt đầu bằng **{last_syllable}** (tiếng cuối của từ trước) chứ!",
                    mention_author=False,
                    delete_after=8,
                )
                return

        await message.add_reaction("✅")
        await db.add_used_word(message.guild.id, message.channel.id, word_norm)
        await db.add_wordchain_score(message.guild.id, message.author.id, 1)
        self.wordchain_state[key] = {"last_word": word_norm, "last_user": message.author.id}

    @app_commands.command(name="noitu_reset", description="Reset van nối từ hiện tại trong kênh nối-từ.")
    async def noitu_reset(self, interaction: discord.Interaction):
        if not (interaction.user.guild_permissions.manage_messages or is_owner(interaction.user.id)):
            await interaction.response.send_message("Cần quyền Manage Messages (hoặc là chủ bot) 🙅", ephemeral=True)
            return
        channel = await resolve_channel(interaction.guild, "wordchain")
        if channel is None:
            await interaction.response.send_message("Chưa tìm thấy kênh nối từ. Dùng `/setkenh` để chỉ định.", ephemeral=True)
            return
        await db.reset_wordchain(interaction.guild_id, channel.id)
        self.wordchain_state.pop((interaction.guild_id, channel.id), None)
        await interaction.response.send_message(f"🔄 Đã reset ván nối từ trong {channel.mention}. Ai nối từ đầu tiên nào!")

    @app_commands.command(name="noitu_bxh", description="Xem bang xep hang noi tu cua server.")
    async def noitu_bxh(self, interaction: discord.Interaction):
        top = await db.get_wordchain_leaderboard(interaction.guild_id, limit=10)
        if not top:
            await interaction.response.send_message("Chưa ai ghi điểm nối từ cả, chơi ngay trong kênh nối-từ đi!")
            return
        lines = []
        for i, row in enumerate(top, start=1):
            lines.append(f"**{i}.** <@{row['user_id']}> — {row['score']} điểm")
        embed = discord.Embed(title="🔤 Bảng xếp hạng Nối từ", description="\n".join(lines), color=discord.Color.teal())
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Channels(bot))

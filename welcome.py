"""
Cog Welcome: chào thành viên mới, tạm biệt thành viên rời đi, tự cấp role khi vào server.

Kênh lấy từ /setkenh (loại "Chào mừng" / "Tạm biệt") hoặc tự dò theo tên kênh
(`chào-mừng`, `welcome`, `tạm-biệt`...). Tin nhắn dùng mẫu có các biến:
{user} (tag), {name} (tên), {server} (tên server), {count} (số thành viên).
"""
import json

import discord
from discord import app_commands
from discord.ext import commands

import db
import helpers
from helpers import has_perm

DEFAULTS = {
    "welcome": "👋 Chào mừng {user} đến với **{server}**! Bạn là thành viên thứ **{count}**. Nhớ ghé đọc luật và chào mọi người nhé!",
    "goodbye": "😢 **{name}** đã rời **{server}**. Hẹn gặp lại nha!",
}
CHOICES = [app_commands.Choice(name="Chào mừng", value="welcome"), app_commands.Choice(name="Tạm biệt", value="goodbye")]


def render(template: str, member: discord.Member, guild: discord.Guild) -> str:
    """Thay biến bằng chuỗi thường (KHÔNG dùng str.format để mẫu do người dùng nhập không đọc được thuộc tính đối tượng)."""
    out = template
    for key, value in (
        ("{user}", member.mention),
        ("{name}", member.display_name),
        ("{server}", guild.name),
        ("{count}", str(guild.member_count)),
    ):
        out = out.replace(key, value)
    return out[:1900]


class Welcome(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _get_cfg(self, guild_id: int, kind: str) -> dict:
        raw = await db.get_kv(guild_id, kind)
        cfg = {"enabled": True, "message": DEFAULTS[kind]}
        if raw:
            try:
                cfg.update(json.loads(raw))
            except (ValueError, TypeError):
                pass
        return cfg

    async def _save_cfg(self, guild_id: int, kind: str, cfg: dict):
        await db.set_kv(guild_id, kind, json.dumps(cfg, ensure_ascii=False))

    async def _send(self, guild: discord.Guild, member: discord.Member, kind: str) -> bool:
        cfg = await self._get_cfg(guild.id, kind)
        if not cfg.get("enabled", True):
            return False
        channel = await helpers.resolve_channel(guild, kind)
        if channel is None:
            return False
        embed = discord.Embed(description=render(cfg["message"], member, guild),
                              color=discord.Color.green() if kind == "welcome" else discord.Color.dark_grey())
        embed.set_thumbnail(url=member.display_avatar.url)
        try:
            await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions(users=True))
            return True
        except (discord.Forbidden, discord.HTTPException):
            return False

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        await self._send(member.guild, member, "welcome")
        raw = await db.get_kv(member.guild.id, "autorole")
        if raw and raw.isdigit():
            role = member.guild.get_role(int(raw))
            # Không bao giờ tự cấp role có quyền quản trị
            if role is not None and not helpers.role_is_dangerous(role) and helpers.role_block_reason(member.guild, None, role) is None:
                try:
                    await member.add_roles(role, reason="Auto-role khi vào server")
                except (discord.Forbidden, discord.HTTPException):
                    pass

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        if member.bot:
            return
        await self._send(member.guild, member, "goodbye")

    # ---------------- Lệnh ----------------
    async def _set(self, interaction: discord.Interaction, kind: str, kenh, tin_nhan):
        if not has_perm(interaction.user, "manage_guild"):
            await interaction.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
            return
        cfg = await self._get_cfg(interaction.guild_id, kind)
        cfg["enabled"] = True
        if tin_nhan:
            cfg["message"] = tin_nhan[:1500]
        await self._save_cfg(interaction.guild_id, kind, cfg)
        if kenh is not None:
            await db.set_channel(interaction.guild_id, kind, kenh.id)
            helpers.invalidate_channel_cache(interaction.guild_id, kind)
        channel = await helpers.resolve_channel(interaction.guild, kind)
        where = channel.mention if channel else "❌ chưa có kênh (hãy chọn `kenh` hoặc đặt tên kênh phù hợp)"
        label = "chào mừng" if kind == "welcome" else "tạm biệt"
        await interaction.response.send_message(
            f"✅ Đã bật tin nhắn **{label}** tại {where}.\nMẫu: {cfg['message']}\n"
            "*Biến dùng được: `{user}` `{name}` `{server}` `{count}`*"
        )

    @app_commands.command(name="welcome_set", description="Bật & cấu hình tin nhắn chào mừng thành viên mới.")
    @app_commands.describe(kenh="Kênh đăng lời chào (bỏ trống = giữ/tự dò)", tin_nhan="Mẫu tin: dùng {user} {name} {server} {count}")
    @app_commands.guild_only()
    async def welcome_set(self, interaction: discord.Interaction, kenh: discord.TextChannel = None, tin_nhan: str = None):
        await self._set(interaction, "welcome", kenh, tin_nhan)

    @app_commands.command(name="goodbye_set", description="Bật & cấu hình tin nhắn tạm biệt khi có người rời server.")
    @app_commands.describe(kenh="Kênh đăng (bỏ trống = giữ/tự dò)", tin_nhan="Mẫu tin: dùng {name} {server} {count}")
    @app_commands.guild_only()
    async def goodbye_set(self, interaction: discord.Interaction, kenh: discord.TextChannel = None, tin_nhan: str = None):
        await self._set(interaction, "goodbye", kenh, tin_nhan)

    @app_commands.command(name="welcome_tat", description="Tắt tin nhắn chào mừng hoặc tạm biệt.")
    @app_commands.describe(loai="Tắt loại tin nào")
    @app_commands.choices(loai=CHOICES)
    @app_commands.guild_only()
    async def welcome_tat(self, interaction: discord.Interaction, loai: app_commands.Choice[str]):
        if not has_perm(interaction.user, "manage_guild"):
            await interaction.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
            return
        cfg = await self._get_cfg(interaction.guild_id, loai.value)
        cfg["enabled"] = False
        await self._save_cfg(interaction.guild_id, loai.value, cfg)
        await interaction.response.send_message(f"🔕 Đã tắt tin nhắn **{loai.name.lower()}**. Bật lại bằng `/{loai.value}_set`.")

    @app_commands.command(name="welcome_test", description="Xem thử tin nhắn chào mừng / tạm biệt với chính bạn.")
    @app_commands.describe(loai="Loại tin cần xem thử")
    @app_commands.choices(loai=CHOICES)
    @app_commands.guild_only()
    async def welcome_test(self, interaction: discord.Interaction, loai: app_commands.Choice[str]):
        if not has_perm(interaction.user, "manage_guild"):
            await interaction.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
            return
        cfg = await self._get_cfg(interaction.guild_id, loai.value)
        text = render(cfg["message"], interaction.user, interaction.guild)
        status = "" if cfg.get("enabled", True) else "\n*(Đang TẮT)*"
        await interaction.response.send_message(f"👀 **Xem thử:**\n{text}{status}", ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="autorole", description="Đặt role tự cấp cho thành viên mới vào server.")
    @app_commands.describe(role="Role tự cấp")
    @app_commands.guild_only()
    async def autorole(self, interaction: discord.Interaction, role: discord.Role):
        if not has_perm(interaction.user, "manage_roles"):
            await interaction.response.send_message("Cần quyền Manage Roles 🙅", ephemeral=True)
            return
        reason = helpers.role_block_reason(interaction.guild, interaction.user, role)
        if reason is None and helpers.role_is_dangerous(role):
            reason = "Role có quyền quản trị không được dùng làm auto-role."
        if reason:
            await interaction.response.send_message(f"🚫 {reason}", ephemeral=True)
            return
        await db.set_kv(interaction.guild_id, "autorole", str(role.id))
        await interaction.response.send_message(f"✅ Thành viên mới sẽ tự nhận role **{role.name}**.",
                                                allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="autorole_tat", description="Tắt auto-role cho thành viên mới.")
    @app_commands.guild_only()
    async def autorole_tat(self, interaction: discord.Interaction):
        if not has_perm(interaction.user, "manage_roles"):
            await interaction.response.send_message("Cần quyền Manage Roles 🙅", ephemeral=True)
            return
        await db.delete_kv(interaction.guild_id, "autorole")
        await interaction.response.send_message("🔕 Đã tắt auto-role.")


async def setup(bot: commands.Bot):
    await bot.add_cog(Welcome(bot))

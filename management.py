"""
Cog Management: công cụ quản lý server - khóa kênh, đổi biệt danh, giao/thu role,
danh sách bị cấm, và bảng tổng quan cấu hình /serverconfig.
Mọi thao tác đều kiểm tra quyền + phân cấp role (xem helpers.py).
"""
import discord
from discord import app_commands
from discord.ext import commands

import config
import db
import helpers
from helpers import has_perm


class Management(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _log(self, guild, title, color, target, moderator, reason, extra=None):
        mod = self.bot.get_cog("Moderation")
        if mod is not None:
            await mod.log_action(guild, title, color, target, moderator, reason, extra)

    # ---------------- Khóa / mở kênh ----------------
    @app_commands.command(name="lock", description="Khóa kênh: thành viên thường không gửi được tin.")
    @app_commands.describe(kenh="Kênh cần khóa (mặc định: kênh hiện tại)", ly_do="Lý do")
    @app_commands.guild_only()
    @app_commands.rename(kenh="channel", ly_do="reason")
    async def lock(self, interaction: discord.Interaction, kenh: discord.TextChannel = None, ly_do: str = "Không rõ"):
        if not has_perm(interaction.user, "manage_channels"):
            await interaction.response.send_message("Cần quyền Manage Channels 🙅", ephemeral=True)
            return
        channel = kenh or interaction.channel
        everyone = interaction.guild.default_role
        overwrite = channel.overwrites_for(everyone)
        overwrite.send_messages = False
        try:
            await channel.set_permissions(everyone, overwrite=overwrite, reason=f"{interaction.user}: {ly_do}")
        except discord.Forbidden:
            await interaction.response.send_message("Mình không đủ quyền chỉnh kênh này.", ephemeral=True)
            return
        await interaction.response.send_message(f"🔒 Đã khóa {channel.mention}. Lý do: *{ly_do}*")
        await self._log(interaction.guild, "🔒 Khóa kênh", discord.Color.dark_red(), channel.mention,
                        interaction.user.mention, ly_do)

    @app_commands.command(name="unlock", description="Mở khóa kênh đã bị /lock.")
    @app_commands.describe(kenh="Kênh cần mở (mặc định: kênh hiện tại)")
    @app_commands.guild_only()
    @app_commands.rename(kenh="channel")
    async def unlock(self, interaction: discord.Interaction, kenh: discord.TextChannel = None):
        if not has_perm(interaction.user, "manage_channels"):
            await interaction.response.send_message("Cần quyền Manage Channels 🙅", ephemeral=True)
            return
        channel = kenh or interaction.channel
        everyone = interaction.guild.default_role
        overwrite = channel.overwrites_for(everyone)
        overwrite.send_messages = None
        try:
            await channel.set_permissions(everyone, overwrite=overwrite, reason=f"{interaction.user}: mở khóa")
        except discord.Forbidden:
            await interaction.response.send_message("Mình không đủ quyền chỉnh kênh này.", ephemeral=True)
            return
        await interaction.response.send_message(f"🔓 Đã mở khóa {channel.mention}.")
        await self._log(interaction.guild, "🔓 Mở khóa kênh", discord.Color.green(), channel.mention,
                        interaction.user.mention, "Mở khóa")

    # ---------------- Biệt danh / role ----------------
    @app_commands.command(name="nick", description="Đổi biệt danh của thành viên (bỏ trống = xóa biệt danh).")
    @app_commands.describe(user="Thành viên", ten="Biệt danh mới (tối đa 32 ký tự)")
    @app_commands.guild_only()
    @app_commands.rename(ten="name")
    async def nick(self, interaction: discord.Interaction, user: discord.Member, ten: str = None):
        if not has_perm(interaction.user, "manage_nicknames"):
            await interaction.response.send_message("Cần quyền Manage Nicknames 🙅", ephemeral=True)
            return
        block = helpers.target_block_reason(interaction.guild, interaction.user, user)
        if block:
            await interaction.response.send_message(f"🚫 {block}", ephemeral=True)
            return
        if ten and len(ten) > 32:
            await interaction.response.send_message("Biệt danh tối đa 32 ký tự.", ephemeral=True)
            return
        try:
            await user.edit(nick=ten or None, reason=f"{interaction.user} đổi biệt danh")
        except discord.Forbidden:
            await interaction.response.send_message("Mình không đủ quyền đổi biệt danh người này.", ephemeral=True)
            return
        msg = f"✏️ Đã đổi biệt danh của {user.mention} thành **{ten}**." if ten else f"✏️ Đã xóa biệt danh của {user.mention}."
        await interaction.response.send_message(msg)

    @app_commands.command(name="giverole", description="Giao 1 role cho thành viên.")
    @app_commands.describe(user="Thành viên", role="Role cần giao")
    @app_commands.guild_only()
    async def giaorole(self, interaction: discord.Interaction, user: discord.Member, role: discord.Role):
        if not has_perm(interaction.user, "manage_roles"):
            await interaction.response.send_message("Cần quyền Manage Roles 🙅", ephemeral=True)
            return
        reason = helpers.role_block_reason(interaction.guild, interaction.user, role)
        if reason is None and user.id != interaction.user.id:
            reason = helpers.target_block_reason(interaction.guild, interaction.user, user)
        if reason:
            await interaction.response.send_message(f"🚫 {reason}", ephemeral=True)
            return
        try:
            await user.add_roles(role, reason=f"{interaction.user} giao role")
        except discord.Forbidden:
            await interaction.response.send_message("Mình không đủ quyền giao role này.", ephemeral=True)
            return
        await interaction.response.send_message(f"➕ Đã giao role **{role.name}** cho {user.mention}.",
                                                allowed_mentions=discord.AllowedMentions.none())
        await self._log(interaction.guild, "➕ Giao role", discord.Color.green(), user.mention,
                        interaction.user.mention, f"Role: {role.name}")

    @app_commands.command(name="takerole", description="Thu hồi 1 role của thành viên.")
    @app_commands.describe(user="Thành viên", role="Role cần thu hồi")
    @app_commands.guild_only()
    async def thurole(self, interaction: discord.Interaction, user: discord.Member, role: discord.Role):
        if not has_perm(interaction.user, "manage_roles"):
            await interaction.response.send_message("Cần quyền Manage Roles 🙅", ephemeral=True)
            return
        reason = helpers.role_block_reason(interaction.guild, interaction.user, role)
        if reason is None and user.id != interaction.user.id:
            reason = helpers.target_block_reason(interaction.guild, interaction.user, user)
        if reason:
            await interaction.response.send_message(f"🚫 {reason}", ephemeral=True)
            return
        try:
            await user.remove_roles(role, reason=f"{interaction.user} thu role")
        except discord.Forbidden:
            await interaction.response.send_message("Mình không đủ quyền thu role này.", ephemeral=True)
            return
        await interaction.response.send_message(f"➖ Đã thu role **{role.name}** của {user.mention}.",
                                                allowed_mentions=discord.AllowedMentions.none())
        await self._log(interaction.guild, "➖ Thu role", discord.Color.orange(), user.mention,
                        interaction.user.mention, f"Role: {role.name}")

    # ---------------- Danh sách cấm ----------------
    @app_commands.command(name="banlist", description="Xem danh sách người đang bị cấm (20 gần nhất).")
    @app_commands.guild_only()
    async def banlist(self, interaction: discord.Interaction):
        if not has_perm(interaction.user, "ban_members"):
            await interaction.response.send_message("Cần quyền Ban Members 🙅", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        lines = []
        try:
            async for entry in interaction.guild.bans(limit=20):
                reason = (entry.reason or "Không rõ").replace("\n", " ")[:60]
                lines.append(f"`{entry.user.id}` **{entry.user}** — {reason}")
        except discord.Forbidden:
            await interaction.followup.send("Mình thiếu quyền Ban Members để xem danh sách.")
            return
        if not lines:
            await interaction.followup.send("Chưa có ai bị cấm 🎉")
            return
        await interaction.followup.send("🔨 **Danh sách cấm:**\n" + "\n".join(lines) + "\n\nGỡ cấm: `/unban <ID>`")

    # ---------------- Tổng quan cấu hình ----------------
    @app_commands.command(name="serverconfig", description="Xem tổng quan cấu hình bot trong server này.")
    @app_commands.guild_only()
    async def serverconfig(self, interaction: discord.Interaction):
        if not has_perm(interaction.user, "manage_guild"):
            await interaction.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        lines = []
        for key in config.CHANNEL_KEYS:
            ch = await helpers.resolve_channel(guild, key)
            manual = await db.get_channel_id(guild.id, key)
            how = " *(đã đặt)*" if manual else " *(tự dò theo tên)*"
            lines.append(f"**{config.CHANNEL_KEY_LABELS[key]}:** {ch.mention + how if ch else '❌ chưa có'}")
        embed = discord.Embed(title=f"⚙️ Cấu hình bot - {guild.name}", color=discord.Color.blurple())
        embed.add_field(name="📍 Kênh chức năng", value="\n".join(lines), inline=False)

        mod = self.bot.get_cog("Moderation")
        if mod is not None:
            cfg = await mod.get_cfg(guild.id)
            names = {"profanity": "Lọc từ chửi", "invites": "Chặn link mời", "spam": "Chống spam",
                     "mentions": "Chặn tag hàng loạt", "logmsg": "Log tin xóa/sửa"}
            embed.add_field(name="🛡️ AutoMod", value=" · ".join(f"{'🟢' if cfg[k] else '🔴'} {v}" for k, v in names.items()), inline=False)

        roles = await db.list_self_roles(guild.id)
        rewards = await db.list_level_rewards(guild.id)
        embed.add_field(name="🏷️ Role tự nhận", value=str(len(roles)), inline=True)
        embed.add_field(name="🏆 Thưởng level", value=str(len(rewards)), inline=True)
        embed.add_field(name="📖 Từ ghi đè nối từ", value=str(len([w for w in await db.list_words(guild.id, 200)])), inline=True)

        wel = await db.get_kv(guild.id, "welcome")
        autorole = await db.get_kv(guild.id, "autorole")
        embed.add_field(name="👋 Chào mừng", value="Đã cấu hình" if wel else "Mặc định", inline=True)
        embed.add_field(name="🎭 Auto-role", value=f"<@&{autorole}>" if autorole else "Chưa đặt", inline=True)
        await interaction.followup.send(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Management(bot))

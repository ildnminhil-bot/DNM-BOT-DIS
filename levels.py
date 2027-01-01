"""
Cog Levels: hệ thống XP / cấp độ. Mỗi tin nhắn (cách nhau ít nhất 60 giây) được cộng 15-25 XP.
Lên cấp thì bot chúc mừng; admin có thể đặt role thưởng cho từng cấp (/level_reward).
Dữ liệu nằm trong SQLite nên không mất khi bot restart.
"""
import json
import random
import time

import discord
from discord import app_commands
from discord.ext import commands

import config
import ui
import db
import helpers
from helpers import has_perm


def xp_to_next(level: int) -> int:
    """XP cần để đi từ `level` lên `level + 1`."""
    return 5 * level * level + 50 * level + 100


def level_from_xp(xp: int):
    """Trả về (cấp, xp đã có trong cấp hiện tại, xp cần cho cấp tiếp theo)."""
    level = 0
    remaining = max(0, xp)
    while remaining >= xp_to_next(level):
        remaining -= xp_to_next(level)
        level += 1
    return level, remaining, xp_to_next(level)


def total_xp_for_level(level: int) -> int:
    return sum(xp_to_next(i) for i in range(level))


def progress_bar(value: int, total: int, width: int = 12) -> str:
    filled = 0 if total <= 0 else min(width, int(width * value / total))
    return "▰" * filled + "▱" * (width - filled)


class Levels(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._cooldown: dict = {}   # (guild, user) -> thời điểm được cộng XP tiếp
        self._cfg: dict = {}        # guild_id -> {"enabled", "announce"}

    @commands.Cog.listener()
    async def on_db_restored(self):
        self._cfg.clear()

    async def get_cfg(self, guild_id: int) -> dict:
        if guild_id in self._cfg:
            return self._cfg[guild_id]
        cfg = {"enabled": False, "announce": True}
        raw = await db.get_kv(guild_id, "levels")
        if raw:
            try:
                cfg.update({k: bool(v) for k, v in json.loads(raw).items() if k in cfg})
            except (ValueError, AttributeError):
                pass
        self._cfg[guild_id] = cfg
        return cfg

    async def _apply_rewards(self, member: discord.Member, level: int):
        for reward in await db.list_level_rewards(member.guild.id):
            if reward["level"] > level:
                continue
            role = member.guild.get_role(reward["role_id"])
            if role is None or role in member.roles or helpers.role_is_dangerous(role):
                continue
            if helpers.role_block_reason(member.guild, None, role) is not None:
                continue
            try:
                await member.add_roles(role, reason=f"Thưởng đạt cấp {reward['level']}")
            except (discord.Forbidden, discord.HTTPException):
                pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or len(message.content.strip()) < 3:
            return
        if message.content.startswith(("/", "!")):
            return
        key = (message.guild.id, message.author.id)
        now = time.time()
        if self._cooldown.get(key, 0) > now:
            return
        cfg = await self.get_cfg(message.guild.id)
        if not cfg["enabled"]:
            return
        self._cooldown[key] = now + config.XP_COOLDOWN
        if len(self._cooldown) > 5000:
            self._cooldown = {k: v for k, v in self._cooldown.items() if v > now}
        gain = random.randint(config.XP_MIN, config.XP_MAX)
        row = await db.add_xp(message.guild.id, message.author.id, gain)
        old_level = level_from_xp(row["xp"] - gain)[0]
        new_level = level_from_xp(row["xp"])[0]
        if new_level > old_level:
            if cfg["announce"]:
                try:
                    await message.channel.send(
                        f"🎉 {message.author.mention} vừa lên **cấp {new_level}**! Chăm chỉ ghê~",
                        delete_after=30,
                        allowed_mentions=discord.AllowedMentions(users=True),
                    )
                except (discord.Forbidden, discord.HTTPException):
                    pass
            await self._apply_rewards(message.author, new_level)

    # ---------------- Lệnh ----------------
    @app_commands.command(name="rank", description="Xem cấp độ và XP của bạn (hoặc người khác).")
    @app_commands.guild_only()
    async def rank(self, interaction: discord.Interaction, user: discord.Member = None):
        user = user or interaction.user
        row = await db.get_level_row(interaction.guild_id, user.id)
        if not row:
            await interaction.response.send_message(f"**{user.display_name}** chưa có XP nào, chat vài câu đi đã~")
            return
        level, into, need = level_from_xp(row["xp"])
        position = await db.get_rank_position(interaction.guild_id, user.id)
        embed = discord.Embed(title=f"🏆 {user.display_name}", color=discord.Color.gold())
        embed.set_thumbnail(url=user.display_avatar.url)
        embed.add_field(name="Cấp", value=str(level), inline=True)
        embed.add_field(name="Hạng", value=f"#{position}", inline=True)
        embed.add_field(name="Tin nhắn", value=str(row["messages"]), inline=True)
        embed.add_field(name=f"XP: {into}/{need}", value=progress_bar(into, need), inline=False)
        embed.set_footer(text=f"Tổng XP: {row['xp']}")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="topxp", description="Bảng xếp hạng cấp độ của server.")
    @app_commands.guild_only()
    async def topxp(self, interaction: discord.Interaction):
        top = await db.top_levels(interaction.guild_id, 10)
        if not top:
            await interaction.response.send_message("Chưa ai có XP cả. Chat đi nào!")
            return
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        lines = []
        for i, row in enumerate(top, 1):
            lines.append(f"{medals.get(i, f'**{i}.**')} <@{row['user_id']}> — cấp **{level_from_xp(row['xp'])[0]}** ({row['xp']} XP)")
        embed = discord.Embed(title="🏆 Bảng xếp hạng cấp độ", description="\n".join(lines), color=discord.Color.gold())
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="level_reward", description="Đặt role thưởng khi thành viên đạt 1 cấp.")
    @app_commands.describe(cap="Cấp cần đạt", role="Role được thưởng")
    @app_commands.guild_only()
    @app_commands.rename(cap="level")
    async def level_thuong(self, interaction: discord.Interaction, cap: int, role: discord.Role):
        if not has_perm(interaction.user, "manage_roles"):
            await interaction.response.send_message("Cần quyền Manage Roles 🙅", ephemeral=True)
            return
        if not 1 <= cap <= 200:
            await interaction.response.send_message("Cấp hợp lệ: 1 - 200.", ephemeral=True)
            return
        reason = helpers.role_block_reason(interaction.guild, interaction.user, role)
        if reason is None and helpers.role_is_dangerous(role):
            reason = "Role có quyền quản trị không được dùng làm phần thưởng level."
        if reason:
            await interaction.response.send_message(f"🚫 {reason}", ephemeral=True)
            return
        await db.set_level_reward(interaction.guild_id, cap, role.id)
        await interaction.response.send_message(f"✅ Đạt cấp **{cap}** sẽ nhận role **{role.name}**.",
                                                allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="level_reward_remove", description="Xóa role thưởng của 1 cấp (hoặc xem danh sách nếu bỏ trống).")
    @app_commands.describe(cap="Cấp cần xóa thưởng")
    @app_commands.guild_only()
    @app_commands.rename(cap="level")
    async def level_thuong_xoa(self, interaction: discord.Interaction, cap: int = None):
        if cap is None:
            rewards = await db.list_level_rewards(interaction.guild_id)
            if not rewards:
                await interaction.response.send_message("Chưa có phần thưởng level nào. Thêm bằng `/level_reward`.", ephemeral=True)
                return
            lines = [f"Cấp **{r['level']}** → <@&{r['role_id']}>" for r in rewards]
            await interaction.response.send_message("🏷️ **Thưởng level:**\n" + "\n".join(lines), ephemeral=True,
                                                    allowed_mentions=discord.AllowedMentions.none())
            return
        if not has_perm(interaction.user, "manage_roles"):
            await interaction.response.send_message("Cần quyền Manage Roles 🙅", ephemeral=True)
            return
        removed = await db.remove_level_reward(interaction.guild_id, cap)
        await interaction.response.send_message("🗑️ Đã xóa." if removed else "Cấp này chưa có thưởng.", ephemeral=True)

    @app_commands.command(name="level_config", description="Bật/tắt hệ thống level hoặc thông báo lên cấp.")
    @app_commands.describe(muc="Mục cần đổi", trang_thai="Bật hay tắt")
    @app_commands.choices(
        muc=[app_commands.Choice(name="Hệ thống level", value="enabled"), app_commands.Choice(name="Thông báo lên cấp", value="announce")],
        trang_thai=[app_commands.Choice(name="Bật", value="on"), app_commands.Choice(name="Tắt", value="off")],
    )
    @app_commands.guild_only()
    @app_commands.rename(muc="setting", trang_thai="enabled")
    async def level_cauhinh(self, interaction: discord.Interaction, muc: app_commands.Choice[str] = None,
                            trang_thai: app_commands.Choice[str] = None):
        if not has_perm(interaction.user, "manage_guild"):
            await interaction.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
            return
        cfg = await self.get_cfg(interaction.guild_id)
        if muc is None or trang_thai is None:
            await ui.send(interaction, self._level_view(interaction.user.id, cfg), "⚙️ Bấm để bật/tắt:")
            return
        cfg[muc.value] = trang_thai.value == "on"
        await db.set_kv(interaction.guild_id, "levels", json.dumps(cfg))
        await interaction.response.send_message(f"✅ **{muc.name}**: {'🟢 bật' if cfg[muc.value] else '🔴 tắt'}.")

    def _level_view(self, author_id: int, cfg) -> ui.AuthorView:
        view = ui.AuthorView(author_id)
        for key, label in (("enabled", "Hệ thống level"), ("announce", "Thông báo lên cấp")):
            async def toggle(i, key=key):
                if not has_perm(i.user, "manage_guild"):
                    return await i.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
                new = await self.get_cfg(i.guild_id)
                new[key] = not new[key]
                await db.set_kv(i.guild_id, "levels", json.dumps(new))
                fresh = self._level_view(author_id, new)
                fresh.message = view.message
                view.stop()
                await i.response.edit_message(view=fresh)
            view.button(f"{label}: {'bật' if cfg[key] else 'tắt'}", toggle,
                        style=discord.ButtonStyle.success if cfg[key] else discord.ButtonStyle.secondary)
        return view

    @app_commands.command(name="setlevel", description="Admin: đặt cấp cho thành viên, hoặc reset XP.")
    @app_commands.describe(user="Thành viên", cap="Cấp muốn đặt (0 = reset về trắng)")
    @app_commands.guild_only()
    @app_commands.rename(cap="level")
    async def xp_dat(self, interaction: discord.Interaction, user: discord.Member, cap: int):
        if not has_perm(interaction.user, "manage_guild"):
            await interaction.response.send_message("Cần quyền Manage Server 🙅", ephemeral=True)
            return
        if not 0 <= cap <= 200:
            await interaction.response.send_message("Cấp hợp lệ: 0 - 200.", ephemeral=True)
            return
        if cap == 0:
            await db.reset_levels(interaction.guild_id, user.id)
        else:
            await db.set_xp(interaction.guild_id, user.id, total_xp_for_level(cap))
            await self._apply_rewards(user, cap)
        await interaction.response.send_message(f"✅ Đã đặt **{user.display_name}** về cấp **{cap}**.")


async def setup(bot: commands.Bot):
    await bot.add_cog(Levels(bot))

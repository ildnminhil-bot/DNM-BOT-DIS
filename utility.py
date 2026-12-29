"""
Cog Utility: thông tin bot/server/thành viên, /help dạng menu chọn mục, /afk.
"""
import json
import time

import discord
from discord import app_commands
from discord.ext import commands

import config
import db
import helpers


# ==================== /help dạng menu ====================
def _help_pages(show_owner: bool) -> dict:
    pages = {
        "ai": ("💬 AI Chat", (
            "Nhắc `@tên_bot` + nội dung, nhắn DM cho bot, hoặc `/chaton` để bot tự nhập hội thoại trong kênh.\n"
            "Bot nhớ **12 tin nhắn gần nhất** của bạn trong kênh (lưu bền, không mất khi restart); đọc được ảnh và file text/code.\n\n"
            "`/chaton` `/chatoff` — bật/tắt chế độ tự chat\n"
            "`/language` — đổi ngôn ngữ trả lời\n"
            "`/persona` — đổi tính cách bot\n"
            "`/history` — xem bot nhớ gì về bạn\n"
            "`/clear` `/reset` — xóa lịch sử / xóa dữ liệu của bạn\n"
            "`/settings` — xem cài đặt")),
        "mod": ("🛡️ Quản lý (Admin/Mod)", (
            "`/warn` `/warns` `/unwarn` `/clearwarns` — cảnh cáo (chỉ ghi hồ sơ, bạn tự quyết hình phạt)\n"
            "`/mute` `/unmute` `/kick` `/ban` `/unban` `/banlist`\n"
            "`/purge` — xóa hàng loạt (lọc theo người / bot / từ khóa)\n"
            "`/slowmode` `/lock` `/unlock` — kiểm soát kênh\n"
            "`/nick` `/giverole` `/takerole` — biệt danh & role\n"
            "`/dm` — nhắn riêng cho thành viên · `/report` — ai cũng báo cáo được\n"
            "`/automod` — bật/tắt lọc chửi, chặn link mời, chống spam, chặn tag hàng loạt\n"
            "`/badwords` — từ cấm riêng của server\n"
            "`/setmodlog` — kênh nhật ký mod · `/serverconfig` — xem tổng quan cấu hình")),
        "chan": ("📍 Kênh chức năng & Nối từ", (
            "`/setchannel` `/removechannel` — gán kênh cho thông báo / nhận role / nối từ / mod log / chào mừng...\n"
            "`/role_add` `/role_remove` `/role_panel` — bảng tự nhận role bằng nút bấm\n\n"
            "**Nối từ** — gõ 1 từ **2 tiếng CÓ NGHĨA** trong kênh nối-từ, tiếng đầu phải trùng tiếng cuối từ trước. "
            "Bot kiểm tra nghĩa rồi chấm điểm.\n"
            "`/wordchain status` `/wordchain leaderboard` `/wordchain hint` `/wordchain check`\n"
            "`/wordchain reset` `/wordchain dictionary` — dành cho mod\n\n"
            "*Thông báo của chủ bot được đăng bằng cách nhắn riêng cho bot.*")),
        "welcome": ("👋 Chào mừng & Level", (
            "`/welcome_set` `/goodbye_set` `/welcome_off` `/welcome_test` — lời chào / tạm biệt\n`/welcome_style` — thêm **ảnh GIF**, tiêu đề, màu, DM, tự xóa...\n"
            "`/autorole` `/autorole_off` — role tự cấp cho thành viên mới\n\n"
            "**Level:** chat để nhận XP.\n"
            "`/rank` `/topxp` — xem cấp & bảng xếp hạng\n"
            "`/level_reward` `/level_reward_remove` `/level_config` `/setlevel` — dành cho admin")),
        "funmore": ("🎲 Trò vui thêm", (
            "`/fun truth` `/fun dare` `/fun wouldyourather` — thật hay thách, chọn A/B\n"
            "`/fun fortune` `/fun slots` `/fun reverse`\n"
            "`/fun hug` `/fun pat` `/fun highfive` `/fun slap` — tương tác với bạn bè")),
        "public": ("🌐 Bot & Hỗ trợ", (
            "`/setup` — cài đặt nhanh (tự tạo kênh thông-báo, nối-từ, mod-log)\n"
            "`/support` — mã mời server hỗ trợ · `/invite` — mời bot · `/about` — giới thiệu\n"
            "`/feedback` — gửi góp ý / báo lỗi cho chủ bot · `/changelog` — có gì mới\n"
            "`/privacy` — bot lưu gì · `/deletedata` — xóa toàn bộ dữ liệu server (admin)")),
        "extra": ("🎁 Giveaway & Tiện ích", (
            "`/giveaway create` `/giveaway end` `/giveaway reroll` — giveaway bấm nút (admin)\n"
            "`/todo` — việc cần làm riêng của bạn\n"
            "`/servericon` `/emoji` `/banner`\n"
            "`/joke` — AI kể chuyện cười · `/horoscope` — tử vi vui")),
        "aitool": ("🧠 AI & Tiện ích", (
            "`/ask` — hỏi AI một câu · `/translate` — dịch · `/summarize` — tóm tắt\n"
            "`/rewrite` — viết lại theo phong cách · `/explain` — giải thích dễ hiểu\n"
            "`/calc` — máy tính · `/timestamp` — mốc giờ Discord · `/random` — số ngẫu nhiên\n"
            "`/aistatus` — admin xem tình trạng AI")),
        "remind": ("⏰ Nhắc nhở", (
            "`/remind 10m uống nước` — hẹn giờ nhắc (hỗ trợ `30s` `10m` `2h` `1d` `1h30m`, tối đa 30 ngày, có thể nhắc qua DM)\n"
            "`/remindlist` — xem danh sách\n"
            "`/remindcancel` — hủy theo ID\n"
            "`/afk` — báo bận, ai tag bạn bot sẽ trả lời hộ")),
        "fun": ("🎲 Giải trí", (
            "`/8ball` `/coinflip` `/dice` `/roast` `/compliment`\n"
            "`/rps` — oẳn tù tì với bot · `/choose` — bot chọn giúp\n"
            "`/rate` — bot chấm điểm mọi thứ · `/ship` — đo độ hợp nhau\n"
            "`/poll` — tạo bình chọn nhanh · `/say` — bot nói thay (mod)")),
        "info": ("ℹ️ Thông tin", (
            "`/ping` `/stats` `/about` `/support`\n"
            "`/serverinfo` `/userinfo` `/avatar` `/roleinfo` `/channelinfo`")),
    }
    pages["words"] = ("🗣️ Gọi lệnh bằng lời", (
        "Gõ `@bot !` + việc muốn làm, **không cần nhớ tên lệnh**. Bot hỏi lại, bạn bấm ✅ mới chạy.\n\n"
        "`@bot !xem avatar của @An`\n"
        "`@bot !nhắc mình uống nước sau 10 phút`\n"
        "`@bot !cấm chat @Nam 30 phút vì spam`\n\n"
        "Quyền giống hệt lệnh `/`. Không phải yêu cầu dùng lệnh thì bot trả lời như chat thường."))
    if show_owner:
        pages["owner"] = ("👑 Chủ bot", (
            "Nhắn **riêng (DM)** cho bot:\n"
            "`thông báo: \"nội dung\"` — bot tự đăng vào kênh thông-báo\n"
            "`!lenh` — xem toàn bộ lệnh chủ bot (gửi tin, nhắn riêng, ban/kick/mute, sao lưu, đổi trạng thái...)"))
    return pages


def build_help_embed(key: str, show_owner: bool) -> discord.Embed:
    pages = _help_pages(show_owner)
    title, desc = pages.get(key, pages["ai"])
    embed = discord.Embed(title=f"📖 {title}", description=desc, color=discord.Color.blurple())
    embed.set_footer(text=f"{config.BOT_VERSION} • Hỗ trợ: {config.SUPPORT_CONTACT} • Chọn mục khác ở menu bên dưới")
    return embed


class HelpView(discord.ui.View):
    def __init__(self, author_id: int, show_owner: bool):
        super().__init__(timeout=180)
        self.author_id = author_id
        self.show_owner = show_owner
        self.message = None
        options = [discord.SelectOption(label=title.split(" ", 1)[1], value=key, emoji=title.split(" ", 1)[0])
                   for key, (title, _desc) in _help_pages(show_owner).items()]
        select = discord.ui.Select(placeholder="Chọn mục cần xem...", options=options)
        select.callback = self._on_select
        self.select = select
        self.add_item(select)

    async def _on_select(self, interaction: discord.Interaction):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("Gõ `/help` để mở menu riêng của bạn nhé 😉", ephemeral=True)
            return
        await interaction.response.edit_message(embed=build_help_embed(self.select.values[0], self.show_owner), view=self)

    async def on_timeout(self):
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass


class Utility(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.afk: dict = {}   # (guild_id, user_id) -> {"reason", "since"}

    async def cog_load(self):
        await self._load_afk()

    async def _load_afk(self):
        self.afk = {}
        for guild_id, key, value in await db.list_kv_prefix("afk:"):
            try:
                data = json.loads(value)
                self.afk[(guild_id, int(key.split(":", 1)[1]))] = {"reason": str(data["reason"]), "since": float(data["since"])}
            except (ValueError, KeyError, TypeError):
                continue

    @commands.Cog.listener()
    async def on_db_restored(self):
        await self._load_afk()

    # ---------------- AFK ----------------
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        gid = message.guild.id
        key = (gid, message.author.id)
        if key in self.afk:
            info = self.afk.pop(key)
            await db.delete_kv(gid, f"afk:{message.author.id}")
            try:
                await message.channel.send(
                    f"👋 Chào mừng {message.author.mention} quay lại! Bạn đã AFK {helpers.fmt_duration(time.time() - info['since'])}.",
                    delete_after=12, allowed_mentions=discord.AllowedMentions(users=True),
                )
            except (discord.Forbidden, discord.HTTPException):
                pass
        for member in message.mentions[:3]:
            info = self.afk.get((gid, member.id))
            if info and member.id != message.author.id:
                try:
                    await message.reply(
                        f"💤 **{member.display_name}** đang AFK (<t:{int(info['since'])}:R>): {info['reason']}",
                        mention_author=False, allowed_mentions=discord.AllowedMentions.none(), delete_after=20,
                    )
                except (discord.Forbidden, discord.HTTPException):
                    pass

    @app_commands.command(name="afk", description="Báo bận: ai tag bạn bot sẽ trả lời hộ.")
    @app_commands.describe(ly_do="Lý do bận")
    @app_commands.guild_only()
    @app_commands.rename(ly_do="reason")
    async def afk_cmd(self, interaction: discord.Interaction, ly_do: str = "Đang bận chút xíu"):
        info = {"reason": ly_do[:150], "since": time.time()}
        self.afk[(interaction.guild_id, interaction.user.id)] = info
        await db.set_kv(interaction.guild_id, f"afk:{interaction.user.id}", json.dumps(info, ensure_ascii=False))
        await interaction.response.send_message(f"💤 {interaction.user.mention} đã chuyển sang AFK: {info['reason']}",
                                                allowed_mentions=discord.AllowedMentions.none())

    # ---------------- Thông tin bot ----------------
    @app_commands.command(name="ping", description="Kiểm tra độ trễ của bot.")
    async def ping(self, interaction: discord.Interaction):
        ms = round(self.bot.latency * 1000)
        mood = "Nhanh như chớp luôn ⚡" if ms < 100 else "Tạm ổn, chưa chết 😌" if ms < 300 else "Chậm như rùa 🐢"
        await interaction.response.send_message(f"🏓 Pong! **{ms}ms** - {mood}")

    @app_commands.command(name="stats", description="Thống kê bot.")
    async def stats(self, interaction: discord.Interaction):
        guilds = len(self.bot.guilds)
        users = sum(g.member_count or 0 for g in self.bot.guilds)
        embed = discord.Embed(title="📊 Thống kê bot", color=discord.Color.blurple())
        embed.add_field(name="Server", value=str(guilds), inline=True)
        embed.add_field(name="Tổng thành viên", value=f"~{users}", inline=True)
        embed.add_field(name="Độ trễ", value=f"{round(self.bot.latency * 1000)}ms", inline=True)
        embed.add_field(name="Model AI", value=config.GEMINI_MODEL, inline=True)
        embed.add_field(name="Version", value=config.BOT_VERSION, inline=True)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="help", description="Danh sách tất cả lệnh của bot (dạng menu).")
    async def help_cmd(self, interaction: discord.Interaction):
        show_owner = helpers.is_owner(interaction.user.id)
        view = HelpView(interaction.user.id, show_owner)
        await interaction.response.send_message(embed=build_help_embed("ai", show_owner), view=view)
        view.message = await interaction.original_response()

    # ---------------- Thông tin server / người / role / kênh ----------------
    @app_commands.command(name="serverinfo", description="Thông tin server hiện tại.")
    @app_commands.guild_only()
    async def serverinfo(self, interaction: discord.Interaction):
        g = interaction.guild
        embed = discord.Embed(title=f"ℹ️ {g.name}", color=discord.Color.gold())
        if g.icon:
            embed.set_thumbnail(url=g.icon.url)
        embed.add_field(name="ID", value=str(g.id), inline=True)
        embed.add_field(name="Chủ sở hữu", value=f"<@{g.owner_id}>", inline=True)
        embed.add_field(name="Thành viên", value=str(g.member_count), inline=True)
        embed.add_field(name="Kênh", value=str(len(g.channels)), inline=True)
        embed.add_field(name="Role", value=str(len(g.roles)), inline=True)
        embed.add_field(name="Boost", value=f"Cấp {g.premium_tier} ({g.premium_subscription_count})", inline=True)
        embed.add_field(name="Tạo ngày", value=g.created_at.strftime("%d/%m/%Y"), inline=True)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="avatar", description="Xem avatar của thành viên.")
    @app_commands.guild_only()
    async def avatar(self, interaction: discord.Interaction, user: discord.Member = None):
        user = user or interaction.user
        embed = discord.Embed(title=f"🖼️ Avatar - {user.display_name}", color=discord.Color.blue())
        embed.set_image(url=user.display_avatar.url)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="userinfo", description="Thông tin thành viên.")
    @app_commands.guild_only()
    async def userinfo(self, interaction: discord.Interaction, user: discord.Member = None):
        user = user or interaction.user
        embed = discord.Embed(title=f"👤 {user.display_name}", color=discord.Color.green())
        embed.set_thumbnail(url=user.display_avatar.url)
        embed.add_field(name="ID", value=str(user.id), inline=True)
        embed.add_field(name="Tên đăng nhập", value=str(user), inline=True)
        embed.add_field(name="Tham gia server", value=user.joined_at.strftime("%d/%m/%Y") if user.joined_at else "?", inline=True)
        embed.add_field(name="Tạo tài khoản", value=user.created_at.strftime("%d/%m/%Y"), inline=True)
        roles = [r.mention for r in user.roles if not r.is_default()][:10]
        embed.add_field(name=f"Roles ({len(user.roles) - 1})", value=" ".join(roles) or "Không có", inline=False)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="roleinfo", description="Thông tin 1 role.")
    @app_commands.guild_only()
    async def roleinfo(self, interaction: discord.Interaction, role: discord.Role):
        embed = discord.Embed(title=f"🏷️ {role.name}", color=role.color)
        embed.add_field(name="ID", value=str(role.id), inline=True)
        embed.add_field(name="Số thành viên", value=str(len(role.members)), inline=True)
        embed.add_field(name="Vị trí", value=str(role.position), inline=True)
        embed.add_field(name="Tách riêng", value="Có" if role.hoist else "Không", inline=True)
        embed.add_field(name="Cho tag", value="Có" if role.mentionable else "Không", inline=True)
        embed.add_field(name="Quyền quản trị", value="⚠️ Có" if helpers.role_is_dangerous(role) else "Không", inline=True)
        embed.add_field(name="Tạo ngày", value=role.created_at.strftime("%d/%m/%Y"), inline=True)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="channelinfo", description="Thông tin 1 kênh chữ.")
    @app_commands.guild_only()
    @app_commands.rename(kenh="channel")
    async def channelinfo(self, interaction: discord.Interaction, kenh: discord.TextChannel = None):
        ch = kenh or interaction.channel
        embed = discord.Embed(title=f"#{ch.name}", description=getattr(ch, "topic", None) or "Không có mô tả", color=discord.Color.teal())
        embed.add_field(name="ID", value=str(ch.id), inline=True)
        embed.add_field(name="Slowmode", value=f"{ch.slowmode_delay}s" if ch.slowmode_delay else "Tắt", inline=True)
        embed.add_field(name="NSFW", value="Có" if ch.is_nsfw() else "Không", inline=True)
        embed.add_field(name="Tạo ngày", value=ch.created_at.strftime("%d/%m/%Y"), inline=True)
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Utility(bot))

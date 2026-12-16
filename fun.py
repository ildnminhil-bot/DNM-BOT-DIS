"""
Cog Fun: mini-games, trò chơi, lệnh vui nhộn giải trí cho server.
"""
import hashlib
import random

import discord
from discord import app_commands
from discord.ext import commands

import helpers

BALL_ANSWERS = [
    "Chắc chắn rồi! Mình mà nói sai mình nhảy xuống sông 🌊",
    "Có vẻ như đúng đấy... hoặc bạn bị lừa, ai biết được 🤷",
    "Không đâu bạn ơi. Đừng hỏi nữa, hỏi mãi cũng thế thôi.",
    "Rất có thể! Nhưng đừng trách mình nếu sai nhé.",
    "Mình đang bận xem phim, hỏi lại sau đi... ok thì **ĐÚNG**.",
    "Sao không? Cứ thử đi, đời không giữ giấy tờ mà.",
    "Xác suất 50/50. Tung đồng xu đi cho nhanh.",
    "Hỏi thằng Google đi, mình chỉ là bot nhỏ bé thôi 😤",
    "Câu trả lời nằm trong trái tim bạn. Mình không dám đọc.",
    "Thiên cơ! (Không biết nghĩa là gì nhưng nghe hay).",
]

ROASTS = [
    "Bạn ơi, WiFi nhà bạn mạnh hơn gương mặt bạn nhiều 😌",
    "Nếu sự ngu ngốc là điểm, bạn đã phá kỷ lục thế giới rồi.",
    "Bạn không xấu, chỉ là hình thù bạn đang thay đổi theo thời tiết thôi.",
    "IQ bạn cao đến mức... khiêm tốn quá nên giấu đi à?",
    "Bạn là lý do người ta phát minh ra nút 'block'.",
    "Nhìn bạn mình hiểu tại sao mẹ bạn hay thức trắng cả đêm rồi.",
]

COMPLIMENTS = [
    "Hôm nay bạn trông thật tuyệt vời! À xin lỗi, mình đọc nhầm kịch bản của máy chủ cũ~ 😇",
    "Bạn là người thú vị đấy! Thật đấy, không đùa đâu. Ok hơi đùa chút.",
    "Nếu server này là lớp học, bạn là bạn được phát hoa hồng ấy.",
    "Nụ cười bạn sáng hơn cả đèn neon của quán net.",
]

RPS = {"keo": ("✌️", "Kéo"), "bua": ("✊", "Búa"), "bao": ("✋", "Bao")}
RPS_BEATS = {"keo": "bao", "bua": "keo", "bao": "bua"}   # khóa thắng giá trị


class Fun(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="8ball", description="Hỏi quả cầu thần kỳ (trả lời chân thật 100%).")
    async def eightball(self, interaction: discord.Interaction, cau_hoi: str):
        ans = random.choice(BALL_ANSWERS)
        await interaction.response.send_message(f"🎱 **Câu hỏi:** {cau_hoi}\n**Trả lời:** {ans}")

    @app_commands.command(name="coinflip", description="Tung đồng xu.")
    async def coinflip(self, interaction: discord.Interaction):
        result = random.choice(["🪙 Mặt SẤP!", "🪙 Mặt NGỬA!"])
        await interaction.response.send_message(result)

    @app_commands.command(name="dice", description="Tung xúc xắc (1-6, có thể nhiều viên).")
    async def dice(self, interaction: discord.Interaction, so_vien: int = 1):
        so_vien = max(1, min(10, so_vien))
        rolls = [random.randint(1, 6) for _ in range(so_vien)]
        await interaction.response.send_message(f"🎲 Kết quả: {rolls} (tổng: **{sum(rolls)}**)")

    @app_commands.command(name="roast", description="Xin bot cà khịa một chút nhé.")
    @app_commands.describe(user="Người muốn bị cà khịa (không để trống = cà khịa bạn)")
    async def roast(self, interaction: discord.Interaction, user: discord.Member = None):
        target = user or interaction.user
        await interaction.response.send_message(f"{target.mention} {random.choice(ROASTS)}")

    @app_commands.command(name="compliment", description="Bot khen người khác (hoặc khen bạn).")
    async def compliment(self, interaction: discord.Interaction, user: discord.Member = None):
        target = user or interaction.user
        await interaction.response.send_message(f"{target.mention} {random.choice(COMPLIMENTS)}")

    @app_commands.command(name="poll", description="Tạo bình chọn nhanh trong kênh.")
    @app_commands.describe(cau_hoi="Câu hỏi bình chọn", lua_chon_1="Lựa chọn 1", lua_chon_2="Lựa chọn 2",
                           lua_chon_3="Lựa chọn 3 (tùy chọn)", lua_chon_4="Lựa chọn 4 (tùy chọn)")
    async def poll(self, interaction: discord.Interaction, cau_hoi: str, lua_chon_1: str, lua_chon_2: str,
                   lua_chon_3: str = None, lua_chon_4: str = None):
        options = [o for o in (lua_chon_1, lua_chon_2, lua_chon_3, lua_chon_4) if o]
        letters = ["🅰️", "🅱️", "🌟", "🔥"]
        desc = "\n".join(f"{letters[i]} {opt}" for i, opt in enumerate(options))
        embed = discord.Embed(
            title=f"📊 {cau_hoi}",
            description=desc + "\n\n*Bấm reaction phía dưới để bình chọn!*",
            color=discord.Color.blurple(),
        )
        embed.set_footer(text=f"Tạo bởi {interaction.user.display_name}")
        await interaction.response.send_message(embed=embed)
        msg = await interaction.original_response()
        for i in range(len(options)):
            try:
                await msg.add_reaction(letters[i])
            except (discord.Forbidden, discord.NotFound):
                break

    @app_commands.command(name="say", description="Mod: bot nói thay lời bạn trong kênh này.")
    @app_commands.describe(noi_dung="Nội dung bot sẽ nói")
    @app_commands.guild_only()
    async def say(self, interaction: discord.Interaction, noi_dung: str):
        # Chỉ mod mới được dùng: tránh người lạ bắt bot nói bậy/giả mạo ai đó
        if not helpers.has_perm(interaction.user, "manage_messages"):
            await interaction.response.send_message("Lệnh này dành cho mod/admin thôi nhé 😉", ephemeral=True)
            return
        await interaction.response.send_message("Đã ghi nhận~", ephemeral=True)
        await interaction.channel.send(noi_dung, allowed_mentions=discord.AllowedMentions.none())

    # ---------------- Mới ----------------
    @app_commands.command(name="rps", description="Oẳn tù tì với bot.")
    @app_commands.describe(lua_chon="Bạn ra gì?")
    @app_commands.choices(lua_chon=[
        app_commands.Choice(name="✌️ Kéo", value="keo"),
        app_commands.Choice(name="✊ Búa", value="bua"),
        app_commands.Choice(name="✋ Bao", value="bao"),
    ])
    async def rps(self, interaction: discord.Interaction, lua_chon: app_commands.Choice[str]):
        mine = lua_chon.value
        bot_pick = random.choice(list(RPS))
        if mine == bot_pick:
            result = "🤝 **Hòa!** Tâm đầu ý hợp ghê."
        elif RPS_BEATS[mine] == bot_pick:
            result = "🎉 **Bạn thắng!** Lần sau mình sẽ không nhường đâu."
        else:
            result = "😎 **Mình thắng!** Quá dễ."
        await interaction.response.send_message(f"Bạn: {RPS[mine][0]} {RPS[mine][1]} — Mình: {RPS[bot_pick][0]} {RPS[bot_pick][1]}\n{result}")

    @app_commands.command(name="choose", description="Bot chọn giúp 1 trong nhiều lựa chọn.")
    @app_commands.describe(cac_lua_chon="Các lựa chọn, cách nhau bằng dấu phẩy hoặc dấu |")
    async def choose(self, interaction: discord.Interaction, cac_lua_chon: str):
        items = [x.strip() for x in cac_lua_chon.replace("|", ",").split(",") if x.strip()]
        if len(items) < 2:
            await interaction.response.send_message("Cho mình ít nhất 2 lựa chọn, cách nhau bằng dấu phẩy nhé!", ephemeral=True)
            return
        await interaction.response.send_message(f"🤔 Mình chọn: **{random.choice(items[:25])}**",
                                                allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="rate", description="Bot chấm điểm mọi thứ trên đời (từ 0 đến 10).")
    @app_commands.describe(thu="Thứ cần chấm điểm")
    async def rate(self, interaction: discord.Interaction, thu: str):
        # Điểm cố định theo nội dung: hỏi lại vẫn ra cùng điểm
        score = int(hashlib.sha256(thu.strip().lower().encode("utf-8")).hexdigest(), 16) % 11
        comment = "Quá đỉnh! 🔥" if score >= 9 else "Khá ổn đấy 👍" if score >= 6 else "Cũng tạm thôi 😐" if score >= 3 else "Thôi bỏ đi bạn ơi 💀"
        await interaction.response.send_message(f"⭐ Mình chấm **{thu}**: **{score}/10** — {comment}",
                                                allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="ship", description="Đo độ hợp nhau của 2 người.")
    @app_commands.describe(nguoi_1="Người thứ nhất", nguoi_2="Người thứ hai")
    async def ship(self, interaction: discord.Interaction, nguoi_1: discord.Member, nguoi_2: discord.Member):
        a, b = sorted((nguoi_1.id, nguoi_2.id))
        pct = int(hashlib.sha256(f"{a}:{b}".encode()).hexdigest(), 16) % 101
        bar = "💗" * (pct // 10) + "🖤" * (10 - pct // 10)
        verdict = "Trời sinh một cặp! 💍" if pct >= 80 else "Có triển vọng đó 😳" if pct >= 50 else "Làm bạn thì hợp hơn 🤝" if pct >= 25 else "Ờm... thôi đừng 😅"
        await interaction.response.send_message(
            f"💘 **{nguoi_1.display_name}** × **{nguoi_2.display_name}**\n{bar} **{pct}%**\n{verdict}"
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(Fun(bot))

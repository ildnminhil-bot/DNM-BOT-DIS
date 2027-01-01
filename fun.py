"""
Cog Fun: mini-games, trò chơi, lệnh vui nhộn giải trí cho server.
"""
import hashlib
import random

import discord
from discord import app_commands
from discord.ext import commands

import helpers
import ui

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


TRUTHS = [
    "Lần gần nhất bạn nói dối là về chuyện gì?", "Thói quen kỳ lạ nhất của bạn là gì?",
    "Bạn từng giả vờ hiểu chuyện gì trong khi chẳng hiểu gì?", "Ứng dụng bạn mở nhiều nhất mà không muốn thừa nhận?",
    "Kỷ niệm xấu hổ nhất hồi đi học của bạn?", "Bạn từng ăn vụng món gì rồi đổ cho người khác?",
]
DARES = [
    "Nhắn một câu khen thật lòng cho người vừa chat trước bạn.", "Gõ tin nhắn tiếp theo mà không dùng dấu cách.",
    "Kể một câu chuyện cười nhạt nhất bạn biết.", "Dùng 5 emoji để tả ngày hôm nay của bạn.",
    "Nói chuyện kiểu vua chúa trong 3 tin nhắn tới.", "Đổi biệt danh thành tên một món ăn trong 10 phút.",
]
WOULD_YOU = [
    ("Biết bay", "Tàng hình"), ("Ăn phở cả năm", "Ăn cơm tấm cả năm"), ("Không có điện thoại 1 tuần", "Không ăn đồ ngọt 1 tháng"),
    ("Đọc được suy nghĩ", "Nhìn thấy tương lai"), ("Mùa đông mãi mãi", "Mùa hè mãi mãi"), ("Giàu nhưng bận", "Vừa đủ nhưng rảnh"),
]
FORTUNES = [
    "🌟 Đại cát: hôm nay làm gì cũng thuận.", "🍀 Cát: có tin vui nhỏ đang tới.", "🌤️ Bình: cứ đều đều là ổn.",
    "🌧️ Hơi xui: kiểm tra lại đồ trước khi ra ngoài.", "🔥 Bùng nổ: thử điều bạn đang chần chừ đi.",
]
ACTIONS = {"hug": "🤗 **{a}** ôm **{b}** một cái thật chặt!", "pat": "🫳 **{a}** xoa đầu **{b}**. Ngoan nào~",
           "highfive": "🙌 **{a}** đập tay cái bốp với **{b}**!", "slap": "🐟 **{a}** vả yêu **{b}** bằng một con cá!"}
SLOTS = ["🍒", "🍋", "🍉", "⭐", "💎"]


class Fun(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="8ball", description="Hỏi quả cầu thần kỳ (trả lời chân thật 100%).")
    @app_commands.rename(cau_hoi="question")
    async def eightball(self, interaction: discord.Interaction, cau_hoi: str):
        ans = random.choice(BALL_ANSWERS)
        await interaction.response.send_message(f"🎱 **Câu hỏi:** {cau_hoi}\n**Trả lời:** {ans}")

    @app_commands.command(name="coinflip", description="Tung đồng xu.")
    async def coinflip(self, interaction: discord.Interaction):
        result = random.choice(["🪙 Mặt SẤP!", "🪙 Mặt NGỬA!"])
        await interaction.response.send_message(result)

    @app_commands.command(name="dice", description="Tung xúc xắc (1-6, có thể nhiều viên).")
    @app_commands.rename(so_vien="count")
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
    @app_commands.rename(cau_hoi="question", lua_chon_1="option1", lua_chon_2="option2", lua_chon_3="option3", lua_chon_4="option4")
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
    @app_commands.rename(noi_dung="content")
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
    @app_commands.rename(lua_chon="choice")
    async def rps(self, interaction: discord.Interaction, lua_chon: app_commands.Choice[str] = None):
        if lua_chon is None:
            view = ui.AuthorView(interaction.user.id)
            for key in RPS:
                async def pick(i, key=key):
                    view.stop()
                    await i.response.edit_message(content=self._rps_result(key), view=None)
                view.button(RPS[key][1], pick, style=discord.ButtonStyle.primary, emoji=RPS[key][0])
            await ui.send(interaction, view, "Bạn ra gì nào?")
            return
        await interaction.response.send_message(self._rps_result(lua_chon.value))

    def _rps_result(self, mine: str) -> str:
        bot_pick = random.choice(list(RPS))
        if mine == bot_pick:
            result = "🤝 **Hòa!** Tâm đầu ý hợp ghê."
        elif RPS_BEATS[mine] == bot_pick:
            result = "🎉 **Bạn thắng!** Lần sau mình sẽ không nhường đâu."
        else:
            result = "😎 **Mình thắng!** Quá dễ."
        return (f"Bạn: {RPS[mine][0]} {RPS[mine][1]} — Mình: {RPS[bot_pick][0]} {RPS[bot_pick][1]}\n{result}")

    @app_commands.command(name="choose", description="Bot chọn giúp 1 trong nhiều lựa chọn.")
    @app_commands.describe(cac_lua_chon="Các lựa chọn, cách nhau bằng dấu phẩy hoặc dấu |")
    @app_commands.rename(cac_lua_chon="options")
    async def choose(self, interaction: discord.Interaction, cac_lua_chon: str):
        items = [x.strip() for x in cac_lua_chon.replace("|", ",").split(",") if x.strip()]
        if len(items) < 2:
            await interaction.response.send_message("Cho mình ít nhất 2 lựa chọn, cách nhau bằng dấu phẩy nhé!", ephemeral=True)
            return
        await interaction.response.send_message(f"🤔 Mình chọn: **{random.choice(items[:25])}**",
                                                allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="rate", description="Bot chấm điểm mọi thứ trên đời (từ 0 đến 10).")
    @app_commands.describe(thu="Thứ cần chấm điểm")
    @app_commands.rename(thu="thing")
    async def rate(self, interaction: discord.Interaction, thu: str):
        # Điểm cố định theo nội dung: hỏi lại vẫn ra cùng điểm
        score = int(hashlib.sha256(thu.strip().lower().encode("utf-8")).hexdigest(), 16) % 11
        comment = "Quá đỉnh! 🔥" if score >= 9 else "Khá ổn đấy 👍" if score >= 6 else "Cũng tạm thôi 😐" if score >= 3 else "Thôi bỏ đi bạn ơi 💀"
        await interaction.response.send_message(f"⭐ Mình chấm **{thu}**: **{score}/10** — {comment}",
                                                allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="ship", description="Đo độ hợp nhau của 2 người.")
    @app_commands.describe(nguoi_1="Người thứ nhất", nguoi_2="Người thứ hai")
    @app_commands.rename(nguoi_1="user1", nguoi_2="user2")
    async def ship(self, interaction: discord.Interaction, nguoi_1: discord.Member, nguoi_2: discord.Member):
        a, b = sorted((nguoi_1.id, nguoi_2.id))
        pct = int(hashlib.sha256(f"{a}:{b}".encode()).hexdigest(), 16) % 101
        bar = "💗" * (pct // 10) + "🖤" * (10 - pct // 10)
        verdict = "Trời sinh một cặp! 💍" if pct >= 80 else "Có triển vọng đó 😳" if pct >= 50 else "Làm bạn thì hợp hơn 🤝" if pct >= 25 else "Ờm... thôi đừng 😅"
        await interaction.response.send_message(
            f"💘 **{nguoi_1.display_name}** × **{nguoi_2.display_name}**\n{bar} **{pct}%**\n{verdict}"
        )


    # ---------------- Nhóm /fun ----------------
    fun_group = app_commands.Group(name="fun", description="Trò vui: thật hay thách, rút quẻ, ôm, máy quay xèng...")

    async def _say(self, interaction: discord.Interaction, text: str):
        await interaction.response.send_message(text[:2000], allowed_mentions=discord.AllowedMentions.none())

    async def _action(self, interaction, user: discord.User, kind: str):
        if user.id == interaction.user.id:
            return await self._say(interaction, "Tự làm với mình thì hơi buồn đó, chọn người khác nhé 😅")
        await self._say(interaction, ACTIONS[kind].format(a=interaction.user.display_name, b=user.display_name))

    @fun_group.command(name="truth", description="Nhận một câu hỏi Thật.")
    async def truth(self, interaction: discord.Interaction):
        await self._say(interaction, f"🗣️ **Thật:** {random.choice(TRUTHS)}")

    @fun_group.command(name="dare", description="Nhận một thử thách nhẹ nhàng.")
    async def dare(self, interaction: discord.Interaction):
        await self._say(interaction, f"🔥 **Thách:** {random.choice(DARES)}")

    @fun_group.command(name="wouldyourather", description="Bạn chọn cái nào?")
    async def wouldyourather(self, interaction: discord.Interaction):
        a, b = random.choice(WOULD_YOU)
        await self._say(interaction, f"🤔 **Bạn chọn gì?**\n🅰️ {a}\n🅱️ {b}")

    @fun_group.command(name="fortune", description="Rút quẻ may mắn hôm nay.")
    async def fortune(self, interaction: discord.Interaction):
        key = f"{interaction.user.id}:{discord.utils.utcnow().date()}".encode()
        await self._say(interaction, FORTUNES[int(hashlib.sha256(key).hexdigest(), 16) % len(FORTUNES)])

    @fun_group.command(name="slots", description="Quay máy xèng (chỉ để vui, không cược gì).")
    async def slots(self, interaction: discord.Interaction):
        roll = [random.choice(SLOTS) for _ in range(3)]
        result = {1: "🎉 NỔ HŨ!", 2: "😏 Trúng đôi!", 3: "😢 Trượt rồi."}[len(set(roll))]
        await self._say(interaction, f"🎰 {' | '.join(roll)}\n{result}")

    @fun_group.command(name="reverse", description="Đảo ngược câu chữ.")
    @app_commands.describe(text="Câu cần đảo ngược")
    async def reverse(self, interaction: discord.Interaction, text: app_commands.Range[str, 1, 500]):
        await self._say(interaction, f"🔁 {text[::-1]}")

    @fun_group.command(name="hug", description="Ôm một người.")
    @app_commands.describe(user="Người bạn muốn ôm")
    async def hug(self, interaction: discord.Interaction, user: discord.User):
        await self._action(interaction, user, "hug")

    @fun_group.command(name="pat", description="Xoa đầu một người.")
    @app_commands.describe(user="Người bạn muốn xoa đầu")
    async def pat(self, interaction: discord.Interaction, user: discord.User):
        await self._action(interaction, user, "pat")

    @fun_group.command(name="highfive", description="Đập tay với một người.")
    @app_commands.describe(user="Người bạn muốn đập tay")
    async def highfive(self, interaction: discord.Interaction, user: discord.User):
        await self._action(interaction, user, "highfive")

    @fun_group.command(name="slap", description="Vả yêu một người bằng cá (đùa thôi).")
    @app_commands.describe(user="Người bị cá vả")
    async def slap(self, interaction: discord.Interaction, user: discord.User):
        await self._action(interaction, user, "slap")


async def setup(bot: commands.Bot):
    await bot.add_cog(Fun(bot))

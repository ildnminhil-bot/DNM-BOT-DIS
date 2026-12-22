"""
Cog AI Tools (v7.1): các lệnh AI dùng một lần (không nhớ hội thoại) + vài tiện ích nhỏ.
AI: /ask /translate /summarize /rewrite /explain /aistatus
Tiện ích: /calc /timestamp /random
Mọi lỗi AI đều được đổi sang câu tiếng Việt dễ hiểu (ai_client.friendly_error).
"""
import ast
import datetime
import operator
import random

import discord
from discord import app_commands
from discord.ext import commands

import ai_client
import config
import helpers
from helpers import deny, has_perm, is_owner, respond

VN_TZ = datetime.timezone(datetime.timedelta(hours=7))
BASE_SYSTEM = (
    "Bạn là trợ lý của một bot Discord. Trả lời bằng tiếng Việt trừ khi được yêu cầu khác, "
    "ngắn gọn, đúng trọng tâm, dùng Markdown nhẹ. Không bịa thông tin; không chắc thì nói không chắc."
)

LANGS = {"vi": "tiếng Việt", "en": "tiếng Anh", "ja": "tiếng Nhật", "ko": "tiếng Hàn",
         "zh": "tiếng Trung giản thể", "fr": "tiếng Pháp"}
STYLES = {"lichsu": "lịch sự, trang trọng", "thanthien": "thân thiện, gần gũi", "ngangon": "ngắn gọn, súc tích",
          "hai": "hài hước, dí dỏm", "chuyennghiep": "chuyên nghiệp, rõ ràng"}

# ---------------- máy tính an toàn (không dùng eval) ----------------
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow}
_UN = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def safe_calc(expr: str):
    """Tính biểu thức số học. Raise ValueError nếu không hợp lệ."""
    expr = expr.strip().replace("×", "*").replace("÷", "/").replace("^", "**").replace(",", ".")
    expr = expr.replace("x", "*") if "x" in expr and not any(c.isalpha() for c in expr.replace("x", "")) else expr
    if not expr or len(expr) > 100:
        raise ValueError("Biểu thức rỗng hoặc quá dài (tối đa 100 ký tự).")

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
            a, b = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and (abs(b) > 64 or abs(a) > 1e6):
                raise ValueError("Lũy thừa quá lớn.")
            return _BIN[type(node.op)](a, b)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UN:
            return _UN[type(node.op)](ev(node.operand))
        raise ValueError("Chỉ hỗ trợ số và + - * / // % ^ ( ).")

    try:
        result = ev(ast.parse(expr, mode="eval"))
    except ZeroDivisionError:
        raise ValueError("Không chia được cho 0.")
    except SyntaxError:
        raise ValueError("Biểu thức sai cú pháp.")
    except OverflowError:
        raise ValueError("Kết quả quá lớn.")
    if isinstance(result, int) and result.bit_length() > 2000:
        raise ValueError("Kết quả quá lớn.")
    return result


def fmt_number(x) -> str:
    if isinstance(x, float):
        if x != x or x in (float("inf"), float("-inf")):
            raise ValueError("Kết quả không hợp lệ.")
        if x.is_integer() and abs(x) < 1e15:
            x = int(x)
        else:
            return f"{x:.10g}"
    return f"{x:,}".replace(",", ".")


def parse_vn_datetime(date_text: str, time_text: str) -> datetime.datetime:
    """'dd/mm/yyyy' (hoặc dd/mm) + 'HH:MM' theo giờ Việt Nam. Bỏ trống = hiện tại."""
    now = datetime.datetime.now(VN_TZ)
    d = now.date()
    if date_text:
        parts = date_text.strip().replace("-", "/").replace(".", "/").split("/")
        try:
            day, month = int(parts[0]), int(parts[1])
            year = int(parts[2]) if len(parts) > 2 else now.year
            d = datetime.date(year, month, day)
        except (ValueError, IndexError):
            raise ValueError("Ngày phải dạng `dd/mm/yyyy` (vd 25/12/2026) hoặc `dd/mm`.")
    hh, mm = (now.hour, now.minute) if not date_text and not time_text else (0, 0)
    if time_text:
        try:
            hh, mm = [int(x) for x in time_text.strip().split(":")[:2]]
            datetime.time(hh, mm)
        except (ValueError, TypeError):
            raise ValueError("Giờ phải dạng `HH:MM` (vd 20:30).")
    return datetime.datetime(d.year, d.month, d.day, hh, mm, tzinfo=VN_TZ)


class AITools(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _run(self, interaction: discord.Interaction, system: str, user: str, title: str,
                   max_tokens: int = 1024, temperature: float = 0.7):
        await interaction.response.defer()
        try:
            text = await ai_client.ask(system, user, max_tokens=max_tokens, temperature=temperature)
        except Exception as e:  # noqa: BLE001
            print(f"[AI TOOLS] {type(e).__name__}: {str(e)[:200]}")
            return await interaction.followup.send(ai_client.friendly_error(e))
        chunks = helpers.chunk_text(text, 1900)
        first = f"**{title}**\n{chunks[0]}"
        await interaction.followup.send(first[:2000])
        for extra in chunks[1:3]:
            await interaction.followup.send(extra)

    # ---------------- AI ----------------
    @app_commands.command(name="ask", description="Hỏi AI một câu (không lưu hội thoại).")
    @app_commands.describe(cau_hoi="Câu bạn muốn hỏi")
    @app_commands.checks.cooldown(1, 8.0, key=lambda i: i.user.id)
    @app_commands.rename(cau_hoi="question")
    async def hoi(self, interaction: discord.Interaction, cau_hoi: app_commands.Range[str, 2, 1500]):
        await self._run(interaction, BASE_SYSTEM, cau_hoi, "🤖 Trả lời", max_tokens=1500)

    @app_commands.command(name="translate", description="Dịch văn bản sang ngôn ngữ khác.")
    @app_commands.describe(van_ban="Nội dung cần dịch", sang="Dịch sang ngôn ngữ nào")
    @app_commands.choices(sang=[app_commands.Choice(name=v.capitalize(), value=k) for k, v in LANGS.items()])
    @app_commands.checks.cooldown(1, 8.0, key=lambda i: i.user.id)
    @app_commands.rename(van_ban="text", sang="to")
    async def dich(self, interaction: discord.Interaction, van_ban: app_commands.Range[str, 1, 1500],
                   sang: app_commands.Choice[str] = None):
        lang = LANGS[sang.value] if sang else LANGS["vi"]
        system = (f"Bạn là dịch giả. Dịch đoạn người dùng gửi sang {lang}, giữ nguyên giọng điệu và emoji. "
                  "Chỉ trả về bản dịch, không giải thích, không thêm lời dẫn.")
        await self._run(interaction, system, van_ban, f"🌐 Dịch sang {lang}", max_tokens=1500, temperature=0.2)

    @app_commands.command(name="summarize", description="Tóm tắt một đoạn văn dài.")
    @app_commands.describe(van_ban="Đoạn cần tóm tắt")
    @app_commands.checks.cooldown(1, 10.0, key=lambda i: i.user.id)
    @app_commands.rename(van_ban="text")
    async def tomtat(self, interaction: discord.Interaction, van_ban: app_commands.Range[str, 50, 4000]):
        system = ("Tóm tắt đoạn văn người dùng gửi bằng tiếng Việt: 1 câu chốt ý chính, rồi 3-5 gạch đầu dòng ý quan trọng. "
                  "Không thêm thông tin ngoài đoạn văn.")
        await self._run(interaction, system, van_ban, "📝 Tóm tắt", max_tokens=800, temperature=0.3)

    @app_commands.command(name="rewrite", description="Viết lại câu/đoạn văn theo phong cách bạn chọn.")
    @app_commands.describe(van_ban="Nội dung cần viết lại", phong_cach="Phong cách mong muốn")
    @app_commands.choices(phong_cach=[
        app_commands.Choice(name="Lịch sự", value="lichsu"), app_commands.Choice(name="Thân thiện", value="thanthien"),
        app_commands.Choice(name="Ngắn gọn", value="ngangon"), app_commands.Choice(name="Hài hước", value="hai"),
        app_commands.Choice(name="Chuyên nghiệp", value="chuyennghiep")])
    @app_commands.checks.cooldown(1, 8.0, key=lambda i: i.user.id)
    @app_commands.rename(van_ban="text", phong_cach="style")
    async def vietlai(self, interaction: discord.Interaction, van_ban: app_commands.Range[str, 2, 1500],
                      phong_cach: app_commands.Choice[str] = None):
        style = STYLES[phong_cach.value] if phong_cach else STYLES["lichsu"]
        system = (f"Viết lại đoạn người dùng gửi theo phong cách {style}, giữ nguyên ý và ngôn ngữ gốc. "
                  "Chỉ trả về bản viết lại.")
        await self._run(interaction, system, van_ban, "✍️ Bản viết lại", max_tokens=1200, temperature=0.8)

    @app_commands.command(name="explain", description="Nhờ AI giải thích một khái niệm thật dễ hiểu.")
    @app_commands.describe(chu_de="Khái niệm cần giải thích (vd: lạm phát, blockchain)")
    @app_commands.checks.cooldown(1, 8.0, key=lambda i: i.user.id)
    @app_commands.rename(chu_de="topic")
    async def giaithich(self, interaction: discord.Interaction, chu_de: app_commands.Range[str, 2, 300]):
        system = ("Giải thích khái niệm người dùng hỏi bằng tiếng Việt cho người mới bắt đầu: 1-2 câu định nghĩa, "
                  "một ví dụ đời thường, và 1 lưu ý hay gặp nhầm. Tối đa khoảng 150 chữ.")
        await self._run(interaction, system, chu_de, f"💡 {chu_de[:60]}", max_tokens=900, temperature=0.5)

    @app_commands.command(name="aistatus", description="Admin: xem model AI đang dùng và sức khỏe kết nối Gemini.")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def aistatus(self, interaction: discord.Interaction):
        if not (is_owner(interaction.user.id) or has_perm(interaction.user, "manage_guild")):
            return await deny(interaction)
        st = ai_client.status()
        embed = discord.Embed(title="🤖 Tình trạng AI", color=discord.Color.blurple())
        embed.add_field(name="Model đang dùng", value=f"`{st['override'] or st['config_model']}`", inline=True)
        embed.add_field(name="Gọi thành công gần nhất", value=f"`{st['last_good'] or 'chưa có'}`", inline=True)
        embed.add_field(name="Thứ tự thử", value=" → ".join(f"`{m}`" for m in st["order"][:5]) or "—", inline=False)
        if st["resting"]:
            embed.add_field(name="Đang tạm nghỉ (lỗi)", value="\n".join(f"`{m}` ~{s}s" for m, s in st["resting"].items())[:900], inline=False)
        embed.add_field(name="Lỗi gần nhất", value=(st["last_error"] or "Không có")[:500], inline=False)
        embed.set_footer(text="Chủ bot: nhắn riêng bot !kiemtraai để thử từng model, !model để đổi")
        await respond(interaction, embed=embed, ephemeral=True)

    # ---------------- Tiện ích ----------------
    @app_commands.command(name="calc", description="Máy tính: + - * / // % ^ và dấu ngoặc.")
    @app_commands.describe(bieu_thuc="Ví dụ: (12+8)*3/4 hoặc 2^10")
    @app_commands.rename(bieu_thuc="expression")
    async def calc(self, interaction: discord.Interaction, bieu_thuc: app_commands.Range[str, 1, 100]):
        try:
            result = fmt_number(safe_calc(bieu_thuc))
        except ValueError as e:
            return await respond(interaction, f"🧮 {e}", ephemeral=True)
        await respond(interaction, f"🧮 `{discord.utils.escape_markdown(bieu_thuc)}` = **{result}**")

    @app_commands.command(name="timestamp", description="Tạo mốc giờ Discord tự đổi theo múi giờ người xem (giờ VN).")
    @app_commands.describe(ngay="dd/mm/yyyy hoặc dd/mm (bỏ trống = hôm nay)", gio="HH:MM (bỏ trống = bây giờ)")
    @app_commands.rename(ngay="date", gio="time")
    async def timestamp(self, interaction: discord.Interaction, ngay: str = "", gio: str = ""):
        try:
            when = parse_vn_datetime(ngay, gio)
        except ValueError as e:
            return await respond(interaction, f"🕒 {e}", ephemeral=True)
        ts = int(when.timestamp())
        await respond(interaction, (
            f"🕒 <t:{ts}:F> (<t:{ts}:R>)\n"
            f"Dán vào tin nhắn để mọi người thấy đúng giờ của họ:\n"
            f"`<t:{ts}:F>` · `<t:{ts}:R>` · `<t:{ts}:t>`"), ephemeral=True)

    @app_commands.command(name="random", description="Bốc một số ngẫu nhiên trong khoảng.")
    @app_commands.describe(tu="Từ số (mặc định 1)", den="Đến số (mặc định 100)")
    @app_commands.rename(tu="min", den="max")
    async def random_number(self, interaction: discord.Interaction, tu: int = 1, den: int = 100):
        if tu > den:
            tu, den = den, tu
        if abs(tu) > 10**12 or abs(den) > 10**12:
            return await respond(interaction, "Số hơi lớn quá, chọn nhỏ hơn 1 nghìn tỷ nhé.", ephemeral=True)
        await respond(interaction, f"🎲 Từ {tu} đến {den}: **{random.randint(tu, den)}**")


async def setup(bot: commands.Bot):
    await bot.add_cog(AITools(bot))

"""
Cog Extras (v8): giveaway (nút bấm, bền qua restart), danh sách việc cần làm (/todo),
và vài lệnh tiện ích / giải trí: /servericon /emoji /banner /joke /horoscope.
"""
import asyncio
import json
import random
import re
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

import ai_client
import db
import ui
import helpers
from helpers import deny, has_perm, respond

GW_PREFIX = "gw:"
GW_KEEP_ENDED = 7 * 86400
MAX_GW_DURATION = 30 * 86400
TODO_MAX = 25
ZODIAC = ["Bạch Dương", "Kim Ngưu", "Song Tử", "Cự Giải", "Sư Tử", "Xử Nữ",
          "Thiên Bình", "Bọ Cạp", "Nhân Mã", "Ma Kết", "Bảo Bình", "Song Ngư"]
EMOJI_RE = re.compile(r"<(a?):(\w+):(\d+)>")


def pick_winners(users: list, n: int, exclude=()) -> list:
    pool = [u for u in dict.fromkeys(users) if u not in set(exclude)]
    return random.sample(pool, min(n, len(pool)))


def gw_embed(data: dict, ended: bool = False) -> discord.Embed:
    embed = discord.Embed(title=f"🎉 {data['prize']}", color=discord.Color.dark_grey() if ended else discord.Color.gold())
    host = f"<@{data['host']}>"
    if ended:
        win = " ".join(f"<@{u}>" for u in data.get("winners", [])) or "Không có ai tham gia 😢"
        embed.description = f"**Đã kết thúc**\nNgười thắng: {win}\nTổ chức bởi {host}"
    else:
        embed.description = (f"Bấm nút **🎉 Tham gia** bên dưới!\nKết thúc: <t:{data['end']}:R> (<t:{data['end']}:f>)\n"
                             f"Số giải: **{data['winners_n']}** · Tổ chức bởi {host}")
    return embed


class GiveawayView(discord.ui.View):
    """View bền (custom_id cố định) - đăng ký lại khi bot khởi động nên nút vẫn bấm được sau restart."""
    lock = asyncio.Lock()

    def __init__(self):
        super().__init__(timeout=None)
        btn = discord.ui.Button(label="Tham gia", emoji="🎉", style=discord.ButtonStyle.primary, custom_id="gw:join")
        btn.callback = self.join
        self.add_item(btn)

    async def join(self, interaction: discord.Interaction):
        key = f"{GW_PREFIX}{interaction.message.id}"
        async with self.lock:
            raw = await db.get_kv(interaction.guild_id or 0, key)
            if not raw:
                return await interaction.response.send_message("Giveaway này không còn dữ liệu.", ephemeral=True)
            data = json.loads(raw)
            if data.get("ended") or data["end"] <= time.time():
                return await interaction.response.send_message("Giveaway đã kết thúc rồi 😢", ephemeral=True)
            uid = interaction.user.id
            if uid in data["users"]:
                data["users"].remove(uid)
                msg = "Bạn đã **rút lui** khỏi giveaway."
            else:
                data["users"].append(uid)
                msg = "✅ Bạn đã **tham gia**! Chúc may mắn 🍀"
            await db.set_kv(interaction.guild_id or 0, key, json.dumps(data))
        await interaction.response.send_message(f"{msg} (hiện có {len(data['users'])} người)", ephemeral=True)


class Extras(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(GiveawayView())
        self.gw_loop.start()

    def cog_unload(self):
        self.gw_loop.cancel()

    # ---------------- Giveaway ----------------
    @tasks.loop(seconds=20)
    async def gw_loop(self):
        now = time.time()
        for gid, key, raw in await db.list_kv_prefix(GW_PREFIX):
            try:
                data = json.loads(raw)
            except ValueError:
                await db.delete_kv(gid, key)
                continue
            if data.get("ended"):
                if now - data.get("ended_at", now) > GW_KEEP_ENDED:
                    await db.delete_kv(gid, key)
            elif data["end"] <= now:
                await self.finish_giveaway(gid, key, data)

    @gw_loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    async def finish_giveaway(self, gid: int, key: str, data: dict, announce: bool = True):
        data["winners"] = pick_winners(data["users"], data["winners_n"])
        data["ended"], data["ended_at"] = True, int(time.time())
        await db.set_kv(gid, key, json.dumps(data))
        channel = self.bot.get_channel(data["channel"])
        if channel is None:
            return
        try:
            msg = channel.get_partial_message(int(key[len(GW_PREFIX):]))
            await msg.edit(embed=gw_embed(data, ended=True), view=None)
            if announce:
                if data["winners"]:
                    mentions = " ".join(f"<@{u}>" for u in data["winners"])
                    await msg.reply(f"🎊 Chúc mừng {mentions}! Bạn thắng **{data['prize']}**!",
                                    allowed_mentions=discord.AllowedMentions(users=True))
                else:
                    await msg.reply(f"😢 Không ai tham gia giveaway **{data['prize']}**.")
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            pass

    gw_group = app_commands.Group(name="giveaway", description="Giveaway có nút tham gia (cần quyền quản lý server).", guild_only=True)

    @gw_group.command(name="create", description="Tạo giveaway có nút tham gia.")
    @app_commands.describe(thoi_gian="Thời lượng, vd 30m, 2h, 1d (tối đa 30 ngày)", phan_thuong="Phần thưởng",
                           so_nguoi_thang="Số người thắng (1-20)")
    @app_commands.rename(thoi_gian="duration", phan_thuong="prize", so_nguoi_thang="winners")
    async def giveaway_tao(self, interaction: discord.Interaction, thoi_gian: str,
                           phan_thuong: app_commands.Range[str, 1, 100], so_nguoi_thang: app_commands.Range[int, 1, 20] = 1):
        if not has_perm(interaction.user, "manage_guild"):
            return await deny(interaction, "Cần quyền quản lý server 🙅")
        seconds = helpers.parse_duration(thoi_gian)
        if not seconds or seconds < 10 or seconds > MAX_GW_DURATION:
            return await deny(interaction, "Thời gian không hợp lệ. Ví dụ: `30m`, `2h`, `1d` (từ 10 giây đến 30 ngày).")
        data = {"channel": interaction.channel_id, "prize": phan_thuong, "winners_n": so_nguoi_thang,
                "end": int(time.time()) + seconds, "host": interaction.user.id, "users": [], "ended": False}
        await interaction.response.send_message(embed=gw_embed(data), view=GiveawayView())
        msg = await interaction.original_response()
        await db.set_kv(interaction.guild_id, f"{GW_PREFIX}{msg.id}", json.dumps(data))

    async def _load_gw(self, interaction, message_id: str):
        if not message_id.strip().isdigit():
            await deny(interaction, "ID tin nhắn phải là dãy số (chuột phải vào tin giveaway → Sao chép ID tin nhắn).")
            return None, None, None
        key = f"{GW_PREFIX}{message_id.strip()}"
        raw = await db.get_kv(interaction.guild_id, key)
        if not raw:
            await deny(interaction, "Không tìm thấy giveaway này trong server.")
            return None, None, None
        return key, json.loads(raw), interaction.guild_id

    @gw_group.command(name="end", description="Kết thúc giveaway ngay và chọn người thắng.")
    @app_commands.describe(id_tin_nhan="ID tin nhắn của giveaway")
    @app_commands.rename(id_tin_nhan="message_id")
    async def giveaway_ketthuc(self, interaction: discord.Interaction, id_tin_nhan: str):
        if not has_perm(interaction.user, "manage_guild"):
            return await deny(interaction, "Cần quyền quản lý server 🙅")
        key, data, gid = await self._load_gw(interaction, id_tin_nhan)
        if data is None:
            return
        if data.get("ended"):
            return await deny(interaction, "Giveaway này đã kết thúc rồi. Dùng `/giveaway reroll` nếu muốn bốc lại.")
        await respond(interaction, "⏹️ Đang kết thúc giveaway...", ephemeral=True)
        await self.finish_giveaway(gid, key, data)

    @gw_group.command(name="reroll", description="Bốc thêm 1 người thắng mới cho giveaway đã kết thúc.")
    @app_commands.describe(id_tin_nhan="ID tin nhắn của giveaway")
    @app_commands.rename(id_tin_nhan="message_id")
    async def giveaway_chonlai(self, interaction: discord.Interaction, id_tin_nhan: str):
        if not has_perm(interaction.user, "manage_guild"):
            return await deny(interaction, "Cần quyền quản lý server 🙅")
        key, data, gid = await self._load_gw(interaction, id_tin_nhan)
        if data is None:
            return
        if not data.get("ended"):
            return await deny(interaction, "Giveaway chưa kết thúc. Dùng `/giveaway end` trước.")
        new = pick_winners(data["users"], 1, exclude=data.get("winners", []))
        if not new:
            return await deny(interaction, "Không còn ai khác để bốc 😅")
        data["winners"] = data.get("winners", []) + new
        await db.set_kv(gid, key, json.dumps(data))
        await respond(interaction, f"🔁 Người thắng mới cho **{data['prize']}**: <@{new[0]}> 🎉",
                      allowed_mentions=discord.AllowedMentions(users=True))

    # ---------------- Todo ----------------
    async def _todo_get(self, uid: int) -> list:
        try:
            return json.loads(await db.get_kv(0, f"todo:{uid}") or "[]")
        except ValueError:
            return []

    @app_commands.command(name="todo", description="Danh sách việc cần làm của riêng bạn.")
    @app_commands.describe(hanh_dong="Việc cần làm", noi_dung="Nội dung (khi thêm)", so="Số thứ tự (khi xong / xóa)")
    @app_commands.choices(hanh_dong=[
        app_commands.Choice(name="Xem danh sách", value="xem"), app_commands.Choice(name="Thêm việc", value="them"),
        app_commands.Choice(name="Đánh dấu xong / bỏ dấu", value="xong"), app_commands.Choice(name="Xóa một việc", value="xoa"),
        app_commands.Choice(name="Dọn các việc đã xong", value="don")])
    @app_commands.rename(hanh_dong="action", noi_dung="content", so="number")
    async def todo(self, interaction: discord.Interaction, hanh_dong: app_commands.Choice[str],
                   noi_dung: app_commands.Range[str, 1, 150] = None, so: app_commands.Range[int, 1, 25] = None):
        uid, act = interaction.user.id, hanh_dong.value
        items = await self._todo_get(uid)
        if act == "them":
            if not noi_dung:
                return await deny(interaction, "Nhập `content` việc cần thêm nhé.")
            if len(items) >= TODO_MAX:
                return await deny(interaction, f"Tối đa {TODO_MAX} việc. Hãy dọn bớt bằng `/todo don`.")
            items.append({"t": noi_dung, "d": False})
        elif act in ("xong", "xoa"):
            if so is None or so > len(items):
                return await deny(interaction, "Nhập `number` là số thứ tự có trong danh sách (xem bằng `/todo xem`).")
            if act == "xong":
                items[so - 1]["d"] = not items[so - 1]["d"]
            else:
                items.pop(so - 1)
        elif act == "don":
            items = [i for i in items if not i["d"]]
        if act != "xem":
            await db.set_kv(0, f"todo:{uid}", json.dumps(items, ensure_ascii=False))
        if not items:
            return await respond(interaction, "📝 Danh sách trống. Thêm việc bằng `/todo them`.", ephemeral=True)
        lines = [f"`{n}.` {'✅ ~~' + i['t'] + '~~' if i['d'] else '⬜ ' + i['t']}" for n, i in enumerate(items, 1)]
        done = sum(1 for i in items if i["d"])
        await respond(interaction, embed=discord.Embed(title=f"📝 Việc cần làm ({done}/{len(items)} xong)",
                                                       description="\n".join(lines), color=discord.Color.teal()), ephemeral=True)

    # ---------------- Tiện ích server / người ----------------
    @app_commands.command(name="servericon", description="Xem biểu tượng (icon) của server.")
    @app_commands.guild_only()
    async def servericon(self, interaction: discord.Interaction):
        g = interaction.guild
        if not g.icon:
            return await respond(interaction, "Server này chưa có icon 🖼️", ephemeral=True)
        await respond(interaction, embed=discord.Embed(title=g.name, color=discord.Color.gold()).set_image(url=g.icon.url))

    @app_commands.command(name="emoji", description="Phóng to một emoji tùy chỉnh của server.")
    @app_commands.describe(emoji="Dán emoji tùy chỉnh vào đây")
    async def emoji(self, interaction: discord.Interaction, emoji: str):
        m = EMOJI_RE.search(emoji)
        if not m:
            return await deny(interaction, "Hãy dán một emoji **tùy chỉnh** (emoji của server, không phải emoji mặc định).")
        animated, name, eid = m.group(1) == "a", m.group(2), m.group(3)
        url = f"https://cdn.discordapp.com/emojis/{eid}.{'gif' if animated else 'png'}?size=256"
        await respond(interaction, embed=discord.Embed(title=f":{name}:", color=discord.Color.blurple()).set_image(url=url))

    @app_commands.command(name="banner", description="Xem banner của thành viên (nếu có).")
    @app_commands.describe(user="Thành viên (mặc định: bạn)")
    async def banner(self, interaction: discord.Interaction, user: discord.User = None):
        target = user or interaction.user
        await interaction.response.defer()
        try:
            full = await self.bot.fetch_user(target.id)
        except discord.HTTPException:
            return await interaction.followup.send("Không lấy được thông tin người này.")
        if not full.banner:
            return await interaction.followup.send(f"**{full.display_name}** chưa có banner 🖼️")
        await interaction.followup.send(embed=discord.Embed(title=f"Banner của {full.display_name}", color=full.accent_color or discord.Color.blurple())
                                        .set_image(url=full.banner.url))

    # ---------------- AI giải trí ----------------
    @app_commands.command(name="joke", description="AI kể một chuyện cười (có thể chọn chủ đề).")
    @app_commands.describe(chu_de="Chủ đề (vd: sinh viên, mèo, công sở)")
    @app_commands.checks.cooldown(1, 10.0, key=lambda i: i.user.id)
    @app_commands.rename(chu_de="topic")
    async def truyencuoi(self, interaction: discord.Interaction, chu_de: app_commands.Range[str, 2, 60] = "tùy ý"):
        await interaction.response.defer()
        try:
            text = await ai_client.ask("Bạn là người kể chuyện cười tiếng Việt, duyên dáng, sạch sẽ, không xúc phạm ai. Kể 1 chuyện ngắn dưới 100 chữ.",
                                       f"Chủ đề: {chu_de}", max_tokens=500, temperature=1.0)
        except Exception as e:  # noqa: BLE001
            return await interaction.followup.send(ai_client.friendly_error(e))
        await interaction.followup.send(f"😂 **{chu_de.capitalize()}**\n{text}"[:2000])

    @app_commands.command(name="horoscope", description="Xem tử vi vui hôm nay theo cung hoàng đạo (chỉ để giải trí).")
    @app_commands.describe(cung="Cung hoàng đạo của bạn")
    @app_commands.choices(cung=[app_commands.Choice(name=z, value=z) for z in ZODIAC])
    @app_commands.checks.cooldown(1, 15.0, key=lambda i: i.user.id)
    @app_commands.rename(cung="sign")
    async def tuvi(self, interaction: discord.Interaction, cung: app_commands.Choice[str] = None):
        if cung is None:
            view = ui.AuthorView(interaction.user.id)

            async def pick(i, value, _label):
                view.stop()
                await i.response.edit_message(content=f"🔮 Đang xem cung **{value}**...", view=None)
                await i.followup.send(await self._horoscope(value))

            view.select("Chọn cung của bạn...", [(z, z) for z in ZODIAC], pick)
            await ui.send(interaction, view, "Bạn cung gì?")
            return
        await interaction.response.defer()
        await interaction.followup.send(await self._horoscope(cung.value))

    async def _horoscope(self, sign: str) -> str:
        today = time.strftime("%d/%m/%Y", time.gmtime(time.time() + 7 * 3600))
        try:
            text = await ai_client.ask("Bạn viết tử vi vui bằng tiếng Việt, tích cực, hài hước nhẹ, tối đa 90 chữ gồm: tình duyên, công việc, "
                                       "may mắn (số/màu). Đây chỉ là giải trí, không dự đoán thật.", f"Cung {sign}, ngày {today}",
                                       max_tokens=600, temperature=1.0)
        except Exception as e:  # noqa: BLE001
            return ai_client.friendly_error(e)
        return (f"🔮 **{sign} — {today}**\n{text}\n*(Chỉ mang tính giải trí)*"[:2000])


async def setup(bot: commands.Bot):
    await bot.add_cog(Extras(bot))

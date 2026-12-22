"""
Cog OwnerDM: chủ bot điều khiển bot bằng cách NHẮN RIÊNG (DM) cho bot.

Chỉ những ID trong OWNER_IDS mới dùng được. Việc nào của chủ server/chủ bot đều làm qua DM:

  thông báo: "nội dung"            -> bot tự đăng thông báo vào kênh thông-báo
  thông báo ping everyone: "..."   -> kèm @everyone / @here / tên role
  !gui <kênh>: nội dung            -> bot nói trong 1 kênh
  !nhan <người>: nội dung          -> bot nhắn riêng cho 1 thành viên
  !server [số|tên]                 -> xem / chọn server đang điều khiển
  !ban / !kick / !mute / !unmute / !unban / !warn
  !trangthai: ...                  -> đổi trạng thái hiển thị của bot
  !thongke  !saoluu  !khoiphuc  !dongbo  !thuhoi  !lenh

Riêng `thông báo: ...` không cần dấu `!`. Các lệnh khác bắt buộc có `!` để không
nhầm với chuyện trò bình thường (vd "ban" cũng là "bạn" khi gõ không dấu).
Tin nhắn DM của chủ bot không phải lệnh vẫn được AI trả lời như thường.
"""
import asyncio
import datetime
import io
import json
import os
import re
import shutil
import tempfile
import time
import traceback
import zipfile
from dataclasses import dataclass
from typing import Optional

import discord
from discord.ext import commands, tasks

import ai_client
import config
import db
import helpers

# ---------------------------------------------------------------- Phân tích lệnh (hàm thuần, dễ test)


@dataclass
class OwnerCmd:
    name: str
    args: str = ""          # phần sau tên lệnh, trước dấu ':' (giữ nguyên chữ gốc)
    body: str = ""          # phần sau dấu ':' (giữ nguyên chữ gốc)
    has_colon: bool = False
    has_bang: bool = False


# (tên lệnh, các cách gọi - đã bỏ dấu, chữ thường). Cách gọi nhiều từ nằm trước để khớp ưu tiên.
_ALIASES = [
    ("recall", ("thu hoi thong bao", "thuhoithongbao", "xoa thong bao", "thu hoi", "thuhoi")),
    ("announce", ("thong bao", "thongbao", "announce")),
    ("say", ("gui", "say", "noi")),
    ("dm", ("nhan rieng", "nhan", "dm")),
    ("unblacklist", ("bo cam", "bocam", "bo chan", "bochan", "unblacklist")),
    ("blacklist", ("cam", "chan", "blacklist")),
    ("leave", ("roi server", "roiserver", "roi", "leave")),
    ("supportinvite", ("ma hotro", "mahotro", "moi hotro", "moihotro")),
    ("usage", ("lenh dung", "lenhdung", "usage")),
    ("status", ("trang thai", "trangthai", "status")),
    ("thought", ("suy nghi", "suynghi", "thought")),
    ("online", ("hoat dong", "hoatdong", "online")),
    ("bio", ("gioi thieu", "bio", "about")),
    ("rename", ("doi ten", "doiten", "ten bot", "tenbot")),
    ("avatar", ("anh dai dien", "avatar")),
    ("servers", ("may chu", "server", "servers")),
    ("stats", ("thong ke", "thongke", "stats")),
    ("help", ("lenh", "tro giup", "help", "menu")),
    ("backup", ("sao luu", "saoluu", "backup")),
    ("restore", ("khoi phuc", "khoiphuc", "restore")),
    ("sync", ("dong bo", "dongbo", "sync")),
    ("aitest", ("kiem tra ai", "kiemtraai", "testai", "aitest")),
    ("model", ("mo hinh", "model")),
    ("ban", ("ban",)),
    ("unban", ("unban",)),
    ("kick", ("kick",)),
    ("mute", ("mute",)),
    ("unmute", ("unmute",)),
    ("warn", ("warn",)),
]
_ALIAS_LIST = sorted(
    ((alias.split(), name) for name, aliases in _ALIASES for alias in aliases),
    key=lambda item: -len(item[0]),
)

_OPEN_QUOTES = "\"“”«„‘'`"
_CLOSE_QUOTES = "\"”“»’'`"


def strip_quotes(text: str) -> str:
    """Bỏ cặp ngoặc kép bao quanh (", “ ”, « », ' ...) nếu có."""
    s = text.strip()
    if len(s) >= 2 and s[0] in _OPEN_QUOTES and s[-1] in _CLOSE_QUOTES:
        s = s[1:-1].strip()
    return s


def parse_owner_command(text: str) -> Optional[OwnerCmd]:
    """Nhận dạng lệnh của chủ bot trong tin nhắn DM. Không phải lệnh -> None."""
    t = (text or "").strip().replace("：", ":")
    if not t:
        return None
    has_bang = t.startswith("!")
    if has_bang:
        t = t[1:].lstrip()
    head, sep, body = t.partition(":")
    head_tokens = head.split()
    if not head_tokens:
        return None
    norm_tokens = [helpers.norm_key(tok) for tok in head_tokens]
    for alias_tokens, name in _ALIAS_LIST:
        n = len(alias_tokens)
        if norm_tokens[:n] == alias_tokens:
            has_colon = bool(sep)
            # Không có '!' thì chỉ chấp nhận "thông báo: ..." (có dấu ':')
            if not has_bang and not (name == "announce" and has_colon):
                return None
            return OwnerCmd(
                name=name,
                args=" ".join(head_tokens[n:]),
                body=body.strip(),
                has_colon=has_colon,
                has_bang=has_bang,
            )
    return None


def split_title(text: str):
    """'Tiêu đề | nội dung' -> (tiêu đề, nội dung). Không có tiêu đề -> (None, text)."""
    if "|" in text:
        left, right = text.split("|", 1)
        if left.strip() and right.strip() and "\n" not in left.strip() and len(left.strip()) <= 100:
            return left.strip(), right.strip()
    return None, text


_ID_OR_MENTION = re.compile(r"^(?:<@!?\d+>|\d{15,21})$")


def split_target(cmd: OwnerCmd):
    """Tách (người cần xử lý, phần còn lại) cho !ban/!kick/!mute/!warn...
    Hỗ trợ `!ban 123456789 spam` và `!ban Nguyễn Văn A: spam` (tên có khoảng trắng thì dùng dấu ':')."""
    tokens = cmd.args.split()
    if not tokens:
        return "", cmd.body.strip()
    first = tokens[0]
    if _ID_OR_MENTION.match(first):
        rest = " ".join(tokens[1:])
        if cmd.has_colon and cmd.body.strip():
            rest = f"{rest}: {cmd.body.strip()}" if rest else cmd.body.strip()
        return first, rest.strip()
    if cmd.has_colon:
        return cmd.args.strip(), cmd.body.strip()
    return first, " ".join(tokens[1:])


def parse_minutes(rest: str, default: int = 10):
    """'30 spam link' -> (30, 'spam link'); '1h flood' -> (60, 'flood'); không có số -> (default, rest)."""
    tokens = rest.split()
    if tokens:
        tok = tokens[0]
        if tok.isdigit():
            return int(tok), " ".join(tokens[1:])
        secs = helpers.parse_duration(tok)
        if secs:
            return max(1, secs // 60), " ".join(tokens[1:])
    return default, rest


def _zip_file(src: str, dest: str):
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.write(src, arcname=os.path.basename(src))


HELP_TEXT = (
    "👑 **Lệnh của chủ bot (nhắn riêng cho mình)**\n\n"
    "📢 `thông báo: \"nội dung\"` → đăng vào kênh thông-báo (không cần `!`)\n"
    "• `thông báo: Tiêu đề | nội dung` — có tiêu đề riêng\n"
    "• `thông báo ping everyone: \"...\"` (hoặc `ping here` / `ping <tên role>`)\n"
    "• Đính kèm ảnh vào tin nhắn → ảnh hiện trong thông báo\n"
    "• `!thuhoi` — xóa thông báo vừa đăng\n\n"
    "💬 `!gui <kênh>: nội dung` — bot nói trong kênh\n"
    "✉️ `!nhan <tên/ID>: nội dung` — bot nhắn riêng thành viên\n"
    "🌐 `!server` xem danh sách · `!server 2` (hoặc tên) chọn server điều khiển\n\n"
    "🔨 `!ban <ID/tên> [lý do]` · `!unban <ID>` · `!kick <ID/tên> [lý do]`\n"
    "🔇 `!mute <ID/tên> [phút|1h] [lý do]` · `!unmute <ID/tên>` · `!warn <ID/tên> [lý do]`\n"
    "   (tên có khoảng trắng: `!ban Nguyễn Văn A: lý do`)\n\n"
    "🎭 `!trangthai: nội dung` — hiện \"Đang xem ...\" (thêm loại: `!trangthai xem|choi|nghe|thi: nội dung`)\n"
    "💭 `!suynghi: nội dung` — dòng suy nghĩ (custom status) · `!trangthai: mặc định` để reset\n"
    "🟢 `!hoatdong online|vang|ban` — chấm trạng thái (online / vắng mặt / đừng làm phiền)\n"
    "📝 `!bio: nội dung` — đổi phần Giới thiệu (About me) của bot, tối đa 400 ký tự\n"
    "🏷️ `!doiten: tên mới` · 🖼️ `!avatar` kèm 1 ảnh — đổi tên / ảnh đại diện\n"
    "📊 `!thongke` · 🔄 `!dongbo` (đồng bộ lệnh /)\n"
    "🌐 `!server` xem tất cả server · `!roi <ID>` rời server · `!lenhdung` lệnh dùng nhiều\n"
    "🚫 `!cam nguoi|server <ID> lý do` · `!bocam nguoi|server <ID>` · `!cam` xem danh sách chặn\n"
    "🛠️ `!mahotro` xem mã mời server hỗ trợ (`!mahotro moi` để tạo lại)\n"
    "🤖 `!kiemtraai` — thử các model Gemini, xem cái nào còn sống\n"
    "🤖 `!model` xem · `!model <tên>` đổi nóng · `!model mặc định` về như cũ\n"
    "💾 `!saoluu` — gửi file sao lưu dữ liệu · `!khoiphuc` + đính kèm file → khôi phục\n"
    "❓ `!lenh` — xem lại bảng này"
)


class OwnerDM(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._notified_new_db = False

    # ------------------------------------------------------------ vòng đời
    async def cog_load(self):
        if config.BACKUP_INTERVAL_HOURS > 0:
            self.auto_backup.change_interval(hours=config.BACKUP_INTERVAL_HOURS)
            self.auto_backup.start()

    def cog_unload(self):
        self.auto_backup.cancel()

    @commands.Cog.listener()
    async def on_ready(self):
        if self._notified_new_db:
            return
        self._notified_new_db = True
        if getattr(self.bot, "db_was_new", False):
            await self._notify_owners(
                "🆕 Mình vừa khởi động với **cơ sở dữ liệu trống** (lần chạy đầu tiên, hoặc vừa deploy bản mới nên ổ đĩa bị xóa).\n"
                "Nếu bạn còn file sao lưu gần nhất, hãy gửi lại cho mình kèm lệnh `!khoiphuc` để lấy lại dữ liệu."
            )

    def is_owner_command(self, message: discord.Message) -> bool:
        """Cog AI dùng hàm này để biết tin DM nào là lệnh (không trả lời bằng AI)."""
        return (
            message.guild is None
            and helpers.is_owner(message.author.id)
            and parse_owner_command(message.content) is not None
        )

    async def _notify_owners(self, text: str, **kwargs):
        for uid in config.OWNER_IDS:
            try:
                user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
                await user.send(text, **kwargs)
            except (discord.Forbidden, discord.HTTPException, discord.NotFound) as e:
                print(f"[OWNER] Không DM được cho {uid}: {e}")

    # ------------------------------------------------------------ nhận tin DM
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or message.guild is not None:
            return
        if not helpers.is_owner(message.author.id):
            return
        cmd = parse_owner_command(message.content)
        if cmd is None:
            return
        handler = getattr(self, f"cmd_{cmd.name}", None)
        if handler is None:
            return
        try:
            async with message.channel.typing():
                await handler(message, cmd)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            await self._say(message, f"⚠️ Lỗi khi chạy lệnh: `{type(e).__name__}: {str(e)[:300]}`")

    # ------------------------------------------------------------ tiện ích
    async def _say(self, message: discord.Message, text: str, **kwargs):
        chunks = helpers.chunk_text(text)
        for i, chunk in enumerate(chunks):
            await message.channel.send(chunk, **(kwargs if i == len(chunks) - 1 else {}))

    def _sorted_guilds(self) -> list:
        return sorted(self.bot.guilds, key=lambda g: g.name.lower())

    async def _get_guild(self, message: discord.Message) -> Optional[discord.Guild]:
        guilds = self._sorted_guilds()
        if not guilds:
            await self._say(message, "Mình chưa ở server nào cả 😅")
            return None
        if len(guilds) == 1:
            return guilds[0]
        raw = await db.get_kv(0, f"owner_guild:{message.author.id}")
        if raw and raw.isdigit():
            guild = self.bot.get_guild(int(raw))
            if guild is not None:
                return guild
        await self._say(message, "Mình đang ở nhiều server, bạn chọn 1 server trước nhé:\n" + self._guild_list(guilds, None)
                        + "\nGõ `!server <số>` (hoặc tên).")
        return None

    def _guild_list(self, guilds: list, current_id: Optional[int]) -> str:
        lines = []
        for i, g in enumerate(guilds, 1):
            mark = " ◀ đang chọn" if g.id == current_id else ""
            lines.append(f"`{i}.` **{g.name}** — {g.member_count} thành viên{mark}")
        return "\n".join(lines)

    async def _pick_member(self, guild: discord.Guild, query: str):
        """Trả về (member|None, user_id|None, lỗi|None)."""
        uid = helpers.parse_user_id(query)
        if uid is not None:
            member = guild.get_member(uid)
            if member is None:
                try:
                    member = await guild.fetch_member(uid)
                except (discord.NotFound, discord.HTTPException):
                    member = None
            return member, uid, None
        matches = helpers.find_members(guild, query)
        if not matches:
            return None, None, f"Không tìm thấy thành viên **{query}** trong {guild.name}."
        if len(matches) > 1:
            names = "\n".join(f"• {m.display_name} (`{m.id}`)" for m in matches)
            return None, None, f"Có nhiều người khớp **{query}**, hãy dùng ID:\n{names}"
        return matches[0], matches[0].id, None

    async def _modlog(self, guild: discord.Guild, title: str, color: discord.Color, target: str, reason: str, extra: str = ""):
        mod = self.bot.get_cog("Moderation")
        if mod is None:
            return
        embed = discord.Embed(title=title, color=color, timestamp=discord.utils.utcnow())
        embed.add_field(name="Đối tượng", value=target, inline=True)
        embed.add_field(name="Bởi", value="Chủ bot (qua DM)", inline=True)
        if extra:
            embed.add_field(name="Chi tiết", value=extra, inline=True)
        embed.add_field(name="Lý do", value=reason[:1000], inline=False)
        await mod.log(guild, embed)

    # ------------------------------------------------------------ !lenh / !thongke / !dongbo
    async def cmd_help(self, message, cmd):
        await self._say(message, HELP_TEXT)

    async def cmd_stats(self, message, cmd):
        counts = await db.table_counts()
        guilds = self.bot.guilds
        members = sum(g.member_count or 0 for g in guilds)
        embed = discord.Embed(title="📊 Thống kê bot", color=discord.Color.blurple())
        embed.add_field(name="Server", value=str(len(guilds)), inline=True)
        embed.add_field(name="Thành viên", value=f"~{members}", inline=True)
        embed.add_field(name="Độ trễ", value=f"{round(self.bot.latency * 1000)}ms", inline=True)
        embed.add_field(name="Chạy được", value=helpers.fmt_duration(time.time() - self.bot.start_time), inline=True)
        embed.add_field(name="Model AI", value=ai_client.get_override() or config.GEMINI_MODEL, inline=True)
        embed.add_field(name="Phiên bản", value=config.BOT_VERSION, inline=True)
        embed.add_field(name="Dung lượng DB", value=f"{db.db_size_bytes() / 1024:.0f} KB", inline=True)
        if counts:
            embed.add_field(
                name="Số dòng dữ liệu",
                value="\n".join(f"`{k}`: {v}" for k, v in counts.items())[:1000],
                inline=False,
            )
        await message.channel.send(embed=embed)

    # ------------------------------------------------------------ Gemini
    async def cmd_aitest(self, message, cmd):
        await self._say(message, "🔎 Đang thử các model Gemini, đợi mình chút...")
        names = []
        for m in [ai_client.get_override(), config.GEMINI_MODEL, *config.GEMINI_FALLBACK_MODELS, *ai_client.list_models()]:
            if m and m not in names:
                names.append(m)
        lines = []
        for name in names[:8]:
            ok, info = await ai_client.probe(name)
            lines.append(f"{'🟢' if ok else '🔴'} `{name}` — {info}")
        st = ai_client.status()
        lines.append("")
        lines.append(f"Đang dùng: **{st['override'] or st['config_model']}**" + (" (do bạn chọn bằng !model)" if st["override"] else ""))
        if st["last_error"]:
            lines.append(f"Lỗi gần nhất: `{st['last_error'][:200]}`")
        lines.append("Đổi model: `!model <tên>` (chọn 1 cái 🟢 ở trên)")
        await self._say(message, "\n".join(lines))

    async def cmd_model(self, message, cmd):
        arg = strip_quotes(cmd.body or cmd.args).strip()
        if not arg:
            st = ai_client.status()
            now = st["override"] or st["config_model"]
            await self._say(message, (
                f"🤖 Model đang dùng: **{now}**" + (" (bạn đã chọn)" if st["override"] else " (mặc định từ cấu hình)") + "\n"
                f"Dự phòng: {', '.join(f'`{m}`' for m in config.GEMINI_FALLBACK_MODELS) or '—'}\n"
                "Đổi: `!model gemini-3.8-flash` · Về mặc định: `!model mặc định` · Kiểm tra: `!kiemtraai`"))
            return
        if helpers.norm_key(arg) in ("mac dinh", "reset", "default"):
            await db.delete_kv(0, "gemini_model")
            ai_client.set_override(None)
            await self._say(message, f"✅ Về model mặc định: **{config.GEMINI_MODEL}**")
            return
        name = arg.replace("models/", "").split()[0]
        ok, info = await ai_client.probe(name)
        if not ok:
            await self._say(message, f"❌ Model `{name}` không dùng được ({info}). Chạy `!kiemtraai` để xem model nào còn sống.")
            return
        await db.set_kv(0, "gemini_model", name)
        ai_client.set_override(name)
        await self._say(message, f"✅ Đã đổi sang **{name}** (thử gọi thành công). Lưu trong DB nên restart vẫn giữ.")

    # ------------------------------------------------------------ bot công khai: chặn, rời server, mã hỗ trợ
    @staticmethod
    def _kind_and_id(tokens):
        if len(tokens) < 2:
            return None, None, ""
        kind = {"nguoi": "user", "user": "user", "u": "user", "server": "guild", "sv": "guild", "guild": "guild", "s": "guild"}.get(helpers.norm_key(tokens[0]))
        target = helpers.parse_user_id(tokens[1]) if kind else None
        return kind, target, " ".join(tokens[2:])

    async def cmd_blacklist(self, message, cmd):
        pub = self.bot.get_cog("Public")
        tokens = (cmd.args + " " + cmd.body).split()
        if pub is None:
            await self._say(message, "Chưa nạp được module Public.")
            return
        if not tokens or helpers.norm_key(tokens[0]) in ("ds", "list", "danh sach"):
            bl = pub.block_list()
            lines = [f"👤 `{i}` — {r}" for i, r in bl["users"].items()] + [f"🏠 `{i}` — {r}" for i, r in bl["guilds"].items()]
            await self._say(message, "🚫 **Danh sách chặn:**\n" + ("\n".join(lines) if lines else "(trống)")
                            + "\n\nChặn: `!cam nguoi <ID> lý do` · `!cam server <ID> lý do` · Gỡ: `!bocam nguoi|server <ID>`")
            return
        kind, target, reason = self._kind_and_id(tokens)
        if not target:
            await self._say(message, "Cú pháp: `!cam nguoi <ID> lý do` hoặc `!cam server <ID> lý do`")
            return
        if kind == "user" and helpers.is_owner(target):
            await self._say(message, "Không thể chặn chủ bot 😅")
            return
        await pub.block(kind, target, reason)
        extra = " Mình đã rời server đó." if kind == "guild" else ""
        await self._say(message, f"🚫 Đã chặn {'người dùng' if kind == 'user' else 'server'} `{target}`.{extra}")

    async def cmd_unblacklist(self, message, cmd):
        pub = self.bot.get_cog("Public")
        kind, target, _ = self._kind_and_id((cmd.args + " " + cmd.body).split())
        if pub is None or not target:
            await self._say(message, "Cú pháp: `!bocam nguoi <ID>` hoặc `!bocam server <ID>`")
            return
        ok = await pub.unblock(kind, target)
        await self._say(message, f"✅ Đã gỡ chặn `{target}`." if ok else f"`{target}` không có trong danh sách chặn.")

    async def cmd_leave(self, message, cmd):
        pub = self.bot.get_cog("Public")
        raw = (cmd.args + " " + cmd.body).strip()
        if pub is None or not raw.isdigit():
            await self._say(message, "Cú pháp: `!roi <ID server>` (xem ID bằng `!server`). Dữ liệu server vẫn giữ lại.")
            return
        name = await pub.leave_guild(int(raw))
        await self._say(message, f"👋 Đã rời server **{name}**." if name else "Mình không ở server có ID đó.")

    async def cmd_supportinvite(self, message, cmd):
        pub = self.bot.get_cog("Public")
        if pub is None:
            return
        force = helpers.norm_key(cmd.args + " " + cmd.body) in ("moi", "tao lai", "new")
        url = await pub.get_support_invite(force=force)
        if url:
            await self._say(message, f"🛠️ Mã mời server hỗ trợ{' (vừa tạo lại)' if force else ''}:\n{url}")
        else:
            await self._say(message, (f"❌ Chưa lấy được mã mời. Mình cần ở trong server hỗ trợ (ID `{config.SUPPORT_GUILD_ID}`) và có quyền **Create Invite**. "
                                      "Hãy mời mình vào đó rồi gõ `!mahotro moi`. Tạm thời có thể đặt biến `SUPPORT_INVITE_URL`."))

    async def cmd_usage(self, message, cmd):
        pub = self.bot.get_cog("Public")
        top = await pub.usage_top(15) if pub else []
        if not top:
            await self._say(message, "Chưa có thống kê lệnh nào.")
            return
        await self._say(message, "📈 **Lệnh dùng nhiều nhất:**\n" + "\n".join(f"`{i}.` /{n} — {c:,}" for i, (n, c) in enumerate(top, 1)))

    async def cmd_sync(self, message, cmd):
        synced = await self.bot.tree.sync()
        await self._say(message, f"🔄 Đã đồng bộ **{len(synced)}** lệnh slash.")

    # ------------------------------------------------------------ !server
    async def cmd_servers(self, message, cmd):
        guilds = self._sorted_guilds()
        if not guilds:
            await self._say(message, "Mình chưa ở server nào cả 😅")
            return
        saved = await db.get_kv(0, f"owner_guild:{message.author.id}")
        current = int(saved) if saved and saved.isdigit() else (guilds[0].id if len(guilds) == 1 else None)
        query = cmd.args.strip() or cmd.body.strip()
        if not query:
            more = f"\n…và **{len(guilds) - 25}** server nữa." if len(guilds) > 25 else ""
            await self._say(message, f"🌐 **Mình đang ở {len(guilds)} server:**\n" + self._guild_list(guilds[:25], current) + more
                            + "\nChọn bằng `!server <số>`, `!server <tên>` hoặc `!server <ID>`.")
            return
        chosen = None
        if query.isdigit() and 1 <= int(query) <= len(guilds):
            chosen = guilds[int(query) - 1]
        elif query.isdigit():
            chosen = self.bot.get_guild(int(query))
        else:
            key = helpers.norm_key(query)
            matches = [g for g in guilds if key in helpers.norm_key(g.name)]
            if len(matches) == 1:
                chosen = matches[0]
            elif len(matches) > 1:
                await self._say(message, "Nhiều server khớp tên này:\n" + self._guild_list(matches, None) + "\nDùng số thứ tự trong `!server`.")
                return
        if chosen is None:
            await self._say(message, f"Không tìm thấy server **{query}**.")
            return
        await db.set_kv(0, f"owner_guild:{message.author.id}", str(chosen.id))
        await self._say(message, f"✅ Từ giờ mình điều khiển server **{chosen.name}**.")

    # ------------------------------------------------------------ thông báo
    def _resolve_ping(self, guild: discord.Guild, target: str):
        t = helpers.norm_key(target.lstrip("@"))
        if t in ("everyone", "here"):
            return f"@{t}", discord.AllowedMentions(everyone=True), None
        for role in guild.roles:
            if not role.is_default() and helpers.norm_key(role.name) == t:
                return role.mention, discord.AllowedMentions(roles=[role]), None
        return None, None, f"Không tìm thấy role **{target}** trong {guild.name}."

    async def cmd_announce(self, message, cmd):
        text = strip_quotes(cmd.body)
        if not text and not message.attachments:
            await self._say(message, "Cú pháp: `thông báo: \"nội dung\"` (hoặc `thông báo: Tiêu đề | nội dung`).")
            return
        guild = await self._get_guild(message)
        if guild is None:
            return
        if len(text) > 4000:
            await self._say(message, f"Nội dung dài {len(text)} ký tự, tối đa 4000 thôi nhé.")
            return
        channel = await helpers.resolve_channel(guild, "announce")
        if channel is None:
            await self._say(
                message,
                f"Chưa tìm thấy kênh thông báo trong **{guild.name}**. Hãy đặt tên kênh là `thông-báo`, "
                "hoặc dùng `/setchannel` trong server để chỉ định.",
            )
            return

        content, allowed = None, discord.AllowedMentions.none()
        ping_match = re.match(r"(?i)ping\s+(.+)", cmd.args.strip())
        if ping_match:
            content, allowed, err = self._resolve_ping(guild, ping_match.group(1).strip())
            if err:
                await self._say(message, err)
                return

        title, body = split_title(text)
        embed = discord.Embed(
            title=title or "📢 Thông báo",
            description=body or None,
            color=discord.Color.blurple(),
            timestamp=discord.utils.utcnow(),
        )
        embed.set_footer(text="Ban quản trị")
        files = []
        image_set = False   # (embed.image luôn là object, không bao giờ None -> dùng cờ riêng)
        for att in message.attachments[:5]:
            if att.size > 8 * 1024 * 1024:
                continue
            f = await att.to_file()
            files.append(f)
            if not image_set and att.content_type and att.content_type.startswith("image/"):
                embed.set_image(url=f"attachment://{f.filename}")
                image_set = True
        kwargs = {"files": files} if files else {}
        try:
            sent = await channel.send(content=content, embed=embed, allowed_mentions=allowed, **kwargs)
        except discord.Forbidden:
            await self._say(message, f"Mình không có quyền gửi tin vào {channel.mention} (Send Messages / Embed Links).")
            return
        await db.set_kv(guild.id, "last_announce", f"{channel.id}:{sent.id}")
        where = f" (server **{guild.name}**)" if len(self.bot.guilds) > 1 else ""
        await self._say(message, f"✅ Đã đăng thông báo vào {channel.mention}{where}.\n{sent.jump_url}\nGõ `!thuhoi` nếu muốn xóa.")

    async def cmd_recall(self, message, cmd):
        guild = await self._get_guild(message)
        if guild is None:
            return
        raw = await db.get_kv(guild.id, "last_announce")
        if not raw or ":" not in raw:
            await self._say(message, "Mình không nhớ thông báo nào để thu hồi.")
            return
        cid, mid = raw.split(":", 1)
        channel = guild.get_channel(int(cid))
        try:
            msg = await channel.fetch_message(int(mid)) if channel else None
            if msg is None:
                raise discord.NotFound(None, "no channel")  # type: ignore[arg-type]
            await msg.delete()
            await db.delete_kv(guild.id, "last_announce")
            await self._say(message, "🗑️ Đã thu hồi thông báo vừa đăng.")
        except (discord.NotFound, discord.Forbidden):
            await db.delete_kv(guild.id, "last_announce")
            await self._say(message, "Không xóa được (thông báo đã bị xóa hoặc mình thiếu quyền).")

    # ------------------------------------------------------------ !gui / !nhan
    async def cmd_say(self, message, cmd):
        if not cmd.has_colon or not cmd.args.strip():
            await self._say(message, "Cú pháp: `!gui <tên kênh>: nội dung`")
            return
        guild = await self._get_guild(message)
        if guild is None:
            return
        found = helpers.find_text_channels(guild, cmd.args)
        if not found:
            await self._say(message, f"Không tìm thấy kênh **{cmd.args}** trong {guild.name}.")
            return
        if len(found) > 1:
            await self._say(message, "Nhiều kênh khớp: " + ", ".join(f"`#{c.name}`" for c in found[:8]) + ". Gõ rõ hơn nhé.")
            return
        channel = found[0]
        text = strip_quotes(cmd.body)
        files = [await a.to_file() for a in message.attachments[:5] if a.size <= 8 * 1024 * 1024]
        if not text and not files:
            await self._say(message, "Thiếu nội dung để gửi.")
            return
        try:
            sent = await channel.send(
                text or None,
                allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
                **({"files": files} if files else {}),
            )
        except discord.Forbidden:
            await self._say(message, f"Mình không có quyền gửi tin vào {channel.mention}.")
            return
        await self._say(message, f"✅ Đã gửi vào {channel.mention}.\n{sent.jump_url}")

    async def cmd_dm(self, message, cmd):
        if not cmd.has_colon or not cmd.args.strip():
            await self._say(message, "Cú pháp: `!nhan <tên hoặc ID>: nội dung`")
            return
        guild = await self._get_guild(message)
        if guild is None:
            return
        member, uid, err = await self._pick_member(guild, cmd.args)
        if err:
            await self._say(message, err)
            return
        text = strip_quotes(cmd.body)
        if not text:
            await self._say(message, "Thiếu nội dung để nhắn.")
            return
        try:
            user = member or await self.bot.fetch_user(uid)
            await user.send(f"📩 **Tin nhắn từ ban quản trị {guild.name}:**\n{text}\n"
                            f"*Bạn có thể trả lời ngay tại đây trong {config.DM_RELAY_SECONDS} giây, mình sẽ chuyển lại.*")
            mod = self.bot.get_cog("Moderation")
            if mod is not None:
                mod.set_relay(user.id, message.author.id, guild.name)
            await self._say(message, f"📨 Đã nhắn riêng cho **{getattr(user, 'display_name', user.name)}**.")
        except discord.Forbidden:
            await self._say(message, "Người này đã tắt DM nên mình không nhắn được.")
        except discord.NotFound:
            await self._say(message, "Không tìm thấy người dùng này.")

    # ------------------------------------------------------------ hồ sơ bot: trạng thái, suy nghĩ, bio, tên, avatar
    _TYPE_WORDS = {"xem": "watching", "watch": "watching", "choi": "playing", "play": "playing",
                   "nghe": "listening", "listen": "listening", "thi": "competing", "compete": "competing"}
    _STATUS_WORDS = {"online": "online", "on": "online", "vang": "idle", "idle": "idle", "treo": "idle",
                     "ban": "dnd", "dnd": "dnd", "khong lam phien": "dnd"}

    async def _save_presence(self, **changes) -> dict:
        data = helpers.load_presence(await db.get_kv(0, "presence"))
        data.update(changes)
        await db.set_kv(0, "presence", json.dumps(data, ensure_ascii=False))
        await self.bot.apply_presence()
        return data

    async def cmd_status(self, message, cmd):
        raw = (cmd.args + (" " + cmd.body if cmd.body else "")).strip() if not cmd.has_colon else cmd.body
        ptype = "watching"
        if cmd.has_colon and cmd.args.strip():              # !trangthai nghe: nội dung
            word = helpers.norm_key(cmd.args)
            if word not in self._TYPE_WORDS:
                await self._say(message, "Loại hợp lệ: `xem`, `choi`, `nghe`, `thi`. Ví dụ: `!trangthai nghe: nhạc lofi`")
                return
            ptype = self._TYPE_WORDS[word]
        text = strip_quotes(raw)
        if not text:
            d = helpers.load_presence(await db.get_kv(0, "presence"))
            await self._say(message, (
                f"Trạng thái hiện tại: **{helpers.PRESENCE_TYPES[d['type']][0]}** {d['text']} · chấm: `{d['status']}`\n"
                "Đổi: `!trangthai: nội dung` · `!suynghi: nội dung` · `!hoatdong online|vang|ban` · Reset: `!trangthai: mặc định`"))
            return
        if helpers.norm_key(text) in ("mac dinh", "reset", "default"):
            await db.delete_kv(0, "presence")
            await self.bot.apply_presence()
            await self._say(message, "✅ Đã về trạng thái mặc định.")
            return
        d = await self._save_presence(type=ptype, text=text[:128])
        await self._say(message, f"✅ Trạng thái mới: *{helpers.PRESENCE_TYPES[d['type']][0]} {d['text']}*")

    async def cmd_thought(self, message, cmd):
        text = strip_quotes(cmd.body or cmd.args)
        if not text:
            await self._say(message, "Cú pháp: `!suynghi: nội dung` (ví dụ `!suynghi: đang nghĩ xem tối nay ăn gì 🍜`)")
            return
        d = await self._save_presence(type="custom", text=text[:128])
        await self._say(message, f"💭 Đã đặt suy nghĩ: *{d['text']}*\n(Discord có thể không hiện custom status của bot ở mọi nơi; nếu không thấy, dùng `!trangthai: ...`.)")

    async def cmd_online(self, message, cmd):
        word = helpers.norm_key(strip_quotes(cmd.body or cmd.args))
        if word not in self._STATUS_WORDS:
            await self._say(message, "Cú pháp: `!hoatdong online` · `!hoatdong vang` · `!hoatdong ban`")
            return
        d = await self._save_presence(status=self._STATUS_WORDS[word])
        label = {"online": "🟢 Online", "idle": "🌙 Vắng mặt", "dnd": "⛔ Đừng làm phiền"}[d["status"]]
        await self._say(message, f"✅ Đã đặt: {label}")

    async def cmd_bio(self, message, cmd):
        text = strip_quotes(cmd.body or cmd.args)
        if not text:
            try:
                info = await self.bot.application_info()
                await self._say(message, f"📝 Giới thiệu hiện tại:\n>>> {info.description or '(trống)'}\n\nĐổi: `!bio: nội dung` (tối đa 400 ký tự)")
            except discord.HTTPException:
                await self._say(message, "Cú pháp: `!bio: nội dung` (tối đa 400 ký tự)")
            return
        if len(text) > 400:
            await self._say(message, f"❌ Bio dài {len(text)} ký tự, Discord chỉ cho tối đa 400. Rút gọn giúp mình nhé.")
            return
        try:
            await self.bot.http.request(discord.http.Route("PATCH", "/applications/@me"), json={"description": text})
        except discord.HTTPException as e:
            await self._say(message, f"❌ Discord từ chối đổi bio (mã {e.status}). Bạn có thể đổi thủ công ở Developer Portal → General Information → Description.")
            return
        await self._say(message, "✅ Đã đổi phần Giới thiệu (About me) của bot. Discord có thể mất vài phút để hiện trên hồ sơ.")

    async def cmd_rename(self, message, cmd):
        name = strip_quotes(cmd.body or cmd.args)
        if not (2 <= len(name) <= 32):
            await self._say(message, "Cú pháp: `!doiten: tên mới` (2-32 ký tự). Discord giới hạn đổi tên bot ~2 lần/giờ.")
            return
        try:
            await self.bot.user.edit(username=name)
        except discord.HTTPException as e:
            await self._say(message, f"❌ Không đổi được tên (mã {e.status}). Có thể bạn đã đổi quá nhiều lần, thử lại sau 1 giờ.")
            return
        await self._say(message, f"✅ Đã đổi tên bot thành **{name}**.")

    async def cmd_avatar(self, message, cmd):
        imgs = [a for a in message.attachments if (a.content_type or "").startswith("image/")]
        if not imgs:
            await self._say(message, "Gửi kèm **1 ảnh** (PNG/JPG/GIF) cùng dòng `!avatar` nhé.")
            return
        if imgs[0].size > 8 * 1024 * 1024:
            await self._say(message, "❌ Ảnh quá lớn (tối đa 8MB).")
            return
        try:
            await self.bot.user.edit(avatar=await imgs[0].read())
        except discord.HTTPException as e:
            await self._say(message, f"❌ Không đổi được ảnh (mã {e.status}). Có thể đã đổi quá nhiều lần, thử lại sau.")
            return
        await self._say(message, "✅ Đã đổi ảnh đại diện của bot.")

    # ------------------------------------------------------------ xử lý thành viên
    async def cmd_warn(self, message, cmd):
        guild = await self._get_guild(message)
        if guild is None:
            return
        query, reason = split_target(cmd)
        if not query:
            await self._say(message, "Cú pháp: `!warn <tên/ID> [lý do]`")
            return
        member, _uid, err = await self._pick_member(guild, query)
        if err or member is None:
            await self._say(message, err or "Người này không ở trong server.")
            return
        mod = self.bot.get_cog("Moderation")
        if mod is None:
            await self._say(message, "Cog Moderation chưa chạy.")
            return
        reason = reason or "Không rõ"
        count = await mod.issue_warn(guild, member, reason, "Chủ bot (qua DM)")
        await self._say(message, f"⚠️ Đã cảnh cáo **{member.display_name}** ({count} cảnh cáo). Lý do: {reason}")

    async def cmd_kick(self, message, cmd):
        guild = await self._get_guild(message)
        if guild is None:
            return
        query, reason = split_target(cmd)
        if not query:
            await self._say(message, "Cú pháp: `!kick <tên/ID> [lý do]`")
            return
        member, _uid, err = await self._pick_member(guild, query)
        if err or member is None:
            await self._say(message, err or "Người này không ở trong server.")
            return
        block = helpers.target_block_reason(guild, None, member)
        if block:
            await self._say(message, f"🚫 {block}")
            return
        reason = reason or "Không rõ"
        try:
            await member.send(f"👢 Bạn đã bị đuổi khỏi server **{guild.name}**. Lý do: *{reason}*")
        except (discord.Forbidden, discord.HTTPException):
            pass
        try:
            await member.kick(reason=f"[Chủ bot] {reason}")
        except discord.Forbidden:
            await self._say(message, "Mình không đủ quyền kick người này.")
            return
        await self._modlog(guild, "👢 Kick", discord.Color.orange(), f"{member} (`{member.id}`)", reason)
        await self._say(message, f"👢 Đã kick **{member.display_name}**. Lý do: {reason}")

    async def cmd_ban(self, message, cmd):
        guild = await self._get_guild(message)
        if guild is None:
            return
        query, reason = split_target(cmd)
        if not query:
            await self._say(message, "Cú pháp: `!ban <tên/ID> [lý do]` (ID cho phép ban cả người đã rời server)")
            return
        member, uid, err = await self._pick_member(guild, query)
        if err:
            await self._say(message, err)
            return
        if member is not None:
            block = helpers.target_block_reason(guild, None, member)
            if block:
                await self._say(message, f"🚫 {block}")
                return
        reason = reason or "Không rõ"
        if member is not None:
            try:
                await member.send(f"🔨 Bạn đã bị cấm khỏi server **{guild.name}**. Lý do: *{reason}*")
            except (discord.Forbidden, discord.HTTPException):
                pass
        try:
            await guild.ban(discord.Object(id=uid), reason=f"[Chủ bot] {reason}", delete_message_seconds=0)
        except discord.Forbidden:
            await self._say(message, "Mình không đủ quyền ban người này.")
            return
        label = f"{member} (`{uid}`)" if member else f"ID `{uid}`"
        await self._modlog(guild, "🔨 Ban", discord.Color.red(), label, reason)
        await self._say(message, f"🔨 Đã ban {label}. Lý do: {reason}")

    async def cmd_unban(self, message, cmd):
        guild = await self._get_guild(message)
        if guild is None:
            return
        query, reason = split_target(cmd)
        uid = helpers.parse_user_id(query) if query else None
        if uid is None:
            await self._say(message, "Cú pháp: `!unban <ID người dùng>`")
            return
        try:
            await guild.unban(discord.Object(id=uid), reason=f"[Chủ bot] {reason or 'Gỡ cấm'}")
        except discord.NotFound:
            await self._say(message, "Người này không có trong danh sách cấm.")
            return
        except discord.Forbidden:
            await self._say(message, "Mình không đủ quyền gỡ cấm.")
            return
        await self._modlog(guild, "🔓 Gỡ cấm", discord.Color.green(), f"ID `{uid}`", reason or "Gỡ cấm")
        await self._say(message, f"🔓 Đã gỡ cấm ID `{uid}`.")

    async def cmd_mute(self, message, cmd):
        guild = await self._get_guild(message)
        if guild is None:
            return
        query, rest = split_target(cmd)
        if not query:
            await self._say(message, "Cú pháp: `!mute <tên/ID> [phút] [lý do]`")
            return
        member, _uid, err = await self._pick_member(guild, query)
        if err or member is None:
            await self._say(message, err or "Người này không ở trong server.")
            return
        block = helpers.target_block_reason(guild, None, member)
        if block:
            await self._say(message, f"🚫 {block}")
            return
        minutes, reason = parse_minutes(rest)
        if not 1 <= minutes <= 40320:
            await self._say(message, "Thời gian mute hợp lệ: 1 phút đến 28 ngày (40320 phút).")
            return
        reason = reason or "Không rõ"
        try:
            await member.timeout(datetime.timedelta(minutes=minutes), reason=f"[Chủ bot] {reason}")
        except discord.Forbidden:
            await self._say(message, "Mình không đủ quyền mute người này.")
            return
        await self._modlog(guild, "🔇 Mute", discord.Color.dark_orange(), f"{member} (`{member.id}`)", reason,
                           extra=helpers.fmt_duration(minutes * 60))
        await self._say(message, f"🔇 Đã mute **{member.display_name}** {helpers.fmt_duration(minutes * 60)}. Lý do: {reason}")

    async def cmd_unmute(self, message, cmd):
        guild = await self._get_guild(message)
        if guild is None:
            return
        query, _rest = split_target(cmd)
        if not query:
            await self._say(message, "Cú pháp: `!unmute <tên/ID>`")
            return
        member, _uid, err = await self._pick_member(guild, query)
        if err or member is None:
            await self._say(message, err or "Người này không ở trong server.")
            return
        try:
            await member.timeout(None, reason="[Chủ bot] Mở mute")
        except discord.Forbidden:
            await self._say(message, "Mình không đủ quyền.")
            return
        await self._modlog(guild, "🔊 Unmute", discord.Color.green(), f"{member} (`{member.id}`)", "Mở mute")
        await self._say(message, f"🔊 Đã mở mute cho **{member.display_name}**.")

    # ------------------------------------------------------------ sao lưu / khôi phục
    async def _build_backup(self):
        """Tạo file sao lưu .zip. Trả về (đường_dẫn_zip|None, thư_mục_tạm, mô_tả)."""
        tmpdir = tempfile.mkdtemp(prefix="botbackup_")
        stamp = time.strftime("%Y%m%d_%H%M%S")
        raw_path = os.path.join(tmpdir, f"bot_data_{stamp}.db")
        zip_path = raw_path + ".zip"
        await db.make_backup(raw_path)
        await asyncio.to_thread(_zip_file, raw_path, zip_path)
        size = os.path.getsize(zip_path)
        if size > config.BACKUP_MAX_BYTES:
            return None, tmpdir, f"File sao lưu {size / 1024 / 1024:.1f}MB, quá giới hạn gửi của Discord."
        counts = await db.table_counts()
        summary = f"{size / 1024:.0f} KB · {counts.get('chat_history', 0)} tin chat · {counts.get('warns', 0)} cảnh cáo · {counts.get('levels', 0)} người có XP"
        return zip_path, tmpdir, summary

    async def cmd_backup(self, message, cmd):
        path, tmpdir, summary = await self._build_backup()
        try:
            if path is None:
                await self._say(message, f"⚠️ {summary}")
                return
            await message.channel.send(
                f"💾 **Sao lưu dữ liệu** ({summary})\nGiữ file này cẩn thận. Khi cần lấy lại: gửi lại file kèm lệnh `!khoiphuc`.",
                file=discord.File(path),
            )
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    @tasks.loop(hours=24)
    async def auto_backup(self):
        if self.auto_backup.current_loop == 0:
            return  # lần chạy đầu ngay khi khởi động -> bỏ qua, DB có thể vừa trống
        path, tmpdir, summary = await self._build_backup()
        try:
            if path is None:
                await self._notify_owners(f"⚠️ Sao lưu tự động thất bại: {summary}")
                return
            for uid in config.OWNER_IDS:
                try:
                    user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
                    await user.send(
                        f"💾 **Sao lưu tự động** ({summary})\nNếu bot mất dữ liệu sau khi deploy, gửi file này kèm `!khoiphuc`.",
                        file=discord.File(path),
                    )
                except (discord.Forbidden, discord.HTTPException, discord.NotFound) as e:
                    print(f"[BACKUP] Không gửi được cho {uid}: {e}")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    @auto_backup.before_loop
    async def _before_backup(self):
        await self.bot.wait_until_ready()

    async def cmd_restore(self, message, cmd):
        att = next((a for a in message.attachments if a.filename.lower().endswith((".zip", ".db", ".sqlite"))), None)
        if att is None:
            await self._say(message, "Gửi file sao lưu (`.zip` hoặc `.db`) **kèm** tin nhắn `!khoiphuc`.")
            return
        if att.size > 25 * 1024 * 1024:
            await self._say(message, "File quá lớn (tối đa 25MB).")
            return
        raw = await att.read()
        tmpdir = tempfile.mkdtemp(prefix="botrestore_")
        try:
            if att.filename.lower().endswith(".zip"):
                try:
                    with zipfile.ZipFile(io.BytesIO(raw)) as z:
                        names = [n for n in z.namelist() if n.lower().endswith((".db", ".sqlite")) and not n.endswith("/")]
                        if not names:
                            await self._say(message, "Trong file zip không có file `.db` nào.")
                            return
                        info = z.getinfo(names[0])
                        if info.file_size > 100 * 1024 * 1024:
                            await self._say(message, "File dữ liệu trong zip quá lớn.")
                            return
                        data = z.read(names[0])
                except zipfile.BadZipFile:
                    await self._say(message, "File zip bị hỏng.")
                    return
            else:
                data = raw
            path = os.path.join(tmpdir, "restore.db")
            with open(path, "wb") as f:
                f.write(data)
            ok, why = await db.validate_backup(path)
            if not ok:
                await self._say(message, f"❌ File không hợp lệ: {why}")
                return
            safety = await db.restore_backup(path)
            self.bot.dispatch("db_restored")  # các cog nạp lại cache từ DB
            counts = await db.table_counts()
            note = "\n(Dữ liệu cũ được giữ ở file `.bak` cạnh file DB.)" if safety else ""
            await self._say(
                message,
                f"✅ **Đã khôi phục dữ liệu!** {counts.get('chat_history', 0)} tin chat · {counts.get('warns', 0)} cảnh cáo · "
                f"{counts.get('levels', 0)} người có XP · {counts.get('channel_config', 0)} cấu hình kênh.{note}",
            )
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(OwnerDM(bot))

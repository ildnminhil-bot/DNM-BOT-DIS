"""
Hàm dùng chung cho nhiều cog: bỏ dấu tiếng Việt, tìm kênh/thành viên, kiểm tra
quyền + phân cấp role, đọc khoảng thời gian, chia tin nhắn dài...
"""
import re
import time
import unicodedata
from typing import Optional

import discord

import config
import db


# ---------------------------------------------------------------- Chuỗi
def strip_accents(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    norm = unicodedata.normalize("NFD", text)
    return "".join(c for c in norm if unicodedata.category(c) != "Mn")


def norm_key(text: str) -> str:
    """Chữ thường, bỏ dấu, gom khoảng trắng - dùng để so khớp tên/lệnh không phân biệt dấu."""
    return re.sub(r"\s+", " ", strip_accents(text).lower()).strip()


def chunk_text(text: str, limit: int = config.MAX_DISCORD_MSG) -> list:
    """Chia văn bản dài thành nhiều đoạn <= limit ký tự, ưu tiên cắt ở xuống dòng / khoảng trắng."""
    if len(text) <= limit:
        return [text]
    chunks = []
    rest = text
    while len(rest) > limit:
        cut = rest.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = rest.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(rest[:cut])
        rest = rest[cut:].lstrip("\n")
    if rest:
        chunks.append(rest)
    return chunks


# ---------------------------------------------------------------- Thời gian
_DUR_FULL = re.compile(r"(?:\d+(?:[.,]\d+)?[smhdwp])+")
_DUR_PART = re.compile(r"(\d+(?:[.,]\d+)?)([smhdwp])")
_DUR_MULT = {"s": 1, "m": 60, "p": 60, "h": 3600, "d": 86400, "w": 604800}


def parse_duration(text: str) -> Optional[int]:
    """'10m' -> 600, '2h' -> 7200, '1h30m' -> 5400, '30s' -> 30, '1d' -> 86400. Sai định dạng -> None.
    Đơn vị: s=giây, m/p=phút, h=giờ, d=ngày, w=tuần."""
    t = (text or "").strip().lower().replace(" ", "")
    if not t or not _DUR_FULL.fullmatch(t):
        return None
    total = 0.0
    for num, unit in _DUR_PART.findall(t):
        total += float(num.replace(",", ".")) * _DUR_MULT[unit]
    return int(total)


def fmt_duration(seconds: int) -> str:
    seconds = int(seconds)
    parts = []
    for name, size in (("ngày", 86400), ("giờ", 3600), ("phút", 60), ("giây", 1)):
        value, seconds = divmod(seconds, size)
        if value:
            parts.append(f"{value} {name}")
    return " ".join(parts) or "0 giây"


# ---------------------------------------------------------------- Quyền
def is_owner(user_id: int) -> bool:
    return user_id in config.OWNER_IDS


def has_perm(user, perm: str) -> bool:
    """Chủ bot, hoặc thành viên có quyền `perm` (admin được tính là có mọi quyền)."""
    if is_owner(user.id):
        return True
    perms = getattr(user, "guild_permissions", None)
    return bool(perms and (perms.administrator or getattr(perms, perm, False)))


DANGEROUS_PERMS = (
    "administrator", "manage_guild", "manage_roles", "manage_channels", "manage_messages",
    "kick_members", "ban_members", "moderate_members", "mention_everyone", "manage_webhooks",
    "manage_nicknames", "manage_expressions",
)


def role_is_dangerous(role: discord.Role) -> bool:
    """Role có quyền quản trị -> KHÔNG được cho người dùng tự nhận / làm phần thưởng level."""
    perms = role.permissions
    return any(getattr(perms, p, False) for p in DANGEROUS_PERMS)


def role_block_reason(guild: discord.Guild, actor, role: discord.Role) -> Optional[str]:
    """Lý do `actor` không được giao/thu role này (None = ổn). Bot phải đứng cao hơn role."""
    if role.is_default():
        return "Không thể thao tác với role @everyone."
    if role.managed:
        return "Role này do bot/tích hợp quản lý, không gán thủ công được."
    me = guild.me
    if me is not None and role >= me.top_role:
        return "Role này cao hơn hoặc bằng role của mình, mình không gán được. Kéo role bot lên cao hơn nhé."
    if actor is not None and not is_owner(actor.id) and actor.id != guild.owner_id and role >= actor.top_role:
        return "Role này cao hơn hoặc bằng role cao nhất của bạn."
    return None


def target_block_reason(guild: discord.Guild, actor, target: discord.Member) -> Optional[str]:
    """Lý do `actor` không được xử lý `target` (kick/ban/mute...). None = được phép.
    Chặn việc mod thấp tận dụng quyền của bot để xử người cao hơn mình."""
    me = guild.me
    if actor is not None and target.id == actor.id:
        return "Không thể tự thao tác lên chính mình 😅"
    if me is not None and target.id == me.id:
        return "Đừng đụng tới mình nha 😤"
    if target.id == guild.owner_id:
        return "Không thể thao tác lên chủ server."
    if actor is not None and not is_owner(actor.id) and actor.id != guild.owner_id and target.top_role >= actor.top_role:
        return "Người này có role cao hơn hoặc bằng bạn."
    if me is not None and target.top_role >= me.top_role:
        return "Role của người này cao hơn hoặc bằng role của mình. Kéo role bot lên cao hơn nhé."
    return None


# ---------------------------------------------------------------- Tìm kênh / thành viên
_channel_cache: dict = {}   # (guild_id, key) -> (channel_id, hết hạn)
_CACHE_TTL = 60.0


def invalidate_channel_cache(guild_id: Optional[int] = None, key: Optional[str] = None):
    for k in list(_channel_cache):
        if (guild_id is None or k[0] == guild_id) and (key is None or k[1] == key):
            _channel_cache.pop(k, None)


async def resolve_channel(guild: discord.Guild, key: str) -> Optional[discord.TextChannel]:
    """Tìm kênh cho 1 chức năng: ưu tiên /setkenh đã lưu, nếu không có thì dò
    theo tên kênh trong config.DEFAULT_CHANNEL_NAMES (không phân biệt dấu)."""
    now = time.time()
    cached = _channel_cache.get((guild.id, key))
    if cached and cached[1] > now:
        channel = guild.get_channel(cached[0]) if cached[0] else None
        if cached[0] == 0:
            return None
        if isinstance(channel, discord.TextChannel):
            return channel

    found = None
    saved_id = await db.get_channel_id(guild.id, key)
    if saved_id:
        channel = guild.get_channel(saved_id)
        if isinstance(channel, discord.TextChannel):
            found = channel
    if found is None:
        candidates = {strip_accents(n).lower() for n in config.DEFAULT_CHANNEL_NAMES.get(key, ())}
        for channel in guild.text_channels:
            if strip_accents(channel.name).lower() in candidates:
                found = channel
                break
    _channel_cache[(guild.id, key)] = (found.id if found else 0, now + _CACHE_TTL)
    return found


def find_text_channels(guild: discord.Guild, query: str) -> list:
    """Tìm kênh chữ theo <#id>, id, hoặc tên (không phân biệt dấu/dấu #). Trả về danh sách khớp."""
    q = query.strip()
    m = re.fullmatch(r"<#(\d+)>", q)
    if m:
        q = m.group(1)
    if q.isdigit():
        ch = guild.get_channel(int(q))
        return [ch] if isinstance(ch, discord.TextChannel) else []
    key = norm_key(q).lstrip("#").strip().replace(" ", "-")
    if not key:
        return []
    exact = [c for c in guild.text_channels if norm_key(c.name) == key]
    if exact:
        return exact
    return [c for c in guild.text_channels if key in norm_key(c.name)]


_MENTION_RE = re.compile(r"<@!?(\d+)>")


def parse_user_id(text: str) -> Optional[int]:
    t = text.strip()
    m = _MENTION_RE.fullmatch(t)
    if m:
        return int(m.group(1))
    if t.isdigit() and 15 <= len(t) <= 21:
        return int(t)
    return None


def find_members(guild: discord.Guild, query: str, limit: int = 6) -> list:
    """Tìm thành viên theo ID / @mention / tên (username, tên hiển thị) không phân biệt dấu."""
    uid = parse_user_id(query)
    if uid is not None:
        m = guild.get_member(uid)
        return [m] if m else []
    q = norm_key(query.lstrip("@"))
    if not q:
        return []
    exact, starts, contains = [], [], []
    for m in guild.members:
        names = {norm_key(n) for n in (m.display_name, m.name, getattr(m, "global_name", None) or "") if n}
        if q in names:
            exact.append(m)
        elif any(n.startswith(q) for n in names):
            starts.append(m)
        elif any(q in n for n in names):
            contains.append(m)
    return (exact or starts or contains)[:limit]


# ---------------------------------------------------------------- Gửi tin an toàn
async def safe_react(message: discord.Message, emoji: str) -> bool:
    try:
        await message.add_reaction(emoji)
        return True
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return False


async def safe_reply(message: discord.Message, text: str, delete_after: Optional[float] = None) -> bool:
    try:
        await message.reply(text, mention_author=False, delete_after=delete_after)
        return True
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        # tin gốc có thể đã bị xoá (vd bởi bộ lọc) -> gửi thường vào kênh
        try:
            await message.channel.send(text, delete_after=delete_after)
            return True
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return False


# ---------------------------------------------------------------- Phản hồi lệnh slash
async def respond(interaction: discord.Interaction, content=None, **kwargs):
    """Trả lời interaction dù đã defer hay chưa."""
    if interaction.response.is_done():
        return await interaction.followup.send(content, **kwargs)
    return await interaction.response.send_message(content, **kwargs)


async def deny(interaction: discord.Interaction, text: str = "Bạn không có quyền dùng lệnh này 🙅"):
    return await respond(interaction, text, ephemeral=True)


# ---------------------------------------------------------------- Hồ sơ / trạng thái bot
PRESENCE_TYPES = {  # khóa lưu DB -> (tên hiển thị, ActivityType)
    "watching": ("Đang xem", discord.ActivityType.watching),
    "playing": ("Đang chơi", discord.ActivityType.playing),
    "listening": ("Đang nghe", discord.ActivityType.listening),
    "competing": ("Đang thi đấu", discord.ActivityType.competing),
    "custom": ("Suy nghĩ", discord.ActivityType.custom),
}
PRESENCE_STATUS = {"online": discord.Status.online, "idle": discord.Status.idle, "dnd": discord.Status.dnd}
DEFAULT_PRESENCE = {"type": "watching", "text": "chat của bạn | /help để xem lệnh", "status": "online"}


def load_presence(raw) -> dict:
    """Đọc cấu hình trạng thái từ DB (chấp nhận cả dạng chữ cũ của v7.0)."""
    import json
    data = dict(DEFAULT_PRESENCE)
    if raw:
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                if obj.get("type") in PRESENCE_TYPES:
                    data["type"] = obj["type"]
                if isinstance(obj.get("text"), str) and obj["text"].strip():
                    data["text"] = obj["text"].strip()[:128]
                if obj.get("status") in PRESENCE_STATUS:
                    data["status"] = obj["status"]
                return data
        except (ValueError, TypeError):
            pass
        data["text"] = str(raw).strip()[:128] or data["text"]   # giá trị cũ: chỉ có chữ
    return data


def build_activity(data: dict):
    if data["type"] == "custom":
        return discord.CustomActivity(name=data["text"][:128])
    return discord.Activity(type=PRESENCE_TYPES[data["type"]][1], name=data["text"][:128])

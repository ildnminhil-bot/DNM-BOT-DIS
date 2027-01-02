"""
Cấu hình tập trung cho bot (v7).
Tất cả giá trị nhạy cảm lấy từ biến môi trường (Render -> Environment Variables).
"""
import os
import re

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off", "")


# ---------- Token / API ----------
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
# Google gỡ model cũ khá nhanh (gemini-3.5-flash, 2.5-flash... đã/đang bị tắt). Model hiện hành: gemini-3.8-flash.
# Chủ bot đổi nóng bằng DM `!model <tên>` không cần deploy lại.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
# Nếu model chính bị Google gỡ (lỗi 404) hoặc hết quota (429), bot tự thử lần lượt các model này
GEMINI_FALLBACK_MODELS = [
    m.strip()
    for m in os.getenv("GEMINI_FALLBACK_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite").split(",")
    if m.strip()
]
# Model "thinking" tính cả phần suy nghĩ vào giới hạn token -> để dư kẻo câu trả lời bị rỗng
MAX_OUTPUT_TOKENS = int(os.getenv("MAX_OUTPUT_TOKENS", "4096"))
# Mức "suy nghĩ" của model: low = nhanh, ít tốn quota. Để trống để dùng mặc định của Google.
# minimal = nhanh nhất; nếu model không hỗ trợ, bot tự hạ xuống low rồi bỏ tham số (xem ai_client._ladder)
GEMINI_REASONING = os.getenv("GEMINI_REASONING", "minimal").strip()
# Chat thường chỉ cần câu trả lời ngắn -> giới hạn thấp để nhanh hơn; hiển thị chữ chạy dần (streaming)
CHAT_MAX_TOKENS = int(os.getenv("CHAT_MAX_TOKENS", "1024"))
CHAT_STREAM = _env_bool("CHAT_STREAM", True)
# Chat: model treo quá số giây này thì chuyển ngay sang model dự phòng
CHAT_TIMEOUT = float(os.getenv("CHAT_TIMEOUT", "20"))
# /think: suy nghĩ kỹ hơn nên chậm hơn và được trả lời dài hơn
THINK_REASONING = os.getenv("THINK_REASONING", "high").strip()
THINK_MAX_TOKENS = int(os.getenv("THINK_MAX_TOKENS", "8192"))
THINK_TIMEOUT = float(os.getenv("THINK_TIMEOUT", "90"))
DM_RELAY_SECONDS = 60
GEMINI_TIMEOUT = float(os.getenv("GEMINI_TIMEOUT", "60"))
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

# ---------- Chủ sở hữu bot (full quyền) ----------
# Điền Discord ID của bạn vào env OWNER_IDS, cách nhau bởi dấu phẩy.
# Chủ bot điều khiển bot bằng cách NHẮN RIÊNG (DM) cho bot - xem cogs/owner.py.
# Đọc dễ tính: chịu được dấu ngoặc kép, <@...>, khoảng trắng, xuống dòng, tên biến OWNER_ID
_owner_raw = " ".join(v for k, v in os.environ.items() if k.strip().upper() in ("OWNER_IDS", "OWNER_ID"))
OWNER_IDS = {int(x) for x in re.findall(r"\d{15,21}|(?<![\w])\d+(?![\w])", _owner_raw)}
print(f"[CHU BOT] Đọc được ID: {', '.join(map(str, sorted(OWNER_IDS))) or 'KHÔNG CÓ (kiểm tra biến OWNER_IDS)'}")

# ---------- Server giữ bot sống trên Render ----------
PORT = int(os.getenv("PORT", "10000"))  # Render tự set PORT; mặc định của Render là 10000
# Render free ngủ sau 15 phút không có request -> bot tự ping URL public của chính nó
KEEPALIVE_URL = os.getenv("KEEPALIVE_URL") or os.getenv("RENDER_EXTERNAL_URL", "")
KEEPALIVE_INTERVAL = int(os.getenv("KEEPALIVE_INTERVAL", "600"))
# Đồng bộ lệnh slash mỗi lần khởi động (đặt SYNC_COMMANDS=0 để tắt khi restart quá nhiều)
SYNC_COMMANDS = _env_bool("SYNC_COMMANDS", True)
# Lệnh slash muốn gỡ khỏi Discord (giải phóng chỗ) nhưng vẫn gọi được bằng "@bot !...", cách nhau dấu phẩy.
TEXT_ONLY_COMMANDS = [c.strip().lower() for c in os.getenv("TEXT_ONLY_COMMANDS", "").split(",") if c.strip()]

# Trên Render, khi deploy bản cũ và bản mới chạy chồng nhau ~60s -> bản mới đợi rồi mới đăng nhập
STARTUP_DELAY = float(os.getenv("STARTUP_DELAY") or (100 if os.getenv("RENDER") else 0))
# DB trống lúc khởi động -> tự khôi phục từ file sao lưu mới nhất trong DM chủ bot
AUTO_RESTORE = _env_bool("AUTO_RESTORE", True)

# ---------- Giới hạn bộ nhớ & file ----------
HISTORY_LENGTH = 12          # số tin nhắn lưu cho mỗi (kênh, người dùng)
MAX_IMAGES_PER_MESSAGE = 4
MAX_IMAGE_BYTES = 6 * 1024 * 1024      # 6 MB
MAX_FILE_BYTES = 1_000_000             # 1 MB
MAX_FILE_CHARS = 3000
# Đọc tin gần đây trong kênh để hiểu ngữ cảnh (chỉ đọc lúc được @, không lưu lại)
CONTEXT_MESSAGES = 20
CONTEXT_MAX_CHARS = 2500
CONTEXT_MAX_AGE_HOURS = 24
# False = trong server chỉ trả lời khi được @ (tắt chế độ /chaton)
AUTO_CHAT = _env_bool("AUTO_CHAT", False)

# Ẩn dòng "X đã dùng /lệnh": bot đăng kết quả như tin nhắn thường
ANONYMOUS_COMMANDS = _env_bool("ANONYMOUS_COMMANDS", True)

# Lệnh đã gỡ khỏi bot (xóa tên khỏi đây nếu muốn dùng lại)
REMOVED_COMMANDS = ("8ball", "coinflip", "dice", "roast", "compliment", "rps", "choose", "rate",
                    "ship", "joke", "horoscope", "chaton", "chatoff")

MAX_MEMBERS_LISTED = 10   # chỉ liệt kê thành viên có tên xuất hiện trong tin nhắn (nhẹ prompt, nhanh hơn)
MAX_DISCORD_MSG = 2000                 # giới hạn Discord
TEXT_FILE_EXTENSIONS = ('.txt', '.py', '.json', '.html', '.md',
                        '.csv', '.js', '.cpp', '.java', '.sql', '.yml', '.yaml')

BOT_VERSION = "v9.2.0"
SUPPORT_CONTACT = os.getenv("SUPPORT_CONTACT", "@demtrangtron")
# Server hỗ trợ: bot tự tạo / lấy mã mời vĩnh viễn từ server này (bot phải ở trong server đó và có quyền Create Invite).
SUPPORT_GUILD_ID = int(os.getenv("SUPPORT_GUILD_ID", "1523267226596151467") or 0)
SUPPORT_INVITE_URL = os.getenv("SUPPORT_INVITE_URL", "").strip()   # dự phòng nếu bot không tự tạo được mã
NOTIFY_GUILD_EVENTS = _env_bool("NOTIFY_GUILD_EVENTS", True)        # DM chủ bot khi bot vào / rời server
# Quyền bot cần khi được mời (link /invite): xem kênh, gửi tin, nhúng link, đính kèm, đọc lịch sử, reaction, emoji ngoài,
# quản lý tin nhắn / kênh / biệt danh / role, kick, ban, timeout
INVITE_PERMISSIONS = sum(1 << b for b in (10, 11, 14, 15, 16, 6, 18, 13, 4, 27, 28, 1, 2, 40))

# ---------- Tính cách mặc định của bot ----------
DEFAULT_PERSONA = (
    "Bạn là một bot Discord thân thiện, vui vẻ, nhiệt tình giúp đỡ "
    "mọi người trong server. "
    "Phong cách của bạn hài hước, gần gũi, hay đùa nhẹ và thỉnh thoảng chế diễu "
    "(không xúc phạm cá nhân, không quá đà). "
    "Trả lời ngắn gọn, đi thẳng vào vấn đề, "
    "dùng Markdown khi cần. Nếu bị trêu chọc thì đáp trả dí dỏm nhưng vẫn lịch sự."
)
DEFAULT_LANGUAGE = "Tiếng Việt"

# ---------- Lưu trữ dữ liệu (SQLite) ----------
# File SQLite lưu lịch sử chat, cảnh cáo, nhắc nhở, cài đặt người dùng, cấu
# hình kênh, role tự nhận, điểm nối từ, từ điển nối từ, level... Xem db.py.
# Render free xoá ổ đĩa mỗi khi deploy code mới -> bot tự sao lưu DB gửi DM cho
# chủ bot (xem BACKUP_INTERVAL_HOURS) để khôi phục bằng lệnh `!khoiphuc`.
DB_PATH = os.getenv("DB_PATH", "bot_data.db")
# Tự động DM file sao lưu DB cho chủ bot mỗi N giờ (0 = tắt). Luôn có lệnh `!saoluu` thủ công.
BACKUP_INTERVAL_HOURS = float(os.getenv("BACKUP_INTERVAL_HOURS", "6"))
BACKUP_MAX_BYTES = 9 * 1024 * 1024  # Discord giới hạn ~10MB/file

# ---------- Kênh theo chức năng ----------
# Bot tự tìm kênh theo TÊN bên dưới nếu admin chưa dùng lệnh /setchannel để chỉ
# định thủ công. "key" dùng nội bộ (channel_config.key trong DB) và cũng là
# giá trị lựa chọn trong lệnh /setchannel.
CHANNEL_KEYS = ("announce", "selfrole", "wordchain", "modlog", "welcome", "goodbye")
CHANNEL_KEY_LABELS = {
    "announce": "Thông báo",
    "selfrole": "Nhận role",
    "wordchain": "Nối từ",
    "modlog": "Nhật ký điều hành (mod log)",
    "welcome": "Chào mừng thành viên mới",
    "goodbye": "Tạm biệt thành viên rời đi",
}
# Tên kênh mặc định bot sẽ tự dò (không dấu/có dấu đều được liệt kê), theo
# thứ tự ưu tiên. Dùng khi guild đó chưa cấu hình bằng /setchannel.
DEFAULT_CHANNEL_NAMES = {
    "announce": ("thông-báo", "thong-bao", "announcements", "announcement"),
    "selfrole": ("nhận-role", "nhan-role", "roles", "self-role"),
    "wordchain": ("nối-từ", "noi-tu", "wordchain", "word-chain"),
    "modlog": ("mod-log", "modlog", "nhật-ký-mod"),
    "welcome": ("chào-mừng", "chao-mung", "welcome", "welcomes"),
    "goodbye": ("tạm-biệt", "tam-biet", "goodbye"),
}

# ---------- Nối từ ----------
# File từ điển (mỗi dòng 1 từ 2 tiếng, '#' là ghi chú). Từ nằm trong file được
# chấp nhận ngay không cần hỏi AI. Có thể thay bằng từ điển lớn (vd Viet74K).
WORDLIST_PATH = os.getenv("WORDLIST_PATH", os.path.join(BASE_DIR, "data", "tu_dien.txt"))
# Từ chưa có trong từ điển -> hỏi Gemini xem có nghĩa rõ ràng không (kết quả được lưu cache).
WORDCHAIN_AI_CHECK = _env_bool("WORDCHAIN_AI_CHECK", True)
# "thongthuong": chấp nhận từ ghép/láy + cụm từ quen thuộc có nghĩa rõ ràng (vd "con mèo", "ăn cơm")
# "tudien": khắt khe, chỉ nhận từ có trong từ điển tiếng Việt (từ ghép/từ láy)
WORDCHAIN_MODE = os.getenv("WORDCHAIN_MODE", "thongthuong").strip().lower()
WORDCHAIN_AI_MAX_TOKENS = int(os.getenv("WORDCHAIN_AI_MAX_TOKENS", "1024"))
WORDCHAIN_AI_TIMEOUT = float(os.getenv("WORDCHAIN_AI_TIMEOUT", "20"))
WORDCHAIN_NEG_CACHE_SECONDS = 24 * 3600   # từ AI chê: sau 24h cho AI xét lại
WORDCHAIN_RETRY_COOLDOWN = 3.0            # giây chờ giữa 2 lần thử sai của cùng 1 người
WORDCHAIN_SHOW_MEANING = _env_bool("WORDCHAIN_SHOW_MEANING", True)

# ---------- Tự động kiểm duyệt (AutoMod) ----------
# Mặc định TẮT hết: admin tự bật bằng /automod khi cần
AUTOMOD_DEFAULTS = {"profanity": False, "invites": False, "spam": False, "mentions": False}
SPAM_MAX_MESSAGES = 6        # >= 6 tin trong SPAM_WINDOW giây => spam
SPAM_WINDOW = 6.0
SPAM_DUPLICATES = 4          # cùng 1 nội dung >= 4 lần trong 20 giây => spam
SPAM_TIMEOUT_MINUTES = 5
MAX_MENTIONS = 5             # 1 tin tag >= 5 người/role => bị xử lý

# ---------- Level / XP ----------
XP_MIN = 15
XP_MAX = 25
XP_COOLDOWN = 60             # giây giữa 2 lần được cộng XP

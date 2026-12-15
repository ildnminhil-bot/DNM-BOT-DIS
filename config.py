"""
Cấu hình tập trung cho bot.
Tất cả giá trị nhạy cảm lấy từ biến môi trường (Render -> Environment Variables).
"""
import os

# ---------- Token / API ----------
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")  # đổi model qua env nếu cần
# Nếu model chính bị Google gỡ (lỗi 404), bot tự thử lần lượt các model này
GEMINI_FALLBACK_MODELS = [
    m.strip()
    for m in os.getenv("GEMINI_FALLBACK_MODELS", "gemini-2.5-flash,gemini-2.5-flash-lite").split(",")
    if m.strip()
]
# Model "thinking" tính cả phần suy nghĩ vào giới hạn token -> để dư kẻo câu trả lời bị rỗng
MAX_OUTPUT_TOKENS = int(os.getenv("MAX_OUTPUT_TOKENS", "4096"))
GEMINI_TIMEOUT = float(os.getenv("GEMINI_TIMEOUT", "60"))
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

# ---------- Chủ sở hữu bot (full quyền) ----------
# Điền Discord ID của bạn vào env OWNER_IDS, cách nhau bởi dấu phẩy.
OWNER_IDS = {
    int(x.strip()) for x in os.getenv("OWNER_IDS", "").split(",") if x.strip().isdigit()
}

# ---------- Server giữ bot sống trên Render ----------
PORT = int(os.getenv("PORT", "10000"))  # Render tự set PORT; mặc định của Render là 10000
# Render free ngủ sau 15 phút không có request -> bot tự ping URL public của chính nó
KEEPALIVE_URL = os.getenv("KEEPALIVE_URL") or os.getenv("RENDER_EXTERNAL_URL", "")
KEEPALIVE_INTERVAL = int(os.getenv("KEEPALIVE_INTERVAL", "600"))
# Đồng bộ lệnh slash mỗi lần khởi động (đặt SYNC_COMMANDS=0 để tắt khi restart quá nhiều)
SYNC_COMMANDS = os.getenv("SYNC_COMMANDS", "1") != "0"

# ---------- Giới hạn bộ nhớ & file ----------
HISTORY_LENGTH = 12          # số tin nhắn lưu cho mỗi (kênh, người dùng)
MAX_IMAGES_PER_MESSAGE = 4
MAX_IMAGE_BYTES = 6 * 1024 * 1024      # 6 MB
MAX_FILE_BYTES = 1_000_000             # 1 MB
MAX_FILE_CHARS = 3000
MAX_MEMBERS_LISTED = 80
MAX_DISCORD_MSG = 2000                 # giới hạn Discord
TEXT_FILE_EXTENSIONS = ('.txt', '.py', '.json', '.html', '.md',
                        '.csv', '.js', '.cpp', '.java', '.sql', '.yml', '.yaml')

BOT_VERSION = "v6.0.0"
SUPPORT_CONTACT = os.getenv("SUPPORT_CONTACT", "@admin")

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
# hình kênh, role tự nhận, điểm nối từ... Xem db.py để biết chi tiết + lưu ý
# về việc Render free xoá ổ đĩa mỗi khi deploy code mới (không phải mỗi lần
# bot "ngủ/thức").
DB_PATH = os.getenv("DB_PATH", "bot_data.db")

# ---------- Kênh theo chức năng ----------
# Bot tự tìm kênh theo TÊN bên dưới nếu admin chưa dùng lệnh /setkenh để chỉ
# định thủ công. "key" dùng nội bộ (channel_config.key trong DB) và cũng là
# giá trị lựa chọn trong lệnh /setkenh.
CHANNEL_KEYS = ("announce", "selfrole", "wordchain")
CHANNEL_KEY_LABELS = {
    "announce": "Thông báo (chủ bot ra lệnh /thongbao sẽ đăng vào đây)",
    "selfrole": "Nhận role (bảng chọn role tự nhận)",
    "wordchain": "Nối từ (trò chơi nối từ tự động)",
    "modlog": "Nhật ký điều hành (log các hành động mod)",
}
# Tên kênh mặc định bot sẽ tự dò (không dấu/có dấu đều được liệt kê), theo
# thứ tự ưu tiên. Dùng khi guild đó chưa cấu hình bằng /setkenh.
DEFAULT_CHANNEL_NAMES = {
    "announce": ("thông-báo", "thong-bao", "announcements", "announcement"),
    "selfrole": ("nhận-role", "nhan-role", "roles", "self-role"),
    "wordchain": ("nối-từ", "noi-tu", "wordchain", "word-chain"),
    "modlog": ("mod-log", "modlog", "nhật-ký-mod"),
}

# Ai được phép dùng lệnh /thongbao (đăng thông báo).
# "owner": chỉ chủ bot (OWNER_IDS). "owner_admin": chủ bot + người có quyền
# Manage Server/Manage Messages.
ANNOUNCE_PERMISSION = os.getenv("ANNOUNCE_PERMISSION", "owner")

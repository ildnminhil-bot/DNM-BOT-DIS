# 🤖 Discord Bot AI (Gemini) v6.0.0

Bot Discord dùng **Google Gemini** làm não, nâng cấp từ code gốc (v4.4.0 → v5.0.1 → **v6.0.0**). Bot chat **thân thiện, vui vẻ, hơi chế diễu** một chút cho vui 😏 — kèm bộ **quản lý server**, **kênh chức năng riêng** (thông báo / nhận role / nối từ), và **lưu dữ liệu bền vững bằng SQLite** nên không còn mất sạch mỗi khi bot khởi động lại.

## ✨ Tính năng chính

### 💬 Chat AI (Gemini)
- Trả lời khi được **@mention**, khi **nhắn DM**, hoặc khi bật `/chaton` trong kênh
- **Nhớ 12 tin nhắn gần nhất** của từng người trong từng kênh → trả lời đúng ngữ cảnh — **lưu trong SQLite, không mất khi bot restart**
- Đọc được **ảnh** (mô tả, giải đề, OCR sơ bộ) và **file text/code**
- Đổi ngôn ngữ (`/language`), đổi tính cách (`/persona`), xem bot nhớ gì (`/history`)
- Trả lời dài tự động **chia tin** để không bị lỗi 2000 ký tự

### 📍 Kênh chức năng (mới ở v6.0.0)
Mỗi kênh có thể đảm nhiệm một chức năng riêng. Bot **tự dò theo tên kênh** (ví dụ kênh tên `thông-báo` sẽ tự là kênh thông báo), hoặc admin có thể chỉ định thủ công bằng:
```
/setkenh loai:<thông báo / nhận role / nối từ> kenh:#ten-kenh
```

| Kênh | Chức năng |
|---|---|
| **#thông-báo** | Chủ bot gõ `/thongbao tieu_de: noi_dung:` → bot **tự đăng** (kèm embed đẹp, có thể đính ảnh / tag role) vào kênh này, không cần ai tự tay vào kênh gõ. Mặc định **chỉ chủ bot (OWNER_IDS)** được dùng lệnh này (đổi qua biến môi trường `ANNOUNCE_PERMISSION=owner_admin` nếu muốn cho cả admin/mod dùng). |
| **#nhận-role** | `/role_them role:@Gamer ten:"🎮 Gamer" emoji:🎮` để thêm role vào bảng chọn, `/role_xoa` để bỏ, `/role_panel` để đăng/làm mới bảng. Bot đăng 1 tin nhắn có **nút bấm** — ai bấm sẽ tự nhận/bỏ role đó, không cần lệnh. |
| **#nối-từ** | Cứ gõ 1 cụm **2 tiếng** trong kênh này là bot tự tính là 1 lượt nối từ: tiếng đầu của từ mới phải trùng tiếng cuối của từ trước, không được lặp từ đã dùng, không được tự nối liên tiếp 2 lượt. Bot thả ✅/❌ và cộng điểm. `/noitu_bxh` xem bảng xếp hạng, `/noitu_reset` chơi lại từ đầu. *(Lưu ý: bot chỉ kiểm tra đúng luật nối chứ chưa có từ điển tiếng Việt để xác minh từ có nghĩa hay không.)* |

### 🛡️ Quản lý server
- **Tự động xóa** tin nhắn có từ chửi bậy (Việt + Anh, có dấu + không dấu) và cảnh cáo người gửi
- **Hệ thống warn**: `/warn` `/warns` `/clearwarns` — đủ **3 lần tự động mute 10 phút**
- `/mute` `/unmute` `/kick` `/ban` `/unban` `/purge` `/slowmode`
- **Nhắn riêng (DM)** cho thành viên bằng `/dm`
- **Nhật ký mod** (`/setmodlog`): mọi hành động quản lý đều được ghi lại

### ⏰ Nhắc nhở
- `/remind 10m uống nước` — bot sẽ nhắc trong kênh hoặc **qua DM**
- `/remindlist`, `/remindcancel`
- Nhắc nhở lưu trong SQLite: nếu bot offline đúng lúc đến giờ nhắc, nó sẽ **nhắc bù ngay khi khởi động lại**

### 🎲 Giải trí
- `/8ball` `/coinflip` `/dice` `/roast` (xin bị cà khịa) `/compliment` `/poll` `/say`

### ℹ️ Thông tin
- `/ping` `/uptime` `/stats` `/serverinfo` `/userinfo` `/avatar` `/help`

## 💾 Lưu trữ dữ liệu

Từ v6.0.0, **tất cả dữ liệu từng người** (lịch sử chat, cài đặt ngôn ngữ/persona, cảnh cáo, nhắc nhở, kênh đã cấu hình, role tự nhận, điểm nối từ, kênh đang bật `/chaton`...) được lưu trong **file SQLite** (`db.py`, đường dẫn đặt ở biến môi trường `DB_PATH`, mặc định `bot_data.db`) thay vì chỉ lưu trong RAM như trước.

**Quan trọng khi chạy trên Render gói free:**
- Gói free **không có "disk" bền vững** — ổ đĩa là tạm (ephemeral).
- File `bot_data.db` **sống sót** qua những lần container tự "ngủ" rồi "thức dậy" do không có request (đây chính là tình huống trước kia làm mất sạch dữ liệu RAM) → **vấn đề cũ đã được khắc phục**.
- File `bot_data.db` **sẽ bị xoá** mỗi khi bạn **deploy code mới** (push Git / bấm Manual Deploy), vì Render tạo hẳn container mới lúc đó.
- Nếu cần dữ liệu sống sót **qua cả những lần deploy**, có 2 lựa chọn:
  1. Nâng cấp lên gói Render có hỗ trợ **Persistent Disk**, mở phần `disk:` đã để sẵn (comment) trong `render.yaml` và đổi `DB_PATH` trỏ vào đó.
  2. Dùng **PostgreSQL miễn phí** (Render Postgres free, Supabase, Neon...) thay cho SQLite — sẽ cần viết lại `db.py` để dùng driver Postgres (asyncpg) thay vì `aiosqlite`; nhắn lại nếu bạn muốn mình làm bản này.

## 🚀 Cài đặt & chạy

### 1. Lấy Discord Token
1. Vào [Discord Developer Portal](https://discord.com/developers/applications) → New Application
2. **Bot → Add Bot** → copy **Token**
3. Bật các **Privileged Gateway Intents**: `MESSAGE CONTENT INTENT`, `SERVER MEMBERS INTENT`
4. OAuth2 → URL Generator: scope `bot` + `applications.commands`, quyền gợi ý: *Send Messages, Manage Messages, Manage Roles, Moderate Members, Kick, Ban, Read Message History, Embed Links, Add Reactions, Use External Emojis, View Channels*

> ⚠️ **Role của bot phải nằm CAO HƠN** mọi role mà nó cần gán (tính năng `/role_them`) hoặc mute/kick/ban, nếu không Discord sẽ từ chối thao tác.

### 2. Lấy Gemini API Key
Vào [Google AI Studio](https://aistudio.google.com/apikey) → tạo API key.

### 3. Deploy lên Render
1. Push code này lên **GitHub**
2. Render → **New → Blueprint** → chọn repo (file `render.yaml` tự tạo service)
3. Vào **Environment Variables** điền:
   | Key | Giá trị |
   |---|---|
   | `DISCORD_TOKEN` | token bước 1 |
   | `GEMINI_API_KEY` | key bước 2 |
   | `OWNER_IDS` | Discord ID của bạn (bật Developer Mode, chuột phải avatar → Copy ID) |
   | `GEMINI_MODEL` | `gemini-2.5-flash` (mặc định) |
   | `ANNOUNCE_PERMISSION` | `owner` (mặc định, chỉ chủ bot dùng `/thongbao`) hoặc `owner_admin` |
4. Deploy → mở log xem dòng `[READY] Dang nhap thanh cong`

> Render free ngủ sau 15 phút không có request → bot offline. Bot đã **tự ping URL public của chính nó mỗi 10 phút** (dùng biến `RENDER_EXTERNAL_URL` do Render tự cấp). Nếu vẫn thấy ngủ, thêm UptimeRobot ping `/healthz` mỗi 5 phút, hoặc nâng gói paid.

### 4. Thiết lập kênh chức năng
Sau khi bot vào server (và server đã có sẵn các kênh như trong cấu trúc `#thông-báo`, `#nhận-role`, `#nối-từ`...), bot sẽ **tự nhận ra** các kênh đó theo tên. Nếu tên kênh khác, hoặc muốn đổi, dùng:
```
/setkenh loai:Thông báo kenh:#kênh-của-bạn
/setkenh loai:"Nhận role" kenh:#kênh-của-bạn
/setkenh loai:"Nối từ" kenh:#kênh-của-bạn
```
Rồi chạy `/role_them` vài lần để thêm role, cuối cùng `/role_panel` để đăng bảng chọn.

### 🔧 Nếu bot không chạy trên Render – xem log và đối chiếu
| Dòng log | Nguyên nhân | Cách sửa |
|---|---|---|
| `[LOI INTENTS] Chua bat Privileged Intents` | Chưa bật intent trong Developer Portal | Bot → bật **MESSAGE CONTENT** + **SERVER MEMBERS** → Save → Restart |
| `DISCORD_TOKEN sai...` | Token sai/đã reset | Reset Token, dán lại vào Environment |
| `Thieu DISCORD_TOKEN` | Chưa điền biến môi trường | Điền ở Render → Environment |
| `[RATE LIMIT] ... 429` | Discord chặn tạm IP dùng chung của Render | Bot tự đợi và thử lại; nếu kéo dài: Manual Deploy để đổi máy chủ hoặc dùng gói paid |
| `Model '...' khong con` | Google gỡ model | Đổi `GEMINI_MODEL` (vd `gemini-3.5-flash`) |
| `[COG LOI]` | Lỗi trong 1 cog | Đọc traceback ngay bên dưới dòng đó |
| Build lỗi / import lỗi | Python quá mới | Đã ghim `PYTHON_VERSION=3.12.8` trong `render.yaml` – nếu tạo service thủ công, tự thêm biến này |
| Bot không gán được role / mute / ban | Role của bot thấp hơn role mục tiêu | Vào Server Settings → Roles, kéo role của bot lên cao hơn |
| `/thongbao` báo "chưa tìm thấy kênh" | Chưa có kênh tên `thông-báo` và chưa `/setkenh` | Chạy `/setkenh loai:"Thông báo" kenh:#...` |

### Chạy local
```bash
pip install -r requirements.txt
cp .env.example .env   # điền token
# (cài python-dotenv nếu muốn nạp .env tự động, hoặc export biến môi trường)
python main.py
```

Sau khi sửa code, luôn chạy:
```bash
python test_bot.py
```
để tự kiểm tra cú pháp, cogs, lệnh slash và các hàm đọc/ghi SQLite trước khi deploy.

## 📁 Cấu trúc
```
├── main.py            # Khoi dong bot + web server (health check cho Render) + init DB
├── config.py           # Cau hinh tap trung (lay tu env)
├── db.py                # Lop luu tru SQLite (aiosqlite) dung chung cho tat ca cogs
├── cogs/
│   ├── ai_chat.py     # Chat AI, bo nho (SQLite), doc anh/file
│   ├── moderation.py  # Loc tu cam, warn, mute, kick, ban, DM, modlog (SQLite)
│   ├── reminders.py   # Nhac nho hen gio (SQLite)
│   ├── fun.py         # Mini-games, poll, roast
│   ├── utility.py     # Thong tin + /help
│   └── channels.py    # Kenh chuc nang: thong bao, nhan role, noi tu, /setkenh
├── requirements.txt
├── render.yaml
├── test_bot.py         # Tu kiem tra, bao gom test cho db.py
└── .env.example
```

## ⚠️ Lưu ý
- Xem mục **"💾 Lưu trữ dữ liệu"** ở trên để hiểu rõ SQLite sống sót/mất dữ liệu khi nào trên Render free.
- Danh sách từ cấm ở `cogs/moderation.py` (`BAD_WORDS`) — tự thêm/bớt tuỳ server.
- Bot phải có **role cao hơn** người/role bị mute/ban/gán thì mới thao tác được.
- Game nối từ chỉ kiểm tra **luật nối** (tiếng đầu = tiếng cuối từ trước, không lặp từ), **chưa** có từ điển để xác minh từ có nghĩa hay không — coi đây là trò chơi vui, không phải trọng tài tuyệt đối.

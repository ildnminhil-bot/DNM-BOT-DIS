# Bot Discord + Gemini — v9.0.0

Bot AI tiếng Việt kèm bộ công cụ quản lý server. Chạy được trên Render (gói free).

## v8.5.0 — Chạy ổn trên Render

- Khởi động mà dữ liệu trống → bot **tự khôi phục** file sao lưu mới nhất trong DM chủ bot (`AUTO_RESTORE=false` để tắt).
- Sao lưu mỗi 6 giờ (gửi im lặng) và ngay trước khi Render tắt bot.
- Trên Render bot đợi 100 giây rồi mới đăng nhập (`STARTUP_DELAY`), để bản cũ tắt hẳn: không trả lời 2 lần.
- Lỗi mạng / Discord 429 / 5xx → tự đợi rồi thử lại; token sai → dừng thử, ghi log.
- **Bắt buộc đặt `OWNER_IDS`**, và đừng chặn DM của bot, nếu không dữ liệu không được giữ.
- Nên tạo thêm monitor ở UptimeRobot trỏ tới `https://<tên-service>.onrender.com/healthz` (mỗi 5 phút) để service free không ngủ.

## v8.4.0 — Gọi lệnh bằng lời

Gõ `@bot !việc muốn làm` → AI chọn lệnh → bot hỏi xác nhận (✅/❌, 60 giây, chỉ người ra lệnh bấm được) → chạy.

- Ví dụ: `@bot !xem avatar của @An`, `@bot !cấm chat @Nam 30 phút vì spam`. Gõ `@bot !` để xem hướng dẫn. Trong DM chỉ cần `!...`.
- Không phải yêu cầu dùng lệnh → AI trả lời như chat thường.
- Quyền, danh sách chặn, cooldown được kiểm tra như lệnh `/`. **Lưu ý:** giới hạn riêng mà quản trị viên đặt ở *Server Settings → Integrations* chỉ áp dụng cho lệnh `/`.
- Thêm lệnh mới không tốn chỗ slash (giới hạn 100): đặt `@textcmd.text_only` trên `@app_commands.command` (ví dụ ở đầu `textcmd.py`).
- Chuyển lệnh slash sang chỉ gọi bằng lời: biến môi trường `TEXT_ONLY_COMMANDS=joke,horoscope,fun` (mặc định để trống = giữ hết).
- Mỗi lần dùng `!` tốn thêm 1 lượt gọi AI (trừ khi gõ đúng tên lệnh không cần tham số, ví dụ `!ping`).

## v8.3.0 — Lệnh tiếng Anh + trò vui
- Mọi tên lệnh `/`, lệnh con và tên ô nhập chuyển sang tiếng Anh; mô tả giữ tiếng Việt. Lệnh DM `!...` không đổi.
- Thêm nhóm `/fun`: truth, dare, wouldyourather, fortune, slots, reverse, hug, pat, highfive, slap.

## v8.2.0 — AI nhanh hơn + trả lời /dm
- **AI trả lời nhanh hơn:** chữ hiện dần (streaming, sửa tin nhắn ~1 giây/lần) thay vì chờ xong cả câu; chế độ suy nghĩ `minimal` (tự hạ xuống `low` nếu model không hỗ trợ); giới hạn câu trả lời chat 1024 token; prompt nhẹ hơn (không còn nhét 80 tên thành viên mỗi lần); đọc DB song song. Có ảnh đính kèm thì dùng cách gọi thường. Tắt streaming: `CHAT_STREAM=false`.
- **Trả lời `/dm`:** người nhận `/dm` (hoặc `!nhan`) trả lời trong DM **trong 60 giây** thì bot chuyển lời đó cho người đã nhắn (kèm ✅), AI không chen vào. Quá 60 giây AI trả lời như bình thường.
- Biến mới: `CHAT_MAX_TOKENS`, `CHAT_STREAM`; `GEMINI_REASONING` mặc định `minimal`.

## v8.1.0 — Lời chào tùy chỉnh
- `/welcome_style`: thêm **ảnh/GIF lớn**, tiêu đề, màu viền, chữ cuối khung, kiểu embed/chữ thường, tag người mới, gửi thêm DM, tự xóa sau N giây. Dùng cho cả lời chào và tạm biệt; có xem thử ngay khi lưu. Biến mới: `{tag}` `{id}` `{created}`.
- Link ảnh phải là **https trực tiếp** (.gif/.png/.jpg/.webp, hoặc giphy / tenor / imgur). Link đính kèm của Discord sẽ hết hạn nên không nên dùng.

## v8.0.0 — Bot công khai
- **Vào server là tự giới thiệu**: embed hướng dẫn bắt đầu nhanh, cảnh báo nếu thiếu quyền, kèm nút *Server hỗ trợ* / *Mời bot*.
- **`/setup`**: admin gõ 1 lệnh, bot tự tạo kênh `thông-báo`, `nối-từ`, `mod-log` (mod-log chỉ quản trị xem được) và gán sẵn.
- **Server hỗ trợ**: bot tự tạo & lưu mã mời **vĩnh viễn** từ server `SUPPORT_GUILD_ID` (mặc định `1523267226596151467`) khi khởi động; `/support` gửi mã đó. Mã bị xóa thì tự tạo lại. **Bot phải ở trong server hỗ trợ và có quyền Create Invite.** Chủ bot xem / tạo lại bằng DM `!mahotro` / `!mahotro moi`.
- Lệnh mới: `/invite` `/about` `/feedback` (gửi thẳng cho chủ bot) `/privacy` `/changelog` `/deletedata` (admin xóa sạch dữ liệu server), `/giveaway create|end|reroll` (nút bấm, bền qua restart), `/todo`, `/servericon` `/emoji` `/banner`, `/joke` `/horoscope`.
- **Quản trị bot công khai (DM chủ bot):** `!cam nguoi|server <ID> lý do` chặn người / server (bot tự rời server bị chặn), `!bocam`, `!roi <ID>`, `!server` (xem mọi server), `!lenhdung` (lệnh dùng nhiều), thông báo khi bot vào / rời server.
- Nối từ chuyển thành nhóm lệnh: `/wordchain status|leaderboard|check|hint|reset|dictionary` (để không vượt giới hạn 100 lệnh của Discord). `/support`, `/version`, `/uptime`, `/membercount` đã gộp vào `/support`, `/about`, `/stats`, `/serverinfo`.
- Trạng thái mặc định: `/help | N server`, tự cập nhật.
- Biến mới: `SUPPORT_GUILD_ID`, `SUPPORT_INVITE_URL` (dự phòng), `NOTIFY_GUILD_EVENTS`.
- **Khi công khai:** Discord yêu cầu xác minh bot khi vào 75+ server và duyệt Privileged Intents (Message Content, Server Members) — chuẩn bị trang `/privacy`. Quá ~2.500 server cần chuyển sang chế độ shard. Render free + SQLite chỉ phù hợp quy mô nhỏ; nhiều server nên dùng ổ đĩa bền hoặc DB ngoài.

## v7.2.0 — Hồ sơ bot (DM)

## v7.1.0 — sửa lỗi Gemini
- **Nguyên nhân lỗi:** Google đã tắt `gemini-3.5-flash` và `gemini-2.5-flash/flash-lite` (bản cũ dùng đúng các model này nên báo lỗi liên tục). Mặc định mới: `gemini-3.8-flash`, dự phòng `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`.
- **Nếu Render có biến `GEMINI_MODEL` cũ, sửa thành `gemini-3.8-flash` (hoặc xóa biến) — biến môi trường ghi đè mặc định trong code.**
- Tự chuyển model khi 404/429/quá tải, tự dò model mới nếu Google lại đổi tên, tự gọi lại khi model "nghĩ" hết token, báo lỗi tiếng Việt dễ hiểu (không còn dán lỗi kỹ thuật vào kênh).
- Chủ bot (DM): `!kiemtraai` thử từng model · `!model <tên>` đổi nóng không cần deploy · `!model mặc định`. Admin server: `/aistatus`.
- Lệnh mới: `/ask`, `/translate`, `/summarize`, `/rewrite`, `/explain` (AI một lần), `/calc`, `/timestamp`, `/random`.
- Mỗi người cách nhau 3 giây giữa 2 lần hỏi AI để không cạn quota miễn phí.
- Biến mới: `GEMINI_REASONING` (mặc định `low`).

## Có gì mới ở v7.0.0
- **Nối từ có kiểm tra nghĩa**: từ phải đúng 2 tiếng, nối đúng tiếng cuối, chưa dùng, không tục, và *có nghĩa rõ ràng* thì mới được tính.
  Thứ tự kiểm tra: admin cho/cấm → từ điển `data/tu_dien.txt` → cache → hỏi Gemini. AI lỗi/mất mạng thì bot báo ⚠️ và **không tính lượt** (không cho qua bừa).
  Trạng thái ván chơi được lưu, restart bot không mất.
- **Chủ bot điều khiển qua tin nhắn riêng (DM)**: thông báo, ban/kick/mute, gửi tin, sao lưu… Lệnh `/thongbao` đã bỏ.
- **Quản lý**: AutoMod (từ tục, link mời, spam, tag hàng loạt — mặc định TẮT, bật bằng `/automod`), warn/unwarn, mute/kick/ban có kiểm tra phân cấp role, khóa kênh, giao/thu role, danh sách ban, log tin nhắn xóa/sửa, báo cáo vi phạm, `/serverconfig`.
- **Level/XP** (mặc định tắt, bật bằng `/level_config`), **chào mừng/tạm biệt/auto-role**, `/help` dạng menu, `/afk`, `/roleinfo`, `/channelinfo`, thêm game vui (`/rps`, `/choose`, `/rate`, `/ship`).
- **Tự sao lưu dữ liệu** gửi DM cho chủ bot (vì Render free xóa ổ đĩa khi deploy).

## Lệnh nhắn riêng cho bot (chỉ ID trong `OWNER_IDS`)
| Gõ | Việc |
|---|---|
| `thông báo: "nội dung"` | đăng vào kênh thông-báo (không cần `!`) |
| `thông báo: Tiêu đề \| nội dung` | có tiêu đề; đính kèm ảnh thì ảnh hiện trong thông báo |
| `thông báo ping everyone: "..."` | ping `everyone` / `here` / tên role |
| `!thuhoi` | xóa thông báo vừa đăng |
| `!server` / `!server 2` | xem / chọn server để điều khiển (nếu bot ở nhiều server) |
| `!gui <kênh>: nội dung` | bot nói trong kênh |
| `!nhan <tên/ID>: nội dung` | bot nhắn riêng thành viên |
| `!ban` `!unban` `!kick` `!mute` `!unmute` `!warn` | xử lý thành viên, vd `!mute 1234 1h spam` |
| `!trangthai: nội dung` | đổi "Đang xem ..." (`!trangthai nghe\|choi\|thi: ...` đổi loại; `mặc định` để reset) |
| `!suynghi: nội dung` | đặt dòng suy nghĩ (custom status) |
| `!hoatdong online\|vang\|ban` | chấm trạng thái: online / vắng mặt / đừng làm phiền |
| `!bio: nội dung` | đổi phần Giới thiệu (About me) của bot, ≤400 ký tự |
| `!doiten: tên` · `!avatar` + ảnh | đổi tên / ảnh đại diện bot |
| `!thongke` · `!dongbo` | thống kê · đồng bộ lệnh `/` |
| `!saoluu` · `!khoiphuc` (kèm file) | sao lưu / khôi phục dữ liệu |
| `!kiemtraai` · `!model [tên]` | thử / đổi model Gemini |
| `!lenh` | xem lại bảng này |

Vì sao các lệnh còn lại cần dấu `!`: để câu chat thường như "ban đầu mình…" không bị hiểu nhầm là lệnh.

## Thiết lập kênh
`/setchannel` chọn kênh cho: `announce` (thông báo), `selfrole`, `wordchain`, `modlog`, `welcome`, `goodbye`.
Không đặt thì bot tự tìm kênh theo tên (vd `thông-báo`, `nối-từ`, `mod-log`).

## Biến môi trường
Xem `.env.example`. Bắt buộc: `DISCORD_TOKEN`, `GEMINI_API_KEY`, `OWNER_IDS`. Mới ở v7: `BACKUP_INTERVAL_HOURS`, `WORDCHAIN_MODE`, `WORDCHAIN_AI_CHECK`, `WORDLIST_PATH`, `WORDCHAIN_AI_MAX_TOKENS`, `WORDCHAIN_AI_TIMEOUT`. Biến `ANNOUNCE_PERMISSION` không còn dùng.

## Triển khai trên Render
1. Đẩy toàn bộ thư mục này lên GitHub (giữ nguyên `cogs/` và `data/`), tạo Web Service từ `render.yaml`.
2. Điền `DISCORD_TOKEN`, `GEMINI_API_KEY`, `OWNER_IDS`.
3. Developer Portal → Bot: bật **Server Members Intent** và **Message Content Intent** (cần cho chào mừng, level, nối từ, AutoMod).
4. Sau khi deploy, nhắn riêng bot `!lenh`, rồi trong server dùng `/help`.

**Về dữ liệu:** Render free dùng ổ đĩa tạm (mất khi restart, ngủ hoặc deploy). Bot tự sao lưu vào DM chủ bot và tự khôi phục; vẫn có `!saoluu` / `!khoiphuc` để làm tay. Nếu bot chết đột ngột, phần thay đổi sau lần sao lưu cuối sẽ mất.

## Kiểm thử
`python test_bot.py` (kiểm tra cú pháp, nạp cogs, giới hạn lệnh slash, bộ lọc, lệnh DM, luồng nối từ, SQLite, sao lưu/khôi phục).

## Cập nhật: ngữ cảnh kênh và menu chọn
- Trong server, bot chỉ trả lời khi được @ (DM vẫn trả lời). Muốn bật lại `/chaton`: đặt `AUTO_CHAT=true`.
- Khi được @, bot đọc tối đa 30 tin gần đây (24 giờ) của kênh đó làm ngữ cảnh, gửi cho AI, không lưu lại. Tắt/bật: `/observe`.
- Cần bật Message Content Intent và quyền Read Message History.
- Bỏ trống tham số để mở menu: `/rps`, `/horoscope`, `/automod`, `/level_config`, `/setchannel`, `/removechannel`.
- `!lenh`: chủ bot (`OWNER_IDS`) nhắn riêng, hoặc gõ trong server thì bot gửi bảng lệnh qua DM.

## v9.0.0
- `/think question:<câu hỏi>`: trả lời sau khi suy nghĩ kỹ (chậm hơn chat thường).
- Khi được @, bot chú ý tin ngay trước của người hỏi. Chỉ @bot không kèm chữ cũng được.
- Bấm "Trả lời" tin của bot (kể cả tin đăng bằng `/say`, kể cả tắt ping): bot đọc tin đó cùng câu hỏi.
- Nhanh hơn: ngữ cảnh gọn hơn (20 tin / 2500 ký tự), model treo quá `CHAT_TIMEOUT` (20s) thì đổi model.

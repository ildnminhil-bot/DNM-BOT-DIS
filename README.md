# Bot Discord + Gemini — v7.0.0

Bot AI tiếng Việt kèm bộ công cụ quản lý server. Chạy được trên Render (gói free).

## Có gì mới ở v7.0.0
- **Nối từ có kiểm tra nghĩa**: từ phải đúng 2 tiếng, nối đúng tiếng cuối, chưa dùng, không tục, và *có nghĩa rõ ràng* thì mới được tính.
  Thứ tự kiểm tra: admin cho/cấm → từ điển `data/tu_dien.txt` → cache → hỏi Gemini. AI lỗi/mất mạng thì bot báo ⚠️ và **không tính lượt** (không cho qua bừa).
  Trạng thái ván chơi được lưu, restart bot không mất.
- **Chủ bot điều khiển qua tin nhắn riêng (DM)**: thông báo, ban/kick/mute, gửi tin, sao lưu… Lệnh `/thongbao` đã bỏ.
- **Quản lý**: AutoMod (từ tục, link mời, spam, tag hàng loạt — mặc định TẮT, bật bằng `/automod`), warn/unwarn, mute/kick/ban có kiểm tra phân cấp role, khóa kênh, giao/thu role, danh sách ban, log tin nhắn xóa/sửa, báo cáo vi phạm, `/serverconfig`.
- **Level/XP** (mặc định tắt, bật bằng `/level_cauhinh`), **chào mừng/tạm biệt/auto-role**, `/help` dạng menu, `/afk`, `/roleinfo`, `/channelinfo`, thêm game vui (`/rps`, `/choose`, `/rate`, `/ship`).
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
| `!trangthai: nội dung` | đổi trạng thái bot (`mặc định` để trả về) |
| `!thongke` · `!dongbo` | thống kê · đồng bộ lệnh `/` |
| `!saoluu` · `!khoiphuc` (kèm file) | sao lưu / khôi phục dữ liệu |
| `!lenh` | xem lại bảng này |

Vì sao các lệnh còn lại cần dấu `!`: để câu chat thường như "ban đầu mình…" không bị hiểu nhầm là lệnh.

## Thiết lập kênh
`/setkenh` chọn kênh cho: `announce` (thông báo), `selfrole`, `wordchain`, `modlog`, `welcome`, `goodbye`.
Không đặt thì bot tự tìm kênh theo tên (vd `thông-báo`, `nối-từ`, `mod-log`).

## Biến môi trường
Xem `.env.example`. Bắt buộc: `DISCORD_TOKEN`, `GEMINI_API_KEY`, `OWNER_IDS`. Mới ở v7: `BACKUP_INTERVAL_HOURS`, `WORDCHAIN_MODE`, `WORDCHAIN_AI_CHECK`, `WORDLIST_PATH`, `WORDCHAIN_AI_MAX_TOKENS`, `WORDCHAIN_AI_TIMEOUT`. Biến `ANNOUNCE_PERMISSION` không còn dùng.

## Triển khai trên Render
1. Đẩy toàn bộ thư mục này lên GitHub (giữ nguyên `cogs/` và `data/`), tạo Web Service từ `render.yaml`.
2. Điền `DISCORD_TOKEN`, `GEMINI_API_KEY`, `OWNER_IDS`.
3. Developer Portal → Bot: bật **Server Members Intent** và **Message Content Intent** (cần cho chào mừng, level, nối từ, AutoMod).
4. Sau khi deploy, nhắn riêng bot `!lenh`, rồi trong server dùng `/help`.

**Về dữ liệu:** Render free dùng ổ đĩa tạm nên mỗi lần deploy mới sẽ mất DB. Bot tự DM file sao lưu mỗi 24 giờ; sau khi deploy xong, gửi lại file đó cho bot kèm `!khoiphuc` là lấy lại hết. Nên `!saoluu` thủ công ngay trước khi deploy.

## Kiểm thử
`python test_bot.py` (kiểm tra cú pháp, nạp cogs, giới hạn lệnh slash, bộ lọc, lệnh DM, luồng nối từ, SQLite, sao lưu/khôi phục).

"""
Giữ dữ liệu trên Render free (ổ đĩa bị xóa mỗi lần restart / ngủ / deploy):
- send_backup: gửi file sao lưu vào DM chủ bot (định kỳ, trước khi tắt, sau /deletedata).
- restore_latest: khởi động mà DB trống -> tự lấy file sao lưu mới nhất bot đã gửi và khôi phục.
"""
import asyncio
import io
import os
import re
import shutil
import tempfile
import time
import zipfile

import discord

import config
import db

BACKUP_NAME = re.compile(r"^bot_data_\d{8}_\d{6}\.db\.zip$")
MAX_DB_BYTES = 100 * 1024 * 1024
# True khi khôi phục tự động bị lỗi: ngừng tự sao lưu để bản trống không đè lên bản tốt
blocked = False


def _zip_file(src: str, dest: str):
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(src, os.path.basename(src))


async def build_backup():
    """(đường_dẫn_zip|None, thư_mục_tạm, mô_tả). Người gọi tự xóa thư mục tạm."""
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
    summary = (f"{size / 1024:.0f} KB · {counts.get('chat_history', 0)} tin chat · "
               f"{counts.get('warns', 0)} cảnh cáo · {counts.get('levels', 0)} người có XP")
    return zip_path, tmpdir, summary


async def _owner(bot, uid: int):
    return bot.get_user(uid) or await bot.fetch_user(uid)


async def send_backup(bot, label: str = "Sao lưu tự động") -> bool:
    """Gửi (im lặng, không kêu thông báo) file sao lưu cho các chủ bot."""
    if blocked or not config.OWNER_IDS:
        return False
    path, tmpdir, summary = await build_backup()
    sent = False
    try:
        for uid in config.OWNER_IDS:
            try:
                user = await _owner(bot, uid)
                if path is None:
                    await user.send(f"⚠️ Sao lưu thất bại: {summary}")
                else:
                    await user.send(f"💾 **{label}** ({summary})", file=discord.File(path), silent=True)
                    sent = True
            except (discord.Forbidden, discord.HTTPException, discord.NotFound) as e:
                print(f"[BACKUP] Không gửi được cho {uid}: {e}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return sent


async def _find_latest(bot):
    newest, failed = None, False
    for uid in config.OWNER_IDS:
        try:
            user = await _owner(bot, uid)
            channel = user.dm_channel or await user.create_dm()
            async for msg in channel.history(limit=200):
                if msg.author.id != bot.user.id:
                    continue   # chỉ tin file do chính bot tạo
                att = next((a for a in msg.attachments if BACKUP_NAME.match(a.filename)), None)
                if att is not None:
                    if newest is None or msg.created_at > newest[0]:
                        newest = (msg.created_at, att)
                    break
        except Exception as e:  # noqa: BLE001
            failed = True
            print(f"[KHOI PHUC] Không đọc được DM của {uid}: {type(e).__name__}")
    return newest, failed


async def restore_latest(bot) -> str:
    """Trả về 'restored' | 'none' (chưa có bản sao lưu) | 'failed'."""
    global blocked
    if not config.OWNER_IDS:
        print("[KHOI PHUC] Chưa đặt OWNER_IDS nên không tự sao lưu / khôi phục được.")
        return "none"
    newest, failed = await _find_latest(bot)
    if newest is None:
        blocked = failed
        return "failed" if failed else "none"
    tmpdir = tempfile.mkdtemp(prefix="botrestore_")
    try:
        raw = await newest[1].read()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            name = next(n for n in z.namelist() if n.endswith(".db"))
            if z.getinfo(name).file_size > MAX_DB_BYTES:
                raise ValueError("file dữ liệu quá lớn")
            data = z.read(name)
        path = os.path.join(tmpdir, "restore.db")
        with open(path, "wb") as f:
            f.write(data)
        ok, why = await db.validate_backup(path)
        if not ok:
            raise ValueError(why)
        await db.restore_backup(path)
        blocked = False
        print(f"[KHOI PHUC] Đã khôi phục từ {newest[1].filename}")
        return "restored"
    except Exception as e:  # noqa: BLE001
        blocked = True
        print(f"[KHOI PHUC LOI] {type(e).__name__}: {e}")
        return "failed"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

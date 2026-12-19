"""
Lưu trữ dữ liệu bền vững bằng SQLite (aiosqlite) - thay cho RAM.

Dữ liệu (lịch sử chat, cảnh cáo, nhắc nhở, cấu hình kênh, từ điển nối từ,
level...) nằm trong 1 file SQLite (config.DB_PATH) nên sống sót qua những lần
process restart (vd Render free cho service "ngủ" rồi "thức dậy").

Lưu ý quan trọng khi chạy trên Render gói free:
- Ổ đĩa là "ephemeral": file bot_data.db CHỈ mất khi có BẢN DEPLOY MỚI.
- Cách chống mất dữ liệu: bot tự DM file sao lưu cho chủ bot (xem cogs/owner.py,
  lệnh `!saoluu` / `!khoiphuc`). Hoặc dùng Persistent Disk / PostgreSQL.
"""
import asyncio
import os
import shutil
import sqlite3
import time
from typing import Optional

import aiosqlite

import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_history_key ON chat_history(channel_id, user_id, id);

CREATE TABLE IF NOT EXISTS user_settings (
    user_id INTEGER PRIMARY KEY,
    language TEXT NOT NULL,
    persona TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS warns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_warns_key ON warns(guild_id, user_id);

CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    guild_id INTEGER,
    message TEXT NOT NULL,
    dm INTEGER NOT NULL,
    fire_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS channel_config (
    guild_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    channel_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, key)
);

CREATE TABLE IF NOT EXISTS active_channels (
    channel_id INTEGER PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS self_roles (
    guild_id INTEGER NOT NULL,
    role_id INTEGER NOT NULL,
    label TEXT NOT NULL,
    emoji TEXT,
    PRIMARY KEY (guild_id, role_id)
);

CREATE TABLE IF NOT EXISTS wordchain_scores (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    score INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS wordchain_used_words (
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    word TEXT NOT NULL,
    PRIMARY KEY (guild_id, channel_id, word)
);

CREATE TABLE IF NOT EXISTS kv_store (
    guild_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (guild_id, key)
);

-- Từ điển nối từ. guild_id = 0: cache toàn cục (kết quả AI); guild_id > 0: admin
-- ghi đè riêng cho server đó (cho phép / cấm 1 từ).
CREATE TABLE IF NOT EXISTS word_dictionary (
    guild_id INTEGER NOT NULL,
    word TEXT NOT NULL,
    valid INTEGER NOT NULL,
    meaning TEXT,
    source TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (guild_id, word)
);

-- Level / XP
CREATE TABLE IF NOT EXISTS levels (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    xp INTEGER NOT NULL DEFAULT 0,
    messages INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_levels_top ON levels(guild_id, xp DESC);

CREATE TABLE IF NOT EXISTS level_rewards (
    guild_id INTEGER NOT NULL,
    level INTEGER NOT NULL,
    role_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, level)
);
"""

# Các bảng bắt buộc phải có để coi 1 file là bản sao lưu hợp lệ
REQUIRED_TABLES = {"user_settings", "warns", "channel_config"}
COUNT_TABLES = (
    "chat_history", "warns", "reminders", "channel_config", "self_roles",
    "wordchain_scores", "word_dictionary", "levels", "kv_store",
)


async def init_db() -> bool:
    """Tạo bảng nếu chưa có. Trả về True nếu file DB vừa được TẠO MỚI (chưa từng tồn tại)."""
    folder = os.path.dirname(os.path.abspath(config.DB_PATH))
    os.makedirs(folder, exist_ok=True)
    created = not os.path.exists(config.DB_PATH)
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.executescript(_SCHEMA)
        await conn.commit()
    return created


# ==================== Chat history (ai_chat) ====================
async def add_chat_message(channel_id: int, user_id: int, role: str, content: str, keep_last: int):
    """Thêm 1 dòng lịch sử và chỉ giữ lại tối đa `keep_last` dòng gần nhất
    cho mỗi cặp (channel_id, user_id)."""
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute(
            "INSERT INTO chat_history (channel_id, user_id, role, content, created_at) VALUES (?,?,?,?,?)",
            (channel_id, user_id, role, content, time.time()),
        )
        await conn.execute(
            """
            DELETE FROM chat_history
            WHERE channel_id=? AND user_id=? AND id NOT IN (
                SELECT id FROM chat_history
                WHERE channel_id=? AND user_id=?
                ORDER BY id DESC LIMIT ?
            )
            """,
            (channel_id, user_id, channel_id, user_id, keep_last),
        )
        await conn.commit()


async def get_chat_history(channel_id: int, user_id: int, limit: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT role, content FROM chat_history WHERE channel_id=? AND user_id=? ORDER BY id ASC LIMIT ?",
            (channel_id, user_id, limit),
        )
        rows = await cur.fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in rows]


async def clear_chat_history(channel_id: int, user_id: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute("DELETE FROM chat_history WHERE channel_id=? AND user_id=?", (channel_id, user_id))
        await conn.commit()


async def clear_all_user_data(user_id: int):
    """Dùng cho /reset: xoá toàn bộ lịch sử + cài đặt của 1 người."""
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute("DELETE FROM chat_history WHERE user_id=?", (user_id,))
        await conn.execute("DELETE FROM user_settings WHERE user_id=?", (user_id,))
        await conn.commit()


# ==================== User settings (ngôn ngữ, persona) ====================
async def get_user_settings(user_id: int) -> Optional[dict]:
    async with aiosqlite.connect(config.DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute("SELECT language, persona FROM user_settings WHERE user_id=?", (user_id,))
        row = await cur.fetchone()
        return {"language": row["language"], "persona": row["persona"]} if row else None


async def get_user_settings_or_default(user_id: int) -> dict:
    return await get_user_settings(user_id) or {
        "language": config.DEFAULT_LANGUAGE,
        "persona": config.DEFAULT_PERSONA,
    }


async def set_user_setting(user_id: int, key: str, value: str):
    current = await get_user_settings_or_default(user_id)
    current[key] = value
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute(
            """
            INSERT INTO user_settings (user_id, language, persona) VALUES (?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET language=excluded.language, persona=excluded.persona
            """,
            (user_id, current["language"], current["persona"]),
        )
        await conn.commit()


# ==================== Warns (moderation) ====================
async def add_warn(guild_id: int, user_id: int, reason: str) -> int:
    """Thêm 1 cảnh cáo, trả về tổng số cảnh cáo hiện tại."""
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute(
            "INSERT INTO warns (guild_id, user_id, reason, created_at) VALUES (?,?,?,?)",
            (guild_id, user_id, reason, time.time()),
        )
        await conn.commit()
        cur = await conn.execute("SELECT COUNT(*) FROM warns WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        (count,) = await cur.fetchone()
        return count


async def get_warns(guild_id: int, user_id: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT id, reason, created_at FROM warns WHERE guild_id=? AND user_id=? ORDER BY id ASC",
            (guild_id, user_id),
        )
        return [dict(r) for r in await cur.fetchall()]


async def delete_warn(guild_id: int, user_id: int, warn_id: int) -> bool:
    """Xoá 1 cảnh cáo theo id (phải đúng server + đúng người). Trả về True nếu có xoá."""
    async with aiosqlite.connect(config.DB_PATH) as conn:
        cur = await conn.execute(
            "DELETE FROM warns WHERE id=? AND guild_id=? AND user_id=?", (warn_id, guild_id, user_id)
        )
        await conn.commit()
        return cur.rowcount > 0


async def clear_warns(guild_id: int, user_id: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute("DELETE FROM warns WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        await conn.commit()


# ==================== Reminders ====================
async def add_reminder(user_id: int, channel_id: int, guild_id, message: str, dm: bool, fire_at: float) -> int:
    async with aiosqlite.connect(config.DB_PATH) as conn:
        cur = await conn.execute(
            "INSERT INTO reminders (user_id, channel_id, guild_id, message, dm, fire_at) VALUES (?,?,?,?,?,?)",
            (user_id, channel_id, guild_id, message, int(dm), fire_at),
        )
        await conn.commit()
        return cur.lastrowid


async def get_all_reminders():
    async with aiosqlite.connect(config.DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute("SELECT * FROM reminders")
        rows = await cur.fetchall()
        return [
            {
                "id": r["id"],
                "user_id": r["user_id"],
                "channel_id": r["channel_id"],
                "guild_id": r["guild_id"],
                "message": r["message"],
                "dm": bool(r["dm"]),
                "fire_at": r["fire_at"],
            }
            for r in rows
        ]


async def delete_reminder(reminder_id: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute("DELETE FROM reminders WHERE id=?", (reminder_id,))
        await conn.commit()


# ==================== Channel config (map tên -> kênh) ====================
async def set_channel(guild_id: int, key: str, channel_id: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute(
            """
            INSERT INTO channel_config (guild_id, key, channel_id) VALUES (?,?,?)
            ON CONFLICT(guild_id, key) DO UPDATE SET channel_id=excluded.channel_id
            """,
            (guild_id, key, channel_id),
        )
        await conn.commit()


async def get_channel_id(guild_id: int, key: str) -> Optional[int]:
    async with aiosqlite.connect(config.DB_PATH) as conn:
        cur = await conn.execute("SELECT channel_id FROM channel_config WHERE guild_id=? AND key=?", (guild_id, key))
        row = await cur.fetchone()
        return row[0] if row else None


async def delete_channel(guild_id: int, key: str):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute("DELETE FROM channel_config WHERE guild_id=? AND key=?", (guild_id, key))
        await conn.commit()


# ==================== Active channels (/chaton - /chatoff) ====================
async def add_active_channel(channel_id: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute("INSERT OR IGNORE INTO active_channels (channel_id) VALUES (?)", (channel_id,))
        await conn.commit()


async def remove_active_channel(channel_id: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute("DELETE FROM active_channels WHERE channel_id=?", (channel_id,))
        await conn.commit()


async def get_active_channels() -> set:
    async with aiosqlite.connect(config.DB_PATH) as conn:
        cur = await conn.execute("SELECT channel_id FROM active_channels")
        rows = await cur.fetchall()
        return {r[0] for r in rows}


# ==================== Self roles (kênh nhận-role) ====================
async def add_self_role(guild_id: int, role_id: int, label: str, emoji: Optional[str]):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute(
            """
            INSERT INTO self_roles (guild_id, role_id, label, emoji) VALUES (?,?,?,?)
            ON CONFLICT(guild_id, role_id) DO UPDATE SET label=excluded.label, emoji=excluded.emoji
            """,
            (guild_id, role_id, label, emoji),
        )
        await conn.commit()


async def remove_self_role(guild_id: int, role_id: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute("DELETE FROM self_roles WHERE guild_id=? AND role_id=?", (guild_id, role_id))
        await conn.commit()


async def list_self_roles(guild_id: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute("SELECT role_id, label, emoji FROM self_roles WHERE guild_id=?", (guild_id,))
        return [dict(r) for r in await cur.fetchall()]


# ==================== Word chain - nối từ (kênh nối-từ) ====================
async def add_wordchain_score(guild_id: int, user_id: int, delta: int = 1):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute(
            """
            INSERT INTO wordchain_scores (guild_id, user_id, score) VALUES (?,?,?)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET score = score + excluded.score
            """,
            (guild_id, user_id, delta),
        )
        await conn.commit()


async def get_wordchain_leaderboard(guild_id: int, limit: int = 10):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT user_id, score FROM wordchain_scores WHERE guild_id=? ORDER BY score DESC LIMIT ?",
            (guild_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def add_used_word(guild_id: int, channel_id: int, word: str):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute(
            "INSERT OR IGNORE INTO wordchain_used_words (guild_id, channel_id, word) VALUES (?,?,?)",
            (guild_id, channel_id, word),
        )
        await conn.commit()


async def is_word_used(guild_id: int, channel_id: int, word: str) -> bool:
    async with aiosqlite.connect(config.DB_PATH) as conn:
        cur = await conn.execute(
            "SELECT 1 FROM wordchain_used_words WHERE guild_id=? AND channel_id=? AND word=?",
            (guild_id, channel_id, word),
        )
        return (await cur.fetchone()) is not None


async def reset_wordchain(guild_id: int, channel_id: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute(
            "DELETE FROM wordchain_used_words WHERE guild_id=? AND channel_id=?", (guild_id, channel_id)
        )
        await conn.commit()


# ---- Từ điển nối từ ----
async def get_word(guild_id: int, word: str) -> Optional[dict]:
    """Tra 1 từ: ưu tiên ghi đè riêng của server (admin), nếu không có thì lấy cache toàn cục."""
    async with aiosqlite.connect(config.DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            """
            SELECT guild_id, word, valid, meaning, source, created_at FROM word_dictionary
            WHERE word=? AND guild_id IN (?, 0) ORDER BY guild_id DESC LIMIT 1
            """,
            (word, guild_id),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def set_word(guild_id: int, word: str, valid: bool, meaning: str, source: str):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute(
            """
            INSERT INTO word_dictionary (guild_id, word, valid, meaning, source, created_at) VALUES (?,?,?,?,?,?)
            ON CONFLICT(guild_id, word) DO UPDATE SET valid=excluded.valid, meaning=excluded.meaning,
                source=excluded.source, created_at=excluded.created_at
            """,
            (guild_id, word, int(valid), meaning, source, time.time()),
        )
        await conn.commit()


async def delete_word(guild_id: int, word: str) -> bool:
    async with aiosqlite.connect(config.DB_PATH) as conn:
        cur = await conn.execute("DELETE FROM word_dictionary WHERE guild_id=? AND word=?", (guild_id, word))
        await conn.commit()
        return cur.rowcount > 0


async def list_words(guild_id: int, limit: int = 30):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT word, valid, meaning, source FROM word_dictionary WHERE guild_id=? ORDER BY created_at DESC LIMIT ?",
            (guild_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def count_words(guild_id: int) -> int:
    async with aiosqlite.connect(config.DB_PATH) as conn:
        cur = await conn.execute("SELECT COUNT(*) FROM word_dictionary WHERE guild_id=?", (guild_id,))
        (n,) = await cur.fetchone()
        return n


# ==================== Key-value chung ====================
async def set_kv(guild_id: int, key: str, value: str):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute(
            """
            INSERT INTO kv_store (guild_id, key, value) VALUES (?,?,?)
            ON CONFLICT(guild_id, key) DO UPDATE SET value=excluded.value
            """,
            (guild_id, key, value),
        )
        await conn.commit()


async def get_kv(guild_id: int, key: str) -> Optional[str]:
    async with aiosqlite.connect(config.DB_PATH) as conn:
        cur = await conn.execute("SELECT value FROM kv_store WHERE guild_id=? AND key=?", (guild_id, key))
        row = await cur.fetchone()
        return row[0] if row else None


async def delete_kv(guild_id: int, key: str):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute("DELETE FROM kv_store WHERE guild_id=? AND key=?", (guild_id, key))
        await conn.commit()


async def list_kv_prefix(prefix: str, guild_id: Optional[int] = None):
    """Liệt kê (guild_id, key, value) có key bắt đầu bằng `prefix` (mọi server nếu guild_id=None)."""
    like = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    async with aiosqlite.connect(config.DB_PATH) as conn:
        if guild_id is None:
            cur = await conn.execute(
                "SELECT guild_id, key, value FROM kv_store WHERE key LIKE ? ESCAPE '\\'", (like,)
            )
        else:
            cur = await conn.execute(
                "SELECT guild_id, key, value FROM kv_store WHERE guild_id=? AND key LIKE ? ESCAPE '\\'",
                (guild_id, like),
            )
        return [(r[0], r[1], r[2]) for r in await cur.fetchall()]


# ==================== Level / XP ====================
async def add_xp(guild_id: int, user_id: int, amount: int) -> dict:
    """Cộng XP + đếm tin nhắn. Trả về {'xp': tổng xp mới, 'messages': tổng tin}."""
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute(
            """
            INSERT INTO levels (guild_id, user_id, xp, messages) VALUES (?,?,?,1)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET xp = xp + excluded.xp, messages = messages + 1
            """,
            (guild_id, user_id, amount),
        )
        cur = await conn.execute("SELECT xp, messages FROM levels WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        row = await cur.fetchone()
        await conn.commit()
        return {"xp": row[0], "messages": row[1]}


async def get_level_row(guild_id: int, user_id: int) -> Optional[dict]:
    async with aiosqlite.connect(config.DB_PATH) as conn:
        cur = await conn.execute("SELECT xp, messages FROM levels WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        row = await cur.fetchone()
        return {"xp": row[0], "messages": row[1]} if row else None


async def set_xp(guild_id: int, user_id: int, xp: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute(
            """
            INSERT INTO levels (guild_id, user_id, xp, messages) VALUES (?,?,?,0)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET xp = excluded.xp
            """,
            (guild_id, user_id, max(0, xp)),
        )
        await conn.commit()


async def get_rank_position(guild_id: int, user_id: int) -> int:
    """Thứ hạng (1 = cao nhất). 0 nếu chưa có dữ liệu."""
    async with aiosqlite.connect(config.DB_PATH) as conn:
        cur = await conn.execute("SELECT xp FROM levels WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        row = await cur.fetchone()
        if not row:
            return 0
        cur = await conn.execute("SELECT COUNT(*) FROM levels WHERE guild_id=? AND xp > ?", (guild_id, row[0]))
        (ahead,) = await cur.fetchone()
        return ahead + 1


async def top_levels(guild_id: int, limit: int = 10):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT user_id, xp, messages FROM levels WHERE guild_id=? ORDER BY xp DESC LIMIT ?",
            (guild_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def reset_levels(guild_id: int, user_id: Optional[int] = None):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        if user_id is None:
            await conn.execute("DELETE FROM levels WHERE guild_id=?", (guild_id,))
        else:
            await conn.execute("DELETE FROM levels WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        await conn.commit()


async def set_level_reward(guild_id: int, level: int, role_id: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute(
            """
            INSERT INTO level_rewards (guild_id, level, role_id) VALUES (?,?,?)
            ON CONFLICT(guild_id, level) DO UPDATE SET role_id=excluded.role_id
            """,
            (guild_id, level, role_id),
        )
        await conn.commit()


async def remove_level_reward(guild_id: int, level: int) -> bool:
    async with aiosqlite.connect(config.DB_PATH) as conn:
        cur = await conn.execute("DELETE FROM level_rewards WHERE guild_id=? AND level=?", (guild_id, level))
        await conn.commit()
        return cur.rowcount > 0


async def list_level_rewards(guild_id: int):
    async with aiosqlite.connect(config.DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT level, role_id FROM level_rewards WHERE guild_id=? ORDER BY level ASC", (guild_id,)
        )
        return [dict(r) for r in await cur.fetchall()]


# ==================== Sao lưu / khôi phục / thống kê ====================
def _backup_sync(dest: str):
    src = sqlite3.connect(config.DB_PATH)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)  # bản sao nhất quán, an toàn kể cả khi bot đang ghi
        finally:
            dst.close()
    finally:
        src.close()


async def make_backup(dest: str):
    await asyncio.to_thread(_backup_sync, dest)


def _validate_sync(path: str):
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except OSError as e:
        return False, f"không đọc được file ({e})"
    if head != b"SQLite format 3\x00":
        return False, "không phải file SQLite"
    conn = None
    try:
        conn = sqlite3.connect(path)
        res = conn.execute("PRAGMA integrity_check").fetchone()
        if not res or res[0] != "ok":
            return False, "file SQLite bị hỏng (integrity_check lỗi)"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.DatabaseError as e:
        return False, f"không mở được ({e})"
    finally:
        if conn is not None:
            conn.close()
    missing = REQUIRED_TABLES - tables
    if missing:
        return False, f"thiếu bảng: {', '.join(sorted(missing))} (không phải DB của bot này?)"
    return True, "ok"


async def validate_backup(path: str):
    """Trả về (ok, thông báo)."""
    return await asyncio.to_thread(_validate_sync, path)


def _restore_sync(src_path: str):
    dest = os.path.abspath(config.DB_PATH)
    folder = os.path.dirname(dest)
    os.makedirs(folder, exist_ok=True)
    safety = None
    if os.path.exists(dest):
        safety = dest + ".bak"
        shutil.copyfile(dest, safety)  # giữ lại bản cũ phòng khi khôi phục nhầm
    tmp = dest + ".restore_tmp"
    shutil.copyfile(src_path, tmp)
    os.replace(tmp, dest)  # thay thế nguyên tử; mọi truy vấn sau đó mở file mới
    return safety


async def restore_backup(src_path: str):
    """Thay DB hiện tại bằng file đã kiểm tra. Trả về đường dẫn bản .bak của DB cũ (hoặc None)."""
    safety = await asyncio.to_thread(_restore_sync, src_path)
    await init_db()  # bản sao lưu cũ có thể thiếu bảng mới
    return safety


def _counts_sync():
    out = {}
    try:
        conn = sqlite3.connect(config.DB_PATH)
    except sqlite3.DatabaseError:
        return out
    try:
        for t in COUNT_TABLES:
            try:
                out[t] = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]  # noqa: S608 - tên bảng cố định
            except sqlite3.DatabaseError:
                out[t] = 0
    finally:
        conn.close()
    return out


async def table_counts() -> dict:
    return await asyncio.to_thread(_counts_sync)


def db_size_bytes() -> int:
    try:
        return os.path.getsize(config.DB_PATH)
    except OSError:
        return 0


async def delete_guild_data(guild_id: int, channel_ids=()) -> dict:
    """Xóa toàn bộ dữ liệu của một server (mọi bảng có cột guild_id + kênh tự chat). Trả về {bảng: số dòng đã xóa}."""
    removed = {}
    async with aiosqlite.connect(config.DB_PATH) as conn:
        cur = await conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
        tables = [r[0] for r in await cur.fetchall()]
        for t in tables:
            cur = await conn.execute(f'PRAGMA table_info("{t}")')
            cols = [r[1] for r in await cur.fetchall()]
            if "guild_id" in cols and guild_id != 0:
                c = await conn.execute(f'DELETE FROM "{t}" WHERE guild_id=?', (guild_id,))
                removed[t] = c.rowcount
            elif t == "active_channels" and "channel_id" in cols:
                for cid in channel_ids:
                    await conn.execute("DELETE FROM active_channels WHERE channel_id=?", (cid,))
        await conn.commit()
    return {k: v for k, v in removed.items() if v}

"""
Luu tru du lieu ben vung bang SQLite (aiosqlite) - thay cho RAM.

Vi sao can file nay: ban dau bot luu lich su chat, canh cao (warn), nhac nho...
trong cac bien Python (dict/deque) nen MOI LAN PROCESS RESTART (vi du Render free
cho web service "ngu" sau 15 phut khong co request roi "thuc day" lai khi co
request moi) la mat sach. Chuyen sang file SQLite (config.DB_PATH) giup du lieu
song sot qua nhung lan restart do, vi file nam tren cung mot dia cung cua
container.

Luu y quan trong (xem them README.md muc "Luu tru du lieu"):
- Tren Render free, dia la "ephemeral": no CHI mat khi co BAN DEPLOY MOI (push
  code / bam Manual Deploy), vi Render tao container hoan toan moi luc do.
  Giua cac lan container tu ngu/thuc day, file bot_data.db van con.
- Neu can du lieu song sot qua ca nhung lan deploy, phai doi sang database
  ngoai nhu PostgreSQL (README co huong dan nhanh).
"""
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
"""


async def init_db():
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.executescript(_SCHEMA)
        await conn.commit()


# ==================== Chat history (ai_chat) ====================
async def add_chat_message(channel_id: int, user_id: int, role: str, content: str, keep_last: int):
    """Them 1 dong lich su va chi giu lai toi da `keep_last` dong gan nhat
    cho moi cap (channel_id, user_id)."""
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
    """Dung cho /reset: xoa toan bo lich su + cai dat cua 1 nguoi."""
    async with aiosqlite.connect(config.DB_PATH) as conn:
        await conn.execute("DELETE FROM chat_history WHERE user_id=?", (user_id,))
        await conn.execute("DELETE FROM user_settings WHERE user_id=?", (user_id,))
        await conn.commit()


# ==================== User settings (ngon ngu, persona) ====================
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
    """Them 1 canh cao, tra ve tong so canh cao hien tai."""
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
            "SELECT reason, created_at FROM warns WHERE guild_id=? AND user_id=? ORDER BY id ASC",
            (guild_id, user_id),
        )
        return [dict(r) for r in await cur.fetchall()]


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


# ==================== Channel config (map ten -> kenh) ====================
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


# ==================== Self roles (kenh nhan-role) ====================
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


# ==================== Word chain - noi tu (kenh noi-tu) ====================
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


# ==================== Key-value chung (vi du: ghi nho message id cua bang chon role) ====================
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

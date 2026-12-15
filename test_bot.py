"""
Script tu kiem tra loi - CHAY SAU MOI LAN SUA CODE:
    python test_bot.py

Kiem tra: cu phap, import, nap cogs, dang ky lenh slash, bo loc tu cam,
parse thoi gian nhac nho, chia tin nhan dai, va cac ham doc/ghi SQLite (db.py).
Khong can token that; dung 1 file SQLite tam rieng (xoa sau khi test xong).
"""
import asyncio
import glob
import os
import py_compile
import sys
import types

TEST_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_test_bot_data.db")
os.environ.setdefault("DISCORD_TOKEN", "test-dummy")
os.environ.setdefault("GEMINI_API_KEY", "test-dummy")
os.environ["DB_PATH"] = TEST_DB
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if os.path.exists(TEST_DB):
    os.remove(TEST_DB)

PASS = 0
FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


print("== 1. Bien dich cu phap ==")
for f in sorted(glob.glob(os.path.join(os.path.dirname(__file__), "**", "*.py"), recursive=True)):
    try:
        py_compile.compile(f, doraise=True)
        check(f"compile {os.path.basename(f)}", True)
    except py_compile.PyCompileError as e:
        check(f"compile {os.path.basename(f)}", False, str(e))

print("== 2. Import config, db & main ==")
try:
    import config
    check("import config", True)
except Exception as e:
    check("import config", False, str(e))
    sys.exit(1)

try:
    import db
    check("import db", True)
except Exception as e:
    check("import db", False, str(e))
    sys.exit(1)

try:
    import main
    check("import main (khong chay bot)", True)
except Exception as e:
    check("import main", False, str(e))
    sys.exit(1)

print("== 3. Nap 6 cogs ==")
import asyncio
async def _load():
    await db.init_db()  # cac cog doc du lieu cu ngay trong cog_load()
    for ext in ("cogs.ai_chat", "cogs.moderation", "cogs.reminders", "cogs.fun", "cogs.utility", "cogs.channels"):
        await main.bot.load_extension(ext)
    return len(main.bot.cogs)
try:
    n = asyncio.run(_load())
    check("nap cogs", n == 6, f"nap duoc {n}")
except Exception as e:
    check("nap cogs", False, str(e))

print("== 4. Lenh slash ==")
try:
    cmds = [c.name for c in main.bot.tree.get_commands()]
    need = {
        "chaton", "chatoff", "warn", "ban", "remind", "8ball", "poll", "help", "ping",
        "thongbao", "setkenh", "role_them", "role_xoa", "role_panel", "noitu_reset", "noitu_bxh",
    }
    check("du lenh slash", need.issubset(set(cmds)), f"thieu: {need - set(cmds)}")
except Exception as e:
    check("du lenh slash", False, str(e))

print("== 4b. Cau hinh Render ==")
_yaml = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "render.yaml"), encoding="utf-8").read()
check("render.yaml ghim PYTHON_VERSION", "PYTHON_VERSION" in _yaml)
check("render.yaml health check", "healthCheckPath" in _yaml)
check("AIChat.active_channels la set", isinstance(getattr(main.bot.get_cog("AIChat"), "active_channels", None), set))
check("Reminders.reminders la list", isinstance(getattr(main.bot.get_cog("Reminders"), "reminders", None), list))

print("== 5. Logic: bo loc tu cam ==")
try:
    from cogs.moderation import find_bad_words
    check("bat tu cam", len(find_bad_words("mày ngu quá")) > 0)
    check("bat tu cam (anh)", len(find_bad_words("what the fuck")) > 0)
    check("khong ban oan", len(find_bad_words("giao dien rat dep")) == 0)
except Exception as e:
    check("bo loc tu cam", False, str(e))

print("== 6. Logic: parse thoi gian ==")
try:
    from cogs.reminders import Reminders
    check("10m -> 600", Reminders.parse_time("10m") == 600)
    check("2h -> 7200", Reminders.parse_time("2h") == 7200)
    check("abc -> None", Reminders.parse_time("abc") is None)
except Exception as e:
    check("parse thoi gian", False, str(e))

print("== 7. Logic: resolve_channel / goc khong dau ==")
try:
    from cogs.channels import _strip_accents
    check("bo dau dung", _strip_accents("thông-báo") == "thong-bao")
except Exception as e:
    check("resolve_channel", False, str(e))

print("== 8. db.py: doc/ghi SQLite tam ==")
async def _db_checks():
    await db.init_db()

    # user settings
    default = await db.get_user_settings_or_default(111)
    assert default["language"] == config.DEFAULT_LANGUAGE
    await db.set_user_setting(111, "language", "English")
    updated = await db.get_user_settings(111)
    check("user_settings luu duoc", updated["language"] == "English")

    # chat history + prune
    for i in range(5):
        await db.add_chat_message(1, 111, "user", f"msg{i}", keep_last=4)
    hist = await db.get_chat_history(1, 111, limit=10)
    check("chat_history gioi han keep_last", len(hist) == 4, f"co {len(hist)} dong")
    await db.clear_chat_history(1, 111)
    hist2 = await db.get_chat_history(1, 111, limit=10)
    check("clear_chat_history", len(hist2) == 0)

    # warns
    c1 = await db.add_warn(999, 222, "ly do 1")
    c2 = await db.add_warn(999, 222, "ly do 2")
    check("warn count tang dan", c1 == 1 and c2 == 2, f"{c1},{c2}")
    rows = await db.get_warns(999, 222)
    check("get_warns tra ve dung so dong", len(rows) == 2)
    await db.clear_warns(999, 222)
    rows2 = await db.get_warns(999, 222)
    check("clear_warns xoa sach", len(rows2) == 0)

    # reminders
    rid = await db.add_reminder(333, 444, 999, "uong nuoc", False, 123456.0)
    all_r = await db.get_all_reminders()
    check("add_reminder luu duoc", any(r["id"] == rid for r in all_r))
    await db.delete_reminder(rid)
    all_r2 = await db.get_all_reminders()
    check("delete_reminder xoa duoc", not any(r["id"] == rid for r in all_r2))

    # channel config
    await db.set_channel(999, "announce", 555)
    cid = await db.get_channel_id(999, "announce")
    check("channel_config luu/doc dung", cid == 555)

    # active channels
    await db.add_active_channel(777)
    active = await db.get_active_channels()
    check("active_channels them duoc", 777 in active)
    await db.remove_active_channel(777)
    active2 = await db.get_active_channels()
    check("active_channels xoa duoc", 777 not in active2)

    # self roles
    await db.add_self_role(999, 1001, "Gamer", "🎮")
    roles = await db.list_self_roles(999)
    check("self_roles them duoc", any(r["role_id"] == 1001 for r in roles))
    await db.remove_self_role(999, 1001)
    roles2 = await db.list_self_roles(999)
    check("self_roles xoa duoc", not any(r["role_id"] == 1001 for r in roles2))

    # wordchain
    await db.add_wordchain_score(999, 555, 1)
    await db.add_wordchain_score(999, 555, 2)
    board = await db.get_wordchain_leaderboard(999)
    check("wordchain_scores cong don", board[0]["score"] == 3, f"{board}")
    await db.add_used_word(999, 1, "con meo")
    used = await db.is_word_used(999, 1, "con meo")
    not_used = await db.is_word_used(999, 1, "con cho")
    check("wordchain used-word nhan dung", used and not not_used)
    await db.reset_wordchain(999, 1)
    used_after = await db.is_word_used(999, 1, "con meo")
    check("reset_wordchain xoa sach", not used_after)

    # kv store
    await db.set_kv(999, "selfrole_panel", "123:456")
    val = await db.get_kv(999, "selfrole_panel")
    check("kv_store luu/doc dung", val == "123:456")
    await db.delete_kv(999, "selfrole_panel")
    val2 = await db.get_kv(999, "selfrole_panel")
    check("kv_store xoa duoc", val2 is None)

try:
    asyncio.run(_db_checks())
except Exception as e:
    check("db.py checks", False, str(e))
finally:
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)

print(f"\nKET QUA: {PASS} dung, {FAIL} sai")
sys.exit(0 if FAIL == 0 else 1)

"""
Script tự kiểm tra lỗi - CHẠY SAU MỖI LẦN SỬA CODE:
    python test_bot.py

Kiểm tra: cú pháp, import, nạp 13 cogs, đăng ký lệnh slash, bộ lọc từ cấm,
parse thời gian, phân tích lệnh DM của chủ bot, kiểm tra nghĩa nối từ (giả lập AI),
luồng chơi nối từ đầy đủ, hàm đọc/ghi SQLite (db.py) và sao lưu/khôi phục.
Không cần token thật, không gọi mạng; dùng 1 file SQLite tạm riêng (xóa sau khi test xong).
"""
import asyncio
import glob
import json
import os
import py_compile
import sys
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_DB = os.path.join(HERE, "_test_bot_data.db")
os.environ.setdefault("DISCORD_TOKEN", "test-dummy")
os.environ.setdefault("GEMINI_API_KEY", "test-dummy")
os.environ["DB_PATH"] = TEST_DB
sys.path.insert(0, HERE)

for suffix in ("", ".bak", ".restore_tmp"):
    if os.path.exists(TEST_DB + suffix):
        os.remove(TEST_DB + suffix)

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


print("== 1. Biên dịch cú pháp ==")
for f in sorted(glob.glob(os.path.join(HERE, "**", "*.py"), recursive=True)):
    try:
        py_compile.compile(f, doraise=True)
        check(f"compile {os.path.relpath(f, HERE)}", True)
    except py_compile.PyCompileError as e:
        check(f"compile {os.path.relpath(f, HERE)}", False, str(e))

print("== 2. Import config, db, helpers, wordcheck & main ==")
try:
    import config
    import db
    import helpers
    import wordcheck
    import ai_client
    check("import config/db/helpers/wordcheck/ai_client", True)
except Exception as e:  # noqa: BLE001
    check("import lõi", False, repr(e))
    sys.exit(1)
try:
    import main
    check("import main (không chạy bot)", True)
except Exception as e:  # noqa: BLE001
    check("import main", False, repr(e))
    sys.exit(1)

print("== 3. Nạp các cogs ==")


async def _load():
    await db.init_db()  # các cog đọc dữ liệu cũ ngay trong cog_load()
    for ext in main.EXTENSIONS:
        await main.bot.load_extension(ext)
    return len(main.bot.cogs)


try:
    n = asyncio.run(_load())
    check(f"nạp {len(main.EXTENSIONS)} cogs", n == len(main.EXTENSIONS), f"nạp được {n}")
except Exception as e:  # noqa: BLE001
    check("nạp cogs", False, repr(e))

print("== 4. Lệnh slash ==")
try:
    cmds = {c.name for c in main.bot.tree.get_commands()}
    need = {
        "chaton", "chatoff", "warn", "unwarn", "ban", "remind", "8ball", "poll", "help", "ping", "setchannel",
        "support", "invite", "about", "setup", "deletedata", "feedback", "privacy", "changelog",
        "welcome_style", "giveaway", "wordchain", "todo", "servericon", "emoji", "banner", "joke", "horoscope",
        "ask", "translate", "summarize", "rewrite", "explain", "aistatus", "calc", "timestamp", "random",
        "role_add", "role_remove", "role_panel", "lock", "unlock", "nick", "giverole", "takerole", "banlist", "automod",
        "badwords", "serverconfig", "welcome_set", "autorole", "rank", "topxp", "afk", "rps", "ship",
    }
    check("đủ lệnh slash", need.issubset(cmds), f"thiếu: {need - cmds}")
    check(f"số lệnh ({len(cmds)}) <= 100 (giới hạn Discord)", len(cmds) <= 100)
    check("/thongbao đã bỏ (chuyển sang DM)", "thongbao" not in cmds)
    check("tên lệnh hợp lệ (<=32, chữ thường)", all(len(c) <= 32 and c == c.lower() for c in cmds))
except Exception as e:  # noqa: BLE001
    check("lệnh slash", False, repr(e))

print("== 4b. Cấu hình Render ==")
_yaml = open(os.path.join(HERE, "render.yaml"), encoding="utf-8").read()
check("render.yaml ghim PYTHON_VERSION", "PYTHON_VERSION" in _yaml)
check("render.yaml health check", "healthCheckPath" in _yaml)
check("AIChat.active_channels là set", isinstance(getattr(main.bot.get_cog("AIChat"), "active_channels", None), set))
check("Reminders.reminders là list", isinstance(getattr(main.bot.get_cog("Reminders"), "reminders", None), list))

print("== 5. Logic: bộ lọc từ cấm ==")
try:
    from cogs.moderation import find_bad_words, INVITE_RE
    check("bắt từ cấm", len(find_bad_words("mày ngu quá")) > 0)
    check("bắt từ cấm (anh)", len(find_bad_words("what the fuck")) > 0)
    check("không bắn oan", len(find_bad_words("giao dien rat dep")) == 0)
    check("từ cấm riêng của server", find_bad_words("hôm nay trời đẹp xấu", extra=["xấu"]) == ["xấu"])
    check("chặn link mời", bool(INVITE_RE.search("vào đây discord.gg/abc123 nhé")) and not INVITE_RE.search("discord là app chat"))
except Exception as e:  # noqa: BLE001
    check("bộ lọc từ cấm", False, repr(e))

print("== 6. Logic: thời gian / chuỗi ==")
try:
    from cogs.reminders import Reminders
    check("10m -> 600", Reminders.parse_time("10m") == 600)
    check("2h -> 7200", Reminders.parse_time("2h") == 7200)
    check("1h30m -> 5400", Reminders.parse_time("1h30m") == 5400)
    check("abc -> None", Reminders.parse_time("abc") is None)
    check("'10' (thiếu đơn vị) -> None", Reminders.parse_time("10") is None)
    check("fmt_duration", helpers.fmt_duration(5400) == "1 giờ 30 phút")
    check("strip_accents", helpers.strip_accents("thông-báo Đà Nẵng") == "thong-bao Da Nang")
    chunks = helpers.chunk_text("a" * 1500 + "\n" + "b" * 1500)
    check("chunk_text chia theo dòng", len(chunks) == 2 and all(len(c) <= 2000 for c in chunks))
except Exception as e:  # noqa: BLE001
    check("thời gian/chuỗi", False, repr(e))

print("== 7. Logic: lệnh DM của chủ bot ==")
try:
    from cogs.owner import OwnerDM, parse_owner_command, strip_quotes, split_title, split_target, parse_minutes
    c = parse_owner_command('thông báo: “Họp lúc 8h tối nay”')
    check("thông báo: “...” (không cần !)", c is not None and c.name == "announce" and strip_quotes(c.body) == "Họp lúc 8h tối nay")
    c = parse_owner_command("thong bao: xin chao")
    check("thong bao không dấu", c is not None and c.name == "announce")
    c = parse_owner_command("thông báo ping everyone: \"Bảo trì\"")
    check("thông báo ping everyone", c is not None and c.args == "ping everyone" and strip_quotes(c.body) == "Bảo trì")
    check("'thông báo' không có ':' => chat thường", parse_owner_command("thông báo cho mình với") is None)
    check("'bạn ơi giúp mình' KHÔNG phải lệnh ban", parse_owner_command("ban oi giup minh") is None)
    check("chat thường => None", parse_owner_command("hôm nay trời đẹp quá") is None)
    c = parse_owner_command("!ban 123456789012345678 spam link")
    check("!ban <ID> <lý do>", c.name == "ban" and split_target(c) == ("123456789012345678", "spam link"))
    c = parse_owner_command("!ban Nguyễn Văn A: quấy rối")
    check("!ban <tên có dấu cách>: lý do", split_target(c) == ("Nguyễn Văn A", "quấy rối"))
    c = parse_owner_command("!mute 123456789012345678 30 flood")
    q, rest = split_target(c)
    check("!mute ID 30 flood", parse_minutes(rest) == (30, "flood"))
    check("parse_minutes 1h", parse_minutes("1h spam")[0] == 60 and parse_minutes("spam")[0] == 10)
    c = parse_owner_command("!gửi thông-báo: xin chào")
    check("!gửi <kênh>: nội dung", c is not None and c.name == "say" and c.args == "thông-báo")
    c = parse_owner_command("!nhắn Nam: mai họp nhé")
    check("!nhắn <tên>: nội dung", c is not None and c.name == "dm" and c.args == "Nam")
    check("!sao lưu / !khôi phục / !thu hồi", [parse_owner_command(x).name for x in ("!sao lưu", "!khôi phục", "!thu hồi")] == ["backup", "restore", "recall"])
    c = parse_owner_command("!server 2")
    check("!server 2", c.name == "servers" and c.args == "2")
    c = parse_owner_command("!trạng thái: đang code")
    check("!trạng thái: ...", c.name == "status" and c.body == "đang code")
    check("strip_quotes các kiểu ngoặc", strip_quotes("“a”") == "a" and strip_quotes('"b"') == "b" and strip_quotes("«c»") == "c" and strip_quotes("d") == "d")
    check("split_title", split_title("Bảo trì | tối nay 10h") == ("Bảo trì", "tối nay 10h") and split_title("không có tiêu đề") == (None, "không có tiêu đề"))
except Exception as e:  # noqa: BLE001
    check("lệnh DM chủ bot", False, repr(e))

print("== 7b. Luồng thông báo qua DM (giả lập) ==")


async def _announce_flow():
    owner = main.bot.get_cog("OwnerDM")
    sent_to_channel = SimpleNamespace(id=7, mention="#thong-bao", send=AsyncMock(return_value=SimpleNamespace(id=99, jump_url="http://jump")))
    role = SimpleNamespace(id=55, name="Gamer", mention="<@&55>", is_default=lambda: False)
    guild = SimpleNamespace(id=5, name="Server Test", roles=[role], get_channel=lambda i: None)
    owner._get_guild = AsyncMock(return_value=guild)
    orig_resolve = helpers.resolve_channel
    helpers.resolve_channel = AsyncMock(return_value=sent_to_channel)
    try:
        dm_channel = SimpleNamespace(send=AsyncMock())
        msg = SimpleNamespace(author=SimpleNamespace(id=1), guild=None, channel=dm_channel, attachments=[],
                              content='thông báo: “Họp lúc 8h tối”')
        cmd = parse_owner_command(msg.content)
        await owner.cmd_announce(msg, cmd)
        kw = sent_to_channel.send.await_args.kwargs
        check("thông báo đăng vào kênh thông-báo", sent_to_channel.send.await_count == 1 and kw["embed"].description == "Họp lúc 8h tối")
        check("thông báo mặc định không ping ai", kw["content"] is None)
        check("chủ bot được báo lại link", "http://jump" in dm_channel.send.await_args.args[0])
        check("lưu id thông báo để thu hồi", await db.get_kv(5, "last_announce") == "7:99")

        msg.content = 'thông báo ping Gamer: "Sự kiện mới"'
        await owner.cmd_announce(msg, parse_owner_command(msg.content))
        kw = sent_to_channel.send.await_args.kwargs
        check("ping role theo tên", kw["content"] == "<@&55>")
        msg.content = 'thông báo ping everyone: Tiêu đề X | nội dung Y'
        await owner.cmd_announce(msg, parse_owner_command(msg.content))
        kw = sent_to_channel.send.await_args.kwargs
        check("ping @everyone + tiêu đề riêng", kw["content"] == "@everyone" and kw["embed"].title == "Tiêu đề X" and kw["embed"].description == "nội dung Y")
        n_before = sent_to_channel.send.await_count
        msg.content = "thông báo ping RoleKhongTonTai: abc"
        await owner.cmd_announce(msg, parse_owner_command(msg.content))
        check("role không tồn tại => không đăng", sent_to_channel.send.await_count == n_before)
    finally:
        helpers.resolve_channel = orig_resolve


try:
    asyncio.run(_announce_flow())
except Exception as e:  # noqa: BLE001
    check("luồng thông báo", False, repr(e))

print("== 8. Nối từ: kiểm tra nghĩa ==")
try:
    check("2 tiếng hợp lệ", wordcheck.is_wellformed("học sinh") and wordcheck.is_wellformed("Con  Mèo"))
    check("từ 1 tiếng / 3 tiếng bị loại", not wordcheck.is_wellformed("học") and not wordcheck.is_wellformed("học sinh giỏi"))
    check("số / ký tự lạ / f j w z bị loại", not wordcheck.is_wellformed("abc123 def") and not wordcheck.is_wellformed("hello world") and not wordcheck.is_wellformed("ok :)"))
    check("chuẩn hóa NFC (dấu gõ kiểu cũ)", wordcheck.normalize_word("học sinh") == "học sinh")
    check("parse JSON AI", wordcheck.parse_ai_verdict('```json\n{"valid": true, "meaning": "học trò"}\n```') == (True, "học trò"))
    check("parse AI: false", wordcheck.parse_ai_verdict('{"valid": false, "meaning": "vô nghĩa"}') == (False, "vô nghĩa"))
    check("parse AI: rác => None", wordcheck.parse_ai_verdict("xin lỗi tôi không biết") is None)

    lines = [ln.split("#", 1)[0].strip() for ln in open(config.WORDLIST_PATH, encoding="utf-8")]
    lines = [ln for ln in lines if ln]
    bad = [ln for ln in lines if not wordcheck.is_wellformed(ln)]
    check(f"file từ điển ({len(lines)} dòng) toàn từ 2 tiếng hợp lệ", not bad, f"sai: {bad[:5]}")
    firsts = {w.split(" ")[0] for w in lines}
    dead = [w for w in set(lines) if w.split(" ")[-1] not in firsts]
    check("từ điển nối được liền mạch (<35% từ cụt)", len(dead) / len(set(lines)) < 0.35, f"{len(dead)} từ cụt")
except Exception as e:  # noqa: BLE001
    check("nối từ - kiểm tra nghĩa", False, repr(e))

AI_CALLS = []


def _fake_ai(valid_words):
    async def fake(messages, **kwargs):
        user = messages[-1]["content"]
        AI_CALLS.append(user)
        if "boom" in user.lower():
            raise RuntimeError("giả lập mất mạng")
        ok = any(f'"{w}"' in user for w in valid_words)
        body = json.dumps({"valid": ok, "meaning": "giải nghĩa thử" if ok else "cụm ghép vô nghĩa"}, ensure_ascii=False)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=body))])
    return fake


async def _wordchain_flow():
    await db.init_db()
    cog = main.bot.get_cog("Channels")
    GID, CID = 900, 901
    ai_client.acomplete = _fake_ai({"chức quyền", "quyền lực"})
    orig_resolve = helpers.resolve_channel
    helpers.resolve_channel = AsyncMock(return_value=SimpleNamespace(id=CID))
    cog.checker.load_file()

    def mk(uid, text):
        m = SimpleNamespace(author=SimpleNamespace(id=uid, bot=False), guild=SimpleNamespace(id=GID),
                            channel=SimpleNamespace(id=CID, send=AsyncMock()), content=text, reactions=[], replies=[])

        async def add_reaction(e):
            m.reactions.append(e)

        async def reply(text, **kw):
            m.replies.append(text)
        m.add_reaction, m.reply = add_reaction, reply
        return m

    async def play(uid, text):
        cog._blocked_until.clear()
        m = mk(uid, text)
        await cog.on_message(m)
        return m

    try:
        m = await play(1, "học sinh")
        check("từ trong từ điển -> ✅ không hỏi AI", m.reactions == ["✅"] and not AI_CALLS)
        m = await play(1, "sinh viên")
        check("cùng 1 người nối liên tiếp -> ⛔", m.reactions == ["⛔"])
        m = await play(2, "xin chào")
        check("sai tiếng đầu -> ❌", m.reactions == ["❌"] and "sinh" in m.replies[0])
        m = await play(2, "sinh viên")
        check("nối đúng người khác -> ✅", m.reactions == ["✅"])
        m = await play(1, "viên bla")
        check("từ vô nghĩa (AI chê) -> 🚫, không tính lượt", m.reactions == ["🚫"] and "không phải từ có nghĩa" in m.replies[0])
        st = await cog._load_state(GID, CID)
        check("trạng thái giữ nguyên sau từ sai", st["last_word"] == "sinh viên" and st["length"] == 2)
        m = await play(1, "viên chức")
        check("viên chức -> ✅", m.reactions == ["✅"])
        m = await play(2, "chức quyền")
        check("từ ngoài từ điển nhưng AI duyệt -> ✅ + giải nghĩa", m.reactions == ["✅"] and any("giải nghĩa thử" in r for r in m.replies))
        calls_before = len(AI_CALLS)
        v = await cog.checker.check(GID, "chức quyền")
        check("lần sau lấy từ cache, không hỏi AI nữa", v.valid is True and v.source == "cache" and len(AI_CALLS) == calls_before)
        await db.add_used_word(GID, CID, "quyền lực")
        m = await play(1, "quyền lực")
        check("từ đã dùng -> ♻️", m.reactions == ["♻️"])
        m = await play(1, "quyền BOOM")
        check("AI lỗi -> ⚠️, không cho qua bừa", m.reactions == ["⚠️"] and (await cog._load_state(GID, CID))["last_word"] == "chức quyền")
        cog.wordchain_state.clear()
        st = await cog._load_state(GID, CID)
        check("trạng thái nối từ sống sót qua restart (đọc từ DB)", st["last_word"] == "chức quyền" and st["last_user"] == 2 and st["length"] == 4)
        m = await play(3, "ok nha bạn")
        check("chat thường (3 chữ) bị bỏ qua", m.reactions == [] and m.replies == [])
        await db.set_word(GID, "quyền hạn", True, "admin cho phép", "admin")
        v = await cog.checker.check(GID, "quyền hạn")
        check("admin cho phép từ -> hợp lệ không cần AI", v.valid is True and v.source == "admin")
        await db.set_word(GID, "quyền lợi", False, "admin cấm", "admin")
        v = await cog.checker.check(GID, "quyền lợi")
        check("admin cấm từ -> bị từ chối", v.valid is False and v.source == "admin")
        await db.set_word(GID, "học sinh", False, "cấm thử", "admin")
        v = await cog.checker.check(GID, "học sinh")
        check("admin cấm thắng cả từ điển", v.valid is False)
        sug = await cog.checker.suggest(GID, CID, "quyền", 3)
        check("gợi ý từ không bị lỗi", isinstance(sug, list))
    finally:
        helpers.resolve_channel = orig_resolve


try:
    asyncio.run(_wordchain_flow())
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    check("luồng nối từ", False, repr(e))

print("== 9. Level / chào mừng / phân cấp ==")
try:
    from cogs.levels import level_from_xp, total_xp_for_level, xp_to_next, progress_bar
    check("level 0 -> 1 cần 100 XP", xp_to_next(0) == 100 and level_from_xp(99)[0] == 0 and level_from_xp(100)[0] == 1)
    check("total_xp_for_level khớp level_from_xp", all(level_from_xp(total_xp_for_level(n))[0] == n for n in range(0, 40)))
    check("progress_bar", progress_bar(6, 12, 12) == "▰" * 6 + "▱" * 6)
    from cogs.welcome import render
    import datetime as _dt0
    member = SimpleNamespace(mention="<@1>", display_name="Nam", id=1, created_at=_dt0.datetime(2020, 1, 1))
    guild = SimpleNamespace(name="Nhà", member_count=42)
    check("welcome render biến", render("Chào {user} ({name}) vào {server} #{count} {__class__}", member, guild) == "Chào <@1> (Nam) vào Nhà #42 {__class__}")
except Exception as e:  # noqa: BLE001
    check("level/welcome", False, repr(e))

print("== 10. db.py: đọc/ghi SQLite tạm ==")


async def _db_checks():
    await db.init_db()

    default = await db.get_user_settings_or_default(111)
    assert default["language"] == config.DEFAULT_LANGUAGE
    await db.set_user_setting(111, "language", "English")
    check("user_settings lưu được", (await db.get_user_settings(111))["language"] == "English")

    for i in range(5):
        await db.add_chat_message(1, 111, "user", f"msg{i}", keep_last=4)
    check("chat_history giới hạn keep_last", len(await db.get_chat_history(1, 111, limit=10)) == 4)
    await db.clear_chat_history(1, 111)
    check("clear_chat_history", len(await db.get_chat_history(1, 111, limit=10)) == 0)

    c1 = await db.add_warn(999, 222, "lý do 1")
    c2 = await db.add_warn(999, 222, "lý do 2")
    check("warn count tăng dần", c1 == 1 and c2 == 2, f"{c1},{c2}")
    rows = await db.get_warns(999, 222)
    check("get_warns trả về id + đúng số dòng", len(rows) == 2 and "id" in rows[0])
    check("delete_warn xóa đúng 1", await db.delete_warn(999, 222, rows[0]["id"]) and len(await db.get_warns(999, 222)) == 1)
    check("delete_warn sai server/người -> False", not await db.delete_warn(1, 222, rows[1]["id"]) and not await db.delete_warn(999, 5, rows[1]["id"]))
    await db.clear_warns(999, 222)
    check("clear_warns xóa sạch", len(await db.get_warns(999, 222)) == 0)

    rid = await db.add_reminder(333, 444, 999, "uống nước", False, 123456.0)
    check("add_reminder lưu được", any(r["id"] == rid for r in await db.get_all_reminders()))
    await db.delete_reminder(rid)
    check("delete_reminder xóa được", not any(r["id"] == rid for r in await db.get_all_reminders()))

    await db.set_channel(999, "announce", 555)
    check("channel_config lưu/đọc đúng", await db.get_channel_id(999, "announce") == 555)
    await db.delete_channel(999, "announce")
    check("delete_channel", await db.get_channel_id(999, "announce") is None)

    await db.add_active_channel(777)
    check("active_channels thêm được", 777 in await db.get_active_channels())
    await db.remove_active_channel(777)
    check("active_channels xóa được", 777 not in await db.get_active_channels())

    await db.add_self_role(999, 1001, "Gamer", "🎮")
    check("self_roles thêm được", any(r["role_id"] == 1001 for r in await db.list_self_roles(999)))
    await db.remove_self_role(999, 1001)
    check("self_roles xóa được", not any(r["role_id"] == 1001 for r in await db.list_self_roles(999)))

    await db.add_wordchain_score(999, 555, 1)
    await db.add_wordchain_score(999, 555, 2)
    check("wordchain_scores cộng dồn", (await db.get_wordchain_leaderboard(999))[0]["score"] == 3)
    await db.add_used_word(999, 1, "con mèo")
    check("wordchain used-word nhận đúng", await db.is_word_used(999, 1, "con mèo") and not await db.is_word_used(999, 1, "con chó"))
    await db.reset_wordchain(999, 1)
    check("reset_wordchain xóa sạch", not await db.is_word_used(999, 1, "con mèo"))

    await db.set_kv(999, "selfrole_panel", "123:456")
    check("kv_store lưu/đọc đúng", await db.get_kv(999, "selfrole_panel") == "123:456")
    await db.set_kv(999, "afk:1", "{}")
    await db.set_kv(998, "afk:2", "{}")
    await db.set_kv(999, "afkx", "{}")
    got = await db.list_kv_prefix("afk:")
    check("list_kv_prefix (mọi server, đúng tiền tố)", sorted((g, k) for g, k, _ in got) == [(998, "afk:2"), (999, "afk:1")])
    check("list_kv_prefix theo server", len(await db.list_kv_prefix("afk:", 999)) == 1)
    await db.delete_kv(999, "selfrole_panel")
    check("kv_store xóa được", await db.get_kv(999, "selfrole_panel") is None)

    # từ điển: ghi đè riêng của server thắng cache toàn cục
    await db.set_word(0, "thử nghiệm", False, "AI chê", "ai")
    await db.set_word(42, "thử nghiệm", True, "admin ok", "admin")
    check("từ điển: ghi đè server thắng cache chung", (await db.get_word(42, "thử nghiệm"))["valid"] == 1 and (await db.get_word(43, "thử nghiệm"))["valid"] == 0)
    check("delete_word", await db.delete_word(42, "thử nghiệm") and (await db.get_word(42, "thử nghiệm"))["valid"] == 0)

    # level
    r1 = await db.add_xp(999, 1, 20)
    r2 = await db.add_xp(999, 1, 30)
    await db.add_xp(999, 2, 10)
    check("add_xp cộng dồn + đếm tin", r1["xp"] == 20 and r2["xp"] == 50 and r2["messages"] == 2)
    check("thứ hạng XP", await db.get_rank_position(999, 1) == 1 and await db.get_rank_position(999, 2) == 2 and await db.get_rank_position(999, 3) == 0)
    check("top_levels", [r["user_id"] for r in await db.top_levels(999, 5)] == [1, 2])
    await db.set_xp(999, 2, 500)
    check("set_xp đảo thứ hạng", await db.get_rank_position(999, 2) == 1)
    await db.set_level_reward(999, 5, 1234)
    check("level_rewards lưu/đọc", await db.list_level_rewards(999) == [{"level": 5, "role_id": 1234}])
    check("remove_level_reward", await db.remove_level_reward(999, 5) and not await db.list_level_rewards(999))
    await db.reset_levels(999, 1)
    check("reset_levels 1 người", await db.get_level_row(999, 1) is None and await db.get_level_row(999, 2) is not None)

    # sao lưu / khôi phục
    backup_path = TEST_DB + ".backup_test"
    await db.make_backup(backup_path)
    ok, why = await db.validate_backup(backup_path)
    check("sao lưu tạo file hợp lệ", ok, why)
    garbage = TEST_DB + ".garbage"
    with open(garbage, "wb") as f:
        f.write(b"khong phai sqlite")
    ok_bad, _ = await db.validate_backup(garbage)
    check("file rác bị từ chối khi khôi phục", not ok_bad)
    os.remove(garbage)
    await db.set_kv(777, "chi_co_sau_backup", "x")
    safety = await db.restore_backup(backup_path)
    check("khôi phục: dữ liệu quay về đúng thời điểm sao lưu", await db.get_kv(777, "chi_co_sau_backup") is None and await db.get_kv(998, "afk:2") == "{}")
    check("khôi phục: giữ bản .bak của DB cũ", safety is not None and os.path.exists(safety))
    counts = await db.table_counts()
    check("table_counts", counts.get("kv_store", 0) >= 1)
    os.remove(backup_path)

    check("init_db báo DB mới tạo", await db.init_db() is False)


try:
    asyncio.run(_db_checks())
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    check("db.py checks", False, repr(e))
finally:
    for suffix in ("", ".bak", ".restore_tmp"):
        if os.path.exists(TEST_DB + suffix):
            os.remove(TEST_DB + suffix)

print("== 11. Gemini: chịu lỗi & model ==")
try:
    import openai
    import ai_client
    from types import SimpleNamespace as NS
    from cogs.ai_tools import safe_calc, fmt_number, parse_vn_datetime

    check("model mặc định là gemini-3.8-flash", config.GEMINI_MODEL == "gemini-3.8-flash" or os.getenv("GEMINI_MODEL"))
    check("model dự phòng không còn gemini-2.5", not any("2.5" in m for m in config.GEMINI_FALLBACK_MODELS))

    def reply(text, finish="stop"):
        return NS(choices=[NS(message=NS(content=text), finish_reason=finish)])

    class FakeCompletions:
        def __init__(self, script): self.script, self.calls = script, []
        def create(self, **kw):
            self.calls.append(kw)
            act = self.script.get(kw["model"], reply("ok"))
            if callable(act): act = act(kw)
            if isinstance(act, Exception): raise act
            return act

    class FakeClient:
        def __init__(self, script, models=()):
            self.chat = NS(completions=FakeCompletions(script))
            self.models = NS(list=lambda: [NS(id="models/" + m) for m in models])
        def with_options(self, **kw): return self

    def setup_fake(script, models=()):
        fc = FakeClient(script, models)
        ai_client._client = fc
        ai_client._dead_until.clear(); ai_client._discovered.clear(); ai_client._discovered_at = 0
        ai_client._last_good = None; ai_client.set_override(None)
        return fc

    NF, RL, SE = openai.NotFoundError("404"), openai.RateLimitError("429"), openai.InternalServerError("503")
    M0, M1, M2 = config.GEMINI_MODEL, *config.GEMINI_FALLBACK_MODELS[:2]

    fc = setup_fake({M0: NF})
    r = ai_client.complete([{"role": "user", "content": "hi"}])
    check("model chính 404 -> chuyển model dự phòng", ai_client.reply_text(r) == "ok" and fc.chat.completions.calls[-1]["model"] == M1)
    n = len(fc.chat.completions.calls)
    ai_client.complete([{"role": "user", "content": "hi"}])
    check("model 404 bị nhớ 'chết', lần sau không gọi lại", all(c["model"] != M0 for c in fc.chat.completions.calls[n:]))

    setup_fake({M0: RL, M1: SE})
    check("429 + 503 -> vẫn có model thứ ba trả lời", ai_client.reply_text(ai_client.complete([{"role": "user", "content": "x"}])) == "ok")

    setup_fake({m: NF for m in (M0, *config.GEMINI_FALLBACK_MODELS)}, models=["gemini-3.9-flash", "gemini-3.8-flash-tts", "gemini-3.9-flash-live", "gemini-3.8-flash-lite"])
    r = ai_client.complete([{"role": "user", "content": "x"}])
    check("mọi model 404 -> tự dò model mới (bỏ tts/live)", ai_client.reply_text(r) == "ok" and ai_client._last_good == "gemini-3.9-flash")

    setup_fake({m: NF for m in (M0, *config.GEMINI_FALLBACK_MODELS)})
    try:
        ai_client.complete([{"role": "user", "content": "x"}]); got = None
    except ai_client.AIError as e:
        got = e.kind
    check("hết cách -> AIError(notfound) + câu báo tiếng Việt", got == "notfound" and "!kiemtraai" in ai_client.friendly_error(ai_client.AIError("notfound")))

    fc = setup_fake({M0: openai.AuthenticationError("bad key")})
    try:
        ai_client.complete([{"role": "user", "content": "x"}]); got = None
    except ai_client.AIError as e:
        got = e.kind
    check("key sai -> báo ngay, không thử model khác", got == "auth" and len(fc.chat.completions.calls) == 1)

    def reject_reasoning(kw):
        return openai.BadRequestError("reasoning_effort unsupported") if "reasoning_effort" in kw else reply("ok")
    fc = setup_fake({M0: reject_reasoning})
    check("400 do reasoning_effort -> gọi lại không có tham số đó", ai_client.reply_text(ai_client.complete([{"role": "user", "content": "x"}])) == "ok")

    seq = {"n": 0}
    def thinking(kw):
        seq["n"] += 1
        return reply("", "length") if kw["max_tokens"] < 1000 else reply("xong")
    fc = setup_fake({M0: thinking})
    r = ai_client.complete([{"role": "user", "content": "x"}], max_tokens=300)
    check("model nghĩ hết token (rỗng) -> tự gọi lại với giới hạn lớn hơn", ai_client.reply_text(r) == "xong")

    fc = setup_fake({})
    ai_client.set_override("gemini-custom")
    ai_client.complete([{"role": "user", "content": "x"}])
    check("model do chủ bot chọn (!model) được ưu tiên", fc.chat.completions.calls[-1]["model"] == "gemini-custom")
    ai_client.set_override(None)

    check("friendly_error: 429", "hết lượt" in ai_client.friendly_error(ai_client.AIError("quota")))
    check("friendly_error: lỗi lạ không lộ chi tiết", "Traceback" not in ai_client.friendly_error(RuntimeError("secret-key-123")) and "secret" not in ai_client.friendly_error(RuntimeError("secret-key-123")))

    check("calc cơ bản", safe_calc("(12+8)*3/4") == 15 and safe_calc("2^10") == 1024 and safe_calc("5 x 3") == 15)
    check("calc định dạng", fmt_number(safe_calc("1000*1000")) == "1.000.000" and fmt_number(safe_calc("1/4")) == "0.25")
    bad = 0
    for expr in ("__import__('os')", "2**9999", "10**100**100", "1/0", "abc", "(1+", "9"*200):
        try:
            safe_calc(expr)
        except ValueError:
            bad += 1
    check("calc chặn mã độc / lũy thừa khổng lồ / chia 0", bad == 7, f"chặn {bad}/7")
    dt = parse_vn_datetime("25/12/2026", "20:30")
    import datetime as _dt
    check("timestamp: 25/12/2026 20:30 giờ VN = 13:30 UTC", dt == _dt.datetime(2026, 12, 25, 13, 30, tzinfo=_dt.timezone.utc))
    from cogs.owner import parse_owner_command
    c1, c2, c3 = parse_owner_command("!model gemini-3.8-flash"), parse_owner_command("!kiemtraai"), parse_owner_command("!model mặc định")
    check("DM: !model / !kiemtraai", c1 and c1.name == "model" and c1.args == "gemini-3.8-flash" and c2 and c2.name == "aitest" and c3 and c3.name == "model")
    try:
        parse_vn_datetime("31/02/2026", ""); ok = False
    except ValueError:
        ok = True
    check("timestamp: ngày sai bị từ chối", ok)
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    check("phần Gemini/AI tools", False, repr(e))


print("== 12. Hồ sơ bot (trạng thái / suy nghĩ / bio) ==")
try:
    import json as _json
    from cogs.owner import parse_owner_command as _p
    d = helpers.load_presence(None)
    check("presence mặc định", d["type"] == "watching" and d["status"] == "online")
    check("presence dạng chữ cũ v7.0 vẫn đọc được", helpers.load_presence("nghe nhạc")["text"] == "nghe nhạc")
    d2 = helpers.load_presence(_json.dumps({"type": "custom", "text": "đang nghĩ 🍜", "status": "dnd"}))
    check("presence JSON", d2["type"] == "custom" and d2["status"] == "dnd" and d2["text"] == "đang nghĩ 🍜")
    check("presence rác bị bỏ qua", helpers.load_presence(_json.dumps({"type": "x", "status": "y"}))["type"] == "watching")
    names = {n: (_p(t).name if _p(t) else None) for n, t in {
        "bio": "!bio: xin chào", "thought": "!suynghi: ăn gì nhỉ", "online": "!hoatdong vang",
        "rename": "!doiten: Bot Xịn", "avatar": "!avatar", "status": "!trangthai nghe: lofi"}.items()}
    check("DM parse: bio/suynghi/hoatdong/doiten/avatar/trangthai", all(names[k] == k for k in names), str(names))
    c = _p("!trangthai nghe: lofi")
    check("!trangthai <loại>: nội dung tách đúng", c.args == "nghe" and c.body == "lofi")
except Exception as e:  # noqa: BLE001
    import traceback; traceback.print_exc()
    check("phần hồ sơ bot", False, repr(e))


print("== 13. Bot công khai (v8) ==")
try:
    import asyncio as _aio
    import discord
    from types import SimpleNamespace as _NS
    import json as _j
    from cogs import public as _pub, extras as _ex
    check("server hỗ trợ mặc định đúng ID", config.SUPPORT_GUILD_ID == 1523267226596151467)
    check("link mời bot có quyền + scope", "applications.commands" in _pub.invite_url(1) and f"permissions={config.INVITE_PERMISSIONS}" in _pub.invite_url(1))
    check("quyền mời gồm kick/ban/manage_roles, không có Administrator", all(config.INVITE_PERMISSIONS & (1 << b) for b in (1, 2, 28)) and not config.INVITE_PERMISSIONS & 8)
    w = _ex.pick_winners([1, 2, 2, 3, 4], 3, exclude=[4])
    check("giveaway: không trùng, loại người đã thắng", len(w) == 3 and len(set(w)) == 3 and 4 not in w)
    check("giveaway: ít người hơn số giải", sorted(_ex.pick_winners([7], 5)) == [7] and _ex.pick_winners([], 2) == [])

    class FakeInvite:  # mô phỏng server hỗ trợ
        def __init__(self, code): self.code, self.url = code, f"https://discord.gg/{code}"
    class FakeCh:
        id = 5
        def __init__(self, ok=True): self.ok, self.created = ok, 0
        def permissions_for(self, me): return _NS(create_instant_invite=self.ok)
        async def create_invite(self, **kw):
            self.created += 1; assert kw["max_age"] == 0 and kw["max_uses"] == 0
            return FakeInvite(f"abc{self.created}")
    async def _public_checks():
        await db.init_db()
        ch = FakeCh()
        guild = _NS(id=config.SUPPORT_GUILD_ID, me=_NS(), system_channel=ch, rules_channel=None, text_channels=[ch])
        gone = {"v": False}
        class FakeBot:
            user = _NS(id=99)
            def get_guild(self, i): return guild if i == config.SUPPORT_GUILD_ID else None
            async def fetch_invite(self, code):
                if gone["v"]: raise discord.NotFound("x")
                return FakeInvite(code)
        pub = _pub.Public(FakeBot())
        u1 = await pub.get_support_invite()
        check("/support: bot tự tạo mã mời vĩnh viễn từ server hỗ trợ", u1 == "https://discord.gg/abc1" and ch.created == 1)
        u2 = await pub.get_support_invite()
        check("mã được lưu & dùng lại, không tạo thêm", u2 == u1 and ch.created == 1 and await db.get_kv(0, "support_invite") == "abc1")
        pub._invite_checked = 0; gone["v"] = True
        u3 = await pub.get_support_invite()
        check("mã bị xóa (404) -> tự tạo mã mới", u3 == "https://discord.gg/abc2")
        gone["v"] = False
        u4 = await pub.get_support_invite(force=True)
        check("!mahotro moi -> ép tạo lại", u4 == "https://discord.gg/abc3")
        guild.me = _NS(); ch.ok = False; await db.delete_kv(0, "support_invite")
        check("không có quyền Create Invite -> None (không crash)", await pub.get_support_invite() in (None, config.SUPPORT_INVITE_URL or None))

        # danh sách chặn
        left = []
        class G2:
            id = 777
            async def leave(self): left.append(1)
        FakeBot.get_guild = lambda self, i: G2() if i == 777 else None
        await pub.block("user", 123, "spam"); await pub.block("guild", 777, "lạm dụng")
        check("chặn người dùng + server (và tự rời server bị chặn)", pub.is_blacklisted(user_id=123) and pub.is_blacklisted(guild_id=777) and left == [1])
        pub2 = _pub.Public(FakeBot()); await pub2._load_block()
        check("danh sách chặn lưu bền qua restart", pub2.is_blacklisted(user_id=123) and pub2.is_blacklisted(guild_id=777))
        inter = _NS(user=_NS(id=123), guild_id=5)
        try:
            await pub._tree_check(inter); blocked = False
        except discord.app_commands.CheckFailure as e:
            blocked = str(e) == "blacklisted"
        check("lệnh slash của người bị chặn bị từ chối", blocked)
        config.OWNER_IDS.add(123)
        check("chủ bot không bao giờ bị chặn", await pub._tree_check(inter) is True)
        config.OWNER_IDS.discard(123)
        check("gỡ chặn", await pub.unblock("user", 123) and not pub.is_blacklisted(user_id=123))

        # đếm lệnh
        await pub.on_app_command_completion(None, _NS(qualified_name="ping")); await pub.on_app_command_completion(None, _NS(qualified_name="ping"))
        check("đếm lượt dùng lệnh", (await pub.usage_top(3))[0] == ("ping", 2))

        # xóa dữ liệu server
        await db.set_kv(4242, "automod", "{}"); await db.set_channel(4242, "announce", 9); await db.add_warn(4242, 1, "x"); await db.set_kv(4243, "automod", "{}")
        removed = await db.delete_guild_data(4242, [9])
        check("/deletedata xóa sạch dữ liệu 1 server, không đụng server khác",
              await db.get_kv(4242, "automod") is None and await db.get_channel_id(4242, "announce") is None
              and not await db.get_warns(4242, 1) and await db.get_kv(4243, "automod") == "{}" and sum(removed.values()) >= 3)
        check("xóa dữ liệu không đụng dữ liệu toàn cục (guild 0)", await db.get_kv(0, "cmd_usage") is not None)
    _aio.run(_public_checks())

    from cogs.owner import parse_owner_command as _po
    got = {t: (_po(t).name if _po(t) else None) for t in ("!cam nguoi 123456789012345678 spam", "!bocam server 123456789012345678", "!roi 123456789012345678",
                                                         "!mahotro moi", "!lenhdung", "!cam", "!bo cam nguoi 1")}
    check("DM parse: cam / bocam / roi / mahotro / lenhdung",
          list(got.values()) == ["blacklist", "unblacklist", "leave", "supportinvite", "usage", "blacklist", "unblacklist"], str(got))
except Exception as e:  # noqa: BLE001
    import traceback; traceback.print_exc()
    check("phần bot công khai", False, repr(e))


print("== 14. Lời chào tùy chỉnh (GIF) ==")
try:
    from types import SimpleNamespace as _N
    import datetime as _d
    from cogs import welcome as _w
    check("link GIF giphy hợp lệ", _w.check_image_url("https://media.giphy.com/media/abc/giphy.gif") is not None)
    check("link .png hợp lệ", _w.check_image_url("https://example.com/a/b.PNG?x=1") is not None)
    check("http / không phải ảnh / có khoảng trắng bị từ chối", all(_w.check_image_url(u) is None for u in
          ("http://a.com/x.gif", "https://example.com/page", "https://a.com/x .gif", "javascript:alert(1)", "https://" + "a" * 600 + ".gif")))
    class _M(_N):
        def __str__(self): return "an#0"
    mem = _M(mention="<@5>", display_name="An", id=5, created_at=_d.datetime(2020, 1, 2), display_avatar=_N(url="https://a/av.png"))
    guild = _N(name="Nhà", member_count=42)
    cfg = {"message": "Chào {user} {tag} {created} {count}", "title": "Hello {name}", "image": "https://media.giphy.com/x.gif", "color": 0xFF66AA, "ping": True, "footer": "bye {server}"}
    content, embed = _w.build_message(cfg, mem, guild, "welcome")
    check("build: ping người mới ngoài khung", content == "<@5>")
    check("build: biến {tag} {created} {count} được thay", "an#0" in embed.description and "02/01/2020" in embed.description and "42" in embed.description)
    check("build: có tiêu đề, GIF, footer", embed.title == "Hello An" and "giphy" in str(embed.image) and embed.footer == "bye Nhà")
    c2, e2 = _w.build_message({"message": "hi {name}", "style": "text", "ping": True}, mem, guild, "welcome")
    check("build: kiểu chữ thường không có embed", e2 is None and c2 == "<@5> hi An")
    c3, e3 = _w.build_message({"message": "bye", "ping": True}, mem, guild, "goodbye")
    check("tạm biệt không ping", c3 is None and e3 is not None)
    check("biến lạ trong mẫu không bị thực thi", _w.render("{user.__class__} {name}", mem, guild).endswith("An") and "{user.__class__}" in _w.render("{user.__class__}", mem, guild))
except Exception as e:  # noqa: BLE001
    import traceback; traceback.print_exc()
    check("phần lời chào tùy chỉnh", False, repr(e))


print("== 15. AI nhanh (stream, reasoning) + chuyển tiếp /dm ==")
try:
    import asyncio as _a15
    import discord
    from types import SimpleNamespace as NS15
    from cogs import moderation as _mod15

    def ch(text):
        return NS15(choices=[NS15(delta=NS15(content=text))])

    async def collect():
        out = []
        async for p in ai_client.astream([{"role": "user", "content": "hi"}]):
            out.append(p)
        return out

    fc = setup_fake({M0: lambda kw: iter([ch("Xin "), ch("chào"), ch("!")]) if kw.get("stream") else reply("ok")})
    check("stream: nhận từng mẩu chữ theo thứ tự", _a15.run(collect()) == ["Xin ", "chào", "!"] and fc.chat.completions.calls[-1].get("stream") is True)
    check("config: chat mặc định stream + reasoning minimal", config.CHAT_STREAM is True and config.GEMINI_REASONING in ("minimal", "low", ""))

    fc = setup_fake({M0: NF, M1: lambda kw: iter([ch("ok")])})
    check("stream: model 404 -> tự chuyển model khác", _a15.run(collect()) == ["ok"] and fc.chat.completions.calls[-1]["model"] == M1)

    def boom_stream(kw):
        def gen():
            yield ch("nửa câu")
            raise openai.InternalServerError("cắt giữa chừng")
        return gen()
    setup_fake({M0: boom_stream})
    got, err = [], None
    async def partial():
        global_got = []
        try:
            async for p in ai_client.astream([{"role": "user", "content": "x"}]):
                global_got.append(p)
        except Exception as e:  # noqa: BLE001
            return global_got, e
        return global_got, None
    got, err = _a15.run(partial())
    check("stream: lỗi giữa chừng -> giữ phần đã nhận rồi ném lỗi", got == ["nửa câu"] and err is not None)

    setup_fake({m: NF for m in (M0, *config.GEMINI_FALLBACK_MODELS)})
    try:
        _a15.run(collect()); kind = None
    except ai_client.AIError as e:
        kind = e.kind
    check("stream: mọi model lỗi -> AIError", kind == "notfound")

    def only_low(kw):
        if kw.get("reasoning_effort") == "minimal":
            return openai.BadRequestError("minimal unsupported")
        return reply("ok")
    ai_client._reasoning_ok.clear()
    fc = setup_fake({M0: only_low})
    ai_client.complete([{"role": "user", "content": "x"}])
    efforts = [c.get("reasoning_effort") for c in fc.chat.completions.calls]
    ai_client.complete([{"role": "user", "content": "x"}])
    efforts2 = [c.get("reasoning_effort") for c in fc.chat.completions.calls][len(efforts):]
    check("reasoning: minimal bị từ chối -> hạ xuống low", efforts[:2] == ["minimal", "low"], str(efforts))
    check("reasoning: nhớ mức đã chạy được, không thử lại minimal", efforts2 == ["low"], str(efforts2))

    # --- chuyển tiếp trả lời /dm
    sent_to = []
    class Target:
        async def send(self, **kw): sent_to.append(kw)
    class RBot:
        def get_user(self, i): return Target() if i == 900 else None
        async def fetch_user(self, i): raise discord.NotFound("x")
    mod = _mod15.Moderation(RBot())
    reacts = []
    class Msg:
        def __init__(self, uid, text="cảm ơn ạ"):
            self.author = NS15(id=uid, display_name="Lan", __str__=None); self.content, self.attachments = text, []
        async def add_reaction(self, e): reacts.append(e)
    check("chưa có /dm thì không chuyển", _a15.run(mod.handle_dm_reply(Msg(5))) is False)
    mod.set_relay(5, 900, "Nhà")
    check("trả lời trong 60s -> chuyển cho mod, không để AI trả lời", _a15.run(mod.handle_dm_reply(Msg(5))) is True and len(sent_to) == 1 and "cảm ơn ạ" in str(sent_to[0]["embed"].description) and reacts == ["✅"])
    check("trả lời lần 2 trong hạn vẫn chuyển", _a15.run(mod.handle_dm_reply(Msg(5, "thêm nữa"))) is True and len(sent_to) == 2)
    mod._relay[5] = (900, time.time() - 1, "Nhà")
    check("quá 60s -> không chuyển (AI trả lời như thường)", _a15.run(mod.handle_dm_reply(Msg(5))) is False and 5 not in mod._relay)
    mod.set_relay(6, 12345, "Nhà")
    reacts.clear()
    check("không gửi được cho mod -> báo ❌, vẫn không để AI chen vào", _a15.run(mod.handle_dm_reply(Msg(6))) is True and reacts == ["❌"])
    mod.set_relay(7, 900, "Nhà")
    mod2 = _mod15.Moderation(RBot())
    check("relay chỉ áp dụng đúng người nhận /dm", _a15.run(mod.handle_dm_reply(Msg(8))) is False)
except Exception as e:  # noqa: BLE001
    import traceback; traceback.print_exc()
    check("phần AI nhanh / relay", False, repr(e))


print("== 16. stream_reply trong kênh chat ==")
try:
    import asyncio as _a16
    from types import SimpleNamespace as N16
    from cogs.ai_chat import AIChat
    log = []
    class Sent:
        def __init__(self, c): self.c = c
        async def edit(self, content): self.c = content; log.append(("edit", content))
        async def delete(self): log.append(("delete",))
    class Chan:
        async def send(self, c): log.append(("send", c))
    class M16:
        channel = Chan()
        async def reply(self, c): log.append(("reply", c)); return Sent(c)
    async def fake_stream(pieces, fail=None):
        async def gen(messages, temperature=0.8, max_tokens=None):
            for p in pieces: yield p
            if fail: raise fail
        return gen
    orig = ai_client.astream
    cog = AIChat(N16(user=None))
    ai_client.astream = _a16.run(fake_stream(["Xin ", "chào ", "bạn"]))
    out = _a16.run(cog.stream_reply(M16(), []))
    check("stream_reply: trả toàn văn, tin cuối không còn con trỏ ▌", out == "Xin chào bạn" and log[0][0] == "reply" and log[-1] == ("edit", "Xin chào bạn"))
    log.clear()
    ai_client.astream = _a16.run(fake_stream(["a" * 2500]))
    out = _a16.run(cog.stream_reply(M16(), []))
    check("stream_reply: câu dài > 2000 ký tự được chia nhiều tin", len(out) == 2500 and all(len(x[1]) <= 2000 for x in log if x[0] in ("edit", "send", "reply")) and any(x[0] == "send" for x in log))
    log.clear()
    ai_client.astream = _a16.run(fake_stream([], fail=ai_client.AIError("busy")))
    check("stream_reply: lỗi trước khi có chữ -> None (dùng cách thường)", _a16.run(cog.stream_reply(M16(), [])) is None and not log)
    ai_client.astream = _a16.run(fake_stream(["một nửa"], fail=RuntimeError("ngắt")))
    log.clear()
    out = _a16.run(cog.stream_reply(M16(), []))
    check("stream_reply: ngắt giữa chừng -> giữ phần đã có", out == "một nửa" and log[-1] == ("edit", "một nửa"))
    ai_client.astream = _a16.run(fake_stream([], fail=ai_client.AIError("auth")))
    try:
        _a16.run(cog.stream_reply(M16(), [])); raised = False
    except ai_client.AIError:
        raised = True
    check("stream_reply: key sai -> báo lỗi ngay", raised)
    ai_client.astream = orig
except Exception as e:  # noqa: BLE001
    import traceback; traceback.print_exc()
    check("phần stream_reply", False, repr(e))


print("== 17. Tên lệnh tiếng Anh ==")
try:
    import asyncio as _a17, glob as _g17, re as _r17
    from types import SimpleNamespace as N17
    old = ["hoi","dich","tomtat","vietlai","giaithich","setkenh","xoakenh","noitu","hotro","xoadulieu","baocao","tucam",
           "giaorole","thurole","truyencuoi","tuvi","level_cauhinh","xp_dat","welcome_tat","autorole_tat","role_them"]
    src = "".join(open(f, encoding="utf-8").read() for f in _g17.glob("cogs/*.py"))
    left = [o for o in old if _r17.search(rf'command\(name="{o}"', src) or _r17.search(rf"(?<![\w.])/{o}(?!\w)", src)]
    check("không còn tên lệnh tiếng Việt trong code/câu chữ", not left, str(left))
    from cogs.fun import Fun
    out = []
    async def _send(text, **kw): out.append(text)
    cog = Fun(N17())
    it = N17(user=N17(id=1, display_name="An"), response=N17(send_message=_send))
    for name in ("truth", "dare", "wouldyourather", "fortune", "slots"):
        _a17.run(getattr(Fun, name).callback(cog, it))
    _a17.run(Fun.reverse.callback(cog, it, "abc"))
    _a17.run(Fun.hug.callback(cog, it, N17(id=2, display_name="Bình")))
    _a17.run(Fun.slap.callback(cog, it, N17(id=1, display_name="An")))
    check("các lệnh /fun chạy được", len(out) == 8 and "cba" in out[5] and "Bình" in out[6] and "chọn người khác" in out[7], str(out))
except Exception as e:  # noqa: BLE001
    import traceback; traceback.print_exc()
    check("phần tên lệnh tiếng Anh", False, repr(e))

print("== 18. Gọi lệnh bằng lời (@bot !) ==")
try:
    import asyncio as _a18, json as _j18
    from types import SimpleNamespace as N18
    import textcmd
    bot = main.bot
    bot.user = N18(id=999)
    async def _tree_ok(i): return True
    errors = []
    async def _on_err(i, e): errors.append(e)
    old_check, old_err = getattr(bot.tree, "interaction_check"), bot.tree.on_error
    bot.tree.interaction_check, bot.tree.on_error = _tree_ok, _on_err
    cat = textcmd.build_catalog(bot)
    text = textcmd.describe_catalog(cat)
    check("danh mục có đủ lệnh (kể cả lệnh con)", len(cat) >= 100 and "ban" in cat and "fun hug" in cat and "wordchain hint" in cat, str(len(cat)))
    check("danh mục ghi tên tham số tiếng Anh", "reason:string" in text and "amount*:integer" in text)

    ask_calls = []
    answer = {"v": "{}"}
    async def _ask(system, user, **kw):
        ask_calls.append(user); return answer["v"]
    old_ask = ai_client.ask
    ai_client.ask = _ask

    def perms(**kw):
        base = dict(administrator=False, ban_members=False, manage_messages=False, use_application_commands=True)
        base.update(kw); return N18(**base)

    class Typing:
        async def __aenter__(self): return None
        async def __aexit__(self, *a): return False

    nam = N18(id=111111111111111111, display_name="Nam", name="nam", global_name=None, mention="<@111111111111111111>")
    nam2 = N18(id=222222222222222222, display_name="Namm", name="namm", global_name=None, mention="x")
    boss = N18(id=1, display_name="Sếp", name="sep", global_name=None, mention="<@1>")
    mine = {"p": perms(administrator=True)}
    channel = N18(id=5, typing=lambda: Typing(), permissions_for=lambda u: mine["p"], mention="<#5>")
    async def _fetch(uid): raise discord.NotFound("x")
    guild = N18(id=7, members=[nam, nam2, boss], roles=[], text_channels=[channel], channels=[channel], name="S",
                get_member=lambda i: {m.id: m for m in [nam, nam2, boss]}.get(i), fetch_member=_fetch, self_role=None)

    def msg(author=boss, g=guild):
        sent = []
        class Sent:
            async def edit(self, **kw): sent.append(("edit", kw))
        async def reply(content, **kw):
            sent.append((content, kw)); return Sent()
        return N18(author=author, guild=g, channel=channel, mentions=[], reply=reply), sent

    def click(user=boss):
        out = []
        done = {"v": False}
        async def send(content=None, **kw): done["v"] = True; out.append(("send", content, kw))
        async def defer(**kw): done["v"] = True; out.append(("defer", None, kw))
        async def edit_message(**kw): done["v"] = True; out.append(("edit", None, kw))
        async def follow(content=None, **kw): out.append(("follow", content, kw))
        it = N18(user=user, guild=guild, guild_id=7, channel=channel, channel_id=5,
                 response=N18(send_message=send, defer=defer, edit_message=edit_message, is_done=lambda: done["v"]),
                 followup=N18(send=follow))
        return it, out

    async def _flow():
        h = lambda m, t: textcmd.handle(bot, m, t)
        m, sent = msg()
        answer["v"] = '{"command": null}'
        check("không phải lệnh -> trả về cho AI trò chuyện", await h(m, "hôm nay trời đẹp nhỉ") is False and not sent)
        answer["v"] = "```json\n" + _j18.dumps({"command": "fun hug", "args": {"user": "<@111111111111111111>"}}) + "\n```"
        m, sent = msg()
        handled = await h(m, "ôm <@111111111111111111> cái")
        view = sent[0][1].get("view")
        check("hỏi xác nhận, chưa chạy ngay", handled and view is not None and "/fun hug" in sent[0][0] and "Nam" in sent[0][0])
        it, out = click(user=nam)
        await view._yes(it)
        check("người khác bấm ✅ -> không chạy", len(out) == 1 and out[0][2].get("ephemeral") and not view.done)
        it, out = click()
        await view._yes(it)
        check("bấm ✅ -> chạy lệnh thật", out and out[0][0] == "send" and "Nam" in out[0][1] and ("edit", {"view": None}) in sent and not errors, str((out, errors)))
        it, out = click()
        await view._yes(it)
        check("bấm 2 lần -> chỉ chạy 1 lần", not out)

        m, sent = msg(); await h(m, "ôm <@111111111111111111> cái"); view = sent[0][1]["view"]
        it, out = click(); await view._no(it)
        check("bấm ❌ -> hủy", out and out[0][0] == "edit" and "hủy" in out[0][2]["content"])
        m, sent = msg(); await h(m, "ôm <@111111111111111111> cái"); view = sent[0][1]["view"]
        await view.on_timeout()
        check("hết giờ -> hủy, gỡ nút", any(s[0] == "edit" and s[1].get("view") is None for s in sent) and view.done)

        answer["v"] = _j18.dumps({"command": "ban", "args": {"user": "<@111111111111111111>", "reason": "spam"}})
        mine["p"] = perms()
        m, sent = msg(); await h(m, "ban <@111111111111111111> vì spam")
        check("không có quyền -> từ chối, không hiện nút", "không có quyền" in sent[0][0] and "view" not in sent[0][1])
        mine["p"] = perms(ban_members=True)
        m, sent = msg(); await h(m, "ban <@111111111111111111> vì spam"); view = sent[0][1]["view"]
        mine["p"] = perms()
        it, out = click(); await view._yes(it)
        check("mất quyền trước khi bấm ✅ -> không chạy", out[0][2].get("ephemeral") and "quyền" in out[0][1])
        mine["p"] = perms(administrator=True)

        m, sent = msg(); await h(m, "ban thằng spam đi")
        check("AI tự bịa ID -> bị chặn", "view" not in sent[0][1] and "@" in sent[0][0])
        answer["v"] = _j18.dumps({"command": "ban", "args": {}})
        m, sent = msg(); await h(m, "ban đi")
        check("thiếu tham số bắt buộc -> báo thiếu", "thiếu `user`" in sent[0][0] and "view" not in sent[0][1])
        answer["v"] = _j18.dumps({"command": "userinfo", "args": {"user": "Na"}})
        m, sent = msg(); await h(m, "info của Na")
        check("tên trùng nhiều người -> yêu cầu @", "nhiều người" in sent[0][0] and "view" not in sent[0][1])
        answer["v"] = _j18.dumps({"command": "userinfo", "args": {"user": "Nam"}})
        m, sent = msg(); await h(m, "info của Nam")
        check("tên khớp chính xác -> nhận đúng người", "view" in sent[0][1] and "111111111111111111" in sent[0][0])
        answer["v"] = _j18.dumps({"command": "purge", "args": {"amount": 500}})
        m, sent = msg(); await h(m, "xoá 500 tin")
        answer2 = sent[0][0]
        answer["v"] = _j18.dumps({"command": "rps", "args": {"choice": "không-có"}})
        m, sent = msg(); await h(m, "oẳn tù tì")
        check("lựa chọn sai -> liệt kê lựa chọn", "chọn một trong" in sent[0][0], sent[0][0])

        # /purge không xoá tin yêu cầu và tin xác nhận
        seen = {}
        async def _purge(limit, check, before=None): seen.update(limit=limit, before=before); return []
        channel.purge = _purge
        answer["v"] = _j18.dumps({"command": "purge", "args": {"amount": 5}})
        mod = bot.get_cog("Moderation")
        old_log = mod.log_action
        mod.log_action = AsyncMock()
        boss.guild_permissions = perms(administrator=True)
        m, sent = msg(); await h(m, "xoá 5 tin"); view = sent[0][1]["view"]
        it, out = click(); await view._yes(it)
        check("purge: bắt đầu xoá từ trước tin yêu cầu", seen == {"limit": 5, "before": m} and out[0][0] == "defer" and out[0][2]["thinking"] is True, str((seen, out, errors)))
        mod.log_action = old_log

        n = len(ask_calls)
        m, sent = msg(); await h(m, "ping")
        check("gõ đúng tên lệnh -> không tốn lượt AI", len(ask_calls) == n and "/ping" in sent[0][0])
        m, sent = msg(); await h(m, "")
        check("'@bot !' trống -> hướng dẫn", "Ví dụ" in sent[0][0])
        answer["v"] = "không phải json"
        m, sent = msg()
        check("AI trả sai định dạng -> báo lỗi, không chạy", await h(m, "abc xyz") is True and "view" not in sent[0][1])

        # lệnh chỉ gọi bằng lời, không tốn chỗ slash
        ran = []
        class Extra:
            @textcmd.text_only
            @discord.app_commands.command(name="chao", description="Chào")
            async def chao(self, interaction, ten: str): ran.append((self, ten))
        extra = Extra(); bot.cogs["Extra"] = extra
        before = len(bot.tree.get_commands())
        answer["v"] = _j18.dumps({"command": "chao", "args": {"ten": "An"}})
        m, sent = msg(); await h(m, "chào An"); view = sent[0][1]["view"]
        it, out = click(); await view._yes(it)
        check("@text_only: chạy được, không chiếm chỗ slash", ran == [(extra, "An")] and len(bot.tree.get_commands()) == before and "**chao**" in sent[0][0], str(errors))
        del bot.cogs["Extra"]
        joke = bot.tree.commands["joke"]
        moved = textcmd.move_to_text(bot, ["joke", "khongco"])
        c2 = textcmd.build_catalog(bot)
        check("TEXT_ONLY_COMMANDS: gỡ khỏi slash nhưng vẫn gọi được", moved == ["joke"] and "joke" not in bot.tree.commands and "joke" in c2 and not c2["joke"].slash and c2["joke"].binding is not None)
        bot.tree.add_command(joke); bot.moved_commands.clear()

    _a18.run(_flow())

    # on_message: chỉ "@bot !..." mới vào phần lệnh
    from cogs.ai_chat import AIChat
    got = []
    async def _handle(b, message, t): got.append(t); return True
    old_handle = textcmd.handle
    textcmd.handle = _handle
    async def _route(content, mention=True):
        cog = AIChat(N18(user=N18(id=999), get_cog=lambda n: None))
        async def noop(*a, **k): pass
        m = N18(author=N18(bot=False, id=1), guild=N18(id=7, self_role=None), channel=N18(id=5), content=content,
                mentions=[cog.bot.user] if mention else [], attachments=[], role_mentions=[], add_reaction=noop)
        await cog.on_message(m)
    _a18.run(_route("<@999> !xem avatar"))
    _a18.run(_route("<@999> ! ping"))
    _a18.run(_route("!ping", mention=False))
    textcmd.handle = old_handle
    check("on_message: '@bot !' vào phần lệnh, thiếu @ thì không", got == ["xem avatar", "ping"], str(got))
    ai_client.ask = old_ask
    bot.tree.interaction_check, bot.tree.on_error = old_check, old_err
except Exception as e:  # noqa: BLE001
    import traceback; traceback.print_exc()
    check("phần gọi lệnh bằng lời", False, repr(e))

print("== 19. Chạy trên Render ==")
try:
    import asyncio as _a19, os as _o19, shutil as _s19, datetime as _d19
    from types import SimpleNamespace as N19
    import persist

    saved = []
    class Att:
        def __init__(self, name, raw): self.filename, self.raw = name, raw
        async def read(self): return self.raw
    class DM:
        def __init__(self): self.msgs = []
        async def history(self, limit=None):
            for m in reversed(self.msgs): yield m
    dm = DM()
    class User:
        dm_channel = dm
        async def send(self, content=None, file=None, silent=False):
            att = [Att(_o19.path.basename(file.fp), open(file.fp, "rb").read())] if file else []
            dm.msgs.append(N19(author=N19(id=999), attachments=att, created_at=_d19.datetime.now(), silent=silent))
    owner_user = User()
    class FBot:
        user = N19(id=999)
        def get_user(self, uid): return owner_user

    old_owner, old_path = config.OWNER_IDS, config.DB_PATH
    config.OWNER_IDS = {42}
    config.DB_PATH = TEST_DB + ".render"

    async def _flow():
        if _o19.path.exists(config.DB_PATH): _o19.remove(config.DB_PATH)
        await db.init_db()
        check("chưa có bản sao lưu -> 'none', không chặn", await persist.restore_latest(FBot()) == "none" and not persist.blocked)
        await db.set_kv(5, "k", "gia-tri")
        check("gửi sao lưu (im lặng)", await persist.send_backup(FBot()) and dm.msgs[-1].silent)
        _o19.remove(config.DB_PATH); await db.init_db()   # mô phỏng Render xóa ổ đĩa
        check("DB trống -> khôi phục đúng dữ liệu", await persist.restore_latest(FBot()) == "restored" and await db.get_kv(5, "k") == "gia-tri")
        dm.msgs.append(N19(author=N19(id=42), attachments=[Att("bot_data_20990101_000000.db.zip", b"rac")], created_at=_d19.datetime.max))
        check("bỏ qua file không do bot gửi", await persist.restore_latest(FBot()) == "restored")
        dm.msgs.append(N19(author=N19(id=999), attachments=[Att("bot_data_20990101_000000.db.zip", b"rac")], created_at=_d19.datetime.max))
        n = len(dm.msgs)
        check("file hỏng -> 'failed' và ngừng tự sao lưu", await persist.restore_latest(FBot()) == "failed" and persist.blocked and not await persist.send_backup(FBot()) and len(dm.msgs) == n)
        persist.blocked = False

        # lỗi mạng khi đăng nhập -> thử lại, không chết
        tries, waits = [], []
        class LoginBot:
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def start(self, token):
                tries.append(1)
                if len(tries) == 1: raise main.aiohttp.ClientError("mat mang")
                if len(tries) == 2:
                    e = discord.HTTPException(None, "rate"); e.status = 429
                    e.response = N19(headers={"Retry-After": "500"}); raise e
        async def _pause(stop, s): waits.append(s); return False
        old = main.create_bot, main.bot, main.pause
        main.create_bot, main.bot, main.pause = (lambda privileged=True: LoginBot()), LoginBot(), _pause
        await main.run_bot(_a19.Event())
        check("lỗi mạng rồi 429 -> đợi rồi thử lại (theo Retry-After)", len(tries) == 3 and waits == [60, 500], str((tries, waits)))
        main.create_bot, main.bot, main.pause = old

        # SIGTERM -> sao lưu rồi mới đóng
        order = []
        class Running(FBot):
            def is_ready(self): return True
            async def close(self): order.append(("close", len(dm.msgs)))
        old_bot = main.bot; main.bot = Running()
        n = len(dm.msgs)
        task = _a19.create_task(_a19.sleep(100))
        await main.shutdown(task)
        check("tắt bot: sao lưu xong mới đóng", order == [("close", n + 1)] and task.cancelled(), str(order))
        main.bot = old_bot
        stop = _a19.Event(); stop.set()
        check("đang đợi khởi động mà bị tắt -> thoát ngay", await main.pause(stop, 100) is True)

    _a19.run(_flow())
    config.OWNER_IDS, config.DB_PATH = old_owner, old_path
    for f in glob.glob(TEST_DB + ".render*"):
        _o19.remove(f)
    _yaml = open(os.path.join(HERE, "render.yaml"), encoding="utf-8").read()
    check("render.yaml có AUTO_RESTORE + bản Python cố định", "AUTO_RESTORE" in _yaml and open(os.path.join(HERE, ".python-version")).read().startswith("3.12"))
except Exception as e:  # noqa: BLE001
    import traceback; traceback.print_exc()
    check("phần Render", False, repr(e))

print(f"\nKẾT QUẢ: {PASS} đúng, {FAIL} sai")
sys.exit(0 if FAIL == 0 else 1)

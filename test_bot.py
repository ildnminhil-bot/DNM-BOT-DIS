"""
Script tự kiểm tra lỗi - CHẠY SAU MỖI LẦN SỬA CODE:
    python test_bot.py

Kiểm tra: cú pháp, import, nạp 10 cogs, đăng ký lệnh slash, bộ lọc từ cấm,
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
        "chaton", "chatoff", "warn", "unwarn", "ban", "remind", "8ball", "poll", "help", "ping", "setkenh",
        "role_them", "role_xoa", "role_panel", "noitu_reset", "noitu_bxh", "noitu_trangthai", "noitu_kiemtra",
        "noitu_goiy", "noitu_tudien", "lock", "unlock", "nick", "giaorole", "thurole", "banlist", "automod",
        "tucam", "serverconfig", "welcome_set", "autorole", "rank", "topxp", "afk", "rps", "ship",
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
    member = SimpleNamespace(mention="<@1>", display_name="Nam")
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

print(f"\nKẾT QUẢ: {PASS} đúng, {FAIL} sai")
sys.exit(0 if FAIL == 0 else 1)

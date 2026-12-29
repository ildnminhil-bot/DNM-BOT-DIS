"""
Gọi lệnh bằng lời: "@bot !<mô tả việc muốn làm>".

AI chọn lệnh + tham số -> bot hỏi xác nhận (✅/❌) -> chạy đúng hàm của lệnh slash đó.
Lệnh slash hiện có tự dùng được, không phải viết lại gì.

Thêm lệnh mới mà KHÔNG tốn chỗ slash (Discord chỉ cho 100 lệnh): trong cog, đặt @textcmd.text_only lên trên cùng:

    @textcmd.text_only
    @app_commands.command(name="chao", description="Chào một người.")
    @app_commands.describe(user="Người muốn chào")
    async def chao(self, interaction: discord.Interaction, user: discord.Member):
        await interaction.response.send_message(f"Chào {user.mention}!")

Hoặc chuyển lệnh slash có sẵn sang chỉ gọi bằng lời: biến môi trường TEXT_ONLY_COMMANDS="joke,horoscope,fun".
"""
import inspect
import json
import re

import discord
from discord import app_commands

import ai_client
import helpers

MARK = "!"
CONFIRM_SECONDS = 60
SNOWFLAKE = re.compile(r"\d{15,22}")

SELF_WORDS = {"me", "toi", "minh", "tao", "tui", "em"}
HERE_WORDS = {"here", "kenh nay", "o day"}
TRUE_WORDS = {"true", "1", "yes", "co", "bat", "on"}
FALSE_WORDS = {"false", "0", "no", "khong", "tat", "off"}

SYSTEM_PROMPT = """Bạn là bộ phân tích yêu cầu cho một bot Discord. Người dùng mô tả bằng lời việc muốn bot làm.
Chọn ĐÚNG MỘT lệnh trong danh sách và trích tham số. Chỉ trả về JSON, không giải thích:
{"command": "<tên lệnh>" hoặc null, "args": {"<tên tham số>": <giá trị>}}
Quy tắc:
- Chỉ chọn lệnh khi người dùng đang muốn bot THỰC HIỆN việc đó. Trò chuyện, hỏi đáp thường, hoặc không lệnh nào khớp -> "command": null.
- Không bịa tham số: người dùng không nói thì bỏ qua. Dấu * là bắt buộc nhưng thiếu thì vẫn bỏ qua.
- user / role / channel: ghi y nguyên mention (<@123>, <@&123>, <#123>) hoặc tên như người dùng viết. Chính người nói -> "me". Kênh đang chat -> "here".
- Chữ tự do (lý do, nội dung, câu hỏi): chép nguyên văn phần người dùng viết.
- Tham số có lựa chọn: dùng đúng value trong danh sách.
- Số/thời lượng: đổi theo đơn vị ghi trong mô tả tham số.

DANH SÁCH LỆNH (tên — mô tả | tham số:kiểu):
"""


class TextOnly:
    """Bọc một lệnh để cog không đăng ký nó thành lệnh slash (chỉ gọi được bằng lời)."""

    def __init__(self, command):
        self.command = command


def text_only(command):
    return TextOnly(command)


def move_to_text(bot, names) -> list:
    """Gỡ lệnh slash khỏi cây (giải phóng chỗ) nhưng vẫn gọi được bằng `@bot !`."""
    store = getattr(bot, "moved_commands", None)
    if store is None:
        store = bot.moved_commands = {}
    moved = []
    for name in names:
        command = bot.tree.remove_command(name)
        if command is not None:
            store[name] = command
            moved.append(name)
    return moved


class Entry:
    def __init__(self, name: str, command, binding, slash: bool):
        self.name, self.command, self.binding, self.slash = name, command, binding, slash

    @property
    def label(self) -> str:
        return f"/{self.name}" if self.slash else self.name

    def chain(self):
        """Lệnh và các nhóm cha của nó."""
        node = self.command
        while node is not None:
            yield node
            node = getattr(node, "parent", None)


def build_catalog(bot) -> dict:
    catalog = {}

    def walk(node, prefix, binding, slash):
        name = f"{prefix}{node.name}"
        children = getattr(node, "commands", None)
        if children is not None:
            for child in children:
                walk(child, name + " ", binding, slash)
        elif hasattr(node, "parameters"):
            catalog[name] = Entry(name, node, getattr(node, "binding", None) or binding, slash)

    for command in bot.tree.get_commands():
        walk(command, "", None, True)
    for command in getattr(bot, "moved_commands", {}).values():
        walk(command, "", None, False)
    for cog in bot.cogs.values():
        for attr in dir(type(cog)):
            value = inspect.getattr_static(type(cog), attr, None)
            if isinstance(value, TextOnly):
                walk(value.command, "", cog, False)
    return catalog


def describe_catalog(catalog: dict) -> str:
    lines = []
    for name in sorted(catalog):
        command = catalog[name].command
        params = []
        for p in command.parameters:
            item = f"{p.display_name}{'*' if p.required else ''}:{p.type.name}"
            if p.choices:
                item += "{" + "|".join(f"{c.value}={c.name}" if str(c.value) != c.name else str(c.value)
                                       for c in p.choices) + "}"
            hint = str(p.description or "")
            if hint and hint != "…":
                item += f" ({hint[:60]})"
            params.append(item)
        line = f"- {name} — {command.description}"
        if params:
            line += " | " + "; ".join(params)
        lines.append(line)
    return "\n".join(lines)


async def detect(text: str, catalog: dict):
    """Trả về (tên lệnh hoặc None, args). Lỗi gọi AI -> ai_client.AIError."""
    # Gõ đúng tên lệnh không cần tham số thì khỏi hỏi AI (đỡ tốn quota)
    typed = " ".join(text.lower().lstrip("/").split())
    if typed in catalog and not any(p.required for p in catalog[typed].command.parameters):
        return typed, {}
    answer = await ai_client.ask(SYSTEM_PROMPT + describe_catalog(catalog), text, max_tokens=1500, temperature=0)
    start, end = answer.find("{"), answer.rfind("}")
    try:
        data = json.loads(answer[start:end + 1])
        name = data.get("command")
        args = data.get("args") or {}
    except (ValueError, AttributeError):
        raise ai_client.AIError("other", "AI trả về không đúng định dạng")
    if not isinstance(name, str) or not isinstance(args, dict):
        return None, {}
    name = " ".join(name.lower().lstrip("/").split())
    return (name, args) if name in catalog else (None, {})


# ---------------------------------------------------------------- tham số
class BadArg(Exception):
    pass


def _annotation(command, param_name: str) -> str:
    return str(inspect.signature(command.callback).parameters[param_name].annotation)


def _need_in_text(value: str, text: str):
    """ID hoặc tên AI đưa ra phải có thật trong câu người dùng viết (chống AI tự bịa đối tượng)."""
    uid = helpers.parse_user_id(value) if not value.startswith(("<#", "<@&")) else None
    found = SNOWFLAKE.search(value)
    if found or uid is not None:
        if found and found.group() not in text:
            raise BadArg("bạn chưa nhắc đối tượng này trong câu, hãy @ đúng người/role/kênh")
    elif helpers.norm_key(value.lstrip("@#")) not in helpers.norm_key(text):
        raise BadArg(f"không thấy “{value}” trong câu bạn viết, hãy @ đúng đối tượng")


def _by_name(items, query: str, what: str):
    def key(s):
        return " ".join(helpers.norm_key(s).replace("-", " ").replace("_", " ").split())

    q = key(query.lstrip("@#"))
    exact = [i for i in items if key(i.name) == q]
    found = exact or [i for i in items if q and q in key(i.name)]
    if len(found) == 1:
        return found[0]
    if found:
        raise BadArg(f"có nhiều {what} khớp “{query}”, hãy @ hoặc # đúng {what}")
    raise BadArg(f"không tìm thấy {what} “{query}”")


async def _member(value: str, message, text: str):
    guild = message.guild
    if helpers.norm_key(value) in SELF_WORDS:
        return message.author
    _need_in_text(value, text)
    uid = helpers.parse_user_id(value)
    if guild is None:
        for user in message.mentions:
            if user.id == uid:
                return user
        raise BadArg("trong tin nhắn riêng chỉ chọn được chính bạn")
    if uid is not None:
        member = guild.get_member(uid)
        if member is None:
            try:
                member = await guild.fetch_member(uid)
            except (discord.NotFound, discord.HTTPException):
                raise BadArg("người này không có trong server")
        return member
    found = helpers.find_members(guild, value, 5)
    if len(found) == 1:
        return found[0]
    if found:
        raise BadArg(f"có nhiều người khớp “{value}”, hãy @ đúng người")
    raise BadArg(f"không tìm thấy thành viên “{value}”")


def _role(value: str, message, text: str):
    if message.guild is None:
        raise BadArg("role chỉ có trong server")
    _need_in_text(value, text)
    found = SNOWFLAKE.search(value)
    if found:
        role = message.guild.get_role(int(found.group()))
        if role is None:
            raise BadArg("không tìm thấy role")
        return role
    return _by_name([r for r in message.guild.roles if r.name != "@everyone"], value, "role")


def _channel(value: str, message, text: str, annotation: str):
    if helpers.norm_key(value) in HERE_WORDS:
        return message.channel
    if message.guild is None:
        raise BadArg("kênh chỉ có trong server")
    _need_in_text(value, text)
    found = SNOWFLAKE.search(value)
    if found:
        channel = message.guild.get_channel(int(found.group()))
        if channel is None:
            raise BadArg("không tìm thấy kênh")
        return channel
    pool = message.guild.text_channels if "TextChannel" in annotation else message.guild.channels
    return _by_name(pool, value, "kênh")


def _choice(param, value: str):
    q = helpers.norm_key(value)
    for c in param.choices:
        if q in (helpers.norm_key(str(c.value)), helpers.norm_key(c.name)):
            return c
    raise BadArg("chọn một trong: " + ", ".join(c.name for c in param.choices))


def _check_range(param, number, what: str):
    low, high = param.min_value, param.max_value
    if (low is not None and number < low) or (high is not None and number > high):
        low = "?" if low is None else low
        high = "?" if high is None else high
        raise BadArg(f"{what} phải từ {low} đến {high}")


async def _convert(entry: Entry, param, value, message, text: str):
    """Trả về (giá trị đưa vào hàm, chữ hiển thị khi xác nhận)."""
    kind = param.type.name
    raw = str(value).strip()
    annotation = _annotation(entry.command, param.name)

    if param.choices:
        choice = _choice(param, raw)
        return (choice if "Choice" in annotation else choice.value), choice.name
    if kind == "user":
        member = await _member(raw, message, text)
        return member, f"{member.display_name} (<@{member.id}>)"
    if kind == "role":
        role = _role(raw, message, text)
        return role, f"@{role.name}"
    if kind == "channel":
        channel = _channel(raw, message, text, annotation)
        return channel, f"<#{channel.id}>"
    if kind == "mentionable":
        if raw.startswith("<@&"):
            role = _role(raw, message, text)
            return role, f"@{role.name}"
        member = await _member(raw, message, text)
        return member, member.display_name
    if kind in ("integer", "number"):
        try:
            number = float(raw)
            if kind == "integer":
                if not number.is_integer():
                    raise ValueError
                number = int(number)
        except (ValueError, OverflowError):
            raise BadArg("cần một con số" + (" nguyên" if kind == "integer" else ""))
        _check_range(param, number, "số")
        return number, str(number)
    if kind == "boolean":
        word = helpers.norm_key(raw)
        if word in TRUE_WORDS:
            return True, "có"
        if word in FALSE_WORDS:
            return False, "không"
        raise BadArg("cần có hoặc không")
    if kind == "string":
        if SNOWFLAKE.fullmatch(raw) and raw not in text:
            raise BadArg("ID này không có trong câu bạn viết")
        _check_range(param, len(raw), "độ dài chữ")
        return raw, f"“{raw[:300]}{'…' if len(raw) > 300 else ''}”"
    raise BadArg("loại tham số này (file đính kèm) chỉ dùng được bằng lệnh /")


async def resolve_args(entry: Entry, args: dict, message, text: str):
    """(kwargs, các dòng hiển thị, các lỗi)."""
    kwargs, shown, problems = {}, [], []
    for param in entry.command.parameters:
        value = args.get(param.display_name, args.get(param.name))
        if value is None or value == "":
            if param.required:
                problems.append(f"thiếu `{param.display_name}` ({param.description or param.type.name})")
            continue
        try:
            kwargs[param.name], label = await _convert(entry, param, value, message, text)
            shown.append(f"• {param.display_name}: {label}")
        except BadArg as e:
            problems.append(f"`{param.display_name}`: {e}")
    return kwargs, shown, problems


# ---------------------------------------------------------------- quyền (Discord chỉ tự kiểm tra cho lệnh slash)
def permission_problem(entry: Entry, user, channel, guild):
    """None nếu được phép, ngược lại là câu từ chối."""
    nodes = list(entry.chain())
    if guild is None:
        if any(getattr(n, "guild_only", False) or getattr(n, "default_permissions", None) is not None for n in nodes):
            return "Lệnh này chỉ dùng được trong server thôi nhé."
        return None
    perms = channel.permissions_for(user)
    if perms.administrator:
        return None
    if not getattr(perms, "use_application_commands", True):
        return "Bạn không được dùng lệnh trong kênh này 🙅"
    for node in nodes:
        needed = getattr(node, "default_permissions", None)
        if needed is None:
            continue
        wanted = [name for name, on in dict(needed).items() if on]
        # default_permissions rỗng = chỉ quản trị viên
        if not wanted or not all(getattr(perms, name, False) for name in wanted):
            return "Bạn không có quyền dùng lệnh này 🙅"
    return None


# ---------------------------------------------------------------- chạy lệnh
class _Response:
    def __init__(self, response):
        self._response = response

    async def defer(self, *, ephemeral: bool = False, thinking: bool = True):
        # Nút bấm mặc định "defer" là sửa tin chứa nút; ép thành tin mới như lệnh slash
        await self._response.defer(ephemeral=ephemeral, thinking=True)

    def __getattr__(self, name):
        return getattr(self._response, name)


class CommandInteraction:
    """Interaction của nút ✅, giả làm interaction của lệnh slash."""

    def __init__(self, interaction, command, request_message):
        self._interaction = interaction
        self.command = command
        self.response = _Response(interaction.response)
        self.purge_before = request_message   # /purge không xoá tin yêu cầu & tin xác nhận

    def __getattr__(self, name):
        return getattr(self._interaction, name)


async def execute(bot, entry: Entry, kwargs: dict, interaction, request_message):
    proxy = CommandInteraction(interaction, entry.command, request_message)
    try:
        await bot.tree.interaction_check(proxy)   # danh sách chặn
        problem = permission_problem(entry, proxy.user, proxy.channel, proxy.guild)
        if problem:
            await proxy.response.send_message(problem, ephemeral=True)
            return
        can_run = getattr(entry.command, "_check_can_run", None)
        if can_run is not None:
            if not await can_run(proxy):
                raise app_commands.CheckFailure("check")
        else:
            for predicate in getattr(entry.command, "checks", []):
                result = predicate(proxy)
                if inspect.isawaitable(result):
                    result = await result
                if not result:
                    raise app_commands.CheckFailure("check")
        args = (entry.binding, proxy) if entry.binding is not None else (proxy,)
        await entry.command.callback(*args, **kwargs)
        bot.dispatch("app_command_completion", proxy, entry.command)
    except Exception as e:  # noqa: BLE001
        await bot.tree.on_error(proxy, e)


class ConfirmRun(discord.ui.View):
    def __init__(self, author_id: int, run):
        super().__init__(timeout=CONFIRM_SECONDS)
        self.author_id, self.run, self.done, self.message = author_id, run, False, None
        yes = discord.ui.Button(label="Chạy", emoji="✅", style=discord.ButtonStyle.success)
        no = discord.ui.Button(label="Hủy", emoji="❌", style=discord.ButtonStyle.secondary)
        yes.callback, no.callback = self._yes, self._no
        self.add_item(yes)
        self.add_item(no)

    async def _claim(self, interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("Chỉ người ra lệnh mới bấm được nút này 😉", ephemeral=True)
            return False
        if self.done:
            return False
        self.done = True
        self.stop()
        return True

    async def _yes(self, interaction):
        if not await self._claim(interaction):
            return
        await self.run(interaction)          # trả lời Discord trước (hạn 3 giây)
        await self._close()                  # rồi mới gỡ nút

    async def _no(self, interaction):
        if await self._claim(interaction):
            await interaction.response.edit_message(content="❌ Đã hủy.", view=None)

    async def on_timeout(self):
        if not self.done:
            self.done = True
            await self._close(content="⌛ Hết thời gian xác nhận, đã hủy.")

    async def _close(self, **changes):
        if self.message is None:
            return
        try:
            await self.message.edit(view=None, **changes)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass


async def _say(message, text: str, **kwargs):
    return await message.reply(text[:2000], mention_author=False,
                               allowed_mentions=discord.AllowedMentions.none(), **kwargs)


USAGE = (
    "Gõ `@bot !` rồi nói việc bạn muốn làm, mình sẽ hỏi lại trước khi chạy. Ví dụ:\n"
    "• `@bot !xem avatar của @An`\n"
    "• `@bot !nhắc mình uống nước sau 10 phút`\n"
    "• `@bot !cấm chat @Nam 30 phút vì spam`\n"
    "Lệnh `/` vẫn dùng như cũ, xem `/help`."
)


async def handle(bot, message, text: str) -> bool:
    """Xử lý phần sau dấu "!". True = đã lo xong; False = không phải lệnh, để AI trò chuyện."""
    if not text:
        await _say(message, USAGE)
        return True
    catalog = build_catalog(bot)
    try:
        async with message.channel.typing():
            name, args = await detect(text, catalog)
    except ai_client.AIError as e:
        print(f"[LENH BANG LOI] {e.kind}")
        await _say(message, ai_client.friendly_error(e))
        return True
    if name is None:
        return False

    entry = catalog[name]
    problem = permission_problem(entry, message.author, message.channel, message.guild)
    if problem:
        await _say(message, problem)
        return True
    kwargs, shown, problems = await resolve_args(entry, args, message, text)
    if problems:
        await _say(message, f"Mình hiểu bạn muốn dùng **{entry.label}**, nhưng:\n"
                            + "\n".join(f"• {p}" for p in problems)
                            + "\nGõ lại `@bot !...` kèm đủ thông tin nhé.")
        return True

    async def run(interaction):
        await execute(bot, entry, kwargs, interaction, message)

    view = ConfirmRun(message.author.id, run)
    body = "\n".join([f"Chạy lệnh **{entry.label}** nhé?", f"_{entry.command.description}_", *shown])
    view.message = await _say(message, body, view=view)
    return True

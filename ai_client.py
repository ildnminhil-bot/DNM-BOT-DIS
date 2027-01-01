"""
Client Gemini (qua endpoint tương thích OpenAI) dùng chung cho chat AI, kiểm tra nối từ và các lệnh AI.

Độ bền (v7.1):
- Tự thử lần lượt: model chọn (chủ bot đổi bằng `!model`) -> model từng chạy tốt -> model dự phòng.
- Model bị gỡ (404) thì nhớ "chết" 6 giờ, không gọi lại; hết quota (429) / quá tải (5xx) / timeout thì nghỉ ngắn.
- Nếu mọi model đều 404 (Google đổi tên/tắt model) -> tự hỏi Google danh sách model đang có và chọn model Flash mới nhất.
- Model "suy nghĩ" ăn hết token nên trả rỗng -> tự gọi lại với giới hạn token lớn hơn.
- Lỗi key sai / thiếu quyền -> báo ngay, không thử vô ích.
- `friendly_error()` đổi lỗi kỹ thuật thành câu tiếng Việt dễ hiểu cho người dùng.
"""
import asyncio
import re
import threading
import time
from typing import Optional

from openai import (APIConnectionError, APIStatusError, APITimeoutError, AuthenticationError,
                    BadRequestError, InternalServerError, NotFoundError, OpenAI,
                    PermissionDeniedError, RateLimitError)

import config

_client: Optional[OpenAI] = None
_override: Optional[str] = None        # model do chủ bot chọn bằng !model (lưu DB, nạp lại khi khởi động)
_last_good: Optional[str] = None       # model gần nhất gọi thành công
_dead_until: dict = {}                 # model -> thời điểm được thử lại
_discovered: list = []                 # model tìm được từ API
_discovered_at: float = 0.0
_last_error: str = ""                  # lỗi cuối cùng (cho /aistatus)

DEAD_404 = 6 * 3600
DEAD_RATE = 60
DEAD_TEMP = 20


class AIError(Exception):
    """Lỗi AI đã phân loại. kind: auth | quota | notfound | busy | bad | empty | other"""

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail


def client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(
            api_key=config.GEMINI_API_KEY or "missing-key",
            base_url=config.GEMINI_BASE_URL,
            timeout=config.GEMINI_TIMEOUT,
            max_retries=1,
        )
    return _client


# ---------------------------------------------------------------- chọn model
def set_override(model: Optional[str]):
    global _override
    _override = (model or "").strip() or None
    if _override:
        _dead_until.pop(_override, None)


def get_override() -> Optional[str]:
    return _override


def _base_models() -> list:
    out = []
    for m in [_override, config.GEMINI_MODEL, _last_good, *config.GEMINI_FALLBACK_MODELS, *_discovered]:
        if m and m not in out:
            out.append(m)
    return out


def _ordered_models() -> list:
    """Model còn sống trước, model đang 'nghỉ' xếp sau (vẫn thử nếu mọi model đều nghỉ)."""
    now = time.time()
    models = _base_models()
    alive = [m for m in models if _dead_until.get(m, 0) <= now]
    resting = [m for m in models if m not in alive]
    return alive + resting


def _mark(model: str, seconds: float):
    _dead_until[model] = time.time() + seconds


_SKIP = ("tts", "live", "image", "audio", "embed", "transcribe", "omni", "robotics", "computer", "native", "veo", "imagen", "aqa")


def _version_key(name: str):
    nums = re.findall(r"\d+(?:\.\d+)?", name)
    ver = float(nums[0]) if nums else 0.0
    lite = 0 if "lite" in name else 1
    preview = 0 if "preview" in name or "exp" in name else 1
    return (preview, ver, lite)


def discover_models(force: bool = False) -> list:
    """Hỏi Google danh sách model đang có, giữ lại các model chat dòng Flash. Cache 1 giờ."""
    global _discovered, _discovered_at
    if not force and _discovered and time.time() - _discovered_at < 3600:
        return _discovered
    try:
        names = [getattr(m, "id", "") for m in client().models.list()]
    except Exception as e:  # noqa: BLE001
        print(f"[GEMINI] Không lấy được danh sách model: {type(e).__name__}")
        return _discovered
    names = [n.split("/")[-1] for n in names if n]
    flash = [n for n in names if n.startswith("gemini-") and "flash" in n and not any(s in n for s in _SKIP)]
    flash.sort(key=_version_key, reverse=True)
    _discovered, _discovered_at = flash[:6], time.time()
    print(f"[GEMINI] Model tìm được: {_discovered}")
    return _discovered


def list_models() -> list:
    return list(discover_models(force=True))


# ---------------------------------------------------------------- gọi API
_reasoning_ok: dict = {}   # model -> mức reasoning đã được chấp nhận (tránh thử lại các mức bị từ chối)


def _ladder(model: str, reasoning):
    """Các mức reasoning thử lần lượt: minimal -> low -> bỏ tham số. Nhớ mức đã chạy được cho từng model."""
    order = ["minimal", "low"]
    if reasoning in order:
        rungs = order[order.index(reasoning):] + [None]
    else:
        rungs = [reasoning, None] if reasoning else [None]
    if reasoning in order and model in _reasoning_ok and _reasoning_ok[model] in rungs:
        rungs = rungs[rungs.index(_reasoning_ok[model]):]
    return rungs


def _build_kwargs(model, messages, temperature, max_tokens, rung, stream=False):
    kwargs = dict(messages=messages, model=model, temperature=temperature, max_tokens=max_tokens)
    if rung:
        kwargs["reasoning_effort"] = rung
    if stream:
        kwargs["stream"] = True
    return kwargs


def _call(c, model, messages, temperature, max_tokens, reasoning):
    last = None
    for rung in _ladder(model, reasoning):
        try:
            resp = c.chat.completions.create(**_build_kwargs(model, messages, temperature, max_tokens, rung))
            if reasoning in (None, "minimal", "low"):
                _reasoning_ok[model] = rung
            return resp
        except BadRequestError as e:
            last = e
            if rung is None:
                raise
    raise last


def _empty_by_length(resp) -> bool:
    try:
        ch = resp.choices[0]
        return not (ch.message.content or "").strip() and getattr(ch, "finish_reason", "") == "length"
    except (AttributeError, IndexError):
        return False


def complete(messages: list, temperature: float = 0.8, max_tokens: Optional[int] = None,
             timeout: Optional[float] = None, retries: Optional[int] = None, model: Optional[str] = None,
             reasoning: Optional[str] = None):
    """Gọi Gemini (đồng bộ - hãy chạy trong thread, dùng `acomplete`). Lỗi -> AIError."""
    global _last_good, _last_error
    c = client()
    if timeout is not None or retries is not None:
        c = c.with_options(
            timeout=timeout if timeout is not None else config.GEMINI_TIMEOUT,
            max_retries=retries if retries is not None else 1,
        )
    limit = max_tokens or config.MAX_OUTPUT_TOKENS
    reasoning = reasoning or config.GEMINI_REASONING or None
    tried, errors = set(), []
    discovered_once = False

    queue = [model] if model else _ordered_models()
    while queue:
        name = queue.pop(0)
        if name in tried:
            continue
        tried.add(name)
        try:
            resp = _call(c, name, messages, temperature, limit, reasoning)
            if _empty_by_length(resp) and limit < 16000:   # model suy nghĩ hết token
                resp = _call(c, name, messages, temperature, min(limit * 4, 16000), reasoning)
            _last_good, _last_error = name, ""
            return resp
        except (AuthenticationError, PermissionDeniedError) as e:
            _last_error = f"{type(e).__name__}: {e}"
            raise AIError("auth", str(e)) from e
        except NotFoundError as e:
            print(f"[GEMINI] Model '{name}' không tồn tại / đã bị gỡ (404)")
            _mark(name, DEAD_404)
            errors.append(("notfound", str(e)))
        except RateLimitError as e:
            print(f"[GEMINI] Model '{name}' hết quota (429)")
            _mark(name, DEAD_RATE)
            errors.append(("quota", str(e)))
        except (InternalServerError, APIConnectionError, APITimeoutError) as e:
            print(f"[GEMINI] Model '{name}' quá tải/mất kết nối ({type(e).__name__})")
            _mark(name, DEAD_TEMP)
            errors.append(("busy", str(e)))
        except BadRequestError as e:
            errors.append(("bad", str(e)))
            break  # lỗi do nội dung yêu cầu, đổi model cũng vô ích
        except APIStatusError as e:
            _mark(name, DEAD_TEMP)
            errors.append(("other", f"{e.status_code}: {e}"))
        if not queue and not model and not discovered_once and all(k == "notfound" for k, _ in errors):
            discovered_once = True
            queue = [m for m in discover_models(force=True) if m not in tried]

    kinds = [k for k, _ in errors]
    kind = "bad" if "bad" in kinds else ("quota" if "quota" in kinds else ("busy" if "busy" in kinds else
           ("notfound" if kinds and all(k == "notfound" for k in kinds) else "other")))
    detail = errors[-1][1] if errors else "không có model nào để thử"
    _last_error = f"{kind}: {detail[:300]}"
    raise AIError(kind, detail)


async def astream(messages: list, temperature: float = 0.8, max_tokens: Optional[int] = None):
    """Sinh dần từng mẩu chữ từ Gemini (streaming) để bot trả lời hiện chữ ngay thay vì chờ xong cả câu.
    Tự đổi model khi lỗi TRƯỚC khi có chữ đầu tiên; lỗi giữa chừng -> ném lỗi (caller giữ phần đã có).
    Không có model nào stream được -> AIError."""
    global _last_good, _last_error
    loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    stop = threading.Event()
    limit = max_tokens or config.CHAT_MAX_TOKENS
    reasoning = config.GEMINI_REASONING or None

    def put(kind, val=None):
        loop.call_soon_threadsafe(q.put_nowait, (kind, val))

    def worker():
        global _last_good, _last_error
        c = client()
        if hasattr(c, "with_options"):
            c = c.with_options(timeout=config.CHAT_TIMEOUT, max_retries=0)
        errors = []
        for name in _ordered_models():
            got = False
            try:
                stream = None
                for rung in _ladder(name, reasoning):
                    try:
                        stream = c.chat.completions.create(**_build_kwargs(name, messages, temperature, limit, rung, stream=True))
                        _reasoning_ok[name] = rung
                        break
                    except BadRequestError:
                        if rung is None:
                            raise
                for chunk in stream:
                    if stop.is_set():
                        try:
                            stream.close()
                        except Exception:  # noqa: BLE001
                            pass
                        return
                    delta = chunk.choices[0].delta.content if getattr(chunk, "choices", None) else None
                    if delta:
                        got = True
                        put("d", delta)
                if got:
                    _last_good, _last_error = name, ""
                    put("end")
                    return
                errors.append(("empty", "stream rỗng"))
            except (AuthenticationError, PermissionDeniedError) as e:
                _last_error = f"{type(e).__name__}: {e}"
                put("err", AIError("auth", str(e)))
                return
            except Exception as e:  # noqa: BLE001
                if got:
                    put("err", e)
                    return
                if isinstance(e, NotFoundError):
                    _mark(name, DEAD_404); errors.append(("notfound", str(e)))
                elif isinstance(e, RateLimitError):
                    _mark(name, DEAD_RATE); errors.append(("quota", str(e)))
                elif isinstance(e, BadRequestError):
                    errors.append(("bad", str(e)))
                    break
                else:
                    _mark(name, DEAD_TEMP); errors.append(("busy", str(e)))
        kinds = [k for k, _ in errors]
        kind = "bad" if "bad" in kinds else ("quota" if "quota" in kinds else ("busy" if "busy" in kinds else
               ("notfound" if kinds and all(k == "notfound" for k in kinds) else "empty")))
        _last_error = f"{kind}: {(errors[-1][1] if errors else '')[:300]}"
        put("err", AIError(kind, errors[-1][1] if errors else "không có model"))

    threading.Thread(target=worker, daemon=True).start()
    try:
        while True:
            kind, val = await q.get()
            if kind == "d":
                yield val
            elif kind == "end":
                return
            else:
                raise val
    finally:
        stop.set()


async def acomplete(messages: list, **kwargs):
    return await asyncio.to_thread(complete, messages, **kwargs)


def reply_text(resp) -> str:
    try:
        return (resp.choices[0].message.content or "").strip()
    except (AttributeError, IndexError):
        return ""


async def ask(system: str, user: str, max_tokens: int = 1024, temperature: float = 0.7) -> str:
    """Hỏi 1 câu một lần (không nhớ hội thoại). Trả về chữ; lỗi -> AIError."""
    resp = await acomplete(
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=temperature, max_tokens=max_tokens,
    )
    text = reply_text(resp)
    if not text:
        raise AIError("empty", "model trả về rỗng")
    return text


def friendly_error(e: Exception) -> str:
    """Câu báo lỗi tiếng Việt cho người dùng (không lộ chi tiết kỹ thuật/khóa)."""
    kind = e.kind if isinstance(e, AIError) else "other"
    return {
        "auth": "🔑 Khóa Gemini API đang sai hoặc bị thu hồi. Chủ bot cần kiểm tra `GEMINI_API_KEY`.",
        "quota": "⏳ Gemini đang hết lượt dùng miễn phí trong phút/ngày này. Đợi một chút rồi hỏi lại nhé!",
        "notfound": "🛠️ Model AI đang dùng đã bị Google gỡ. Chủ bot hãy nhắn riêng bot `!kiemtraai` hoặc `!model`.",
        "busy": "🌩️ Gemini đang quá tải hoặc mất kết nối, thử lại sau ít giây nhé.",
        "bad": "🤔 Gemini từ chối yêu cầu này (nội dung/ảnh không hợp lệ hoặc bị bộ lọc an toàn chặn). Thử diễn đạt khác nhé.",
        "empty": "😶 Gemini không trả lời gì cả. Hỏi lại giúp mình nhé.",
    }.get(kind, "⚠️ Gemini đang gặp sự cố, thử lại sau nhé.")


def status() -> dict:
    now = time.time()
    return {
        "override": _override,
        "config_model": config.GEMINI_MODEL,
        "last_good": _last_good,
        "order": _ordered_models(),
        "resting": {m: int(t - now) for m, t in _dead_until.items() if t > now},
        "discovered": list(_discovered),
        "last_error": _last_error,
    }


async def probe(model: str) -> tuple:
    """Thử gọi 1 model cụ thể. Trả về (ok, mô tả)."""
    try:
        resp = await acomplete([{"role": "user", "content": "Trả lời đúng một chữ: OK"}],
                               temperature=0, max_tokens=64, timeout=25, retries=0, model=model)
        return True, (reply_text(resp) or "(rỗng)")[:40]
    except AIError as e:
        return False, f"{e.kind}"
    except Exception as e:  # noqa: BLE001
        return False, type(e).__name__

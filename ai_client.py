"""
Client Gemini (qua endpoint tương thích OpenAI) dùng chung cho chat AI và kiểm tra nghĩa từ.
Model chính bị gỡ (404) hoặc hết quota (429) -> tự thử lần lượt các model dự phòng.
"""
import asyncio
from typing import Optional

from openai import NotFoundError, OpenAI, RateLimitError

import config

_client: Optional[OpenAI] = None


def client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(
            api_key=config.GEMINI_API_KEY or "missing-key",
            base_url=config.GEMINI_BASE_URL,
            timeout=config.GEMINI_TIMEOUT,
            max_retries=2,
        )
    return _client


def complete(messages: list, temperature: float = 0.8, max_tokens: Optional[int] = None,
             timeout: Optional[float] = None, retries: Optional[int] = None):
    """Gọi Gemini (đồng bộ - hãy chạy trong thread, dùng `acomplete`)."""
    c = client()
    if timeout is not None or retries is not None:
        c = c.with_options(
            timeout=timeout if timeout is not None else config.GEMINI_TIMEOUT,
            max_retries=retries if retries is not None else 2,
        )
    models = [config.GEMINI_MODEL] + [m for m in config.GEMINI_FALLBACK_MODELS if m != config.GEMINI_MODEL]
    last_error = None
    for model in models:
        try:
            return c.chat.completions.create(
                messages=messages,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens or config.MAX_OUTPUT_TOKENS,
            )
        except (NotFoundError, RateLimitError) as e:
            print(f"[GEMINI] Model '{model}' lỗi ({type(e).__name__}) - thử model dự phòng")
            last_error = e
    raise last_error


async def acomplete(messages: list, **kwargs):
    return await asyncio.to_thread(complete, messages, **kwargs)


def reply_text(resp) -> str:
    try:
        return (resp.choices[0].message.content or "").strip()
    except (AttributeError, IndexError):
        return ""

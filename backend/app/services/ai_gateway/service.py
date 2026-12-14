from __future__ import annotations

import json
import logging
import re
import threading
import time
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception

from backend.app.core.config import get_settings

logger = logging.getLogger(__name__)


class AIGatewayError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


                                                              
class _KeyPool:
    """Thread-safe round-robin API key rotator."""

    def __init__(self) -> None:
        self._keys: list[str] = []
        self._index = 0
        self._lock = threading.Lock()
        self._initialized = False

    def _ensure_init(self) -> None:
        if self._initialized:
            return
        with self._lock:
            if self._initialized:
                return
            s = get_settings()
                                                                                   
            raw = (s.llm_api_keys or "").strip()
            if raw:
                self._keys = [k.strip() for k in raw.split(",") if k.strip()]
            if not self._keys and s.llm_api_key:
                self._keys = [s.llm_api_key]
                                         
            if not self._keys:
                p = s.llm_provider.lower().strip()
                for candidate in [
                    s.deepseek_api_key if p == "deepseek" else "",
                    s.openai_api_key if p == "openai" else "",
                    s.qwen_api_key if p == "qwen" else "",
                ]:
                    if candidate:
                        self._keys = [candidate]
                        break
            self._initialized = True
            if self._keys:
                logger.info(
                    "[ai_gateway] Key pool initialized: %d key(s) available",
                    len(self._keys),
                )

    def next_key(self) -> tuple[str, int]:
        """Return (key, 1-based index) using round-robin. Returns ('', 0) if no keys."""
        self._ensure_init()
        if not self._keys:
            return "", 0
        with self._lock:
            idx = self._index % len(self._keys)
            self._index += 1
            return self._keys[idx], idx + 1                       

    @property
    def size(self) -> int:
        self._ensure_init()
        return len(self._keys)

    @property
    def configured(self) -> bool:
        self._ensure_init()
        return len(self._keys) > 0


_key_pool = _KeyPool()


def get_key_pool_size() -> int:
    """Return the number of API keys in the pool (for worker scaling)."""
    return _key_pool.size


def get_status() -> dict[str, Any]:
    s = get_settings()
    provider = s.llm_provider.lower().strip()
    configured = _key_pool.configured
    return {
        "provider": provider,
        "base_url": s.llm_base_url,
        "model": s.llm_model,
        "analysis_model": s.llm_analysis_model,
        "grading_model": s.llm_grading_model,
        "fast_model": s.llm_fast_model,
        "fallback_model": s.llm_fallback_model,
        "timeout_seconds": s.llm_timeout_seconds,
        "key_pool_size": _key_pool.size,
        "configured": configured,
        "message": "ready" if configured else "api key missing (service will return fallback response)",
    }


def _should_retry(exc: BaseException) -> bool:
    """Retry only on transient transport/provider failures."""
    if isinstance(exc, AIGatewayError):
        return exc.status_code in (429, 500, 503)
    if isinstance(exc, httpx.HTTPError):
        return True
    return False


def _log_retry(retry_state: Any) -> None:
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    detail = getattr(exc, "detail", str(exc) if exc else "unknown error")
    logger.warning(
        f"[ai_gateway] Retrying LLM request after error: {detail[:240]}"
    )


@retry(
    stop=stop_after_attempt(2),
    wait=wait_exponential(multiplier=1, min=1, max=6),
    retry=retry_if_exception(_should_retry),
    before_sleep=_log_retry,
    reraise=True,
)
def chat(
    messages: list[dict[str, str]],
    model: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 4096,
    timeout: float | None = None,
) -> dict[str, Any]:
    s = get_settings()
    provider = s.llm_provider.lower().strip()
    base_url = s.llm_base_url.rstrip("/")
    selected_model = model or s.llm_model
    key, key_idx = _key_pool.next_key()
    key_tag = f"[Key#{key_idx}]" if key_idx else "[Key#?]"
    effective_timeout = timeout or float(s.llm_timeout_seconds or 60.0)

    if not key:
        return {
            "provider": provider,
            "model": selected_model,
            "configured": False,
            "answer": (
                "[AI未配置] 当前未提供API Key，系统已降级为可运行模式。"
                "你可先体验上传、审核、对齐、批改和评估流程。"
            ),
            "usage": None,
        }

    url = f"{base_url}/chat/completions"
    payload = {
        "model": selected_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

    t0 = time.monotonic()
    try:
        with httpx.Client(timeout=effective_timeout) as client:
            resp = client.post(url, json=payload, headers=headers)
        elapsed_ms = (time.monotonic() - t0) * 1000
        if resp.status_code == 429:
            logger.warning("[ai_gateway]%s model=%s → 429 rate-limited (%.0fms)", key_tag, selected_model, elapsed_ms)
            raise AIGatewayError(429, f"{key_tag} Rate limited by provider, will retry...")
        if resp.status_code >= 500:
            logger.warning("[ai_gateway]%s model=%s → %d server error (%.0fms)", key_tag, selected_model, resp.status_code, elapsed_ms)
            raise AIGatewayError(resp.status_code, f"{key_tag} Provider server error: {resp.text[:300]}")
        if resp.status_code >= 400:
            raise AIGatewayError(resp.status_code, f"{key_tag} Provider error: {resp.text[:300]}")
        data = resp.json()
    except httpx.ReadTimeout as e:
        elapsed_ms = (time.monotonic() - t0) * 1000
        logger.warning("[ai_gateway]%s model=%s → timeout (%.0fms)", key_tag, selected_model, elapsed_ms)
        raise AIGatewayError(
            408,
            f"{key_tag} AI provider read timed out for model {selected_model} after {effective_timeout}s",
        ) from e
    except httpx.HTTPError as e:
        elapsed_ms = (time.monotonic() - t0) * 1000
        logger.warning("[ai_gateway]%s model=%s → transport error (%.0fms)", key_tag, selected_model, elapsed_ms)
        raise AIGatewayError(502, f"{key_tag} AI provider request failed for model {selected_model}: {e}") from e

    elapsed_ms = (time.monotonic() - t0) * 1000
    usage = data.get("usage", {})
    tokens = usage.get("total_tokens", "?") if usage else "?"
    logger.info("[ai_gateway]%s model=%s → 200 (%dms, %s tokens)", key_tag, selected_model, int(elapsed_ms), tokens)

    choices = data.get("choices", [])
    if not choices:
        raise AIGatewayError(502, f"{key_tag} AI provider returned no choices.")
    answer = choices[0].get("message", {}).get("content", "")
    return {
        "provider": provider,
        "model": selected_model,
        "configured": True,
        "answer": answer,
        "usage": usage,
    }


def _extract_json_from_text(text: str) -> dict[str, Any] | list | None:
    """Robustly extract JSON from LLM response, handling markdown fences and preamble."""
                                     
    m = re.search(r"```json\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            pass

                                                    
    m = re.search(r"```\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            pass

                                            
    for opener, closer in [("{", "}"), ("[", "]")]:
        start = text.find(opener)
        if start < 0:
            continue
        depth = 0
        in_str = False
        i = start
        while i < len(text):
            c = text[i]
            if c == '"' and (i == 0 or text[i - 1] != '\\'):
                in_str = not in_str
            elif not in_str:
                if c == opener:
                    depth += 1
                elif c == closer:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(text[start:i + 1])
                        except json.JSONDecodeError:
                            break
            i += 1

                                             
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        return None


def chat_json(
    messages: list[dict[str, str]],
    model: str | None = None,
    temperature: float = 0.1,
    max_tokens: int = 4096,
    retries_on_parse_fail: int = 1,
    timeout: float | None = None,
) -> dict[str, Any] | None:
    """Call LLM and parse the response as JSON. Returns None if both call and parse fail."""
    for attempt in range(1 + retries_on_parse_fail):
        selected_model = model or get_settings().llm_model
        try:
            result = chat(messages, model=selected_model, temperature=temperature, max_tokens=max_tokens, timeout=timeout)
        except AIGatewayError as e:
            fallback_model = (get_settings().llm_fallback_model or "").strip()
            if fallback_model and fallback_model != selected_model:
                logger.warning(
                    "[ai_gateway] model %s failed, falling back to %s: %s",
                    selected_model,
                    fallback_model,
                    e.detail[:240],
                )
                try:
                    result = chat(
                        messages,
                        model=fallback_model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        timeout=timeout,
                    )
                except AIGatewayError as fallback_error:
                    logger.error(f"[ai_gateway] chat_json call failed: {fallback_error.detail}")
                    return None
            else:
                logger.error(f"[ai_gateway] chat_json call failed: {e.detail}")
                return None

        if not result.get("configured"):
            logger.warning("[ai_gateway] AI not configured, returning None from chat_json")
            return None

        answer = result.get("answer", "")
        parsed = _extract_json_from_text(answer)
        if parsed is not None:
            return parsed

        logger.warning(
            f"[ai_gateway] chat_json parse attempt {attempt + 1} failed. "
            f"Raw response (first 500 chars): {answer[:500]}"
        )
        if attempt < retries_on_parse_fail:
                                                                  
            messages = messages + [
                {"role": "assistant", "content": answer},
                {"role": "user", "content": "你的回复不是有效的JSON格式。请只输出纯JSON，不要包含任何解释文字或markdown标记。"},
            ]
            temperature = max(0.0, temperature - 0.05)

    return None

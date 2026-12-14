"""Hardened Gemini API Gateway with Error Classification, Exponential Backoff,
Model Fallback Chain, Strict JSON Validation, and Secret-Safe Telemetry.
"""

from __future__ import annotations

import logging
import os
import random
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Deque, Dict, List, Optional, Tuple, Type, TypeVar

from pydantic import BaseModel, ValidationError

from core.rate_limiter import GEMINI_RATE_LIMITER

logger = logging.getLogger("cadgen.gemini_gateway")

T = TypeVar("T", bound=BaseModel)


@dataclass
class GeminiCallMetric:
    timestamp: str
    operation: str
    model_name: str
    duration_ms: float
    status: str  # "success" | "fallback_or_error"
    retry_count: int = 0
    error_category: Optional[str] = None
    prompt_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    safe_message: str = ""


_TELEMETRY_LOCK = threading.Lock()
_TELEMETRY_LOG: Deque[GeminiCallMetric] = deque(maxlen=200)


def sanitize_gemini_error(exc: Exception | str) -> str:
    """Strip any accidental API keys, tokens, or file paths from error messages."""
    raw = str(exc)
    raw = re.sub(r"AIza[0-9A-Za-z\-_]{10,}", "[REDACTED_API_KEY]", raw)
    raw = re.sub(r"AQ\.[0-9A-Za-z\-_]{10,}", "[REDACTED_API_KEY]", raw)
    raw = re.sub(r"(?i)(api[_-]?key|token|secret)\s*[:=]\s*\S+", r"\1=[REDACTED]", raw)
    return raw[:260]


def classify_gemini_error(exc: Exception) -> Tuple[str, bool, Optional[float]]:
    """Classify Gemini/HTTP exception into (category, is_recoverable, retry_after_s)."""
    msg = str(exc)
    lower = msg.lower()

    retry_after: Optional[float] = None
    m_retry = re.search(r"retry[-_\s]*(?:after|in)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*s?", lower)
    if m_retry:
        try:
            retry_after = min(5.0, max(0.05, float(m_retry.group(1))))
        except ValueError:
            retry_after = None

    if isinstance(exc, (ValidationError, ValueError)) and (
        "json" in lower or "validation error" in lower or "expecting value" in lower
    ):
        return "invalid_json", False, None

    if any(k in lower for k in ("api_key_invalid", "invalid api key", "api key not valid", "401", "permission_denied", "403")):
        return "invalid_api_key", False, None

    if any(k in lower for k in ("resource_exhausted", "quota", "billing", "exceeded your current quota")):
        return "quota_exhausted", False, None

    if any(k in lower for k in ("429", "rate_limit", "rate limit", "too many requests")):
        return "rate_limited", True, retry_after

    if any(k in lower for k in ("context length", "max_tokens", "token limit", "too many tokens")):
        return "context_limit", False, None

    if any(k in lower for k in ("timeout", "timed out", "deadline_exceeded", "readtimeout")):
        return "timeout", True, retry_after

    if any(k in lower for k in ("connection", "network", "dns", "remoteprotocol", "name resolution", "socket")):
        return "network_error", True, retry_after

    if any(k in lower for k in ("404", "not_found", "model not found", "503", "unavailable", "high demand", "overloaded")):
        return "model_unavailable", True, retry_after

    if any(k in lower for k in ("500", "502", "504", "internal", "bad gateway", "service error")):
        return "server_error", True, retry_after

    return "server_error", False, None


def get_gemini_model_chain() -> List[str]:
    """Return ordered deduplicated Gemini model chain prioritizing configured + resilient models."""
    configured = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    candidates = [
        configured,
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-2.0-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
    ]
    seen: List[str] = []
    for c in candidates:
        if c and c not in seen:
            seen.append(c)
    return seen


def create_gemini_client(timeout_ms: Optional[int] = None):
    """Build Gemini client with configured timeout or return None when API key is missing."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    eff_timeout = int(timeout_ms or os.getenv("CADGEN_GEMINI_TIMEOUT_MS", "12000"))
    try:
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore

        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=eff_timeout),
        )
    except Exception:
        return None


def _record_metric(metric: GeminiCallMetric) -> None:
    with _TELEMETRY_LOCK:
        _TELEMETRY_LOG.append(metric)
    log_msg = (
        f"op={metric.operation} model={metric.model_name} status={metric.status} "
        f"dur={metric.duration_ms:.1f}ms retries={metric.retry_count} "
        f"err={metric.error_category or 'none'} tokens={metric.total_tokens}"
    )
    if metric.status == "success":
        logger.info("Gemini OK: %s", log_msg)
    else:
        logger.warning("Gemini Fallback/Error: %s msg=%s", log_msg, metric.safe_message)


def get_gemini_telemetry_history(limit: int = 50) -> List[Dict[str, Any]]:
    with _TELEMETRY_LOCK:
        items = list(_TELEMETRY_LOG)[-limit:]
    return [
        {
            "timestamp": m.timestamp,
            "operation": m.operation,
            "model_name": m.model_name,
            "duration_ms": round(m.duration_ms, 1),
            "status": m.status,
            "retry_count": m.retry_count,
            "error_category": m.error_category,
            "prompt_tokens": m.prompt_tokens,
            "output_tokens": m.output_tokens,
            "total_tokens": m.total_tokens,
            "safe_message": m.safe_message,
        }
        for m in reversed(items)
    ]


def get_gemini_telemetry_summary() -> Dict[str, Any]:
    hist = get_gemini_telemetry_history(200)
    total = len(hist)
    success = sum(1 for h in hist if h["status"] == "success")
    failures = total - success
    by_cat: Dict[str, int] = {}
    for h in hist:
        if h["error_category"]:
            by_cat[h["error_category"]] = by_cat.get(h["error_category"], 0) + 1
    avg_ms = round(sum(h["duration_ms"] for h in hist) / max(1, total), 1)
    return {
        "total_calls": total,
        "success_calls": success,
        "failed_or_fallback_calls": failures,
        "api_failure_rate_pct": round(100.0 * failures / max(1, total), 2) if total > 0 else 0.0,
        "avg_duration_ms": avg_ms,
        "error_categories": by_cat,
    }


def clear_gemini_telemetry() -> None:
    with _TELEMETRY_LOCK:
        _TELEMETRY_LOG.clear()


def invoke_gemini_structured(
    *,
    operation: str,
    contents: Any,
    system_instruction: str,
    response_schema: Type[T],
    client: Any = None,
    models: Optional[List[str]] = None,
    max_retries_per_model: Optional[int] = None,
    base_delay_s: float = 0.25,
    rate_limit_key: str = "gemini:global",
    max_requests_per_min: int = 45,
) -> Tuple[Optional[T], Optional[str], Optional[str]]:
    """Invoke Gemini with retries on recoverable errors, model fallback, schema validation & telemetry.

    Returns: (parsed_payload, user_friendly_error, error_category)
    """
    rl = GEMINI_RATE_LIMITER.check_and_record(rate_limit_key, max_requests=max_requests_per_min, window_seconds=60)
    if not rl.allowed:
        err_msg = f"Local Gemini rate guard triggered; retry in {rl.retry_after_seconds}s."
        _record_metric(
            GeminiCallMetric(
                timestamp=datetime.now().isoformat(timespec="seconds"),
                operation=operation,
                model_name="-",
                duration_ms=0.0,
                status="fallback_or_error",
                error_category="rate_limited",
                safe_message=err_msg,
            )
        )
        return None, err_msg, "rate_limited"

    active_client = client if client is not None else create_gemini_client()
    if active_client is None:
        return None, "GEMINI_API_KEY is not configured.", "invalid_api_key"

    from google.genai import types  # type: ignore

    model_chain = models if models else get_gemini_model_chain()
    retries_allowed = int(
        max_retries_per_model
        if max_retries_per_model is not None
        else os.getenv("CADGEN_GEMINI_MAX_RETRIES", "2")
    )

    last_err_msg = "Gemini request failed."
    last_cat = "server_error"
    total_retries = 0
    t_start_all = time.perf_counter()

    for model_name in model_chain:
        attempt = 0
        while attempt <= retries_allowed:
            t0 = time.perf_counter()
            try:
                resp = active_client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        response_schema=response_schema,
                        temperature=0.0,
                    ),
                )
                raw_text = (getattr(resp, "text", None) or "").strip()
                if not raw_text:
                    raise RuntimeError("Empty response received from Gemini model.")

                parsed = response_schema.model_validate_json(raw_text)
                usage = getattr(resp, "usage_metadata", None)
                p_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
                o_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
                t_tok = int(getattr(usage, "total_token_count", 0) or (p_tok + o_tok))
                _record_metric(
                    GeminiCallMetric(
                        timestamp=datetime.now().isoformat(timespec="seconds"),
                        operation=operation,
                        model_name=model_name,
                        duration_ms=(time.perf_counter() - t0) * 1000.0,
                        status="success",
                        retry_count=total_retries,
                        prompt_tokens=p_tok,
                        output_tokens=o_tok,
                        total_tokens=t_tok,
                    )
                )
                return parsed, None, None

            except Exception as exc:
                safe_txt = sanitize_gemini_error(exc)
                if "empty response" in safe_txt.lower():
                    cat, recoverable, retry_after = "empty_response", True, None
                else:
                    cat, recoverable, retry_after = classify_gemini_error(exc)

                last_err_msg = safe_txt
                last_cat = cat

                # Do NOT retry non-recoverable credential / quota / context errors
                if not recoverable:
                    _record_metric(
                        GeminiCallMetric(
                            timestamp=datetime.now().isoformat(timespec="seconds"),
                            operation=operation,
                            model_name=model_name,
                            duration_ms=(time.perf_counter() - t_start_all) * 1000.0,
                            status="fallback_or_error",
                            retry_count=total_retries,
                            error_category=cat,
                            safe_message=safe_txt,
                        )
                    )
                    if cat in ("invalid_api_key", "quota_exhausted", "context_limit"):
                        return None, f"[{cat}] {safe_txt}", cat
                    break  # e.g., invalid_json -> stop retrying this model, maybe try next model cleanly

                if attempt < retries_allowed:
                    total_retries += 1
                    jitter = random.uniform(0.05, 0.25)
                    sleep_s = retry_after if retry_after is not None else min(4.0, (base_delay_s * (2 ** attempt)) + jitter)
                    time.sleep(sleep_s)
                    attempt += 1
                    continue
                else:
                    # Exhausted retries for this model -> proceed to fallback model
                    break

    _record_metric(
        GeminiCallMetric(
            timestamp=datetime.now().isoformat(timespec="seconds"),
            operation=operation,
            model_name=",".join(model_chain),
            duration_ms=(time.perf_counter() - t_start_all) * 1000.0,
            status="fallback_or_error",
            retry_count=total_retries,
            error_category=last_cat,
            safe_message=last_err_msg,
        )
    )
    return None, f"[{last_cat}] {last_err_msg}", last_cat

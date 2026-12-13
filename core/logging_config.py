"""Redacting structured application logger and health diagnostics for CADGEN AI."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT_DIR / "logs"

_SECRET_PATTERNS = [
    (re.compile(r"AIza[0-9A-Za-z\-_]{10,}"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"eyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+"), "[REDACTED_JWT]"),
    (re.compile(r"sb_(?:secret|publishable)_[A-Za-z0-9\-_]+"), "[REDACTED_SUPABASE_KEY]"),
    (re.compile(r"(password[\"']?\s*[:=]\s*[\"']?)[^\"',\s}]+", re.IGNORECASE), r"\1[REDACTED]"),
]


def redact_secrets(text: str) -> str:
    clean = text
    for pat, repl in _SECRET_PATTERNS:
        clean = pat.sub(repl, clean)
    return clean


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if record.args:
            try:
                record.msg = redact_secrets(record.getMessage())
                record.args = None
            except Exception:
                pass
        return True


def configure_logging(level_name: str = "INFO") -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("cadgen")
    if logger.handlers:
        return logger

    level = getattr(logging, level_name.upper(), logging.INFO)
    logger.setLevel(level)
    handler = RotatingFileHandler(LOG_DIR / "cadgen.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s"))
    handler.addFilter(RedactingFilter())
    logger.addHandler(handler)
    return logger

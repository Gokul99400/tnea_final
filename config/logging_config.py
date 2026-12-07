"""Central structured logging for Saathi operational events."""

from __future__ import annotations

import logging
import os
import sys
from typing import Any, Optional

from config.settings import LOGS_DIR


_configured = False


def configure_logging(level: Optional[str] = None) -> logging.Logger:
    """Configure and return the shared Saathi logger."""
    global _configured
    logger = logging.getLogger("saathi")
    if not _configured:
        formatter = logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s event=%(message)s"
        )
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

        if os.getenv("SAATHI_LOG_TO_FILE", "").strip().lower() in {"1", "true", "yes"}:
            try:
                LOGS_DIR.mkdir(parents=True, exist_ok=True)
                file_handler = logging.FileHandler(LOGS_DIR / "application.log", encoding="utf-8")
                file_handler.setFormatter(formatter)
                logger.addHandler(file_handler)
            except OSError:
                pass
        _configured = True

    resolved_level = level or os.getenv("SAATHI_LOG_LEVEL", "INFO")
    logger.setLevel(getattr(logging, resolved_level.upper(), logging.INFO))
    return logger


def log_event(
    event: str,
    *,
    status: str = "ok",
    duration_ms: Optional[float] = None,
    error_code: Optional[str] = None,
    **fields: Any,
) -> None:
    """Emit one structured, secret-safe operational event."""
    parts = [f"event={event}", f"status={status}"]
    if duration_ms is not None:
        parts.append(f"duration_ms={duration_ms:.2f}")
    if error_code:
        parts.append(f"error_code={error_code}")
    for key, value in fields.items():
        safe_key = str(key).replace(" ", "_").replace("=", "_")
        safe_value = str(value).replace("\n", " ").replace("\r", " ")
        if len(safe_value) > 200:
            safe_value = safe_value[:197] + "..."
        parts.append(f"{safe_key}={safe_value}")
    configure_logging().info(" ".join(parts))

"""Central structured logging for Saathi operational events."""

from __future__ import annotations

import logging
import sys
from typing import Any, Optional


_configured = False


def configure_logging(level: Optional[str] = None) -> logging.Logger:
    global _configured
    logger = logging.getLogger("saathi")
    if not _configured:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s %(name)s event=%(message)s"
            )
        )
        logger.addHandler(handler)
        _configured = True
    logger.setLevel(getattr(logging, (level or "INFO").upper(), logging.INFO))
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

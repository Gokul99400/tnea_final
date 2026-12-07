"""Start the Streamlit application for a container platform."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import List, Optional

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from scripts.startup_check import check_startup, ensure_persistent_indexes


def resolve_port(raw_port: Optional[str] = None) -> int:
    """Resolve and validate the HTTP port from PORT, defaulting to 10000."""
    value = raw_port if raw_port is not None else os.environ.get("PORT", "10000")
    text = str(value).strip() or "10000"
    try:
        port = int(text)
    except ValueError as exc:
        raise ValueError(f"Invalid PORT value {text!r}: must be an integer between 1 and 65535.") from exc
    if not 1 <= port <= 65535:
        raise ValueError(f"Invalid PORT value {port}: must be between 1 and 65535.")
    return port


def build_streamlit_command(port: int) -> List[str]:
    """Build the headless Streamlit server command bound to 0.0.0.0:$PORT."""
    return [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        "app.py",
        "--server.address=0.0.0.0",
        f"--server.port={port}",
        "--server.headless=true",
    ]


def _wait_for_streamlit_health(port: int, process: subprocess.Popen, timeout_seconds: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout_seconds
    url = f"http://127.0.0.1:{port}/_stcore/health"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if getattr(resp, "status", 200) == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return process.poll() is None


def _background_initialize_rag(port: int, process: subprocess.Popen, core_has_manifest: bool) -> None:
    """Initialize missing persistent RAG indexes only after Streamlit starts serving."""
    if not core_has_manifest:
        return
    if not _wait_for_streamlit_health(port, process):
        return
    if process.poll() is not None:
        return
    index_status = ensure_persistent_indexes()
    if index_status.get("rag_ready"):
        print(
            f"Saathi RAG ready: action={index_status.get('action')} "
            f"vector_count={index_status.get('vector_count')} "
            f"lexical_count={index_status.get('lexical_count')}",
            flush=True,
        )
    else:
        print(
            f"Saathi RAG initialization warning: action={index_status.get('action')}; "
            "structured recommendations remain available.",
            file=sys.stderr,
            flush=True,
        )


def main() -> None:
    report = check_startup()
    if not report["core_ready"]:
        print("Saathi startup failed: required structured dataset or college master is unavailable.", file=sys.stderr)
        raise SystemExit(2)

    try:
        port = resolve_port()
    except ValueError as exc:
        print(f"Saathi startup failed: {exc}", file=sys.stderr)
        raise SystemExit(2)

    command = build_streamlit_command(port)
    print(f"Starting Saathi Streamlit server on 0.0.0.0:{port}", flush=True)
    process = subprocess.Popen(command, cwd=str(_PROJECT_ROOT))
    received_shutdown = False

    def shutdown(signum, frame):
        nonlocal received_shutdown
        received_shutdown = True
        if process.poll() is None:
            try:
                process.terminate()
            except Exception:
                pass

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    bg_thread = threading.Thread(
        target=_background_initialize_rag,
        args=(port, process, bool(report["critical"].get("rag_manifest"))),
        daemon=True,
    )
    bg_thread.start()

    try:
        return_code = process.wait()
    except KeyboardInterrupt:
        shutdown(signal.SIGINT, None)
        try:
            return_code = process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            return_code = process.wait()

    if received_shutdown:
        if process.poll() is None:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        return_code = 0
    raise SystemExit(return_code)


if __name__ == "__main__":
    main()

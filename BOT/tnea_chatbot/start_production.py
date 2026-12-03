"""Start the Streamlit application for a container platform."""

from __future__ import annotations

import os
import signal
import subprocess
import sys

from startup_check import check_startup, ensure_persistent_indexes


def main() -> None:
    report = check_startup()
    if not report["core_ready"]:
        print("Saathi startup failed: required structured dataset or college master is unavailable.", file=sys.stderr)
        raise SystemExit(2)

    index_status = ensure_persistent_indexes()
    if not index_status["rag_ready"] and report["critical"]["rag_manifest"]:
        print(
            "Saathi RAG startup warning: indexes are unavailable or could not be initialized; "
            "structured recommendations remain available.",
            file=sys.stderr,
        )

    port = os.getenv("PORT", "8501")
    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        "app.py",
        "--server.address",
        "0.0.0.0",
        "--server.port",
        port,
        "--server.headless",
        "true",
    ]
    process = subprocess.Popen(command)
    received_shutdown = False

    def shutdown(signum, frame):
        nonlocal received_shutdown
        received_shutdown = True
        if process.poll() is None:
            process.send_signal(signum)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    try:
        return_code = process.wait()
    except KeyboardInterrupt:
        shutdown(signal.SIGINT, None)
        return_code = process.wait()
    if received_shutdown:
        return_code = 0
    raise SystemExit(return_code)


if __name__ == "__main__":
    main()

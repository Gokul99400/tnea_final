"""Small credential-safe health endpoint for platform health checks."""

from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from scripts.startup_check import check_startup


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path not in {"/", "/healthz", "/healthz/live", "/healthz/ready"}:
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"not_found"}')
            return

        report = check_startup()
        if self.path in {"/healthz/ready", "/healthz"}:
            status_code = 200 if report["core_ready"] else 503
        else:
            status_code = 200
        payload = {
            "status": report["status"],
            "core_ready": report["core_ready"],
            "recommendation_ready": report["recommendation_ready"],
            "rag_ready": report["rag_ready"],
            "llm_ready": report["llm_ready"],
        }
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode("utf-8"))

    def log_message(self, format: str, *args) -> None:
        return


def main() -> None:
    port = int(os.getenv("SAATHI_HEALTH_PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()


if __name__ == "__main__":
    main()

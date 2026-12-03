import os
import subprocess
import sys
import unittest
from pathlib import Path

from startup_check import check_startup


ROOT = Path(__file__).resolve().parent


class Stage8DeploymentTests(unittest.TestCase):
    def test_startup_check_identifies_core_services(self):
        report = check_startup()
        self.assertTrue(report["core_ready"])
        self.assertTrue(report["recommendation_ready"])

    def test_rag_persistence_is_present_for_restart(self):
        report = check_startup()
        self.assertTrue(report["optional"]["vector_store"])
        self.assertTrue(report["optional"]["lexical_index"])

    def test_deployment_files_exist(self):
        for name in ("Dockerfile", "render.yaml", ".dockerignore", "Procfile",
                     "DEPLOYMENT_GUIDE.md", "PRODUCTION_ENVIRONMENT.md",
                     "OPERATIONS_GUIDE.md", "BACKUP_AND_RECOVERY.md"):
            self.assertTrue((ROOT / name).exists(), name)

    def test_env_example_has_no_real_key_shape(self):
        text = (ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertIn("OPENROUTER_API_KEY=", text)
        self.assertNotIn("sk-or-v1-", text)

    def test_health_server_reports_without_secrets(self):
        env = os.environ.copy()
        env["SAATHI_HEALTH_PORT"] = "8011"
        proc = subprocess.Popen(
            [sys.executable, "health_server.py"],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            import time
            import urllib.request
            payload = ""
            for _ in range(20):
                if proc.poll() is not None:
                    break
                try:
                    with urllib.request.urlopen("http://127.0.0.1:8011/healthz/ready", timeout=1) as response:
                        payload = response.read().decode("utf-8")
                        break
                except Exception:
                    time.sleep(0.25)
            self.assertTrue(payload)
            self.assertIn('"core_ready"', payload)
            self.assertNotIn("OPENROUTER_API_KEY", payload)
        finally:
            proc.terminate()
            proc.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()

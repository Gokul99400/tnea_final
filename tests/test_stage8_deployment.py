import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import start_production
from scripts.startup_check import check_startup


ROOT = Path(__file__).resolve().parent.parent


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
        for rel_path in (
            "Dockerfile",
            "render.yaml",
            ".dockerignore",
            "Procfile",
            "docs/DEPLOYMENT_GUIDE.md",
            "docs/PRODUCTION_ENVIRONMENT.md",
            "docs/OPERATIONS_GUIDE.md",
            "docs/BACKUP_AND_RECOVERY.md",
        ):
            self.assertTrue((ROOT / rel_path).exists(), rel_path)

    def test_env_example_has_no_real_key_shape(self):
        text = (ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertIn("OPENROUTER_API_KEY=", text)
        self.assertNotIn("sk-or-v1-", text)

    def test_start_production_port_and_command(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(start_production.resolve_port(), 10000)
        with patch.dict(os.environ, {"PORT": "10000"}):
            port = start_production.resolve_port()
            self.assertEqual(port, 10000)
            cmd = start_production.build_streamlit_command(port)
            self.assertIn("streamlit", cmd)
            self.assertIn("app.py", cmd)
            self.assertIn("--server.address=0.0.0.0", cmd)
            self.assertIn("--server.port=10000", cmd)
            self.assertIn("--server.headless=true", cmd)
            for forbidden in ("8501", "8511", "8516"):
                self.assertNotIn(forbidden, " ".join(cmd))
        with self.assertRaises(ValueError):
            start_production.resolve_port("not-a-port")
        with self.assertRaises(ValueError):
            start_production.resolve_port("70000")

    def test_dockerfile_uses_cpu_torch_and_render_port(self):
        text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("PORT=10000", text)
        self.assertIn("EXPOSE 10000", text)
        self.assertIn("https://download.pytorch.org/whl/cpu", text)
        self.assertIn("/_stcore/health", text)
        self.assertIn('CMD ["python", "scripts/start_production.py"]', text)
        self.assertIn("COPY services ./services", text)
        self.assertIn("college_info.json", text)
        self.assertNotIn("8501", text)

    def test_health_server_reports_without_secrets(self):
        env = os.environ.copy()
        env["SAATHI_HEALTH_PORT"] = "8011"
        proc = subprocess.Popen(
            [sys.executable, "scripts/health_server.py"],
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

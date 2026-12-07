import os
import subprocess
import sys
import tempfile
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

    def test_requirements_specify_cpu_torch_and_modern_streamlit(self):
        text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("https://download.pytorch.org/whl/cpu", text)
        self.assertIn("streamlit>=1.55", text)

    def test_app_import_keeps_heavy_rag_packages_lazy(self):
        code = (
            "import sys; import app; "
            "bad = [m for m in ('torch', 'chromadb', 'sentence_transformers', 'transformers') if m in sys.modules]; "
            "assert not bad, f'Eager heavy imports: {bad}'"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

    def test_rag_falls_back_cleanly_to_lexical_when_dense_disabled(self):
        import csv
        import tempfile
        from rag.config import RAGConfig
        from rag.rag_service import RAGService
        from scripts.startup_check import ensure_persistent_indexes

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            kb = root / "knowledge_base"
            kb.mkdir()
            (kb / "brochure.txt").write_text(
                "Candidates must upload Transfer Certificate and Community Certificate for TNEA 2026 counselling.",
                encoding="utf-8",
            )
            manifest = kb / "source_manifest.csv"
            fields = [
                "document_id", "document_title", "source_url", "issuing_organization",
                "document_type", "publication_date", "admission_year", "effective_date",
                "expiry_date", "retrieval_date", "sha256_hash", "verification_status",
                "file_location", "active_status",
            ]
            with manifest.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                writer.writerow({
                    "document_id": "tnea_2026_test",
                    "document_title": "TNEA 2026 Brochure",
                    "source_url": "https://www.tneaonline.org/",
                    "issuing_organization": "DoTE",
                    "document_type": "brochure",
                    "publication_date": "2026-05-01",
                    "admission_year": "2026",
                    "effective_date": "2026-05-01",
                    "expiry_date": "",
                    "retrieval_date": "2026-12-07",
                    "sha256_hash": "",
                    "verification_status": "OFFICIALLY_VERIFIED",
                    "file_location": "brochure.txt",
                    "active_status": "active",
                })
            cfg = RAGConfig(
                expected_embedding_dim=4,
                persist_directory=root / "chroma",
                lexical_db_path=root / "lexical.sqlite",
                ingestion_state_path=root / "ingestion_state.json",
                knowledge_base_dir=kb,
            )
            with patch.dict(os.environ, {"RAG_DENSE_ENABLED": "false"}):
                init_res = ensure_persistent_indexes(config=cfg)
                self.assertTrue(init_res["rag_ready"])
                self.assertEqual(init_res["action"], "INITIALIZED_LEXICAL")
                self.assertEqual(init_res["vector_count"], 0)
                self.assertGreater(init_res["lexical_count"], 0)

                reused = ensure_persistent_indexes(config=cfg)
                self.assertTrue(reused["rag_ready"])
                self.assertEqual(reused["action"], "REUSED")

                service = RAGService(config=cfg)
                try:
                    self.assertTrue(service.is_ready())
                    resp = service.answer_knowledge_query(
                        "Is Transfer Certificate required for TNEA 2026 counselling?"
                    )
                    self.assertFalse(resp.abstained)
                    self.assertFalse(resp.retrieval_result.dense_available)
                    self.assertIn("Transfer Certificate", resp.answer_markdown)
                finally:
                    service.lexical_retriever.close()

    def test_startup_error_boundary_renders_traceback_and_clean_cloud_boot_passes(self):
        from streamlit.testing.v1 import AppTest
        import app as root_app

        # 1. Simulate Cloud boot with RAG_DENSE_ENABLED=false and empty database paths
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            with patch.dict(
                os.environ,
                {
                    "RAG_DENSE_ENABLED": "false",
                    "OPENROUTER_API_KEY": "",
                    "RAG_PERSIST_DIRECTORY": str(root / "chroma"),
                    "RAG_LEXICAL_DB_PATH": str(root / "lexical.sqlite"),
                    "RAG_INGESTION_STATE_PATH": str(root / "ingestion_state.json"),
                },
            ):
                at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
                self.assertEqual(len(at.exception), 0, f"Cloud boot raised: {at.exception}")
                labels = [b.label for b in at.button]
                self.assertIn("Start college counselling", labels)

        # 2. Verify top-level startup error boundary surfaces exact error details on-screen
        errors = []
        exceptions = []
        codes = []
        with (
            patch.object(root_app.st, "set_page_config", side_effect=RuntimeError("already called")),
            patch.object(root_app.st, "error", side_effect=errors.append),
            patch.object(root_app.st, "exception", side_effect=exceptions.append),
            patch.object(root_app.st, "code", side_effect=lambda txt, **kw: codes.append(txt)),
        ):
            try:
                raise ValueError("simulated cloud boot crash")
            except ValueError as exc:
                root_app._render_startup_error(exc)

        self.assertEqual(errors, ["Saathi Startup Error"])
        self.assertEqual(len(exceptions), 1)
        self.assertIn("simulated cloud boot crash", codes[0])


if __name__ == "__main__":
    unittest.main()

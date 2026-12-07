import csv
import tempfile
import unittest
from pathlib import Path

from rag.config import RAGConfig
from rag.embedding_service import EmbeddingService
from rag.ingestion import IngestionPipeline
from rag.lexical_retriever import LexicalRetriever
from scripts.startup_check import ensure_persistent_indexes


class RenderPersistenceTests(unittest.TestCase):
    def test_empty_storage_initializes_once_and_populated_storage_reuses(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            kb = root / "knowledge_base"
            kb.mkdir()
            (kb / "sample.txt").write_text(
                "TNEA eligibility requires a qualifying examination.",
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
                    "document_id": "render_test",
                    "document_title": "Render Test Document",
                    "source_url": "",
                    "issuing_organization": "Test",
                    "document_type": "test",
                    "publication_date": "2026-01-01",
                    "admission_year": "2026",
                    "effective_date": "2026-01-01",
                    "expiry_date": "",
                    "retrieval_date": "2026-12-03",
                    "sha256_hash": "",
                    "verification_status": "OFFICIALLY_VERIFIED",
                    "file_location": "sample.txt",
                    "active_status": "active",
                })

            cfg = RAGConfig(
                expected_embedding_dim=4,
                persist_directory=root / "chroma",
                lexical_db_path=root / "lexical.sqlite",
                ingestion_state_path=root / "ingestion_state.json",
                knowledge_base_dir=kb,
            )
            emb = EmbeddingService(
                cfg,
                encode_fn=lambda texts: [[1.0, 0.0, 0.0, 0.0] for _ in texts],
            )
            pipeline = IngestionPipeline(config=cfg, embedding_service=emb)

            first = ensure_persistent_indexes(config=cfg, pipeline=pipeline)
            self.assertTrue(first["rag_ready"])
            self.assertGreater(first["vector_count"], 0)
            self.assertGreater(first["lexical_count"], 0)

            second = ensure_persistent_indexes(config=cfg)
            self.assertTrue(second["rag_ready"])
            self.assertEqual(second["action"], "REUSED")
            self.assertEqual(second["vector_count"], first["vector_count"])
            self.assertEqual(second["lexical_count"], first["lexical_count"])

            LexicalRetriever(cfg).reset()
            repaired = ensure_persistent_indexes(config=cfg, pipeline=pipeline)
            self.assertTrue(repaired["rag_ready"])
            self.assertEqual(repaired["action"], "INITIALIZED")
            self.assertGreater(repaired["lexical_count"], 0)


if __name__ == "__main__":
    unittest.main()

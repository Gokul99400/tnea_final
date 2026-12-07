import unittest

from rag.ingestion import load_manifest
from rag.config import get_config


class RAGIngestionTests(unittest.TestCase):
    def test_manifest_loads_verified_sources(self):
        cfg = get_config()
        records = load_manifest(cfg.knowledge_base_dir / "source_manifest.csv")
        self.assertTrue(records)
        self.assertTrue(any(r.verification_status == "OFFICIALLY_VERIFIED" for r in records))


if __name__ == "__main__":
    unittest.main()

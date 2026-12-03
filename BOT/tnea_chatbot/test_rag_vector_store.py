import unittest

from rag.chunking import DocumentChunk
from rag.config import RAGConfig
from rag.vector_store import ChromaVectorStore


class RAGVectorStoreTests(unittest.TestCase):
    def test_persistence_filter_and_delete(self):
        cfg = RAGConfig(expected_embedding_dim=4)
        store = ChromaVectorStore(cfg, in_memory=True)
        chunk = DocumentChunk(
            chunk_id="chunk-2026",
            document_id="doc",
            document_title="Official 2026",
            source_url="https://example.test/doc",
            publisher="DoTE",
            document_type="brochure",
            admission_year=2026,
            publication_date="2026-01-01",
            effective_from="2026-01-01",
            effective_to="2026-12-31",
            verification_status="OFFICIALLY_VERIFIED",
            active_status="active",
            original_text="Policy 2026",
            embedding_text="passage: Policy 2026",
            page_start=2,
            page_end=2,
            section_title="Eligibility",
            chunk_index=0,
            token_count=2,
        )
        self.assertEqual(store.upsert_chunks([chunk], [[1.0, 0.0, 0.0, 0.0]]), 1)
        hits = store.query([1.0, 0.0, 0.0, 0.0], top_k=5, admission_year=2026)
        self.assertEqual([h.chunk_id for h in hits], ["chunk-2026"])
        self.assertEqual(store.query([1.0, 0.0, 0.0, 0.0], top_k=5, admission_year=2025), [])
        store.delete_document("doc")
        self.assertEqual(store.count(), 0)


if __name__ == "__main__":
    unittest.main()

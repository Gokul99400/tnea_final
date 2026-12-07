import unittest

from rag.citation_formatter import build_citations, validate_and_sanitize_citations
from rag.retriever import RetrievedChunk


class RAGCitationTests(unittest.TestCase):
    def test_invalid_citations_removed(self):
        chunk = RetrievedChunk(
            chunk_id="x",
            text="Policy text",
            metadata={"document_id": "doc", "document_title": "Official", "publisher": "DoTE",
                      "admission_year": 2026, "page_start": 3, "page_end": 3,
                      "section_title": "Eligibility", "source_url": "", "verification_status": "OFFICIALLY_VERIFIED",
                      "active_status": "active"},
        )
        citations = build_citations([chunk])
        sanitized, used, invalid = validate_and_sanitize_citations("Yes [1]. No [99].", citations)
        self.assertIn("[1]", sanitized)
        self.assertNotIn("[99]", sanitized)
        self.assertEqual(invalid, [99])
        self.assertEqual(len(used), 1)


if __name__ == "__main__":
    unittest.main()

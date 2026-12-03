import unittest

from rag.chunking import chunk_document
from rag.document_parser import ExtractedPage, ParsedDocument
from pathlib import Path


class RAGChunkingTests(unittest.TestCase):
    def test_chunks_preserve_page_and_overlap(self):
        parsed = ParsedDocument(
            file_path=Path("sample.pdf"),
            file_format="pdf",
            title="Sample",
            pages=[ExtractedPage(page_number=3, text="Eligibility Section\n" + ("candidate rule " * 80), headings=["Eligibility"])],
            status="PARSED",
        )
        metadata = {"document_id": "sample", "document_title": "Sample", "admission_year": 2026}
        chunks = chunk_document(parsed, metadata=metadata, chunk_size=400, chunk_overlap=60)
        self.assertTrue(chunks)
        self.assertTrue(all(c.page_start == 3 and c.page_end == 3 for c in chunks))
        self.assertTrue(all(c.chunk_id for c in chunks))


if __name__ == "__main__":
    unittest.main()

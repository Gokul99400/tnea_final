import unittest

from rag.vector_store import ChromaVectorStore
from rag.config import RAGConfig


class RAGYearFilteringTests(unittest.TestCase):
    def test_filter_builder_is_explicit(self):
        store = ChromaVectorStore(RAGConfig(), in_memory=True)
        filt = store.build_where_filter(admission_year=2026)
        self.assertIn("admission_year", str(filt))
        self.assertIn("2026", str(filt))


if __name__ == "__main__":
    unittest.main()

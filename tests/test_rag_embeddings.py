import unittest

from rag.config import RAGConfig
from rag.embedding_service import EmbeddingService


class RAGEmbeddingTests(unittest.TestCase):
    def test_e5_prefixes_batch_and_query(self):
        seen = []
        def encode(texts):
            seen.extend(texts)
            return [[1.0, 0.0, 0.0, 0.0] for _ in texts]
        cfg = RAGConfig(expected_embedding_dim=4)
        service = EmbeddingService(cfg, encode_fn=encode)
        vectors = service.encode_documents(["Policy text", ""])
        self.assertEqual(len(vectors), 2)
        self.assertEqual(seen[0], "passage: Policy text")
        self.assertTrue(seen[1].startswith("passage:"))
        query = service.encode_query("What is the rule?")
        self.assertEqual(seen[-1], "query: What is the rule?")
        self.assertEqual(len(query), 4)
        self.assertEqual(service.encode_documents([]), [])


if __name__ == "__main__":
    unittest.main()

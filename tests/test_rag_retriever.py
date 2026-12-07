import unittest

from rag.config import RAGConfig
from rag.embedding_service import EmbeddingService
from rag.lexical_retriever import LexicalRetriever
from rag.reranker import CrossEncoderReranker
from rag.retriever import HybridRetriever
from rag.vector_store import ChromaVectorStore


class RAGRetrieverTests(unittest.TestCase):
    def test_hybrid_retrieval_and_year_filter(self):
        cfg = RAGConfig(expected_embedding_dim=4)
        emb = EmbeddingService(cfg, encode_fn=lambda texts: [[1.0, 0.0, 0.0, 0.0] for _ in texts])
        vec = ChromaVectorStore(cfg, in_memory=True)
        lex = LexicalRetriever(cfg, in_memory=True)
        retriever = HybridRetriever(cfg, emb, vec, lex, CrossEncoderReranker(cfg))
        result = retriever.retrieve("eligibility", admission_year=2026)
        self.assertFalse(result.sufficient_evidence)
        self.assertIsNotNone(result.abstention_reason)


if __name__ == "__main__":
    unittest.main()

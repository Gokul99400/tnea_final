import unittest

from rag.config import RAGConfig
from rag.generation import RAGGenerator
from rag.retriever import RetrievalResult


class RAGGenerationTests(unittest.TestCase):
    def test_missing_evidence_abstains_without_api(self):
        cfg = RAGConfig()
        generator = RAGGenerator(cfg, openai_client=None)
        generator._get_client = lambda: None
        result = RetrievalResult(query="unknown", sufficient_evidence=False, abstention_reason="No evidence")
        answer = generator.generate("unknown", result)
        self.assertTrue(answer.abstained)
        self.assertFalse(answer.used_llm)


if __name__ == "__main__":
    unittest.main()

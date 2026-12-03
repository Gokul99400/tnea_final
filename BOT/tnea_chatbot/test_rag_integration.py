import unittest

from knowledge_service import RAGKnowledgeService
from conversation_router import route_conversation


class RAGIntegrationTests(unittest.TestCase):
    def test_stage4_policy_routes_to_rag_intent(self):
        routed = route_conversation("What documents are required for TNEA 2026?")
        self.assertEqual(routed.intent, "DOCUMENT_REQUIREMENT_QUERY")
        service = RAGKnowledgeService()
        self.assertIsNotNone(service.answer)


if __name__ == "__main__":
    unittest.main()

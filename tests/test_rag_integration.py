import unittest

from core import chatbot
from services.knowledge_service import RAGKnowledgeService
from core.conversation_router import route_conversation


class RAGIntegrationTests(unittest.TestCase):
    def test_stage4_policy_routes_to_rag_intent(self):
        routed = route_conversation("What documents are required for TNEA 2026?")
        self.assertEqual(routed.intent, "DOCUMENT_REQUIREMENT_QUERY")
        service = RAGKnowledgeService()
        self.assertIsNotNone(service.answer)

    def test_2026_knowledge_query_uses_rag_not_2025_cutoff_guard(self):
        state = chatbot.new_state()
        resp, history = chatbot.process_message("What documents are required for TNEA 2026?", state, [])
        self.assertNotIn("does not contain TNEA 2026 closing cutoffs", resp)
        self.assertTrue(history[-1].get("rag_evidence"))
        self.assertTrue("marksheet" in resp.lower() or "certificate" in resp.lower())


if __name__ == "__main__":
    unittest.main()

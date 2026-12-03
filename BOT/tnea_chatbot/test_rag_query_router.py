import unittest

from rag.query_router import route_query, CUTOFF_QUERY, DOCUMENT_REQUIREMENT_QUERY, STRUCTURED_COLLEGE_QUERY


class RAGQueryRouterTests(unittest.TestCase):
    def test_structured_and_rag_routes(self):
        self.assertEqual(route_query("What documents are required for TNEA 2026?").route, DOCUMENT_REQUIREMENT_QUERY)
        self.assertEqual(route_query("Historical BC cutoff for college code 1234").route, CUTOFF_QUERY)
        self.assertEqual(route_query("Recommend colleges in Chennai").route, STRUCTURED_COLLEGE_QUERY)


if __name__ == "__main__":
    unittest.main()

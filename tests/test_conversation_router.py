import unittest

from core.conversation_router import route_conversation


class ConversationRouterTests(unittest.TestCase):
    def test_clear_intents(self):
        cases = {
            "Hello": "GREETING",
            "Start over": "RESET_CONVERSATION",
            "Show more colleges": "MORE_RESULTS",
            "More information about TNEA": "GENERAL_TNEA_QUESTION",
            "What is better, CSE or IT?": "GENERAL_TNEA_QUESTION",
            "Change my district": "PROFILE_CORRECTION",
            "I don't know my cutoff": "FOLLOW_UP_QUERY",
            "What about Coimbatore?": "FOLLOW_UP_QUERY",
            "Compare the first two": "COLLEGE_COMPARISON",
        }
        for message, expected in cases.items():
            with self.subTest(message=message):
                self.assertEqual(route_conversation(message).intent, expected)

    def test_out_of_scope_negative(self):
        self.assertEqual(route_conversation("Weather in Chennai").intent, "OUT_OF_SCOPE")

    def test_marks_route(self):
        routed = route_conversation("My maths is 67, physics 78 and chemistry 71")
        self.assertEqual(routed.intent, "MARKS_COLLECTION")


if __name__ == "__main__":
    unittest.main()

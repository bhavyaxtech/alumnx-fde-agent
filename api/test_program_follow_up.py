import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import knowledge
import main
import model
import store


class ProgramFollowUpTests(unittest.TestCase):
    def test_same_chat_remembers_program_and_accepts_topic_changes(self):
        passages = [
            ("A live 6-week program for FDEs and AI engineers with programming experience.", {}),
            ("The two plans\nStandard (₹20,060 incl. GST)\nWith Placement Support (₹25,000 incl. GST)", {}),
            ("3.2  Personalised AI Mentorship for Senior Professionals\n"
             "An application-only program.\n₹1,25,000\nper participant", {}),
        ]
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(store, "DATABASE_URL", ""), \
                patch.object(store, "SQLITE_PATH", str(Path(temp) / "chats.sqlite")), \
                patch.object(knowledge, "PASSAGES", passages), patch.object(model, "KEY", ""):
            store.initialize()
            client = TestClient(main.app)
            chat = client.post("/api/chats").json()
            url = f"/api/chats/{chat['id']}/message"

            def ask(text):
                reply = client.post(url, json={"text": text}).json()
                self.assertEqual(reply["messages"][-2]["text"], text)
                return reply["messages"][-1]

            self.assertEqual(ask("How long is it?")["text"], "Which Alumnx program do you mean?")
            ask("What is the AI FDE Accelerator?")
            duration = ask("How long is it?")
            self.assertIn("6-week", duration["text"])
            self.assertTrue(duration["citations"])
            fee = ask("How much does it cost?")
            self.assertIn("₹20,060", fee["text"])
            self.assertIn("₹25,000", fee["text"])
            self.assertTrue(fee["citations"])
            self.assertEqual(ask("What is the weather in Hyderabad?")["text"], model.UNVERIFIED)
            ask("Tell me about Personalised AI Mentorship")
            self.assertIn("₹1,25,000", ask("How much does it cost?")["text"])
            ask("Compare AI FDE Accelerator and Personalised AI Mentorship")
            self.assertEqual(ask("How much does it cost?")["text"], "Which Alumnx program do you mean?")

    def test_explicit_plan_is_preserved(self):
        history = [{"role": "user", "text": "Tell me about the AI FDE Accelerator with Placement Support"}]
        self.assertEqual(knowledge.resolve_program_follow_up("How much does it cost?", history),
                         "What is the fee for the AI FDE Accelerator with Placement Support?")

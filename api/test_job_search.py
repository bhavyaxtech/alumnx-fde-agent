import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import jobs
import main
import model
import store


def posting(title, mode, details):
    return {"title": title, "company": "Example", "url": f"https://alumnx.com/jobs/{title.replace(' ', '-')}",
            "location": "Hyderabad", "mode": mode, "details": details}


class JobSearchTests(unittest.TestCase):
    def test_keyword_and_remote_follow_up_use_the_same_role(self):
        results = [posting("React Intern", "Remote", "React"),
                   posting("React Office Intern", "Office", "React"),
                   posting("React Engineer", "Remote", "React")]
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(store, "DATABASE_URL", ""), \
                patch.object(store, "SQLITE_PATH", str(Path(temp) / "chats.sqlite")), \
                patch.object(jobs, "fetch_jobs", new_callable=AsyncMock, return_value=(results, "")) as fetch:
            store.initialize()
            client = TestClient(main.app)
            chat = client.post("/api/chats").json()
            url = f"/api/chats/{chat['id']}/message"
            reply = client.post(url, json={"text": "Find React internships"}).json()
            self.assertEqual(fetch.call_args.args[1], "React")
            self.assertEqual(len(reply["messages"][-1]["jobs"]), 2)

            # A new client restores the same search context using only the session cookie.
            restored = TestClient(main.app, cookies=dict(client.cookies))
            reply = restored.post(url, json={"text": "Remote only"}).json()
            self.assertEqual(fetch.call_args.args[1], "React")
            self.assertEqual([card["title"] for card in reply["messages"][-1]["jobs"]], ["React Intern"])
            self.assertEqual(reply["usage"], [])
            self.assertEqual(TestClient(main.app).get(f"/api/chats/{chat['id']}").status_code, 404)

    def test_remote_mode_is_read_from_the_portal_text(self):
        listing = ("1. **React Intern** at Example\nMode: remote | Location: Hyderabad\n"
                   "Apply: https://alumnx.com/jobs/remote-react\n"
                   "2. **React Intern** at Example\nMode: hybrid | Location: Remote/Hyderabad\n"
                   "Apply: https://alumnx.com/jobs/hybrid-react")
        remote, hybrid = jobs.parse_alumnx_list(listing)
        self.assertTrue(jobs.explicitly_remote(remote))
        self.assertFalse(jobs.explicitly_remote(hybrid))

    def test_conflicts_rank_after_unknown_and_unknown_has_a_question(self):
        profile = main.Profile(skills=["React", "Python", "Java", "Django"], year="2027").model_dump()
        items = [posting("React Conflict", "Office", "React, Python, Java, Django. Eligible batch: 2026."),
                 posting("React Intern", "Remote", "React.js")]
        unknown, conflicting = jobs.rank_jobs(items, profile)
        self.assertEqual(unknown["status"], "Ask before applying")
        self.assertIn("Are students graduating in 2027 eligible?", unknown["recruiter_question"])
        self.assertTrue(conflicting["conflict"])

    def test_availability_preview_uses_original_cards_without_saving_or_calling_services(self):
        results = [posting("React Intern", "Hybrid", "React. Start date: 2027-05-01."),
                   posting("Python Intern", "Remote", "Python.")]
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(store, "DATABASE_URL", ""), \
                patch.object(store, "SQLITE_PATH", str(Path(temp) / "chats.sqlite")), \
                patch.object(jobs, "fetch_jobs", new_callable=AsyncMock, return_value=(results, "")) as fetch, \
                patch.object(model, "generate", new_callable=AsyncMock) as generate:
            store.initialize()
            client = TestClient(main.app)
            chat_id = client.post("/api/chats").json()["id"]
            chat_url = f"/api/chats/{chat_id}"
            saved = client.post(chat_url + "/jobs", json={"skills": ["React"], "year": "2027",
                                                         "availability": "2027-06-01", "location": "Remote"}).json()
            result = saved["messages"][-1]
            preview_url = f"{chat_url}/jobs/{result['id']}/preview"
            response = client.post(preview_url, json={"availability": "2027-05-01", "location": "Hyderabad"})
            self.assertEqual(response.status_code, 200)
            previews = response.json()["jobs"]
            self.assertEqual([card["url"] for card in result["jobs"]], [card["url"] for card in previews])
            original = next(card for card in result["jobs"] if card["title"] == "React Intern")
            updated = next(card for card in previews if card["title"] == "React Intern")
            self.assertTrue(original["conflict"])
            self.assertEqual(updated["status"], "Ask before applying")
            self.assertIn("A preferred city is listed.", updated["reasons"])
            self.assertTrue(any("2027-05-01" in reason for reason in updated["reasons"]))
            self.assertEqual(updated["check_topics"], ["Graduation batch"])
            self.assertEqual(client.get(chat_url).json(), saved)
            self.assertEqual(TestClient(main.app).post(preview_url, json={}).status_code, 404)
            fetch.assert_awaited_once()
            generate.assert_not_called()

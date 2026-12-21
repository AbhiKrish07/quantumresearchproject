"""Public-beta policy and lifecycle tests. No email or hosted provider is contacted."""
import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient


class PublicBeta(unittest.TestCase):
    def setUp(self):
        import server, db, store, jobs
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {
            "QRA_PUBLIC_BETA": "1", "QRA_PUBLIC_ORIGIN": "https://beta.example",
            "SMTP_HOST": "smtp.invalid", "SMTP_FROM": "test@example.com",
            "QRA_OPS_TOKEN": "x" * 40,
        })
        self.env.start(); self.addCleanup(self.env.stop)
        self.patches = []
        for obj, attr, value in (
            (db, "PATH", os.path.join(self.tmp.name, "app.db")),
            (store, "ROOT", self.tmp.name),
            (store, "SHARES", os.path.join(self.tmp.name, "shares.json")),
            (server, "_send_auth_link", lambda *args: None),
            (server, "_hits", __import__("collections").defaultdict(__import__("collections").deque)),
            (jobs, "manager", jobs.JobManager()),
        ):
            p = patch.object(obj, attr, value); p.start(); self.addCleanup(p.stop)
        self.server, self.db = server, db
        db.init()
        self.client = TestClient(server.app, base_url="https://beta.example")
        self.headers = {"Origin": "https://beta.example", "X-QRA-CSRF": "1"}

    def post(self, path, data):
        return self.client.post(path, json=data, headers=self.headers)

    def test_verification_csrf_and_ownership(self):
        self.assertEqual(self.client.get("/api/conversations").status_code, 401)
        self.assertEqual(self.client.post("/api/auth/signup", json={}).status_code, 403)
        r = self.post("/api/auth/signup", {"email":"a@example.com", "password":"password123"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("Secure", r.headers["set-cookie"])
        self.assertEqual(self.client.get("/api/conversations").status_code, 401)
        token = self.db.issue_token("a@example.com", "verify", 60)
        self.assertEqual(self.post("/api/auth/verify", {"token":token}).status_code, 200)
        self.assertEqual(self.post("/api/auth/verify", {"token":token}).status_code, 400)
        self.assertEqual(self.client.get("/api/conversations").status_code, 200)
        self.assertEqual(self.client.get("/metrics").status_code, 401)
        self.assertEqual(self.client.get("/metrics", headers={"Authorization":"Bearer " + "x"*40}).status_code, 200)
        self.assertEqual(self.client.post("/api/provider-consent", json={"allow_hosted":True},
                         headers={"Origin":"https://evil.example","X-QRA-CSRF":"1"}).status_code, 403)

    def test_reset_revokes_sessions_and_delete_requires_password(self):
        self.post("/api/auth/signup", {"email":"b@example.com", "password":"password123"})
        uid = self.db.login("b@example.com", "password123")
        self.db.consume_token(self.db.issue_token("b@example.com", "verify", 60), "verify")
        session = self.db.new_session(uid)
        token = self.db.issue_token("b@example.com", "reset", 60)
        self.assertEqual(self.post("/api/auth/reset", {"token":token,"password":"newpassword123"}).status_code, 200)
        self.assertIsNone(self.db.user_for(session))
        self.post("/api/auth/login", {"email":"b@example.com","password":"newpassword123"})
        self.db.save_conv(f"u:{uid}", "test", "private", {"text":"secret"})
        self.assertEqual(self.client.get("/api/account/export").json()["conversations"][0]["title"], "private")
        self.assertEqual(self.client.request("DELETE", "/api/account", json={"password":"wrong"}, headers=self.headers).status_code, 400)
        self.assertEqual(self.client.request("DELETE", "/api/account", json={"password":"newpassword123"}, headers=self.headers).status_code, 200)
        self.assertIsNone(self.db.get_conv(f"u:{uid}", "test"))
        with self.assertRaises(ValueError): self.db.login("b@example.com", "newpassword123")

    def test_budget_and_revoked_consent(self):
        import llm
        owner = "u:999"
        self.db.set_provider_consent(owner, True)
        a = llm.OWNER.set(owner)
        try:
            llm.authorize_remote(llm.Gemini("test"), "sys", "question", {"max_tokens":10})
            self.db.set_provider_consent(owner, False)
            with self.assertRaises(llm.LLMError):
                llm.authorize_remote(llm.Gemini("test"), "sys", "question", {"max_tokens":10})
        finally: llm.OWNER.reset(a)

    def test_invite_and_password_change_revoke_sessions(self):
        with patch.dict(os.environ, {"QRA_BETA_INVITE_CODE":"invite"}):
            self.assertEqual(self.post("/api/auth/signup", {"email":"c@example.com","password":"password123"}).status_code, 403)
            self.assertEqual(self.post("/api/auth/signup", {"email":"c@example.com","password":"password123","invite":"invite"}).status_code, 200)
        uid = self.db.login("c@example.com", "password123")
        self.db.consume_token(self.db.issue_token("c@example.com", "verify", 60), "verify")
        other = self.db.new_session(uid)
        response = self.client.patch("/api/me", json={"password":"newpassword123","old_password":"password123"}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.db.user_for(other))
        self.assertEqual(self.client.get("/api/conversations").status_code, 200)

    def test_bad_pdf_and_retention_validation(self):
        self.post("/api/auth/signup", {"email":"d@example.com","password":"password123"})
        self.db.consume_token(self.db.issue_token("d@example.com", "verify", 60), "verify")
        response = self.client.post("/api/upload", files={"file":("bad.pdf",b"not a pdf","application/pdf")}, headers=self.headers)
        self.assertEqual(response.status_code, 400)
        response = self.client.patch("/api/me", json={"settings":{"retention_days":-1}}, headers=self.headers)
        self.assertEqual(response.status_code, 400)

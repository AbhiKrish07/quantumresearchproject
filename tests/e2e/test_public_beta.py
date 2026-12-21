"""HTTPS beta onboarding smoke test with an ephemeral local certificate and fake mail."""
import os
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack
from unittest.mock import patch

from playwright.sync_api import sync_playwright, Error as PlaywrightError
import uvicorn


class BetaBrowser(unittest.TestCase):
    def test_chromium(self): self.exercise("chromium")
    def test_firefox(self): self.exercise("firefox")
    def test_webkit(self): self.exercise("webkit")

    def exercise(self, engine):
        import server, db
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            cert, key = os.path.join(tmp, "cert.pem"), os.path.join(tmp, "key.pem")
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                            "-keyout", key, "-out", cert, "-days", "1", "-subj", "/CN=localhost"],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            sock = socket.socket(); sock.bind(("127.0.0.1", 0)); sock.listen(128)
            base = f"https://127.0.0.1:{sock.getsockname()[1]}"
            stack.enter_context(patch.dict(os.environ, {"QRA_PUBLIC_BETA":"1", "QRA_PUBLIC_ORIGIN":base,
                "QRA_OPS_TOKEN":"x"*40, "QRA_BETA_INVITE_CODE":"invite-test"}))
            stack.enter_context(patch.object(db, "PATH", os.path.join(tmp, "app.db"))); db.init()
            stack.enter_context(patch.object(server, "_send_auth_link", lambda *args: None))
            stack.enter_context(patch.object(server.router, "chains", {k: [] for k in server.router.chains}))
            stack.enter_context(patch.object(server.router, "fast_chain", []))
            app = uvicorn.Server(uvicorn.Config(server.app, ssl_certfile=cert, ssl_keyfile=key,
                                              log_level="error", access_log=False, lifespan="off"))
            thread = threading.Thread(target=app.run, kwargs={"sockets":[sock]}, daemon=True); thread.start()
            try:
                end = time.monotonic()+10
                while not app.started and time.monotonic() < end: time.sleep(.05)
                self.assertTrue(app.started)
                with sync_playwright() as p:
                    try: browser = getattr(p, engine).launch(headless=True)
                    except PlaywrightError as exc: self.skipTest(f"{engine} unavailable: {exc}")
                    page = browser.new_page(ignore_https_errors=True)
                    page.goto(base+"/welcome")
                    page.get_by_role("button", name="Create account").click()
                    page.locator("#invite").fill("invite-test")
                    page.locator("#name").fill("Beta Tester")
                    page.locator("#email").fill("browser@example.com")
                    page.locator("#password").fill("password123")
                    page.locator("#submit").click()
                    page.get_by_text("Verify your email", exact=True).wait_for()
                    token = db.issue_token("browser@example.com", "verify", 60)
                    page.goto(base+"/welcome#verify="+token)
                    page.get_by_text("Choose your starting point").wait_for()
                    page.get_by_role("button", name="Open workspace").click()
                    page.locator("#q-home").wait_for()
                    self.assertEqual(page.request.get(base+"/api/conversations").status, 200)
                    self.assertEqual(page.request.get(base+"/api/account/export").status, 200)
                    page.locator("#q-home").fill("Hello")
                    page.locator("#send-home").click()
                    page.get_by_role("button", name="Keep hosted providers off").click()
                    page.locator("#thread .ans").first.wait_for(timeout=20000)
                    response = page.request.post(base+"/api/simulate", headers={"Origin":base,"X-QRA-CSRF":"1"},
                        data={"circuit":{"n":1,"gates":[{"g":"h","q":[0]}]}})
                    self.assertEqual(response.status, 200)
                    browser.close()
            finally:
                app.should_exit = True; thread.join(timeout=10); sock.close()

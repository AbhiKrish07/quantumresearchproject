"""Small real-browser smoke tests. Run with: python -m unittest tests.e2e.test_browser_main_flows"""
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from tests.e2e.session import onboard_test_user
from contextlib import ExitStack
from urllib.request import urlopen
from unittest.mock import patch

from playwright.sync_api import sync_playwright

class MainFlows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = os.environ.get("QRA_E2E_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
        try: urlopen(cls.base + "/api/health", timeout=2).close()
        except Exception as exc: raise unittest.SkipTest(f"Start the app at {cls.base} first: {exc}")

    def test_consent_chat_and_simulator(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.route("**/api/chat**", lambda route: route.fulfill(status=200, content_type="text/event-stream",
                      body='data: {"agent":"orchestrator","step":"intent","intent":"smalltalk"}\n\ndata: {"agent":"orchestrator","step":"token","text":"Hello from the research assistant."}\n\ndata: {"agent":"orchestrator","step":"final","answer":"Hello from the research assistant.","conversational":true}\n\nevent: done\ndata: {}\n\n'))
            onboard_test_user(page, self.base)
            page.goto(self.base + "/app", wait_until="domcontentloaded")
            page.get_by_role("button", name="Collapse sidebar").click()      # desktop wording; "Hide/Show sidebar" is the mobile drawer
            page.get_by_role("button", name="Expand sidebar").wait_for()
            page.get_by_role("button", name="Expand sidebar").click()
            page.get_by_role("button", name="Open Qubit research companion").click()
            page.get_by_role("region", name="Qubit research companion").wait_for()
            page.get_by_role("button", name="Close companion").click()
            page.set_viewport_size({"width": 390, "height": 844})
            page.get_by_role("button", name="Show sidebar").click()
            page.get_by_role("button", name="Hide sidebar").click()
            page.set_viewport_size({"width": 1280, "height": 900})
            page.locator("#q-home").fill("hello")
            page.locator("#send-home").click()                      # the consent choice is asked at first send
            page.get_by_role("button", name="Keep hosted providers off").click()
            page.get_by_text("Hello from the research assistant.").first.wait_for(timeout=10000)
            page.goto(self.base + "/app", wait_until="domcontentloaded")      # a fresh page: with a conversation open the simulator opens as a side artifact instead
            page.evaluate("show('sim')"); page.evaluate("setSim('build')")
            page.locator("#v-sim").get_by_text("Bell", exact=True).first.click()
            page.locator("#simout").wait_for()
            page.locator('#rtabs button[data-r="results"]').click()
            page.get_by_text("Exact probabilities", exact=True).wait_for(timeout=15000)
            self.assertFalse(errors, "browser JavaScript errors: " + "; ".join(errors))
            browser.close()

class Track08PromptToRefinement(unittest.TestCase):
    """Real browser -> API -> production agent/simulator, with only LLM calls stubbed."""
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        import server, jobs, uvicorn
        cls.server_app = server
        cls.stack = ExitStack()
        cls.tmp = tempfile.TemporaryDirectory(prefix="qra-track08-e2e-")
        cls.stack.enter_context(patch.object(server.db, "PATH", os.path.join(cls.tmp.name, "app.db")))
        server.db.init()
        cls.previous_manager = jobs.manager
        cls.manager = jobs.JobManager(db_path=os.path.join(cls.tmp.name, "jobs.sqlite3"))
        jobs.manager = cls.manager
        cls.stack.callback(cls.manager._pool.shutdown, wait=True)
        cls.stack.enter_context(patch.object(server.db, "provider_consent", return_value="local"))
        cls.stack.enter_context(patch.object(server.db, "set_provider_consent", return_value=None))
        cls.stack.enter_context(patch.object(server.db, "usage", return_value={"today": {"tokens": 0, "tin": 0, "tout": 0, "calls": 0, "runs": 0}, "days": [], "total_tokens": 0}))
        cls.stack.enter_context(patch.object(server.db, "add_usage", return_value=None))
        cls.stack.enter_context(patch.object(server, "_persist", return_value=None))
        # Ensure the real route executes instead of replaying a developer's
        # previously cached answer for this exact demo prompt.
        cls.stack.enter_context(patch.object(server, "replay_load", return_value=None))
        cls.stack.enter_context(patch.object(server, "replay_save", return_value=None))
        cls.provider_calls = []
        fanout = {"n": 3, "gates": [{"g": "h", "q": [0]}, {"g": "cx", "q": [0, 1]}, {"g": "cx", "q": [0, 2]}]}

        def offline_model(role, system, prompt, **kwargs):
            cls.provider_calls.append(role)
            if role == "planner":
                return "offline deterministic fixture", {
                    "goal": "Prepare a GHZ state on linear connectivity",
                    "n_qubits": 3, "hardware": "linear", "algorithm": "ghz",
                }
            # Simulate a provider suggesting the unchanged draft; the real
            # objective-aware repair must reject it and produce the chain.
            return "offline deterministic fixture", fanout

        cls.stack.enter_context(patch.object(server.router, "call_json", side_effect=offline_model))
        cls.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        cls.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        cls.listener.bind(("127.0.0.1", 0)); cls.listener.listen(128)
        cls.base = f"http://127.0.0.1:{cls.listener.getsockname()[1]}"
        cls.uvicorn = uvicorn.Server(uvicorn.Config(server.app, log_level="error", access_log=False, lifespan="off"))
        cls.thread = threading.Thread(target=cls.uvicorn.run, kwargs={"sockets": [cls.listener]}, daemon=True)
        cls.thread.start()
        deadline = time.time() + 10
        while not cls.uvicorn.started and time.time() < deadline: time.sleep(0.05)
        if not cls.uvicorn.started:
            cls.uvicorn.should_exit = True
            cls.thread.join(timeout=3)
            cls.stack.close(); cls.listener.close(); cls.tmp.cleanup()
            raise RuntimeError("isolated QRA test server did not start")

    @classmethod
    def tearDownClass(cls):
        cls.uvicorn.should_exit = True
        cls.thread.join(timeout=5)
        cls.listener.close()
        import jobs
        jobs.manager = cls.previous_manager
        cls.stack.close()
        cls.tmp.cleanup()

    def test_landing_onboarding_navigation_and_dark_pet(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(self.base + "/")
            page.get_by_role("link", name="Start Your Research", exact=False).first.click()
            page.get_by_role("button", name="Create account").click()
            page.locator("#name").fill("Browser tester")
            page.locator("#email").fill("onboard@example.com")
            page.locator("#password").fill("test-password-123")
            page.locator("#submit").click()
            page.get_by_text("Choose your starting point").wait_for()
            page.get_by_role("button", name="Open workspace").click()
            page.locator("#q-home").wait_for()
            page.locator("#theme-toggle").click()
            self.assertEqual(page.locator("html").get_attribute("data-theme"), "dark")
            self.assertIn("qubit-ghost-dark.svg", page.locator("#qpet-launch").evaluate("(el) => getComputedStyle(el, '::before').backgroundImage"))
            page.get_by_role("link", name="Qubit Research home").click()
            self.assertEqual(page.url.rstrip("/"), self.base)
            browser.close()

    def test_research_plan_and_route_are_visible(self):
        import json, server, agent
        plan = {"sub_questions": ["How is Bell fidelity measured?"], "math_concepts": ["State fidelity"], "experiment": None}
        with patch.object(server.router, "call", return_value=("fixture", json.dumps(plan))), \
             patch.object(agent.tools, "search_all", return_value=([], [])), sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                onboard_test_user(page, self.base)
                page.goto(self.base + "/app", wait_until="domcontentloaded")
                page.wait_for_function("typeof ME !== 'undefined' && ME && ME.provider_consent === 'local'")
                page.locator("#q-home").fill("/research Explain Bell state fidelity")
                page.locator("#send-home").click()
                page.get_by_text("Research plan", exact=True).first.wait_for(timeout=20000)
                page.get_by_text("Research plan", exact=True).first.click()
                page.get_by_text("How is Bell fidelity measured?", exact=True).first.wait_for()
                page.get_by_text("State fidelity", exact=True).first.wait_for()
                self.assertIn("Focused explanation by default", page.locator("#thread").inner_text())
                page.get_by_role("button", name="Edit and rerun plan").click()
                page.locator("#plan-questions").fill("How does noise affect Bell fidelity?")
                page.get_by_role("button", name="Run edited plan").click()
                page.get_by_text("Research plan", exact=True).nth(1).wait_for(timeout=30000)
                page.get_by_text("Research plan", exact=True).nth(1).click()
                page.get_by_text("How does noise affect Bell fidelity?", exact=True).wait_for(timeout=20000)
            finally:
                browser.close()

    def test_research_job_reconnects_after_reload(self):
        import server
        started, release = threading.Event(), threading.Event()
        def work(question, mode, docs, owner, consent, plan, emit):
            emit(agent="planner", step="plan", plan={"sub_questions":["Check Bell correlations"], "math_concepts":[]})
            started.set()
            if not release.wait(20): raise TimeoutError("test release")
            emit(agent="orchestrator", step="final", answer="Bell outcomes are correlated [1].",
                 report_evidence=[{"claim":"Bell outcomes are correlated [1].", "title":"Bell source",
                                   "passages":["Correlated outcomes"], "basis":"Test passage"}])
        with patch.object(server, "_research_work", work), sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                onboard_test_user(page, self.base)
                page.goto(self.base + "/app", wait_until="domcontentloaded")
                page.wait_for_function("typeof ME !== 'undefined' && ME && ME.provider_consent === 'local'")
                page.locator("#q-home").fill("/research Explain Bell correlations")
                page.locator("#send-home").click()
                self.assertTrue(started.wait(10))
                page.wait_for_function("!!localStorage.getItem('qr_active_job')")
                page.reload(wait_until="domcontentloaded")
                page.get_by_text("Background job", exact=False).first.wait_for(timeout=15000)
                release.set()
                page.get_by_text("Bell outcomes are correlated", exact=False).first.wait_for(timeout=15000)
                page.locator('#tabs [data-tab="evidence"]').click()
                page.get_by_text("Correlated outcomes", exact=True).wait_for(timeout=10000)
            finally:
                release.set()
                browser.close()

    def test_natural_language_agent_plans_routes_refines_and_verifies(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            errors, failed_responses, api_calls = [], [], []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("response", lambda response: failed_responses.append(f"{response.status} {response.url}") if response.status >= 400 else None)
            page.on("request", lambda request: api_calls.append(request.method + " " + request.url) if "/api/" in request.url else None)
            onboard_test_user(page, self.base)
            page.goto(self.base + "/app", wait_until="domcontentloaded")
            page.locator('[data-mode="agent"]').first.click()
            page.locator("#q-home").fill("Create a 3-qubit GHZ state optimized for linear hardware connectivity")
            page.locator("#send-home").click()

            # Verify the user-facing execution trace contains every live stage
            # and that the analysis explicitly discovers the topology violation.
            for label in ("Plan", "Generate circuit", "Simulate", "Analyze noise and depth", "Refine"):
                page.get_by_text(label, exact=True).first.wait_for(timeout=30000)
            page.get_by_text("Complete", exact=True).wait_for(timeout=30000)
            self.assertIn("planner", self.provider_calls, f"test provider was not used: {self.provider_calls}")
            trace_text = page.locator("#thread").inner_text()
            self.assertIn("linear hardware requires 2 routing SWAPs", trace_text, trace_text)
            step_titles = page.locator("#thread .run .st b").all_text_contents()
            order = [step_titles.index(label) for label in ("Plan", "Generate circuit", "Simulate", "Analyze noise and depth", "Refine")]
            self.assertEqual(order, sorted(order), "the visible agent stages are not in the expected sequence")
            panel_text = page.locator("#pscroll").inner_text()
            self.assertIn("8 → 2", panel_text, panel_text)
            self.assertIn("2 → 0", panel_text, panel_text)
            page.get_by_text("CNOT-equivalent", exact=False).first.wait_for()
            page.get_by_text("Routing SWAPs", exact=False).first.wait_for()

            # Inspect the visible circuit stages and their computed costs.
            page.get_by_role("button", name="Generated draft").click()
            page.get_by_text("depth 3 · CNOT-equivalent 2 · SWAP 0", exact=True).wait_for()
            page.get_by_role("button", name="After routing").click()
            page.get_by_text("depth 5 · CNOT-equivalent 8 · SWAP 2", exact=True).wait_for()
            page.get_by_role("button", name="After refine").click()
            page.get_by_text("depth 3 · CNOT-equivalent 2 · SWAP 0", exact=True).wait_for()

            self.assertIn("/api/chat?", "\n".join(api_calls), "the natural-language prompt did not reach the chat API")
            self.assertFalse(any(url.startswith("POST ") and "/api/jobs" in url for url in api_calls), "expected the prompt UI path, not a test-only direct job injection")
            self.assertIn("planner", self.provider_calls)
            self.assertIn("structured", self.provider_calls)
            self.assertFalse(failed_responses, "API errors: " + "; ".join(failed_responses))
            self.assertFalse(errors, "browser JavaScript errors: " + "; ".join(errors))
            browser.close()


class ResponsiveAccessibility(unittest.TestCase):
    """Viewport, theme contrast, hit-target and keyboard smoke checks."""
    @classmethod
    def setUpClass(cls):
        cls.base = os.environ.get("QRA_E2E_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
        try: urlopen(cls.base + "/api/health", timeout=2).close()
        except Exception as exc: raise unittest.SkipTest(f"Start the app at {cls.base} first: {exc}")

    def test_phone_tablet_desktop_theme_and_keyboard_navigation(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page_errors = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            onboard_test_user(page, self.base)
            page.goto(self.base + "/app", wait_until="domcontentloaded")
            page.locator("#q-home").wait_for()

            # Navigation and starter prompts must be real keyboard controls,
            # not clickable divs that are invisible to keyboard users.
            self.assertEqual(page.locator("button.nav[data-v]").count(), 5)
            self.assertEqual(page.locator("#v-home .cards button.sc").count(), 3)
            self.assertEqual(page.locator(".nav[aria-current='page']").count(), 1)
            home_targets = page.evaluate("""() => ['#sidebar-toggle','#theme-toggle','#v-home [data-mode="chat"]',
              '#v-home [data-mode="agent"]','#v-home #send-home','#v-home .hint a',
              '#v-home .cards .sc','#qpet-launch'].map(q=>{
                const r=document.querySelector(q).getBoundingClientRect();return {control:q,w:Math.round(r.width),h:Math.round(r.height)};
              })""")
            self.assertTrue(all(x["w"] >= 40 and x["h"] >= 40 for x in home_targets), home_targets)
            page.get_by_role("button", name="Show sidebar").click()
            page.locator("#theme-toggle").press("Tab")
            self.assertTrue(page.locator(".brand").evaluate("(e) => e === document.activeElement"))
            page.locator(".brand").press("Tab")
            self.assertTrue(page.locator(".newb").evaluate("(e) => e === document.activeElement"))
            page.locator(".newb").press("Tab")
            self.assertTrue(page.locator(".nav[data-v='home']").evaluate("(e) => e === document.activeElement"))
            page.locator(".nav[data-v='home']").press("Tab")
            self.assertTrue(page.locator(".nav[data-v='sim']").evaluate("(e) => e === document.activeElement"))
            focus_ring = page.locator(".nav[data-v='sim']").evaluate(
                "(e) => ({style:getComputedStyle(e).outlineStyle,width:getComputedStyle(e).outlineWidth})")
            self.assertEqual(focus_ring["style"], "solid", focus_ring)
            self.assertGreaterEqual(int(focus_ring["width"].replace("px", "")), 2, focus_ring)
            page.locator(".nav[data-v='sim']").press("Enter")      # Simulator is a menu group: Enter expands its submenu rather than navigating
            self.assertEqual(page.locator(".nav[data-v='sim']").get_attribute("aria-expanded"), "true")
            page.locator(".nav[data-v='rev']").focus(); page.locator(".nav[data-v='rev']").press("Enter")
            self.assertTrue(page.locator("#v-rev").evaluate("(e) => e.classList.contains('on')"))
            self.assertTrue(page.locator("#sidebar-toggle").evaluate("(e) => e === document.activeElement"))
            self.assertEqual(page.locator(".nav[aria-current='page']").get_attribute("data-v"), "rev")

            # Check the other main app surfaces at the narrow breakpoint too.
            for route in ("rev", "lib", "rep"):
                page.get_by_role("button", name="Show sidebar").click()
                page.locator(f".nav[data-v='{route}']").click()
                page.wait_for_timeout(180)
                result = page.evaluate("""() => {
                  const v=document.querySelector('.view.on'),r=v.getBoundingClientRect(),h=v.querySelector('.ph');
                  return {view:v.id,viewport:innerWidth,doc:document.documentElement.scrollWidth,
                    width:Math.round(r.width),scroll:v.scrollWidth,
                    headerChildren:[...h.children].map(e=>{const x=e.getBoundingClientRect();return [Math.round(x.left),Math.round(x.right)]})};
                }""")
                self.assertEqual(result["doc"], 390, f"document overflow in {route}: {result}")
                self.assertLessEqual(result["scroll"], result["width"] + 2,
                                     f"mobile surface overflows in {route}: {result}")
                self.assertTrue(all(left >= 32 and right <= 390 for left, right in result["headerChildren"]),
                                f"mobile header content is clipped in {route}: {result}")
            page.get_by_role("button", name="Show sidebar").click()
            page.evaluate("show('sim')"); page.evaluate("setSim('build')")

            # The circuit editor is operable without a mouse: select a gate,
            # use arrows to move the single-focus wire cursor, then place a
            # two-qubit interaction using Enter.
            page.locator(".gchip").first.focus()
            page.locator(".gchip").first.press("Enter")
            self.assertTrue(page.locator("#simbody .cell[data-q='0'][data-c='0']")
                            .evaluate("(e) => e === document.activeElement"))
            page.locator("#simbody .cell[data-q='0'][data-c='0']").press("Enter")
            self.assertIn("H gate", page.locator("#simbody .cell[data-q='0'][data-c='0']")
                          .get_attribute("aria-label"))
            page.locator(".gchip").filter(has_text="CX").focus()
            page.locator(".gchip").filter(has_text="CX").press("Enter")
            page.locator("#simbody .cell[data-q='1'][data-c='0']").press("Enter")
            self.assertTrue(page.locator("#simbody .cell[data-q='2'][data-c='0']")
                            .evaluate("(e) => e === document.activeElement"))
            page.locator("#simbody .cell[data-q='2'][data-c='0']").press("Enter")
            self.assertIn("CX gate", page.locator("#simbody .cell[data-q='2'][data-c='0']")
                          .get_attribute("aria-label"))
            output_tab = page.locator("#rtabs button[data-r='3d']")
            output_tab.focus()
            output_tab.press("ArrowRight")
            self.assertEqual(page.locator("#rtabs button[data-r='bloch']").get_attribute("aria-selected"), "true")
            self.assertTrue(page.locator("#rtabs button[data-r='bloch']")
                            .evaluate("(e) => e === document.activeElement"))

            # Record actual responsive bounds and assert no viewport-level
            # horizontal scrolling/clipping at phone, tablet, and desktop sizes.
            measurements = []
            for width, height in ((390, 844), (768, 900), (1280, 900)):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(120)
                result = page.evaluate("""() => {
                  const v=document.querySelector('.view.on'), r=v.getBoundingClientRect();
                  const seg=document.querySelector('#simseg');
                  return {viewport:innerWidth, document:document.documentElement.scrollWidth,
                    view:Math.round(r.width), viewScroll:v.scrollWidth,
                    simulatorTabs:[...seg.querySelectorAll('button')].map(b=>Math.round(b.getBoundingClientRect().height)),
                    tabScroll:seg.scrollWidth, tabClient:seg.clientWidth};
                }""")
                measurements.append(result)
                self.assertEqual(result["document"], width, f"horizontal document overflow: {result}")
                self.assertLessEqual(result["viewScroll"], result["view"] + 2,
                                     f"active view overflows its viewport: {result}")
                if width <= 640:
                    self.assertTrue(all(h >= 44 for h in result["simulatorTabs"]), result)
                    self.assertLessEqual(result["tabScroll"], result["tabClient"] + 2,
                                         f"simulator tabs are clipped: {result}")

            # Theme persists across reload, and primary/muted text meet AA
            # contrast against both page and panel surfaces.
            theme_button = page.locator("#theme-toggle")
            for expected, next_label in (("light", "Switch to dark mode"), ("dark", "Switch to light mode")):
                current_theme = page.locator("html").get_attribute("data-theme")
                if current_theme != expected:
                    theme_button.click()
                self.assertEqual(page.locator("html").get_attribute("data-theme"), expected)
                page.wait_for_timeout(500)   # theme variables animate for ~320 ms; measure the settled colours
                ratios = page.evaluate("""() => {
                  const s=getComputedStyle(document.documentElement);
                  const lum=h=>{let x=h.trim();let raw;if(x.startsWith('rgb')){raw=x.match(/[\d.]+/g).slice(0,3).map(Number)}else{x=x.replace('#','');if(x.length===3)x=x.split('').map(c=>c+c).join('');raw=x.match(/../g).map(v=>Number.parseInt(v,16))}
                    const c=raw.map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);
                    return .2126*c[0]+.7152*c[1]+.0722*c[2]};
                  const ratio=(a,b)=>{const x=lum(a),y=lum(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05)};
                  return {primaryPage:ratio(s.getPropertyValue('--tx'),s.getPropertyValue('--bg')),
                    primaryPanel:ratio(s.getPropertyValue('--tx'),s.getPropertyValue('--panel')),
                    mutedPage:ratio(s.getPropertyValue('--mut'),s.getPropertyValue('--bg')),
                    mutedPanel:ratio(s.getPropertyValue('--mut'),s.getPropertyValue('--panel')),
                    teal:Math.min(ratio(s.getPropertyValue('--teal'),s.getPropertyValue('--bg')),
                      ratio(s.getPropertyValue('--teal'),s.getPropertyValue('--tealbg'))),
                    blue:Math.min(ratio(s.getPropertyValue('--blue'),s.getPropertyValue('--bg')),
                      ratio(s.getPropertyValue('--blue'),s.getPropertyValue('--bluebg'))),
                    ok:ratio(s.getPropertyValue('--ok'),s.getPropertyValue('--okbg')),
                    warn:ratio(s.getPropertyValue('--warn'),s.getPropertyValue('--warnbg')),
                    bad:ratio(s.getPropertyValue('--bad'),document.documentElement.dataset.theme==='dark'?'#3a1a1a':'#fde7e7'),
                    orange:ratio(s.getPropertyValue('--orange'),s.getPropertyValue('--orangebg'))};
                }""")
                self.assertTrue(all(value >= 4.5 for value in ratios.values()),
                                f"{expected} text/status contrast below WCAG AA: {ratios}")
                self.assertEqual(theme_button.get_attribute("aria-label"), next_label)
                page.reload(wait_until="domcontentloaded")
                self.assertEqual(page.locator("html").get_attribute("data-theme"), expected)

            self.assertTrue(all(m["document"] == m["viewport"] for m in measurements))
            self.assertFalse(page_errors, "browser JavaScript errors: " + "; ".join(page_errors))
            browser.close()


if __name__ == "__main__": unittest.main()

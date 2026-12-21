"""Offline provider tests: never load project secrets or contact services."""
import importlib.util
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx


class ProvidersPhase8(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        spec = importlib.util.spec_from_file_location(
            "llm_phase8_isolated", Path(__file__).resolve().parents[1] / "llm.py")
        self.llm = importlib.util.module_from_spec(spec)
        # Suppress dotenv discovery before import; do not read any real .env.
        with patch("os.path.exists", return_value=False):
            spec.loader.exec_module(self.llm)
        # Provider integration tests explicitly opt in; production defaults stay local-only.
        self.consent_token = self.llm.REMOTE_CONSENT.set(True)
        self.addCleanup(self.llm.REMOTE_CONSENT.reset, self.consent_token)
        for method in ("post", "get", "stream"):
            guard = patch.object(httpx, method, side_effect=AssertionError("Live HTTP forbidden"))
            guard.start()
            self.addCleanup(guard.stop)
        os.environ["QRA_NOCACHE"] = "1"

    def configure(self):
        os.environ.update(ANTHROPIC_API_KEY="test-key", ANTHROPIC_MODEL="test-model")

    def test_optional_configuration_and_default_order(self):
        self.assertFalse(any(p.name == "anthropic" for p in self.llm.Router().fast_chain))
        os.environ["ANTHROPIC_API_KEY"] = "test-key"
        self.assertFalse(any(p.name == "anthropic" for p in self.llm.Router().fast_chain))
        self.configure()
        router = self.llm.Router()
        for chain in [*router.chains.values(), router.fast_chain]:
            names = [p.name for p in chain]
            self.assertEqual(names.count("anthropic"), 1)
            self.assertLess(names.index("anthropic"), names.index("ollama"))
            self.assertEqual(chain[0].name, "gemini" if chain is router.chains["verifier"] else "groq")
        del os.environ["ANTHROPIC_API_KEY"]
        self.assertFalse(self.llm.Anthropic("test-model").available())
        self.assertFalse(self.llm.Anthropic("").configured())

    def test_explicit_overrides(self):
        self.configure()
        os.environ.update(QRA_WRITER=" mock:env ", QRA_FAST=" mock:fast ")
        router = self.llm.Router({"planner": ["mock:explicit"]})
        self.assertEqual([str(p) for p in router.chains["writer"]], ["mock:env"])
        self.assertEqual([str(p) for p in router.chains["planner"]], ["mock:explicit"])
        self.assertEqual([str(p) for p in router.fast_chain], ["mock:fast"])
        self.assertEqual(str(self.llm.make("anthropic:chosen")), "anthropic:chosen")

    def test_messages_request_and_text_blocks(self):
        self.configure()
        response = httpx.Response(200, json={"content": [
            {"type": "thinking", "thinking": "hidden"},
            {"type": "text", "text": "first"}, {"type": "text", "text": " second"}]})
        with patch.object(httpx, "post", return_value=response) as post:
            provider = self.llm.Anthropic("test-model")
            self.assertEqual(provider.chat("system", "user", 123, 0.4), "first second")
            self.assertEqual(list(provider.stream("system", "user")), ["first second"])
        args, kw = post.call_args_list[0]
        self.assertEqual(args, ("https://api.anthropic.com/v1/messages",))
        self.assertEqual(kw["headers"], {"x-api-key": "test-key", "anthropic-version": "2023-06-01", "Content-Type": "application/json"})
        self.assertEqual(kw["json"], {"model": "test-model", "system": "system", "max_tokens": 123,
                                      "messages": [{"role": "user", "content": "user"}]})
        self.assertEqual(kw["timeout"], self.llm.REMOTE_TIMEOUT)

    def test_missing_config_and_malformed_response(self):
        with self.assertRaises(self.llm.LLMError):
            self.llm.Anthropic("test-model").chat("", "hello")
        self.configure()
        for body in ({}, {"content": []}, {"content": [{"type": "text", "text": None}]}):
            with patch.object(httpx, "post", return_value=httpx.Response(200, json=body)):
                with self.assertRaises(self.llm.LLMError):
                    self.llm.Anthropic("test-model").chat("", "hello")

    def test_failover_for_rate_timeout_and_http_error(self):
        self.configure()
        for stream in (False, True):
            for failure in (httpx.Response(429, headers={"retry-after": "60"}),
                            httpx.ReadTimeout("test timeout"), httpx.Response(401, text="denied")):
                self.llm.COOL.clear()
                router = self.llm.Router({"writer": ["anthropic:test-model", "mock:fallback"]})
                kwargs = {"side_effect": failure} if isinstance(failure, Exception) else {"return_value": failure}
                with patch.object(httpx, "post", **kwargs):
                    if stream:
                        provider, text = list(router.stream("writer", "", "hello"))[-1]
                    else:
                        provider, text = router.call("writer", "", "hello")
                self.assertEqual(provider.name, "mock")
                self.assertTrue(router.last_errors)
                if isinstance(failure, httpx.Response) and failure.status_code == 429:
                    self.assertGreater(self.llm.COOL["anthropic:test-model"], self.llm.time.time())

    def test_short_rate_retry_and_server_retry(self):
        self.configure()
        for status, headers in ((429, {"retry-after": "1"}), (503, {})):
            with patch.object(httpx, "post", side_effect=[httpx.Response(status, headers=headers),
                    httpx.Response(200, json={"content": [{"type": "text", "text": "ok"}]})]) as post, \
                    patch.object(self.llm.time, "sleep"):
                self.assertEqual(self.llm.Anthropic("test-model").chat("", "hello"), "ok")
                self.assertEqual(post.call_count, 2)

    def test_health_configuration_availability_and_model_kind(self):
        self.configure()
        os.environ["GROQ_API_KEY"] = "test-key"
        router = self.llm.Router({"writer": ["groq:test", "anthropic:test-model", "ollama:missing", "mock:test"]})
        self.llm.COOL["anthropic:test-model"] = self.llm.time.time() + 30
        with patch.object(self.llm, "_installed", return_value=[]):
            rows = router.status()["writer"]
            info = router.orchestration()["writer"]
        self.assertTrue(rows[0]["open_weight"])
        self.assertFalse(rows[0]["proprietary"])
        self.assertTrue(rows[1]["configured"])
        self.assertFalse(rows[1]["available"])
        self.assertTrue(rows[1]["proprietary"])
        self.assertTrue(rows[2]["configured"])
        self.assertFalse(rows[2]["available"])
        self.assertFalse(rows[3]["open_weight"])
        self.assertTrue(info["contract"]["open_source"])
        self.assertFalse(info["contract"]["closed_source"])

    def test_env_handles_closed_and_existing_environment_wins(self):
        handles = []
        def opened(*args, **kwargs):
            handle = io.StringIO("ANTHROPIC_MODEL=file-model\n")
            handles.append(handle)
            return handle
        os.environ["ANTHROPIC_MODEL"] = "explicit-model"
        with patch("os.path.exists", return_value=True), patch("builtins.open", side_effect=opened):
            self.llm._load_env()
        self.assertEqual(os.environ["ANTHROPIC_MODEL"], "explicit-model")
        self.assertTrue(all(h.closed for h in handles))

    def test_cache_read_write_handles_closed(self):
        self.configure()
        os.environ.pop("QRA_NOCACHE")
        real_open = open
        handles = []
        def opened(*args, **kwargs):
            handle = real_open(*args, **kwargs)
            handles.append(handle)
            return handle
        with tempfile.TemporaryDirectory() as cache:
            router = self.llm.Router({"writer": ["anthropic:test-model"]})
            router.CACHE = cache
            with patch.object(httpx, "post", return_value=httpx.Response(200, json={"content": [{"type": "text", "text": "cached"}]})) as post, \
                    patch("builtins.open", side_effect=opened):
                for stream in (False, True):
                    for _ in range(2):
                        if stream:
                            output = list(router.stream("writer", "", "stream"))[0][1]
                        else:
                            output = router.call("writer", "", "call")[1]
                        self.assertEqual(output, "cached")
                        self.assertTrue(all(h.closed for h in handles))
                self.assertEqual(post.call_count, 2)

    def test_context_executor_preserved(self):
        token = self.llm.OWNER.set("test-owner")
        try:
            with self.llm.ContextThreadPoolExecutor(max_workers=1) as pool:
                self.assertEqual(pool.submit(self.llm.OWNER.get).result(), "test-owner")
            with self.llm._cf.ThreadPoolExecutor(max_workers=1) as pool:
                self.assertIsNone(pool.submit(self.llm.OWNER.get).result())
        finally:
            self.llm.OWNER.reset(token)


if __name__ == "__main__":
    unittest.main()

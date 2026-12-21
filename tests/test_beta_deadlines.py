import os
import threading
import time
import unittest
from unittest.mock import patch


class Deadlines(unittest.TestCase):
    def test_stream_deadline_keeps_slot_until_worker_exits(self):
        import server
        release = threading.Event()
        started = threading.Event()
        def slow(emit):
            started.set()
            release.wait(2)
        with patch.dict(os.environ, {"QRA_RESEARCH_DEADLINE_SECONDS":"0.05"}):
            events = list(server.stream_fn(slow, owner="test"))
        self.assertTrue(started.is_set())
        self.assertEqual(events[-1]["step"], "error")
        release.set()

    def test_expired_provider_deadline(self):
        import llm
        token = llm.DEADLINE.set(time.monotonic()-1)
        try:
            with self.assertRaises(TimeoutError): llm.remaining_timeout(60)
        finally: llm.DEADLINE.reset(token)

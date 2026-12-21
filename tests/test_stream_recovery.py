"""Regression coverage for interrupted and slow chat streams; no live providers."""
import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import llm
import server


def first_frame(response):
    async def read():
        return await response.body_iterator.__anext__()
    return asyncio.run(read())


def test_stream_failure_sends_error_and_terminal_event():
    def broken():
        yield {"step": "token", "text": "Partial"}
        raise RuntimeError("private provider details")
    response = server.sse(broken())
    async def collect():
        return [frame async for frame in response.body_iterator]
    frames = asyncio.run(collect())
    assert "Partial" in frames[0]
    assert '"step":"error"' in frames[1]
    assert "private provider details" not in "".join(frames)
    assert "event: done" in frames[2]


def test_routing_begins_after_first_stream_frame():
    request = SimpleNamespace(state=SimpleNamespace(owner="test", provider_consent=False))
    with patch.object(server.db, "usage", return_value={"today": {"tokens": 0}}), \
         patch.object(server, "limit_for", return_value=100), \
         patch.object(server, "intent", side_effect=AssertionError("routing ran too early")):
        response = server.chat(request, "Explain quantum circuits", mode=None, docs="", force=None, h="[]", agent=0)
        assert "Understanding your request" in first_frame(response)


def test_provider_failure_after_tokens_is_not_a_success():
    class Broken:
        name = "test"
        def stream(self, *args, **kwargs):
            yield "partial"
            raise OSError("disconnected")
    router = llm.Router()
    with patch.object(router, "chain", return_value=[Broken()]), \
         patch.object(llm, "authorize_remote"), \
         patch.dict("os.environ", {"QRA_NOCACHE": "1"}):
        stream = router.stream("writer", "system", "question")
        assert next(stream)[1] == "partial"
        try:
            next(stream)
        except llm.LLMError as exc:
            assert "interrupted" in str(exc)
        else:
            raise AssertionError("Truncated response was treated as complete")

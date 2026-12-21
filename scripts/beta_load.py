"""Isolated local beta smoke/load test. No hosted providers or email are called.

Runs one Bell simulation per concurrent client at 10, 50 and 100 clients.
This measures a small CPU workload on this machine, not internet capacity.
"""
import asyncio
import os
import socket
import tempfile
import threading
import time

os.environ.update(QRA_PUBLIC_BETA="1", QRA_PUBLIC_ORIGIN="https://beta.test",
                  SMTP_HOST="unused.invalid", SMTP_FROM="test@example.com",
                  QRA_OPS_TOKEN="x"*40, QRA_BACKUP_HOURS="0", QRA_LOCAL="0",
                  QRA_RATE_PER_MIN="10000", QRA_HEAVY_PER_MIN="10000",
                  QRA_BETA_HEAVY_PER_USER_MIN="10000")
os.environ.pop("QRA_ACCESS_KEY", None)
os.environ["QRA_JOBS_DB"] = os.path.join(tempfile.gettempdir(), "qra-unused-load-jobs.sqlite3")
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import httpx
import uvicorn


async def exercise(base, tokens):
    body = {"circuit":{"n":2,"gates":[{"g":"h","q":[0]},{"g":"cx","q":[0,1]}]}, "shots":1024}
    for concurrency in (10, 50, 100):
        limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
        async with httpx.AsyncClient(limits=limits, timeout=120, trust_env=False) as client:
            async def run(index):
                start = time.perf_counter()
                try:
                    r = await client.post(base+"/api/simulate", json=body, headers={
                        "Cookie":"qr_session="+tokens[index], "Origin":"https://beta.test", "X-QRA-CSRF":"1"})
                    ok = r.status_code == 200 and abs(r.json()["probs"].get("00", 0)-0.5) < 1e-6
                except Exception: ok = False
                return (time.perf_counter()-start, ok)
            results = await asyncio.gather(*(run(i) for i in range(concurrency)))
        times = sorted(t for t, _ in results)
        print(f"concurrency={concurrency} success={sum(ok for _,ok in results)}/{concurrency} "
              f"p50={times[(concurrency-1)//2]:.3f}s p95={times[min(concurrency-1, int(concurrency*.95))]:.3f}s", flush=True)


def main():
    with tempfile.TemporaryDirectory(prefix="qra-beta-load-") as tmp:
        os.environ["QRA_JOBS_DB"] = os.path.join(tmp, "jobs.sqlite3")
        os.environ["QRA_DB_PATH"] = os.path.join(tmp, "app.db")
        import server, db, store
        db.PATH = os.path.join(tmp, "app.db"); db.init()
        store.ROOT = tmp; store.SHARES = os.path.join(tmp, "shares.json")
        tokens = []
        for i in range(100):
            email = f"load-{i}@example.com"
            uid = db.signup(email, "Load", "load-password-123")
            db.consume_token(db.issue_token(email, "verify", 60), "verify")
            tokens.append(db.new_session(uid))
        sock = socket.socket(); sock.bind(("127.0.0.1", 0)); sock.listen(256)
        port = sock.getsockname()[1]
        app = uvicorn.Server(uvicorn.Config(server.app, log_level="error", access_log=False, lifespan="off"))
        thread = threading.Thread(target=app.run, kwargs={"sockets":[sock]}, daemon=True); thread.start()
        try:
            deadline = time.monotonic()+10
            while not app.started and time.monotonic() < deadline: time.sleep(.05)
            if not app.started: raise RuntimeError("Server did not start")
            asyncio.run(exercise(f"http://127.0.0.1:{port}", tokens))
        finally:
            app.should_exit = True; thread.join(timeout=10); sock.close()


if __name__ == "__main__": main()

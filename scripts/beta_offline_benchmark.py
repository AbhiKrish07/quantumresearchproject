"""Local-only Chat and Agent benchmark using the built-in offline engine."""
import json
import os
import statistics
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    with tempfile.TemporaryDirectory(prefix="qra-benchmark-") as tmp:
        os.environ.update(QRA_PUBLIC_BETA="0", QRA_LOCAL="0", QRA_BACKUP_HOURS="0",
                          QRA_DB_PATH=os.path.join(tmp,"app.db"), QRA_JOBS_DB=os.path.join(tmp,"jobs.sqlite3"),
                          QRA_NOCACHE="1", QRA_REPLAY_DAYS="0", QRA_OFFLINE_ENGINE="1")
        os.environ.pop("QRA_ACCESS_KEY", None)
        import server, store
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        store.ROOT = tmp; store.SHARES = os.path.join(tmp,"shares.json")
        server.router.chains = {k: [] for k in server.router.chains}
        server.router.fast_chain = []
        results = {"chat": [], "agent": []}
        with patch.object(server, "ACCESS_KEY", ""), TestClient(server.app) as client:
            client.post("/api/provider-consent", json={"allow_hosted":False}).raise_for_status()
            for _ in range(3):
                start=time.perf_counter()
                r=client.get("/api/chat", params={"q":"Explain a Bell state.", "force":"chat"})
                ok=r.status_code==200 and '"step": "final"' in r.text
                results["chat"].append((time.perf_counter()-start, ok))
                start=time.perf_counter(); ok=False
                r=client.post("/api/jobs", json={"kind":"circuit","prompt":"Create a 3-qubit GHZ state on linear connectivity"})
                if r.status_code==200:
                    jid=r.json()["job_id"]
                    while time.perf_counter()-start < 180:
                        j=client.get("/api/jobs/"+jid).json()
                        if j.get("status") in ("completed","failed","cancelled"):
                            ok=j.get("status")=="completed"; break
                        time.sleep(.05)
                results["agent"].append((time.perf_counter()-start, ok))
        for name, rows in results.items():
            times=sorted(t for t,_ in rows)
            print(json.dumps({"workflow":name,"completed":sum(ok for _,ok in rows),"samples":len(rows),
                "p50_seconds":round(statistics.median(times),3),"p95_seconds":round(times[-1],3)}))


if __name__ == "__main__": main()

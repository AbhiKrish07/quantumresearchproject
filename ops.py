"""Operations: optional Sentry, Prometheus-format metrics, and nightly SQLite backups with retention. Everything degrades to a no-op when unconfigured."""
from __future__ import annotations
import os, time, sqlite3, glob, threading, collections, logging, shutil

log = logging.getLogger("qra.ops")
START = time.time()

# ------------------------------------------------------------------ Sentry
def init_sentry():
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn: return False
    try:
        import sentry_sdk
        import beta_security
        sentry_sdk.init(dsn=dsn, traces_sample_rate=0 if beta_security.enabled() else float(os.getenv("SENTRY_TRACES", "0")), send_default_pii=False,
                        include_local_variables=False, max_request_body_size="never", release=os.getenv("RAILWAY_GIT_COMMIT_SHA", "dev")[:12],
                        environment=os.getenv("RAILWAY_ENVIRONMENT_NAME", "production"), before_send=_scrub)
        return True
    except Exception as e: log.warning("sentry not started: %s", e); return False
def _scrub(event, hint):
    """Never ship user questions, keys or cookies to the error tracker."""
    req = event.get("request") or {}
    for k in ("cookies", "data", "query_string", "headers", "env"): req.pop(k, None)
    if "url" in req: req["url"] = req["url"].split("?")[0].split("#")[0]
    for k in ("breadcrumbs", "extra", "message", "logentry", "user"): event.pop(k, None)
    for exc in (event.get("exception") or {}).get("values", []):
        exc.pop("value", None)
        for frame in (exc.get("stacktrace") or {}).get("frames", []):
            frame.pop("vars", None)
    return event

# ------------------------------------------------------------------ metrics
class Metrics:
    def __init__(self):
        self.lock = threading.Lock(); self.count = collections.Counter(); self.lat_sum = collections.Counter(); self.lat_n = collections.Counter(); self.buckets = collections.Counter()
    BOUNDS = (0.05, 0.25, 1, 5, 30, 120)
    def observe(self, route: str, status: int, seconds: float):
        key = (route, str(status)); cls = f"{status // 100}xx"
        with self.lock:
            self.count[(route, cls)] += 1; self.lat_sum[route] += seconds; self.lat_n[route] += 1
            for b in self.BOUNDS:
                if seconds <= b: self.buckets[(route, b)] += 1
    def render(self, extra: dict | None = None) -> str:
        L = ["# HELP qra_requests_total HTTP requests by route and status class", "# TYPE qra_requests_total counter"]
        with self.lock:
            for (r, c), v in sorted(self.count.items()): L.append(f'qra_requests_total{{route="{r}",class="{c}"}} {v}')
            L += ["# HELP qra_request_seconds Request latency", "# TYPE qra_request_seconds histogram"]
            for r in sorted(self.lat_n):
                for b in self.BOUNDS: L.append(f'qra_request_seconds_bucket{{route="{r}",le="{b}"}} {self.buckets[(r, b)]}')
                L += [f'qra_request_seconds_bucket{{route="{r}",le="+Inf"}} {self.lat_n[r]}', f'qra_request_seconds_sum{{route="{r}"}} {self.lat_sum[r]:.6f}', f'qra_request_seconds_count{{route="{r}"}} {self.lat_n[r]}']
        L += ["# TYPE qra_uptime_seconds gauge", f"qra_uptime_seconds {time.time() - START:.0f}"]
        for k, v in (extra or {}).items(): L += [f"# TYPE {k} gauge", f"{k} {v}"]
        return "\n".join(L) + "\n"
METRICS = Metrics()

def route_label(path: str) -> str:
    """Collapse ids so metric cardinality stays bounded."""
    import re
    p = re.sub(r"/[0-9a-f]{8,}", "/{id}", path); p = re.sub(r"/\d+", "/{n}", p); p = re.sub(r"^/share/[^/]+", "/share/{token}", p)
    return p if p.startswith(("/api/", "/share/", "/static/")) or p in ("/", "/app", "/classic", "/metrics") else "/other"

# ------------------------------------------------------------------ backups
def backup_now(db_path: str, dest_dir: str, keep: int = 14) -> str:
    """Consistent online copy using SQLite's backup API (safe while the app writes), then prune to `keep` newest."""
    os.makedirs(dest_dir, exist_ok=True); out = os.path.join(dest_dir, time.strftime("app-%Y%m%d-%H%M%S.db"))
    src = sqlite3.connect(db_path, timeout=30); dst = sqlite3.connect(out)
    try: src.backup(dst)
    finally: dst.close(); src.close()
    chk = sqlite3.connect(out); ok = chk.execute("PRAGMA integrity_check").fetchone()[0]; chk.close()
    if ok != "ok": os.remove(out); raise RuntimeError("backup failed integrity check")
    for old in sorted(glob.glob(os.path.join(dest_dir, "app-*.db")))[:-keep]: os.remove(old)
    return out
def list_backups(dest_dir): return sorted(os.path.basename(p) for p in glob.glob(os.path.join(dest_dir, "app-*.db")))

def start_backup_thread(db_path, dest_dir):
    hours = float(os.getenv("QRA_BACKUP_HOURS", "24"))
    if hours <= 0: return None
    def loop():
        time.sleep(60)
        while True:
            try: log.info("backup written: %s", backup_now(db_path, dest_dir, int(os.getenv("QRA_BACKUP_KEEP", "14"))))
            except Exception as e: log.error("backup failed: %s", e)
            time.sleep(hours * 3600)
    t = threading.Thread(target=loop, daemon=True, name="qra-backup"); t.start(); return t

"""SQLite persistence: accounts, sessions, settings, token usage, saved conversations. Passwords use PBKDF2-SHA256 (260k rounds) with a per-user salt."""
import sqlite3, os, hashlib, secrets, json, time, threading, re
PATH = os.getenv("QRA_DB_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs", "app.db")); os.makedirs(os.path.dirname(os.path.abspath(PATH)), exist_ok=True)
_L = threading.Lock()
def _c():
    c = sqlite3.connect(PATH, timeout=30); c.execute('PRAGMA journal_mode=WAL'); c.execute('PRAGMA busy_timeout=30000'); c.row_factory = sqlite3.Row; return c
def init():
    with _L, _c() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, email TEXT UNIQUE, name TEXT, salt TEXT, pw TEXT, created REAL, settings TEXT DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER, created REAL);
        CREATE TABLE IF NOT EXISTS usage(owner TEXT, day TEXT, tin INTEGER DEFAULT 0, tout INTEGER DEFAULT 0, calls INTEGER DEFAULT 0, runs INTEGER DEFAULT 0, PRIMARY KEY(owner, day));
        CREATE TABLE IF NOT EXISTS provider_consents(owner TEXT PRIMARY KEY, allow_hosted INTEGER NOT NULL, updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS convs(id TEXT PRIMARY KEY, owner TEXT, title TEXT, data TEXT, updated REAL);
        CREATE INDEX IF NOT EXISTS convs_owner ON convs(owner, updated);
        CREATE TABLE IF NOT EXISTS user_sequence(id INTEGER PRIMARY KEY CHECK(id=1), value INTEGER NOT NULL);
        INSERT OR IGNORE INTO user_sequence SELECT 1, COALESCE(MAX(id),0) FROM users;
        CREATE TABLE IF NOT EXISTS remote_budget(day TEXT NOT NULL, owner TEXT NOT NULL, tokens INTEGER NOT NULL, PRIMARY KEY(day,owner));
        CREATE TABLE IF NOT EXISTS research_plans(id TEXT PRIMARY KEY, owner TEXT NOT NULL, data TEXT NOT NULL, expires REAL NOT NULL);
        CREATE INDEX IF NOT EXISTS research_plans_owner ON research_plans(owner, expires);
        CREATE TABLE IF NOT EXISTS feedback(id TEXT PRIMARY KEY, owner TEXT NOT NULL, message TEXT NOT NULL, created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS verified_emails(user_id INTEGER PRIMARY KEY, verified REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS auth_tokens(digest TEXT PRIMARY KEY, user_id INTEGER NOT NULL, purpose TEXT NOT NULL, expires REAL NOT NULL);
        CREATE INDEX IF NOT EXISTS auth_tokens_user ON auth_tokens(user_id, purpose);""")
init()
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,200}\.[^@\s]{2,}$")
def expire_research_plans():
    with _L, _c() as c:
        return c.execute("DELETE FROM research_plans WHERE expires<=?", (time.time(),)).rowcount


expire_research_plans()

def save_research_plan(owner, data):
    pid = secrets.token_urlsafe(24)
    now = time.time()
    with _L, _c() as c:
        if str(owner).startswith("u:") and not c.execute("SELECT 1 FROM users WHERE id=?", (int(owner[2:]),)).fetchone():
            raise ValueError("Account was deleted.")
        c.execute("DELETE FROM research_plans WHERE expires<=?", (now,))
        if c.execute("SELECT COUNT(*) FROM research_plans WHERE owner=?", (owner,)).fetchone()[0] >= 100:
            raise ValueError("Too many active research plans. Try again after they expire.")
        c.execute("INSERT INTO research_plans VALUES(?,?,?,?)", (pid, owner, json.dumps(data), now + 86400))
    return pid


def get_research_plan(pid, owner):
    with _c() as c:
        row = c.execute("SELECT data FROM research_plans WHERE id=? AND owner=? AND expires>?", (pid, owner, time.time())).fetchone()
    return json.loads(row[0]) if row else None


def provider_consent(owner):
    with _c() as c: row = c.execute("SELECT allow_hosted FROM provider_consents WHERE owner=?", (owner,)).fetchone()
    return "remote" if row and row[0] else "local" if row else "unset"
def set_provider_consent(owner, allow_hosted):
    with _L, _c() as c:
        c.execute("INSERT INTO provider_consents VALUES(?,?,?) ON CONFLICT(owner) DO UPDATE SET allow_hosted=excluded.allow_hosted, updated=excluded.updated", (owner, int(bool(allow_hosted)), time.time()))
def _hash(pw, salt): return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 260000, 32).hex()
def signup(email, name, pw):
    email = (email or "").strip().lower()
    if not EMAIL.match(email): raise ValueError("Enter a valid email address.")
    if not 8 <= len(pw or "") <= 1024: raise ValueError("Password must be at least 8 characters.")
    salt = secrets.token_hex(16)
    try:
        with _L, _c() as c:
            c.execute("UPDATE user_sequence SET value=value+1 WHERE id=1")
            uid = c.execute("SELECT value FROM user_sequence WHERE id=1").fetchone()[0]
            c.execute("INSERT INTO users(id,email,name,salt,pw,created) VALUES(?,?,?,?,?,?)", (uid, email, (name or email.split("@")[0])[:60], salt, _hash(pw, salt), time.time())); return uid
    except sqlite3.IntegrityError: raise ValueError("An account with this email already exists.")
def login(email, pw):
    with _c() as c: u = c.execute("SELECT * FROM users WHERE email=?", ((email or "").strip().lower(),)).fetchone()
    digest = _hash(pw or "", u["salt"] if u else "0" * 32)
    ok = u and secrets.compare_digest(digest, u["pw"])
    if not ok: raise ValueError("Wrong email or password.")
    return u["id"]
def new_session(uid):
    t = secrets.token_urlsafe(32)
    with _L, _c() as c: c.execute("INSERT INTO sessions VALUES(?,?,?)", (t, uid, time.time()))
    return t
def end_session(t):
    with _L, _c() as c: c.execute("DELETE FROM sessions WHERE token=?", (t,))
def user_for(token):
    if not token: return None
    with _c() as c:
        r = c.execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.created>?", (token, time.time() - 30 * 86400)).fetchone()
    return dict(r) if r else None
def public(u): return dict(id=u["id"], email=u["email"], name=u["name"], created=u["created"], settings=json.loads(u["settings"] or "{}"), email_verified=is_verified(u["id"]))
def update_user(uid, name=None, settings=None, pw=None, old=None):
    with _L, _c() as c:
        u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if name is not None: c.execute("UPDATE users SET name=? WHERE id=?", (name.strip()[:60] or u["name"], uid))
        if settings is not None:
            if "retention_days" in settings and (type(settings["retention_days"]) is not int or not 0 <= settings["retention_days"] <= 365):
                raise ValueError("Retention must be between 0 and 365 days.")
            s = json.loads(u["settings"] or "{}"); s.update({k: v for k, v in settings.items() if k in ("theme", "speed", "mode", "voice_lang", "sources_per_answer", "onboarding_complete", "retention_days") and isinstance(v, (str, int))}); c.execute("UPDATE users SET settings=? WHERE id=?", (json.dumps(s), uid))
        if pw:
            if not secrets.compare_digest(_hash(old or "", u["salt"]), u["pw"]): raise ValueError("Current password is wrong.")
            if not 8 <= len(pw) <= 1024: raise ValueError("New password must be between 8 and 1024 characters.")
            salt = secrets.token_hex(16); c.execute("UPDATE users SET salt=?, pw=? WHERE id=?", (salt, _hash(pw, salt), uid))
            c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
# ---- usage ----
def add_usage(owner, tin=0, tout=0, calls=1, runs=0):
    if not owner: return
    d = time.strftime("%Y-%m-%d")
    with _L, _c() as c:
        c.execute("INSERT OR IGNORE INTO usage(owner,day) VALUES(?,?)", (owner, d))
        c.execute("UPDATE usage SET tin=tin+?, tout=tout+?, calls=calls+?, runs=runs+? WHERE owner=? AND day=?", (tin, tout, calls, runs, owner, d))
def usage(owner, days=14):
    with _c() as c: rows = [dict(r) for r in c.execute("SELECT * FROM usage WHERE owner=? ORDER BY day DESC LIMIT ?", (owner, days))]
    today = time.strftime("%Y-%m-%d"); t = next((r for r in rows if r["day"] == today), dict(tin=0, tout=0, calls=0, runs=0))
    return dict(today=dict(tokens=t["tin"] + t["tout"], tin=t["tin"], tout=t["tout"], calls=t["calls"], runs=t["runs"]), days=[dict(day=r["day"], tokens=r["tin"] + r["tout"], runs=r["runs"]) for r in reversed(rows)], total_tokens=sum(r["tin"] + r["tout"] for r in rows))
# ---- conversations ----
def save_conv(owner, cid, title, data):
    with _L, _c() as c:
        c.execute("INSERT INTO convs VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title, data=excluded.data, updated=excluded.updated WHERE owner=excluded.owner", (cid, owner, title[:90], json.dumps(data)[:900000], time.time()))
def list_convs(owner, limit=40, query=""):
    with _c() as c:
        return [dict(r) for r in c.execute("SELECT id,title,updated FROM convs WHERE owner=? AND instr(lower(title),lower(?))>0 ORDER BY updated DESC LIMIT ?", (owner, query[:100], min(limit, 200)))]
def get_conv(owner, cid):
    with _c() as c: r = c.execute("SELECT * FROM convs WHERE id=? AND owner=?", (cid, owner)).fetchone()
    return dict(id=r["id"], title=r["title"], data=json.loads(r["data"])) if r else None
def del_conv(owner, cid):
    with _L, _c() as c: c.execute("DELETE FROM convs WHERE id=? AND owner=?", (cid, owner))

def rename_conv(owner, cid, title):
    with _L, _c() as c: c.execute("UPDATE convs SET title=? WHERE id=? AND owner=?", (title.strip()[:80] or "Untitled", cid, owner))


def is_verified(uid):
    with _c() as c:
        return c.execute("SELECT 1 FROM verified_emails WHERE user_id=?", (uid,)).fetchone() is not None


def issue_token(email, purpose, ttl):
    import beta_security
    token = secrets.token_urlsafe(32)
    with _L, _c() as c:
        u = c.execute("SELECT id FROM users WHERE email=?", ((email or "").strip().lower(),)).fetchone()
        if not u: return None
        c.execute("DELETE FROM auth_tokens WHERE user_id=? AND purpose=?", (u["id"], purpose))
        c.execute("DELETE FROM auth_tokens WHERE expires<?", (time.time(),))
        c.execute("INSERT INTO auth_tokens VALUES(?,?,?,?)", (beta_security.token_hash(token), u["id"], purpose, time.time()+ttl))
    return token


def consume_token(token, purpose, password=None):
    import beta_security
    if not isinstance(token, str) or len(token) > 200: raise ValueError("Invalid or expired link.")
    if purpose == "reset" and (not password or not 8 <= len(password) <= 1024):
        raise ValueError("Password must be between 8 and 1024 characters.")
    with _L, _c() as c:
        row = c.execute("SELECT user_id FROM auth_tokens WHERE digest=? AND purpose=? AND expires>?", (beta_security.token_hash(token), purpose, time.time())).fetchone()
        if not row: raise ValueError("Invalid or expired link.")
        uid = row["user_id"]
        if purpose == "verify":
            c.execute("INSERT OR REPLACE INTO verified_emails VALUES(?,?)", (uid, time.time()))
        elif purpose == "reset":
            salt = secrets.token_hex(16)
            c.execute("UPDATE users SET salt=?,pw=? WHERE id=?", (salt, _hash(password, salt), uid))
            c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        else: raise ValueError("Invalid token purpose.")
        c.execute("DELETE FROM auth_tokens WHERE digest=?", (beta_security.token_hash(token),))
    return uid


def delete_user(uid, password):
    with _L, _c() as c:
        u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not u or not secrets.compare_digest(_hash(password or "", u["salt"]), u["pw"]):
            raise ValueError("Current password is wrong.")
        owner = f"u:{uid}"
        for table in ("sessions", "verified_emails", "auth_tokens"):
            c.execute(f"DELETE FROM {table} WHERE user_id=?", (uid,))
        # Keep only anonymous aggregate reservations so deletion cannot reset the global budget.
        for row in c.execute("SELECT day,tokens FROM remote_budget WHERE owner=?", (owner,)).fetchall():
            c.execute("INSERT INTO remote_budget VALUES(?,?,?) ON CONFLICT(day,owner) DO UPDATE SET tokens=tokens+excluded.tokens", (row["day"], "aggregate", row["tokens"]))
        for table in ("convs", "usage", "provider_consents", "remote_budget", "feedback", "research_plans"):
            c.execute(f"DELETE FROM {table} WHERE owner=?", (owner,))
        c.execute("DELETE FROM users WHERE id=?", (uid,))


def check_password(uid, password):
    with _c() as c:
        u = c.execute("SELECT salt,pw FROM users WHERE id=?", (uid,)).fetchone()
    return bool(u and secrets.compare_digest(_hash(password or "", u["salt"]), u["pw"]))


def export_user(uid):
    owner = f"u:{uid}"
    with _c() as c:
        rows = c.execute("SELECT id,title,data,updated FROM convs WHERE owner=?", (owner,)).fetchall()
        plans = c.execute("SELECT id,data,expires FROM research_plans WHERE owner=?", (owner,)).fetchall()
    return dict(research_plans=[dict(id=r["id"], data=json.loads(r["data"]), expires=r["expires"]) for r in plans], conversations=[dict(id=r["id"], title=r["title"], data=json.loads(r["data"]), updated=r["updated"]) for r in rows],
                usage=usage(owner), provider_consent=provider_consent(owner), feedback=feedback_for(owner))


def reserve_remote(owner, tokens):
    """Conservative token reservations bound concurrent hosted calls, including retries."""
    if not owner: return False
    day = time.strftime("%Y-%m-%d")
    with _L, _c() as c:
        user = c.execute("SELECT tokens FROM remote_budget WHERE day=? AND owner=?", (day, owner)).fetchone()
        total = c.execute("SELECT COALESCE(SUM(tokens),0) FROM remote_budget WHERE day=?", (day,)).fetchone()[0]
        used = user[0] if user else 0
        if used + tokens > int(os.getenv("QRA_REMOTE_USER_DAILY_TOKENS", "80000")) or total + tokens > int(os.getenv("QRA_REMOTE_GLOBAL_DAILY_TOKENS", "1000000")): return False
        c.execute("INSERT INTO remote_budget VALUES(?,?,?) ON CONFLICT(day,owner) DO UPDATE SET tokens=tokens+excluded.tokens", (day, owner, tokens))
    return True


def add_feedback(owner, message):
    with _L, _c() as c:
        c.execute("INSERT INTO feedback VALUES(?,?,?,?)", (secrets.token_hex(16), owner, message[:2000], time.time()))


def feedback_for(owner):
    with _c() as c:
        return [dict(r) for r in c.execute("SELECT message,created FROM feedback WHERE owner=?", (owner,))]


def retention_policies():
    with _c() as c:
        users = c.execute("SELECT id,settings FROM users").fetchall()
    result = []
    for u in users:
        days = json.loads(u["settings"] or "{}").get("retention_days", 0)
        if type(days) is int and 1 <= days <= 365: result.append((f"u:{u['id']}", days))
    return result


def expire_conversations(owner, cutoff):
    with _L, _c() as c:
        return c.execute("DELETE FROM convs WHERE owner=? AND updated<?", (owner, cutoff)).rowcount


def user_exists(uid):
    with _c() as c: return c.execute("SELECT 1 FROM users WHERE id=?", (uid,)).fetchone() is not None

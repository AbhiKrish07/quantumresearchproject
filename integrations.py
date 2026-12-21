"""Chat and email front doors for the research agent: Slack (slash command + app mention), Microsoft Teams (outgoing webhook), email (inbound webhook + SMTP reply).
Every endpoint is OFF until its secret is configured, verifies the sender's signature, and by default answers from the local/offline engines only:
set QRA_INTEGRATION_ALLOW_REMOTE=1 to let these channels use hosted model keys (a deliberate choice, since the question text then leaves this server)."""
from __future__ import annotations
import os, re, hmac, hashlib, base64, time, json, smtplib, threading
from email.message import EmailMessage
from urllib.parse import parse_qs
import httpx

MAX_Q = 600
class NotConfigured(Exception): pass
class BadSignature(Exception): pass

def _need(name):
    v = os.getenv(name, "").strip()
    if not v: raise NotConfigured(f"{name} is not set")
    return v

# ------------------------------------------------------------------ signatures
def slack_verify(body: bytes, ts: str, sig: str, secret=None, now=None):
    secret = secret or _need("SLACK_SIGNING_SECRET")
    try: age = abs((now or time.time()) - int(ts))
    except Exception: raise BadSignature("bad timestamp")
    if age > 300: raise BadSignature("stale request")
    want = "v0=" + hmac.new(secret.encode(), b"v0:" + ts.encode() + b":" + body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want, sig or ""): raise BadSignature("bad signature")

def teams_verify(body: bytes, auth: str, secret=None):
    secret = secret or _need("TEAMS_SECURITY_TOKEN")
    try: key = base64.b64decode(secret)
    except Exception: raise NotConfigured("TEAMS_SECURITY_TOKEN must be the base64 token Teams gave you")
    want = "HMAC " + base64.b64encode(hmac.new(key, body, hashlib.sha256).digest()).decode()
    if not hmac.compare_digest(want, auth or ""): raise BadSignature("bad signature")

def shared_secret_verify(header_value: str, secret=None):
    secret = secret or _need("QRA_EMAIL_INBOUND_SECRET")
    if not hmac.compare_digest(header_value or "", secret): raise BadSignature("bad secret")

# ------------------------------------------------------------------ asking the agent
def clean_question(text: str) -> str:
    t = re.sub(r"<@[A-Z0-9]+>|<at>.*?</at>|&lt;.*?&gt;", " ", text or ""); t = re.sub(r"<(?:https?://[^|>]+)\|?([^>]*)>", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()[:MAX_Q]

def ask(question: str, router, run_fn, owner="integration") -> dict:
    """Run the agent in fast mode and return a compact, cited answer. Never raises: failures become a plain-language message."""
    q = clean_question(question)
    if len(q) < 4: return dict(ok=False, text="Ask me a research question, for example: how does BB84 detect an eavesdropper?")
    allow = os.getenv("QRA_INTEGRATION_ALLOW_REMOTE") == "1"; final = None
    try:
        for ev in run_fn(q, router=router, mode="fast", save=True, owner=owner, allow_remote=allow):
            if isinstance(ev, dict) and ev.get("step") == "final": final = ev
    except Exception as e: return dict(ok=False, text=f"I could not finish that question ({type(e).__name__}). Please try again.")
    if not final: return dict(ok=False, text="I could not produce an answer for that.")
    src = final.get("sources") or []; refs = [f"[{s.get('n')}] {s.get('title', '')[:110]} ({s.get('year', '')}) {s.get('url', '')}" for s in src[:4] if isinstance(s, dict)]
    take = (final.get("takeaway") or "").strip(); ans = final.get("answer") or ""
    body = take or re.sub(r"[#*`$]", "", ans)[:700]
    return dict(ok=True, text=body, references=refs, answer=ans, run_id=final.get("run_id"), question=q)

def render_plain(res: dict, base_url: str = "") -> str:
    parts = [res["text"]]
    if res.get("references"): parts += ["", "Sources:"] + res["references"]
    if res.get("run_id") and base_url: parts += ["", f"Full report: {base_url.rstrip('/')}/app#run={res['run_id']}"]
    return "\n".join(parts)

# ------------------------------------------------------------------ transport
def slack_post(response_url: str, text: str):
    if not response_url.startswith("https://hooks.slack.com/"): raise ValueError("refusing to post to a non-Slack URL")
    httpx.post(response_url, json={"response_type": "in_channel", "text": text[:3500]}, timeout=10)

def slack_chat_post(channel: str, text: str, thread_ts: str | None = None):
    r = httpx.post("https://slack.com/api/chat.postMessage", headers={"Authorization": "Bearer " + _need("SLACK_BOT_TOKEN")}, json={"channel": channel, "text": text[:3500], **({"thread_ts": thread_ts} if thread_ts else {})}, timeout=10)
    return r.status_code == 200 and r.json().get("ok", False)

_EMAIL = re.compile(r"^[^@\s<>\"',;]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")
def parse_sender(s: str) -> str:
    m = re.search(r"<([^>]+)>", s or ""); a = (m.group(1) if m else (s or "")).strip()
    if not _EMAIL.match(a): raise ValueError("invalid sender address")
    return a

def send_email(to: str, subject: str, body: str):
    host = _need("SMTP_HOST"); msg = EmailMessage(); msg["From"] = os.getenv("SMTP_FROM", os.getenv("SMTP_USER", "research@localhost")); msg["To"] = parse_sender(to)
    msg["Subject"] = re.sub(r"[\r\n]+", " ", subject)[:200]; msg.set_content(body)
    with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=20) as s:
        s.starttls()
        if os.getenv("SMTP_USER"): s.login(os.environ["SMTP_USER"], os.getenv("SMTP_PASSWORD", ""))
        s.send_message(msg)

def status() -> dict:
    return dict(slack=bool(os.getenv("SLACK_SIGNING_SECRET")), slack_events_reply=bool(os.getenv("SLACK_BOT_TOKEN")), teams=bool(os.getenv("TEAMS_SECURITY_TOKEN")),
                email_inbound=bool(os.getenv("QRA_EMAIL_INBOUND_SECRET")), email_reply=bool(os.getenv("SMTP_HOST")), remote_models_allowed=os.getenv("QRA_INTEGRATION_ALLOW_REMOTE") == "1")

def background(fn, *a):
    threading.Thread(target=lambda: _safe(fn, *a), daemon=True).start()
def _safe(fn, *a):
    try: fn(*a)
    except Exception: pass

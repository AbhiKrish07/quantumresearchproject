"""Public-beta deployment policy. Enable with QRA_PUBLIC_BETA=1."""
import hashlib
import hmac
import os
from urllib.parse import urlsplit


def enabled():
    return os.getenv("QRA_PUBLIC_BETA", "0") == "1"


def origin():
    return os.getenv("QRA_PUBLIC_ORIGIN", "").rstrip("/")


def validate_config():
    if not enabled():
        return
    u = urlsplit(origin())
    if u.scheme != "https" or not u.netloc or u.path or u.query or u.fragment or u.username:
        raise RuntimeError("Public beta requires QRA_PUBLIC_ORIGIN=https://your-domain")
    if os.getenv("QRA_ACCESS_KEY"): raise RuntimeError("QRA_ACCESS_KEY is incompatible with the browser beta; use verified accounts")
    for name in ("SMTP_HOST", "SMTP_FROM", "QRA_OPS_TOKEN"):
        if not os.getenv(name, "").strip():
            raise RuntimeError("Public beta requires " + name)
    if len(os.environ["QRA_OPS_TOKEN"]) < 32:
        raise RuntimeError("QRA_OPS_TOKEN must be at least 32 characters")


def csrf_allowed(request):
    # A non-simple header and an exact origin check prevent cross-site form/fetch
    # requests. No wildcard CORS policy is enabled.
    return (request.headers.get("origin") == origin()
            and hmac.compare_digest(request.headers.get("x-qra-csrf", ""), "1"))


def ops_allowed(request):
    token = os.getenv("QRA_OPS_TOKEN", "")
    return bool(token) and hmac.compare_digest(request.headers.get("authorization", ""), "Bearer " + token)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()

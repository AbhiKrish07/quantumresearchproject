"""Provider-agnostic LLM layer.
Proprietary: gemini, anthropic. Hosted open weights: groq. Local: ollama, mlx. Offline: mock.
Model specs look like "gemini:gemini-2.5-pro", "groq:llama-3.3-70b-versatile", "ollama:qwen2.5:14b"."""
from __future__ import annotations
import os, json, time, threading, hashlib, httpx

def _load_env():
    """Read KEY=VALUE lines from .env (project root or qra/). Real environment variables win."""
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(here, ".env"), os.path.join(os.path.dirname(here), ".env")):
        if os.path.exists(p):
            with open(p) as env_file:
                for ln in env_file:
                    ln = ln.strip()
                    if ln and not ln.startswith("#") and "=" in ln:
                        k, v = ln.split("=", 1); os.environ.setdefault(k.strip(), v.strip().strip("\"'"))
_load_env()

class LLMError(Exception): pass

import contextvars, concurrent.futures as _cf
OWNER = contextvars.ContextVar("qra_owner", default=None)
REMOTE_CONSENT = contextvars.ContextVar("qra_remote_provider_consent", default=False)
DEADLINE = contextvars.ContextVar("qra_deadline", default=None)

def remaining_timeout(maximum):
    deadline = DEADLINE.get()
    if deadline is None: return maximum
    remaining = deadline - time.monotonic()
    if remaining <= 0: raise TimeoutError("Research execution deadline exceeded")
    return min(maximum, remaining)


class ContextThreadPoolExecutor(_cf.ThreadPoolExecutor):
    """Propagate request context only through agent-owned worker pools."""
    def submit(self, fn, /, *args, **kwargs):
        ctx = contextvars.copy_context()
        return super().submit(ctx.run, fn, *args, **kwargs)

def meter(system, user, out):
    o = OWNER.get()
    if not o: return
    try:
        import db; db.add_usage(o, (len(system) + len(user)) // 4, len(out) // 4, 1)
    except Exception: pass

class RateLimited(LLMError):
    def __init__(self, msg, retry_after): super().__init__(msg); self.retry_after = retry_after

BUDGET = {}   # "provider:model" -> (remaining_tokens, as_of_time) from provider rate-limit headers
COOL = {}   # "provider:model" -> unix time until which the engine is skipped (circuit breaker)
def _retry_after(r): 
    try: return float(r.headers.get("retry-after", 0)) or 6.0
    except Exception: return 6.0

def _note(key, h):
    try:
        if key and h.get("x-ratelimit-remaining-tokens") is not None: BUDGET[key] = (int(h["x-ratelimit-remaining-tokens"]), time.time())
    except Exception: pass

REMOTE_TIMEOUT = max(5, min(300, float(os.getenv("QRA_REMOTE_TIMEOUT", "60"))))

def _post(url, headers, body, timeout=None, tries=2, key=None):
    timeout = REMOTE_TIMEOUT if timeout is None else timeout
    for i in range(tries):
        r = httpx.post(url, headers=headers, json=body, timeout=remaining_timeout(timeout))
        if r.status_code == 429:
            ra = _retry_after(r)
            if ra <= 1.5 and i < tries - 1: time.sleep(ra); continue
            raise RateLimited(f"{url.split('?')[0]} 429 (retry in {ra:.0f}s)", ra)     # fail over instead of waiting
        if r.status_code in (500, 502, 503):
            if i < tries - 1: time.sleep(2 ** i)
            continue
        if r.status_code >= 400: raise LLMError(f"{url.split('?')[0]} {r.status_code}: {r.text[:200]}")
        _note(key, r.headers); return r.json()
    raise LLMError(f"{url.split('?')[0]} still {r.status_code} after {tries} tries")

def _gemini_cfg(model, max_tokens, temperature):
    cfg = {"temperature": temperature, "maxOutputTokens": max_tokens}
    if model.startswith("gemini-2.5-pro"): cfg["thinkingConfig"] = {"thinkingBudget": 128}
    elif model.startswith("gemini-2.5"): cfg["thinkingConfig"] = {"thinkingBudget": 0}
    elif model.startswith("gemini-3") or model.startswith("gemini-4"): cfg["thinkingConfig"] = {"thinkingLevel": os.getenv("QRA_THINK_LEVEL", "low")}
    return cfg

def _groq_extra(model):
    if "gpt-oss" in model: return {"reasoning_effort": os.getenv("QRA_GROQ_EFFORT", "low")}
    if "qwen" in model: return {"reasoning_effort": "none"}
    return {}

class Provider:
    name = ""; closed = False; remote = False
    def __init__(self, model): self.model = model
    @property
    def family(self): return self.name
    def configured(self): return bool(self.model.strip())
    def available(self): return False
    def chat(self, system, user, max_tokens=2000, temperature=0.2): raise NotImplementedError
    def stream(self, system, user, max_tokens=2000, temperature=0.2):
        yield self.chat(system, user, max_tokens, temperature)
    def __repr__(self): return f"{self.name}:{self.model}"

class Gemini(Provider):
    name, closed, remote = "gemini", True, True
    def configured(self): return super().configured() and bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
    def available(self): return self.configured()
    def chat(self, system, user, max_tokens=2000, temperature=0.2):
        key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        j = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
                  {"x-goog-api-key": key},
                  {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": user}]}],
                   "generationConfig": _gemini_cfg(self.model, max_tokens, temperature)})
        try: return "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"])
        except Exception: raise LLMError(f"gemini bad response: {str(j)[:200]}")

def _sse_lines(r):
    for ln in r.iter_lines():
        if ln.startswith("data:"):
            d = ln[5:].strip()
            if d and d != "[DONE]": yield d

def _gemini_stream(self, system, user, max_tokens=2000, temperature=0.2):
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    with httpx.stream("POST", f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:streamGenerateContent?alt=sse", headers={"x-goog-api-key": key}, timeout=remaining_timeout(REMOTE_TIMEOUT),
                      json={"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": user}]}], "generationConfig": _gemini_cfg(self.model, max_tokens, temperature)}) as r:
        if r.status_code == 429: raise RateLimited("gemini stream 429", _retry_after(r))
        if r.status_code >= 400: raise LLMError(f"gemini stream {r.status_code}")
        for d in _sse_lines(r):
            try: yield "".join(p.get("text", "") for p in json.loads(d)["candidates"][0]["content"]["parts"])
            except Exception: pass
Gemini.stream = _gemini_stream

class Anthropic(Provider):
    """Standard Messages API; model selection is always explicit."""
    name, closed, remote = "anthropic", True, True
    def configured(self): return super().configured() and bool(os.getenv("ANTHROPIC_API_KEY", "").strip())
    def available(self): return self.configured()
    def chat(self, system, user, max_tokens=2000, temperature=0.2):
        if not self.configured():
            raise LLMError("Anthropic requires an explicit model and ANTHROPIC_API_KEY")
        # Sampling parameters are unsupported by newer models/API versions.
        j = _post("https://api.anthropic.com/v1/messages",
                  {"x-api-key": os.environ["ANTHROPIC_API_KEY"],
                   "anthropic-version": "2023-06-01", "Content-Type": "application/json"},
                  {"model": self.model, "max_tokens": max_tokens, "system": system,
                   "messages": [{"role": "user", "content": user}]}, key=str(self))
        try:
            out = "".join(b["text"] for b in j["content"] if b["type"] == "text")
            if not out: raise ValueError("no text")
            return out
        except (KeyError, TypeError, ValueError):
            raise LLMError("anthropic bad response: missing text content") from None

class Groq(Provider):
    name, closed, remote = "groq", False, True
    def configured(self): return super().configured() and bool(os.getenv("GROQ_API_KEY"))
    def available(self): return self.configured()
    def chat(self, system, user, max_tokens=2000, temperature=0.2):
        j = _post("https://api.groq.com/openai/v1/chat/completions", {"Authorization": "Bearer " + os.environ["GROQ_API_KEY"]},
                  {"model": self.model, "max_tokens": max_tokens, "temperature": temperature, **_groq_extra(self.model),
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, key=str(self))
        return j["choices"][0]["message"].get("content") or ""

def _groq_stream(self, system, user, max_tokens=2000, temperature=0.2):
    with httpx.stream("POST", "https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": "Bearer " + os.environ["GROQ_API_KEY"]}, timeout=remaining_timeout(REMOTE_TIMEOUT),
                      json={"model": self.model, "stream": True, "max_tokens": max_tokens, "temperature": temperature, **_groq_extra(self.model), "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}) as r:
        _note(str(self), r.headers)
        if r.status_code == 429: raise RateLimited("groq stream 429", _retry_after(r))
        if r.status_code >= 400: raise LLMError(f"groq stream {r.status_code}")
        for d in _sse_lines(r):
            try: yield json.loads(d)["choices"][0]["delta"].get("content") or ""
            except Exception: pass
Groq.stream = _groq_stream

_ollama_tags = {"t": 0, "names": []}
_ollama_lock = threading.Semaphore(int(os.getenv("QRA_OLLAMA_PARALLEL", "1")))  # one local GPU/CPU: serialize
def _installed():
    if time.time() - _ollama_tags["t"] > 30:
        try: _ollama_tags["names"] = [m["name"] for m in httpx.get("http://localhost:11434/api/tags", timeout=1.5).json()["models"]]
        except Exception: _ollama_tags["names"] = []
        _ollama_tags["t"] = time.time()
    return _ollama_tags["names"]

class Ollama(Provider):
    name = "ollama"
    def _resolve(self):  # "mixtral" -> "mixtral:8x7b" if installed; exact match first
        names = _installed()
        if self.model in names: return self.model
        return next((n for n in names if n.split(":")[0] == self.model.split(":")[0] and (":" not in self.model or n.startswith(self.model))), None)
    @property
    def family(self): return "ollama/" + self.model.split(":")[0].rstrip("0123456789.")
    def available(self): return self._resolve() is not None
    def chat(self, system, user, max_tokens=2000, temperature=0.2):
        with _ollama_lock:
            j = _post("http://localhost:11434/api/chat", {}, {"model": self._resolve(), "stream": False,
                      "keep_alive": "30m", "options": {"temperature": temperature, "num_predict": max_tokens, "num_ctx": 6144},
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, timeout=int(os.getenv("QRA_LOCAL_TIMEOUT", "75")), tries=1)
        return j["message"]["content"]

def _ollama_stream(self, system, user, max_tokens=2000, temperature=0.2):
    with _ollama_lock:
        with httpx.stream("POST", "http://localhost:11434/api/chat", timeout=remaining_timeout(int(os.getenv("QRA_LOCAL_TIMEOUT", "75"))), json={"model": self._resolve(), "stream": True, "keep_alive": "30m",
                          "options": {"temperature": temperature, "num_predict": max_tokens, "num_ctx": 6144}, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}) as r:
            if r.status_code >= 400: raise LLMError(f"ollama stream {r.status_code}")
            for ln in r.iter_lines():
                if ln:
                    try: yield json.loads(ln).get("message", {}).get("content", "")
                    except Exception: pass
Ollama.stream = _ollama_stream

class MLX(Provider):
    """Local fine-tuned model served by `python -m mlx_lm.server --model train/fused --port 8081` (OpenAI-compatible)."""
    name = "mlx"
    def available(self):
        try: return httpx.get("http://localhost:8081/v1/models", timeout=1.0).status_code == 200
        except Exception: return False
    def chat(self, system, user, max_tokens=2000, temperature=0.2):
        j = _post("http://localhost:8081/v1/chat/completions", {}, {"model": "default_model", "max_tokens": max_tokens, "temperature": temperature,
                  "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, timeout=120, tries=1)
        return j["choices"][0]["message"]["content"]

class Mock(Provider):
    name = "mock"
    def available(self): return True
    def chat(self, system, user, max_tokens=2000, temperature=0.2):
        if "ROUTER" in system: return json.dumps({"mode": "shallow", "workflow": "explain", "assumptions": []})
        if "PLANNER" in system: return json.dumps({"sub_questions": [user.split("QUESTION:")[-1].strip()[:200]], "queries": [user.split("QUESTION:")[-1].strip()[:100]], "math_concepts": []})
        if "RESEARCHER" in system: return json.dumps({"notes": ["(mock) see sources [1]"], "follow_up_query": None})
        if "VERIFIER" in system: return json.dumps({"supported": True, "issues": []})
        return "(mock model) Retrieval worked but no real LLM is configured. Set GEMINI_API_KEY / GROQ_API_KEY or start Ollama."

class OpenAICompat(Provider):
    """Any OpenAI-compatible chat endpoint: vLLM, LM Studio, llama.cpp server, OpenRouter, Together, Azure-style gateways, a self-hosted model.
    Configure QRA_OPENAI_BASE_URL (e.g. http://gpu-box:8000/v1) and QRA_OPENAI_API_KEY (optional for local servers); spec "openai:<model>".
    A loopback / private-network base URL counts as local (no hosted-provider consent needed); anything else is treated as a remote provider."""
    name, closed = "openai", False
    @staticmethod
    def base():
        b = os.getenv("QRA_OPENAI_BASE_URL", "").strip().rstrip("/")
        if b and not b.startswith(("http://", "https://")): return ""
        return b
    @property
    def remote(self):
        import ipaddress, urllib.parse
        host = urllib.parse.urlparse(self.base()).hostname or ""
        if host in ("localhost", "host.docker.internal") or host.endswith(".internal") or host.endswith(".local"): return False
        try: ip = ipaddress.ip_address(host); return not (ip.is_loopback or ip.is_private)
        except ValueError: return True
    def configured(self): return super().configured() and bool(self.base())
    def available(self): return self.configured()
    def _headers(self):
        k = os.getenv("QRA_OPENAI_API_KEY", "").strip(); return {"Authorization": "Bearer " + k} if k else {}
    def chat(self, system, user, max_tokens=2000, temperature=0.2):
        j = _post(self.base() + "/chat/completions", self._headers(), {"model": self.model, "max_tokens": max_tokens, "temperature": temperature,
                  "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, key=str(self))
        try: return j["choices"][0]["message"].get("content") or ""
        except Exception: raise LLMError(f"openai-compatible bad response: {str(j)[:160]}")
    def stream(self, system, user, max_tokens=2000, temperature=0.2):
        with httpx.stream("POST", self.base() + "/chat/completions", headers=self._headers(), timeout=remaining_timeout(REMOTE_TIMEOUT),
                          json={"model": self.model, "stream": True, "max_tokens": max_tokens, "temperature": temperature,
                                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}) as r:
            if r.status_code == 429: raise RateLimited("openai-compatible stream 429", _retry_after(r))
            if r.status_code >= 400: raise LLMError(f"openai-compatible stream {r.status_code}")
            for d in _sse_lines(r):
                try: yield json.loads(d)["choices"][0]["delta"].get("content") or ""
                except Exception: pass

class Local(Provider):
    """Bundled small open-weight model run in-process (llama.cpp). Short structured roles only, unless QRA_LOCAL_WRITER=1."""
    name = "local"
    def available(self):
        if os.getenv("QRA_LOCAL", "1") == "0": return False
        import local_llm; return local_llm.status()["ready"]
    def chat(self, system, user, max_tokens=2000, temperature=0.2):
        import local_llm
        if os.getenv("QRA_LOCAL_WRITER") != "1" and not any(k in system for k in local_llm.ROLES_USING_LOCAL):
            raise LLMError("bundled model is reserved for short structured roles")
        try: return local_llm.complete(system, user, min(max_tokens, 700), 0.0 if any(k in system for k in local_llm.ROLES_USING_LOCAL) else temperature)
        except Exception as e: raise LLMError(f"local model: {str(e)[:160]}")

class Offline(Provider):
    """Deterministic grounded engine (offline.py): always available, never invents citations."""
    name = "offline"
    def available(self): return True
    def chat(self, system, user, max_tokens=2000, temperature=0.2):
        import offline; return offline.ENGINE.handle(system, user)

PROVIDERS = {"gemini": Gemini, "anthropic": Anthropic, "groq": Groq, "ollama": Ollama, "mlx": MLX, "openai": OpenAICompat, "local": Local, "offline": Offline, "mock": Mock}

# Chosen from bench/engines.json + bench/eval_cloud.json. Groq free tier = 8k tokens/min PER MODEL, so roles are spread across
# models (independent budgets) and Gemini is a separate pool; local models are the last resort.
QW, G120, G20, GF = "groq:qwen/qwen3.8-27b", "groq:openai/gpt-oss-120b", "groq:openai/gpt-oss-20b", "gemini:gemini-2.5-flash"
DEFAULTS = {  # role -> ordered failover chain
    "router":     [QW, GF, G20, "local:bundled", "ollama:qwen2.5:7b"],
    "planner":    [QW, GF, G20, "local:bundled", "ollama:qwen2.5:7b"],
    "researcher": [G20, GF, QW, "ollama:qwen2.5:7b"],
    "structured": [QW, GF, G20, "mlx:qc", "ollama:qwen2.5:7b"],
    "math":       [G120, GF, QW, "ollama:qwen2.5:7b", "ollama:qwen2.5:14b"],
    "writer":     [G120, GF, QW, "ollama:qwen2.5:7b", "ollama:qwen2.5:14b"],
    "verifier":   [GF, G20, QW, "ollama:gemma3:4b"],
}
# Product-level contract: each agent role has a primary responsibility and an
# intentional fallback order. The UI can expose this as orchestration metadata
# without leaking provider/model names to end users.
ROLE_CONTRACTS = {
    "router": {"label": "Task router", "kind": "classification", "open_source": True, "closed_source": True},
    "planner": {"label": "Experiment planner", "kind": "planning", "open_source": True, "closed_source": True},
    "researcher": {"label": "Literature researcher", "kind": "retrieval", "open_source": True, "closed_source": True},
    "structured": {"label": "Circuit/code generator", "kind": "structured_generation", "open_source": True, "closed_source": True},
    "math": {"label": "Math explainer", "kind": "derivation", "open_source": True, "closed_source": True},
    "writer": {"label": "Report writer", "kind": "synthesis", "open_source": True, "closed_source": True},
    "verifier": {"label": "Independent critic", "kind": "verification", "open_source": True, "closed_source": True},
}
FAST = [QW, GF, G20, "local:bundled", "mlx:qc", "ollama:qwen2.5:7b"]

def make(spec):
    n, m = spec.split(":", 1)
    return PROVIDERS[n](m)

def _default_chain(specs):
    specs = list(specs)
    om = os.getenv("QRA_OPENAI_MODEL", "").strip()
    if om and os.getenv("QRA_OPENAI_BASE_URL", "").strip():
        idx = next((i for i, x in enumerate(specs) if x.startswith(("local:", "ollama:", "mlx:"))), len(specs)); specs.insert(idx, "openai:" + om)
    model = os.getenv("ANTHROPIC_MODEL", "").strip()
    if model:
        index = next((i for i, s in enumerate(specs) if s.startswith(("ollama:", "mlx:"))), len(specs))
        specs.insert(index, "anthropic:" + model)
    return specs

def authorize_remote(provider, system, user, kw):
    remaining_timeout(1)
    import beta_security
    if not provider.remote or not beta_security.enabled(): return
    import db
    owner = OWNER.get()
    if not owner or db.provider_consent(owner) != "remote":
        raise LLMError("Hosted processing consent is no longer active")
    # UTF-8 byte count upper-bounds input tokens for typical tokenizers.
    estimate = len((system + user).encode("utf-8")) + int(kw.get("max_tokens", 800))
    if not db.reserve_remote(owner, estimate):
        raise LLMError("Hosted processing budget exhausted")


class Router:
    """role -> failover chain. `avoid` = family of the writer, so the verifier is a different model family when possible."""
    def __init__(self, overrides=None):
        self.chains = {}
        for role, d in DEFAULTS.items():
            specs = (overrides or {}).get(role) or [s.strip() for s in os.getenv(f"QRA_{role.upper()}", "").split(",") if s.strip()] or _default_chain(d)
            self.chains[role] = [make(s) for s in specs]
        self.fast_chain = [make(x) for x in ([s.strip() for s in os.getenv("QRA_FAST", "").split(",") if s.strip()] or _default_chain(FAST))]
        self.usage = {}; self.last_errors = []
    def chain(self, role, avoid=None, fast=False, need=0):
        now = time.time(); c = [p for p in (self.fast_chain if fast else self.chains[role])
                                if COOL.get(str(p), 0) <= now and p.available() and (REMOTE_CONSENT.get() or not p.remote)]
        # Local LLMs (Ollama, MLX, the bundled model) are OPT-IN: on CPU they take 25-100+ s per call, which is what stalled research runs against the 180 s deadline,
        # while the deterministic offline engine answers instantly with real citations. Set QRA_LOCAL_LLM=1 on a machine with a GPU/Apple-silicon to use them;
        # QRA_LOCAL_PLANNER=1 additionally lets the small bundled model plan when no hosted engine is available.
        if os.getenv("QRA_LOCAL_LLM") != "1":
            keep_bundled = os.getenv("QRA_LOCAL_PLANNER") == "1" and role in ("router", "planner")
            c = [p for p in c if getattr(p, "name", "") not in ("ollama", "mlx") and (getattr(p, "name", "") != "local" or keep_bundled)]
        def has_room(p):   # Groq reports remaining tokens/minute; the budget refills within ~60s
            b = BUDGET.get(str(p)); return b is None or now - b[1] > 60 or b[0] >= need
        c = [p for p in c if has_room(p)] + [p for p in c if not has_room(p)]
        if avoid: c = [p for p in c if p.family != avoid] + [p for p in c if p.family == avoid]
        fallback = Mock("mock") if os.getenv("QRA_OFFLINE_ENGINE", "1") == "0" else Offline("builtin")
        return c + ([fallback] if COOL.get(str(fallback), 0) <= now else [])
    CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "llm")
    def _ck(self, role, system, user, fast, kw):
        scope = ["v2", OWNER.get(), REMOTE_CONSENT.get(), role, system, user, fast, kw]
        owner_prefix = hashlib.sha256(str(OWNER.get()).encode()).hexdigest()
        return os.path.join(self.CACHE, owner_prefix + "-" + hashlib.sha256(json.dumps(scope, sort_keys=True, default=str).encode()).hexdigest())
    def stream(self, role, system, user, avoid=None, fast=False, **kw):
        """Yields (provider_or_None, text_chunk). Cached replies come back instantly as one chunk."""
        ck = self._ck(role, system, user, fast, kw); nocache = os.getenv("QRA_NOCACHE") or ("1" if __import__("beta_security").enabled() else "")
        if not nocache and os.path.exists(ck):
            with open(ck) as cache_file: out = cache_file.read()
            yield None, out
            return
        errs = []
        for p in self.chain(role, avoid, fast, need=(len(system) + len(user)) // 3 + kw.get('max_tokens', 800)):
            got = []
            try:
                authorize_remote(p, system, user, kw)
                for ch in p.stream(system, user, **kw):
                    remaining_timeout(1)
                    if ch: got.append(ch); yield p, ch
                out = "".join(got); self.usage[str(p)] = self.usage.get(str(p), 0) + 1; meter(system, user, out)
                if out and not nocache and p.name not in ("mock", "offline"):
                    os.makedirs(self.CACHE, exist_ok=True)
                    with open(ck, "w") as cache_file: cache_file.write(out)
                return
            except TimeoutError:
                raise
            except Exception as e:
                if isinstance(e, RateLimited): COOL[str(p)] = time.time() + min(e.retry_after, 45)
                errs.append(f"{p}: {e}"); self.last_errors = errs
                if got: raise LLMError("The provider interrupted the response. Please retry.") from e
        raise LLMError("; ".join(errs))
    def call(self, role, system, user, avoid=None, fast=False, **kw):
        ck = self._ck(role, system, user, fast, kw); nocache = os.getenv("QRA_NOCACHE") or ("1" if __import__("beta_security").enabled() else "")
        if not nocache and os.path.exists(ck):
            with open(ck) as cache_file: out = cache_file.read()
            return Mock("cache"), out
        errs = []
        for p in self.chain(role, avoid, fast, need=(len(system) + len(user)) // 3 + kw.get('max_tokens', 800)):
            try:
                authorize_remote(p, system, user, kw)
                out = p.chat(system, user, **kw); self.usage[str(p)] = self.usage.get(str(p), 0) + 1; meter(system, user, out)
                if out and not nocache and p.name not in ("mock", "offline"):
                    os.makedirs(self.CACHE, exist_ok=True)
                    with open(ck, "w") as cache_file: cache_file.write(out)
                return p, out
            except TimeoutError:
                raise
            except Exception as e:
                if isinstance(e, RateLimited): COOL[str(p)] = time.time() + min(e.retry_after, 45)
                errs.append(f"{p}: {e}"); self.last_errors = errs
        raise LLMError("; ".join(errs))
    def call_json(self, role, system, user, avoid=None, fast=False, validator=None, **kw):
        """Call a structured role and return a parsed object with one repair retry."""
        last = None
        for attempt in range(2):
            prompt = user if attempt == 0 else user + "\n\nReturn ONLY valid JSON. Do not use markdown fences or commentary."
            provider, raw = self.call(role, system, prompt, avoid=avoid, fast=fast, **kw)
            try:
                text = raw.strip()
                if text.startswith("```"): text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
                obj = json.loads(text)
                if validator and not validator(obj): raise ValueError("structured output failed validation")
                return provider, obj
            except Exception as exc:
                last = exc
        raise LLMError(f"{role} did not return valid JSON: {last}")
    def status(self):
        return {role: [dict(model=str(p), ok=(meta := self._health(p))["available"], **meta) for p in c]
                for role, c in self.chains.items()}
    @staticmethod
    def _health(p):
        configured = p.configured()
        # Cloud availability means credentials present, not verified service health.
        available = configured and p.available() and COOL.get(str(p), 0) <= time.time()
        return dict(family=p.family, configured=configured, available=available,
                    open_weight=p.name in ("groq", "ollama", "mlx", "local", "offline", "openai"), proprietary=p.closed,
                    availability_check="configuration" if p.name in ("gemini", "groq", "anthropic", "openai") else "local")
    def capability(self):
        """Which tier answers right now: 'hosted' (a key is set), 'local' (bundled model), or 'offline' (grounded built-in engine). No model names."""
        hosted = any(p.available() and p.remote for c in self.chains.values() for p in c)
        try:
            import local_llm; loc = local_llm.status()
        except Exception: loc = dict(ready=False)
        tier = "hosted" if hosted else "local" if loc.get("ready") else "offline"
        return dict(tier=tier, hosted=hosted, local_model=bool(loc.get("ready")), offline_engine=os.getenv("QRA_OFFLINE_ENGINE", "1") != "0")
    def orchestration(self):
        result = {}
        for role, chain in self.chains.items():
            providers = [self._health(p) for p in chain]
            contract = dict(ROLE_CONTRACTS.get(role, {}))
            # Retain legacy names for consumers, but derive them from usable providers.
            contract.update(open_source=any(p["available"] and p["open_weight"] for p in providers),
                            closed_source=any(p["available"] and p["proprietary"] for p in providers))
            result[role] = dict(contract=contract, providers=providers)
        return result

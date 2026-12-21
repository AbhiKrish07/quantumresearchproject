"""Download the pinned bundled model into models/ and verify its SHA-256. Run at image build time (see Dockerfile). Skips if present.
python scripts/fetch_model.py [--small]   (--small = 0.5B model, ~400 MB, faster and weaker)"""
import os, sys, hashlib, urllib.request, urllib.error, json
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); DEST = os.path.join(HERE, "models")
MODELS = {"base": ("Qwen/Qwen2.5-1.5B-Instruct-GGUF", "qwen2.5-1.5b-instruct-q4_k_m.gguf"), "small": ("Qwen/Qwen2.5-0.5B-Instruct-GGUF", "qwen2.5-0.5b-instruct-q4_k_m.gguf")}
def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
def main():
    repo, name = MODELS["small" if "--small" in sys.argv or os.getenv("QRA_MODEL_SIZE") == "small" else "base"]; os.makedirs(DEST, exist_ok=True); out = os.path.join(DEST, name); url = f"https://huggingface.co/{repo}/resolve/main/{name}"
    head = urllib.request.Request(url, method="HEAD"); want = None
    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k): return None
    try: urllib.request.build_opener(_NoRedirect).open(head, timeout=30)
    except urllib.error.HTTPError as e: want = (e.headers.get("x-linked-etag") or "").strip('"') or None   # the 302 from Hugging Face carries the file's SHA-256
    except Exception as e: print("could not read the published checksum:", e)
    if os.getenv("QRA_REQUIRE_CHECKSUM", "1") == "1" and not want: print("no published checksum: refusing to install an unverified model"); return 1
    print("expected sha256", (want or "")[:12])
    if os.path.exists(out) and (not want or sha256(out) == want): print("model already present:", out); return 0
    tmp = out + ".part"; print("downloading", url); urllib.request.urlretrieve(url, tmp)
    got = sha256(tmp)
    if want and got != want: os.remove(tmp); print("CHECKSUM MISMATCH", got, want); return 1
    os.replace(tmp, out); json.dump({"file": name, "sha256": got, "source": url}, open(os.path.join(DEST, "MODEL.json"), "w")); print("ok", out, got[:12]); return 0
if __name__ == "__main__": sys.exit(main())

"""python3 render.py probe t1 t2 ...  |  python3 render.py full out.mp4"""
import io, sys, os, subprocess, threading, functools, http.server, base64
from playwright.sync_api import sync_playwright
from PIL import Image
FILM = os.getenv("FILM", "film_long.html")
WD, HT = int(os.getenv("W", 1920)), int(os.getenv("H", 1080))
root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
class H(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=root)); threading.Thread(target=srv.serve_forever, daemon=True).start()
FPS = 30
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", args=["--use-angle=metal", "--ignore-gpu-blocklist", "--hide-scrollbars"])
    pg = b.new_page(viewport={"width": WD, "height": HT}); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    pg.goto(f"http://127.0.0.1:{srv.server_port}/video/launch/{FILM}")
    try: pg.wait_for_function("window.ready===true", timeout=60000)
    except Exception: sys.exit("not ready: %s" % errs)
    cdp = pg.context.new_cdp_session(pg)
    def grab(t):
        pg.evaluate("t=>window.seek(t)", t)
        return base64.b64decode(cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 94, "captureBeyondViewport": True, "clip": {"x": 0, "y": 0, "width": WD, "height": HT, "scale": 1}})["data"])
    if sys.argv[1] == "probe":
        os.makedirs("probe", exist_ok=True)
        for f in os.listdir("probe"): os.remove("probe/" + f)
        for i, t in enumerate(sys.argv[2:]): open(f"probe/{i:02d}.jpg", "wb").write(grab(float(t)))
    else:
        ff = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-i", "-", "-vf", "noise=alls=3:allf=t", "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", sys.argv[2]], stdin=subprocess.PIPE)
        dur = pg.evaluate("window.DUR")
        for i in range(int(dur * FPS)):
            t = i / FPS; n = pg.evaluate("t=>window.samples?window.samples(t):1", t)
            if n == 1: data = grab(t)
            else:
                acc = None
                for k in range(n):
                    im = Image.open(io.BytesIO(grab(t + (k / n) * .5 / FPS))).convert("RGB")
                    acc = im if acc is None else Image.blend(acc, im, 1 / (k + 1))
                buf = io.BytesIO(); acc.save(buf, "JPEG", quality=95); data = buf.getvalue()
            ff.stdin.write(data)
        ff.stdin.close(); ff.wait()
    if errs: print("page errors:", errs[:3])
    b.close()

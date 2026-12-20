"""Qubit Research showcase film, timed to the recorded voice-over. Renders 16:9 (1920x1080) and 9:16 (1080x1920).
python3 video/compose3.py 169|916|audio|both [seconds]
Screens are real recordings of the running app (video/cap_scenes.py -> clips/*.webm); text, dot, cards are drawn here."""
import sys, os, io, glob, math, numpy as np, av, wave
from PIL import Image, ImageDraw, ImageFont, ImageFilter
H = os.path.dirname(os.path.abspath(__file__)); CL = "/private/tmp/claude-501/s/186459126389/scratchpad/clips/"; FPS = 30; SR = 44100
VOICE = glob.glob("/Users/abhivalo360gmail.com/Downloads/ElevenLabs_2026-12-15*.mp3")[0]
BG = (245, 245, 242); INK = (14, 14, 16); MUT = (118, 118, 126); LIME = (205, 242, 79)
FB = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"; FR = "/System/Library/Fonts/Supplemental/Arial.ttf"; FS = "/System/Library/Fonts/Supplemental/Georgia Bold.ttf"
F = {}
def font(sz, bold=True, serif=False):
    k = (sz, bold, serif)
    if k not in F: F[k] = ImageFont.truetype(FS if serif else (FB if bold else FR), sz)
    return F[k]
cl = lambda x: max(0.0, min(1.0, x)); eo = lambda x: 1 - (1 - cl(x)) ** 3
eio = lambda x: (lambda x: 4 * x ** 3 if x < .5 else 1 - (-2 * x + 2) ** 3 / 2)(cl(x))
ss = lambda x: (lambda x: x * x * (3 - 2 * x))(cl(x))
def spring(x, k=9.0):   # closed-form step response, small overshoot
    x = max(0.0, x)
    return 1 - math.exp(-k * x) * (1 + k * x) if x < 5 else 1.0

# ------------------------------------------------------------------ timeline (seconds, from the transcript of the voice-over)
SUBS = [(0, "Quantum research is slow."), (2.4, "Papers pile up, simulators live in separate tools,"), (6.24, "and big claims go unchecked."),
 (9.2, "Meet Qubit Research,"), (11.04, "an agentic assistant built for quantum research."), (14.8, "Ask a question in plain language."),
 (17.24, "It plans the search, reads real papers,"), (20.2, "and writes an answer with citations you can click."), (23.76, "Every claim is tied to a source,"),
 (26.0, "so you can see where it came from."), (28.16, "Need to test an idea?"), (29.92, "Build a circuit by dragging gates,"),
 (32.2, "add noise, and inspect every state."), (35.16, "Or write real Qiskit and run it."), (38.16, "The app then tells you honestly"),
 (40.04, "whether quantum gives any advantage over a classical method."), (44.08, "Now the part we built for secure communication."),
 (47.28, "Type slash communicate,"), (49.2, "then describe any scenario in your own words."), (52.36, "A fibre link across a city, a hospital,"),
 (55.4, "a data centre, or a satellite in orbit."), (58.6, "The agent runs the physics and shows it in 3D."), (62.28, "Alice, Bob, and an eavesdropper on the line."),
 (65.84, "You can see where every photon is lost, and why."), (69.76, "Errors from noise and errors from an attack look similar,"),
 (73.32, "so the app separates them statistically"), (75.64, "and aborts the key when the error rate is too high."),
 (79.12, "Compare BB84, B92 and E91."), (83.56, "Check a quantum random number generator"), (85.72, "with standard randomness tests,"),
 (87.56, "and route keys across a network of trusted nodes."), (91.36, "When the key survives, it encrypts a real message."),
 (95.08, "Bob decrypts it with his own key"), (97.28, "and a tampered message is rejected."), (100.0, "Nothing is a black box."),
 (102.08, "Every run is saved with its settings,"), (104.56, "random seed, and checksums."), (106.92, "Review checks the claims."),
 (108.8, "The library keeps your work"), (110.44, "and reports package the raw data and figures"), (113.64, "so anyone can reproduce the result."),
 (116.32, "A built-in benchmark keeps the assistant honest,"), (119.2, "and a small companion summarises each result in a sentence.")]
# name, start, end, kind, clip, headlines [(u, text)], camera keys [(u, cx, cy, zoom)] (clip px), time map [(u, clip seconds)], chapter
SC = [
 ("hook", 0, 9.2, "hook", None, [], [], [], ""),
 ("conv", 9.2, 28.16, "clip", "conv", [(0, "Meet Qubit Research."), (5.6, "Ask in plain language."), (14.4, "Every claim, a source.")],
  [(0, 750, 420, 1.0), (4.6, 885, 390, 1.55), (10.6, 885, 390, 1.55), (12.6, 1150, 330, 1.25), (14.6, 1060, 640, 1.55), (18.96, 1060, 640, 1.6)],
  [(0, .2), (4.8, .9), (10.3, 6.2), (12.5, 10), (14, 15), (15.5, 22), (17, 25.2), (18.96, 26.5)], "Research"),
 ("sim", 28.16, 38.16, "clip", "sim", [(0, "Build. Add noise. Inspect.")],
  [(0, 700, 400, 1.0), (1.5, 420, 280, 1.7), (5, 420, 280, 1.7), (6, 750, 520, 1.45), (9.9, 750, 420, 1.2)], [(0, 1.2), (10, 14.5)], "Simulator"),
 ("adv", 38.16, 44.08, "clip", "adv", [(0, "Does quantum even help?")],
  [(0, 880, 420, 1.0), (.8, 1000, 330, 1.5), (5.9, 1050, 300, 1.55)], [(0, 1.5), (1.8, 4.0), (5.92, 7.2)], "Advantage"),
 ("comm1", 44.08, 69.76, "clip", "comm1", [(0, "Describe any scenario."), (14.5, "Watch it in 3D.")],
  [(0, 750, 425, 1.0), (2.0, 885, 390, 1.7), (8.2, 885, 390, 1.7), (9.2, 750, 425, 1.1), (13.5, 1060, 480, 1.1), (15, 1060, 470, 1.6), (25.7, 1060, 470, 1.55)],
  [(0, .3), (2.9, .9), (5.2, 3.1), (5.6, 5.0), (8.0, 7.6), (8.3, 10.5), (14, 15.8), (25.68, 24.5)], "Communication simulator"),
 ("comm2", 69.76, 79.12, "clip", "comm2", [(0, "Noise or Eve? Measured.")],
  [(0, 1080, 430, 1.45), (9.4, 1080, 470, 1.55)], [(0, 7.8), (4.4, 12.4), (4.5, 13.0), (9.36, 17.5)], "Charts and explanation"),
 ("comm3", 79.12, 91.36, "clip", "comm3", [(0, "BB84 · B92 · E91"), (4.5, "QRNG, tested."), (8.5, "Trusted-node network.")],
  [(0, 735, 430, 1.3), (12.2, 735, 430, 1.45)],
  [(0, 4.4), (1.3, 6), (1.4, 11), (2.8, 12.8), (2.9, 17.5), (4.4, 19.5), (4.5, 24.3), (8.4, 27.6), (8.5, 30.2), (12.24, 33.6)], "Protocols"),
 ("comm4", 91.36, 100.0, "clip", "comm4", [(0, "The key encrypts a message.")],
  [(0, 735, 425, 1.1), (4, 700, 500, 1.5), (8.6, 700, 480, 1.6)], [(0, 6.5), (4.0, 9.5), (8.64, 14)], "Secure message"),
 ("evid", 100.0, 106.92, "clip", "comm2", [(0, "Every run, on the record.")],
  [(0, 1080, 430, 1.6), (6.9, 1080, 470, 1.6)], [(0, 18.2), (6.9, 22.0)], "Evidence"),
 ("rev", 106.92, 110.44, "clip", "rev", [(0, "Review checks claims.")],
  [(0, 700, 400, 1.0), (1.2, 700, 330, 1.35), (3.5, 750, 560, 1.4)], [(0, 2), (3.5, 6)], "Review"),
 ("lib", 110.44, 116.32, "clip", "libacct", [(0, "Library and reports.")],
  [(0, 700, 400, 1.0), (.8, 600, 340, 1.35), (5.9, 700, 330, 1.3)], [(0, 1), (5.88, 8.5)], "Library and reports"),
 ("bench", 116.32, 119.2, "bench", None, [(0, "Measured, not claimed.")], [], [], "Benchmark"),
 ("pet", 119.2, 123.56, "clip", "comm5", [(0, "A companion summarises.")],
  [(0, 1100, 440, 1.3), (4.4, 1100, 440, 1.4)], [(0, 5), (4.36, 11.5)], "Companion"),
 ("assure", 123.56, 129.96, "assure", None, [], [], [], ""),
 ("end", 129.96, 136.8, "end", None, [], [], [], "")]
TOTAL = SC[-1][2]
DOT = {"169": (960, 330), "916": (540, 560)}

class Clip:
    def __init__(s, name):
        s.name = name; s.c = av.open(CL + name + ".webm"); s.it = s.c.decode(video=0); s.cur = next(s.it); s.nxt = next(s.it, None); s.last = -1
    def at(s, t):
        if t < s.last - .001: s.__init__(s.name)
        s.last = t
        while s.nxt is not None and s.nxt.time <= t: s.cur = s.nxt; s.nxt = next(s.it, None)
        a = s.cur.to_image()
        if s.nxt is not None and s.nxt.time - s.cur.time < .25:
            fr = cl((t - s.cur.time) / (s.nxt.time - s.cur.time))
            if .04 < fr: a = Image.blend(a, s.nxt.to_image(), fr)
        return a.convert("RGB").resize((1500, 850))
CLIPS = {}
def clip_img(name, t):
    if name not in CLIPS: CLIPS[name] = Clip(name)
    return CLIPS[name].at(t)
def tmap(m, u):
    if u <= m[0][0]: return m[0][1]
    for a, b in zip(m, m[1:]):
        if u <= b[0]: return a[1] + (b[1] - a[1]) * (u - a[0]) / max(1e-6, b[0] - a[0])
    return m[-1][1]
def cam_at(keys, u):
    if not keys: return 750, 425, 1.0
    if u <= keys[0][0]: return keys[0][1:]
    for a, b in zip(keys, keys[1:]):
        if u <= b[0]:
            e = ss((u - a[0]) / max(.001, b[0] - a[0])); z = math.exp(math.log(a[3]) * (1 - e) + math.log(b[3]) * e)
            return a[1] + (b[1] - a[1]) * e, a[2] + (b[2] - a[2]) * e, z
    return keys[-1][1:]
def mask(w, h, r): m = Image.new("L", (w, h), 0); ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), r, fill=255); return m
def shadow(w, h, r, pad=50):
    s = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0)); ImageDraw.Draw(s).rounded_rectangle((pad, pad + 20, pad + w, pad + h + 20), r, fill=(0, 0, 0, 34)); return s.filter(ImageFilter.GaussianBlur(24))
def wrap(txt, f, maxw):
    ws, lines, cur = txt.split(), [], ""
    for w in ws:
        t = (cur + " " + w).strip()
        if f.getlength(t) <= maxw or not cur: cur = t
        else: lines.append(cur); cur = w
    return lines + [cur]
def rise(im, x, y, text, sz, col, p, bold=True, serif=False, anchor="l", delay=.07, dur=.5):
    """words rise from behind a mask line"""
    f = font(sz, bold, serif); d = ImageDraw.Draw(im); tw = d.textlength(text, font=f); x0 = x - tw / 2 if anchor == "c" else x
    band = Image.new("RGBA", (int(tw) + 40, int(sz * 1.35)), (0, 0, 0, 0)); bd = ImageDraw.Draw(band); xx = 0
    for i, w in enumerate(text.split(" ")):
        pp = eo((p - i * delay) / dur); bd.text((xx, 4 + (1 - pp) * sz * 1.3), w, font=f, fill=col + (255,)); xx += bd.textlength(w + " ", font=f)
    im.paste(band, (int(x0), int(y)), band)

# ------------------------------------------------------------------ scene renderers
def dims(fmt): return (1920, 1080) if fmt == "169" else (1080, 1920)
def sub_at(t):
    cs = [s for s in SUBS if s[0] <= t]; return cs[-1] if cs else None
def clip_scene(sc, t, fmt):
    name, a, b, kind, src, heads, keys, tm, chap = sc; u = max(0, t - a); W, Hh = dims(fmt)
    img = clip_img(src, tmap(tm, u)); cx, cy, z = cam_at(keys, u); z *= 1 + .02 * cl(u / max(1, b - a))
    im = Image.new("RGB", (W, Hh), BG); d = ImageDraw.Draw(im)
    if fmt == "169":
        WIN = (210, 170, 1500, 850); im.paste(shadow(1500, 850, 22), (WIN[0] - 50, WIN[1] - 50), shadow(1500, 850, 22)) if False else None
        sh = shadow(1500, 850, 22); im.paste(sh, (WIN[0] - 50, WIN[1] - 50), sh); im.paste(img, (WIN[0], WIN[1]), mask(1500, 850, 22))
        fx, fy = WIN[0] + cx, WIN[1] + cy
        if z > 1.001:
            px = (z * fx - 960) / (z - 1); py = (z * fy - 560) / (z - 1)
            im = im.transform((1920, 1080), Image.AFFINE, (1 / z, 0, px - px / z, 0, 1 / z, py - py / z), resample=Image.BICUBIC, fillcolor=BG)
        d = ImageDraw.Draw(im); d.rectangle((0, 0, 1920, 128), fill=BG); d.rectangle((0, 1022, 1920, 1080), fill=BG)
        if heads:
            cur = [h for h in heads if h[0] <= u][-1]; rise(im, 210, 28, cur[1], 60, INK, u - cur[0])
        if chap:
            tw = d.textlength(chap, font=font(24, False)); p = eo(u / .6); y0 = 46 - (1 - p) * 40
            d.rounded_rectangle((1710 - tw - 44, y0, 1710, y0 + 46), 23, fill=(236, 236, 232)); d.text((1710 - tw - 22, y0 + 8), chap, font=font(24, False), fill=MUT)
        s0 = sub_at(t)
        if s0 and t >= 9.2:
            p = eo((t - s0[0]) / .4); tw = d.textlength(s0[1], font=font(30, False)); col = tuple(int(BG[i] + (INK[i] - BG[i]) * p) for i in range(3))
            d.text((960 - tw / 2, 1034 + (1 - p) * 20), s0[1], font=font(30, False), fill=col)
    else:
        zp = 1 + (z - 1) * .6; vw = 750 / zp; vh = vw * 1.12; cxx = min(max(cx - 60, vw / 2), 1500 - vw / 2); cyy = min(max(cy, vh / 2), 850 - vh / 2)
        view = img.transform((1000, 1120), Image.EXTENT, (cxx - vw / 2, cyy - vh / 2, cxx + vw / 2, cyy + vh / 2), resample=Image.BICUBIC)
        sh = shadow(1000, 1120, 30); im.paste(sh, (40 - 50, 370 - 50), sh); im.paste(view, (40, 370), mask(1000, 1120, 30))
        if heads:
            cur = [h for h in heads if h[0] <= u][-1]; yy = 150
            for ln in wrap(cur[1], font(84), 960): rise(im, 60, yy, ln, 84, INK, u - cur[0]); yy += 96
        if chap:
            tw = d.textlength(chap, font=font(30, False)); p = eo(u / .6); y0 = 62 - (1 - p) * 40
            d.rounded_rectangle((60, y0, 60 + tw + 44, y0 + 54), 27, fill=(236, 236, 232)); d.text((82, y0 + 10), chap, font=font(30, False), fill=MUT)
        s0 = sub_at(t)
        if s0 and t >= 9.2:
            p = eo((t - s0[0]) / .4); col = tuple(int(BG[i] + (INK[i] - BG[i]) * p) for i in range(3)); yy = 1590 + (1 - p) * 18
            for ln in wrap(s0[1], font(46, False), 940): tw = d.textlength(ln, font=font(46, False)); d.text((540 - tw / 2, yy), ln, font=font(46, False), fill=col); yy += 58
    d.rectangle((0, Hh - 6, W * cl(t / TOTAL), Hh), fill=INK)
    return im
def hook_scene(sc, t, fmt):
    u = t - sc[1]; W, Hh = dims(fmt); im = Image.new("RGB", (W, Hh), BG); d = ImageDraw.Draw(im); L = fmt == "169"
    big = 124 if L else 104; sm = 62 if L else 64; x = 150 if L else 70; y = 250 if L else 440
    lines = ["Quantum research", "is slow."]
    for i, ln in enumerate(lines): rise(im, x, y + i * (big + 8), ln, big, INK, u - .15 - i * .35, dur=.7)
    items = [(2.5, "Papers pile up."), (4.4, "Tools don't talk."), (6.4, "Claims go unchecked.")]
    for i, (t0, txt) in enumerate(items): rise(im, x, y + 2 * (big + 8) + 40 + i * (sm + 26), txt, sm, MUT if i < 2 or u < 8 else INK, u - t0, dur=.5)
    # the dot: drops in, then sits next to the headline; later it grows to flood into the next scene
    dx, dy = (x - 70, y + big + 60) if L else (x + 3, y - 90)
    p = spring((u - .05) / 1.0); r = 22 * p if L else 24 * p; oy = (1 - p) * -260
    d.ellipse((dx - r, dy + oy - r, dx + r, dy + oy + r), fill=LIME)
    d.rectangle((0, Hh - 6, W * cl(t / TOTAL), Hh), fill=INK)
    return im
def bench_scene(sc, t, fmt):
    u = t - sc[1]; W, Hh = dims(fmt); im = Image.new("RGB", (W, Hh), BG); d = ImageDraw.Draw(im); L = fmt == "169"
    rise(im, 210 if L else 60, 28 if L else 150, "Measured, not claimed.", 60 if L else 84, INK, u)
    cards = [("Correctness benchmark", "Pass", "current simulator, offline"), ("Checks", "4", "theory · transpilation · noisy shots · QML gradient"), ("Earlier build", "Fail", "same benchmark, same seed 20261215")]
    cw, ch = (500, 420) if L else (900, 300)
    for i, (lab, big, note) in enumerate(cards):
        p = spring((u - .15 - i * .18) / 1.0, 8); x0 = 210 + i * 530 if L else 90; y0 = 300 + (1 - p) * 120 if L else 380 + i * 340 + (1 - p) * 90
        card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0)); cd = ImageDraw.Draw(card); cd.rounded_rectangle((0, 0, cw - 1, ch - 1), 28, fill=(255, 255, 255, 255))
        cd.text((36, 34), lab, font=font(28 if L else 30, False), fill=MUT)
        cd.text((36, 100 if L else 80), big, font=font(150 if L else 120), fill=INK if big != "Fail" else (214, 69, 69))
        yy = 290 if L else 220
        for ln in wrap(note, font(26, False), cw - 72): cd.text((36, yy), ln, font=font(26, False), fill=MUT); yy += 34
        sh = shadow(cw, ch, 28, 30); im.paste(sh, (x0 - 30, int(y0) - 30), sh); im.paste(card, (x0, int(y0)), card)
    d.rectangle((0, Hh - 6, W * cl(t / TOTAL), Hh), fill=INK)
    s0 = sub_at(t)
    if s0:
        if L: tw = d.textlength(s0[1], font=font(30, False)); d.text((960 - tw / 2, 1034), s0[1], font=font(30, False), fill=INK)
        else:
            yy = 1590
            for ln in wrap(s0[1], font(46, False), 940): tw = d.textlength(ln, font=font(46, False)); d.text((540 - tw / 2, yy), ln, font=font(46, False), fill=INK); yy += 58
    return im
def assure_scene(sc, t, fmt):
    u = t - sc[1]; W, Hh = dims(fmt); im = Image.new("RGB", (W, Hh), INK); L = fmt == "169"
    x = 160 if L else 80; y = 330 if L else 600; big = 110 if L else 104
    d = ImageDraw.Draw(im); d.ellipse((x, y - 100, x + 40, y - 60), fill=LIME)
    for i, ln in enumerate(["This is a", "simulation."]): rise(im, x, y + i * (big + 6), ln, big, (255, 255, 255), u - .1 - i * .3, dur=.6)
    rows = [(2.2, "Single-photon source, no photon-number-splitting attack."), (3.6, "Error correction, privacy amplification, finite-key bound."), (5.0, "Not a full composable security proof.")]
    for i, (t0, txt) in enumerate(rows):
        for j, ln in enumerate(wrap(txt, font(38 if L else 44, False), (1500 if L else 920))): rise(im, x, y + 2 * (big + 6) + 70 + i * (110 if not L else 70) + j * 52, ln, 38 if L else 44, (170, 170, 178), u - t0, bold=False, dur=.5)
    return im
def end_scene(sc, t, fmt):
    u = t - sc[1]; W, Hh = dims(fmt); im = Image.new("RGB", (W, Hh), BG); d = ImageDraw.Draw(im); L = fmt == "169"
    cx, cy = W // 2, (Hh // 2 - 40 if L else Hh // 2 - 120); fs = 170 if L else 100
    f = font(fs, True, True); tw = d.textlength("Qubit Research", font=f); x0 = cx - tw / 2 + 0
    p = spring(u / .9, 8); r = (34 if L else 28) * (0.4 + .6 * p)
    slide = eio((u - .5) / .9)            # the dot is the mark; the wordmark wipes out from behind it
    dotx = x0 - (60 if L else 44) * slide - 0 if False else cx - (tw / 2 + (62 if L else 48)) * slide
    reveal = eio((u - .5) / 1.0)
    word = Image.new("RGBA", (int(tw) + 20, int(fs * 1.3)), (0, 0, 0, 0)); ImageDraw.Draw(word).text((0, 0), "Qubit Research", font=f, fill=INK + (255,))
    wm = Image.new("L", word.size, 0); ImageDraw.Draw(wm).rectangle((0, 0, int(word.size[0] * reveal), word.size[1]), fill=255); word.putalpha(Image.composite(word.split()[3], Image.new("L", word.size, 0), wm))
    im.paste(word, (int(x0 + (30 if L else 20)), int(cy - fs * .62)), word)
    d.ellipse((dotx - r, cy - r, dotx + r, cy + r), fill=LIME)
    rise(im, cx, cy + fs * .75, "Ask. Simulate. Prove it.", 54 if L else 58, MUT, u - 1.5, bold=False, anchor="c")
    return im

def scene_frame(sc, t, fmt):
    k = sc[3]
    return {"clip": clip_scene, "hook": hook_scene, "bench": bench_scene, "assure": assure_scene, "end": end_scene}[k](sc, t, fmt)
def transition(A, B, kind, e, fmt):
    W, Hh = dims(fmt); out = Image.new("RGB", (W, Hh), BG)
    if kind == "push_left": out.paste(A, (int(-W * e), 0)); out.paste(B, (int(W * (1 - e)), 0))
    elif kind == "push_up": out.paste(A, (0, int(-Hh * e))); out.paste(B, (0, int(Hh * (1 - e))))
    elif kind == "cover_up": out.paste(A, (0, 0)); out.paste(B, (0, int(Hh * (1 - e))))
    else: out.paste(A, (0, 0)); out.paste(B, (int(-W * (1 - e)), 0))
    return out
def iris(A, B, e, fmt):
    """lime dot floods the frame (about 0.5 s) and the next scene is carried inside the circle"""
    W, Hh = dims(fmt); cx, cy = DOT[fmt]; R = math.hypot(max(cx, W - cx), max(cy, Hh - cy)) * 1.02; r = 24 + R * e
    m = Image.new("L", (W, Hh), 0); ImageDraw.Draw(m).ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
    lime = Image.new("RGB", (W, Hh), LIME); out = A.copy(); out.paste(lime, (0, 0), m)
    if e > .55:
        m2 = Image.new("L", (W, Hh), 0); r2 = R * eio((e - .55) / .45) * 1.0; ImageDraw.Draw(m2).ellipse((cx - r2, cy - r2, cx + r2, cy + r2), fill=255); out.paste(B, (0, 0), m2)
    return out
TRANS = ["push_left", "cover_up", "push_up", "cover_right"]
def render(fmt, limit=None, start=0):
    W, Hh = dims(fmt); n = int((limit or TOTAL) * FPS); n0 = int(start * FPS); out = av.open(H + f"/showcase_{fmt}_silent.mp4", "w"); st = out.add_stream("libx264", rate=FPS)
    st.width, st.height, st.pix_fmt = W, Hh, "yuv420p"; st.options = {"crf": "17", "preset": "medium"}
    for f in range(n0, n):
        t = f / FPS; i = next((k for k, s in enumerate(SC) if s[1] <= t < s[2]), len(SC) - 1); cur = SC[i]; nxt = SC[i + 1] if i + 1 < len(SC) else None; prv = SC[i - 1] if i else None
        TW = .4; im = None
        if nxt and t > cur[2] - TW:
            e = eio((t - (cur[2] - TW)) / (2 * TW)); im = iris(scene_frame(cur, t, fmt), scene_frame(nxt, t, fmt), e, fmt) if cur[0] == "hook" else transition(scene_frame(cur, t, fmt), scene_frame(nxt, t, fmt), TRANS[i % 4], e, fmt)
        elif prv and t < cur[1] + TW:
            e = eio((t - (cur[1] - TW)) / (2 * TW)); im = iris(scene_frame(prv, t, fmt), scene_frame(cur, t, fmt), e, fmt) if prv[0] == "hook" else transition(scene_frame(prv, t, fmt), scene_frame(cur, t, fmt), TRANS[(i - 1) % 4], e, fmt)
        else: im = scene_frame(cur, t, fmt)
        for pk in st.encode(av.VideoFrame.from_image(im)): out.mux(pk)
        if f % 150 == 0: print(fmt, "frame", f, "/", n, flush=True)
    for pk in st.encode(): out.mux(pk)
    out.close()
def audio():
    dur = TOTAL; nn = int(dur * SR); y = np.zeros(nn); rs = np.random.RandomState(5)
    def add(at, s, g=1.0):
        i = int(at * SR)
        if 0 <= i < nn: e = min(nn, i + len(s)); y[i:e] += s[: e - i] * g
    def mix(a, b2): m = np.zeros(max(len(a), len(b2))); m[:len(a)] += a; m[:len(b2)] += b2; return m
    def tone(fq, d, dec=8, sh=0): x = np.arange(int(d * SR)) / SR; return np.sin(2 * np.pi * fq * x + sh) * np.exp(-dec * x)
    def noise(d, dec=6, lp=.2): x = rs.randn(int(d * SR)); k = max(1, int(1 / lp)); x = np.convolve(x, np.ones(k) / k, "same"); return x * np.exp(-dec * np.arange(len(x)) / SR)
    click = lambda f=1800: mix(tone(f, .03, 120), noise(.02, 200, .5) * .5)
    pop = lambda f=620: mix(tone(f, .12, 30), tone(f * 2, .08, 40) * .4)
    chime = lambda f=880: mix(mix(tone(f, .6, 6), tone(f * 1.5, .6, 7) * .6), tone(f * 2, .5, 8) * .3)
    swoosh = lambda d=.6, lp=.04: noise(d, 2.2, lp) * np.sin(np.linspace(0, np.pi, int(d * SR))) ** 1.5 * 1.3
    thump = lambda f=55: mix(tone(f, .35, 9) * 1.4, tone(f * 2, .15, 25))
    for k, s in enumerate(SC[1:]): add(s[1] - .4, swoosh(.6, [.04, .06, .03, .08][k % 4]), .3); add(s[1] - .05, thump(48 + 4 * (k % 5)), .45)
    typ = lambda t0, n, gap, f=1800: [add(t0 + i * gap, click(f + 120 * (i % 4)), .2) for i in range(n)]
    typ(14.0, 46, .12); add(19.6, pop(), .45)                                      # conv: question typed + sent
    for t0, f in ((29.6, 520), (31.2, 700), (32.9, 880), (34.4, 620)): add(t0, pop(f), .35)   # gates
    typ(38.7, 14, .07, 2100); add(40.2, chime(660), .3)                              # /advantage
    typ(47.0, 12, .15, 1500); add(49.3, pop(500), .45); typ(49.8, 49, .05, 1650); add(52.5, pop(760), .5)   # /communicate flow
    add(63.0, tone(310, .5, 7) * .6, .3); add(66.5, click(900), .3)                  # Eve blip, loss tick
    add(69.9, click(1300), .3); add(74.3, click(1200), .3); add(78.6, tone(220, .6, 4) * .8, .25)  # chart tabs, abort limit
    for t0, f in ((80.5, 560), (82.0, 660), (83.7, 760), (87.7, 860)): add(t0, pop(f), .3)
    add(91.7, click(1000), .3); add(96.0, chime(1040), .38); add(98.6, thump(90), .35)   # key ok, decrypt, tamper rejected
    add(100.4, click(1400), .3); add(107.1, pop(700), .3); add(110.6, click(1100), .3)
    add(117.0, thump(70), .5); add(117.05, chime(520), .25)                           # benchmark stamp
    add(119.6, pop(940), .35); add(121.6, chime(1180), .3)                           # companion
    for t0 in (125.8, 127.4, 128.9): add(t0, click(1000 + int(t0) * 3), .3)
    add(130.4, mix(chime(1320), chime(1980)), .35); add(131.5, thump(52), .5)
    prog = [(220, 261.6, 329.6), (174.6, 220, 261.6), (261.6, 329.6, 392), (196, 246.9, 293.7)]
    for bar in range(int(dur / 2) + 1):
        ch = prog[bar % 4]
        for q in range(4):
            tt = bar * 2 + q * .5
            if q % 2 == 0: add(tt, tone(62, .16, 28), .14)
            add(tt + .25, noise(.04, 90, .35), .03); add(tt, tone(ch[q % 3] * 2, .5, 5), .026); add(tt + .25, tone(ch[(q + 1) % 3] * 2, .35, 7), .018)
        add(bar * 2, tone(ch[0] / 2, 1.9, 1.2), .03)
    c = av.open(VOICE); v = np.concatenate([fr.to_ndarray().reshape(-1) for fr in c.decode(audio=0)]).astype(float)
    if abs(v).max() > 2: v /= 32768
    v = v / abs(v).max() * .9; duck = np.ones(nn); duck[: len(v) + SR // 2] = .55; y = y * duck; y[: len(v)] += v[:nn]
    y = np.tanh(y * 1.15) * .92; w = wave.open(H + "/showcase_audio.wav", "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((y * 32767).astype("<i2").tobytes()); w.close()
def mux(fmt, name):
    v = av.open(H + f"/showcase_{fmt}_silent.mp4"); a = av.open(H + "/showcase_audio.wav"); o = av.open(H + "/" + name, "w")
    vs = o.add_stream_from_template(v.streams.video[0]); as_ = o.add_stream("aac", rate=SR); as_.layout = "mono"
    for pk in v.demux(v.streams.video[0]):
        if pk.dts is None: continue
        pk.stream = vs; o.mux(pk)
    for fr in a.decode(a.streams.audio[0]):
        for pk in as_.encode(fr): o.mux(pk)
    for pk in as_.encode(): o.mux(pk)
    o.close()
if __name__ == "__main__":
    what = sys.argv[1]; lim = float(sys.argv[2]) if len(sys.argv) > 2 else None
    if what == "audio": audio(); print("audio ok")
    elif what == "still":                      # python3 compose3.py still 169 t1,t2,...
        fmt = sys.argv[2]; ts = [float(x) for x in sys.argv[3].split(",")]
        for t in ts:
            i = next((k for k, s in enumerate(SC) if s[1] <= t < s[2]), len(SC) - 1); scene_frame(SC[i], t, fmt).save(f"/private/tmp/claude-501/s/186459126389/scratchpad/showcase/still_{fmt}_{int(t*10)}.png")
    else:
        for fmt in (["169", "916"] if what == "both" else [what]):
            render(fmt, lim); mux(fmt, f"qubit_showcase_{'16x9' if fmt == '169' else '9x16'}.mp4"); print("done", fmt)

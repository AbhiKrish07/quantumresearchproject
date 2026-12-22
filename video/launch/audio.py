"""Original score and effects, synthesised. Times match film.html."""
import numpy as np, wave
SR = 48000; DUR = 20.0; mix = np.zeros((int(SR*DUR), 2)); rng = np.random.default_rng(3)
def add(t, s, g=1.0, pan=0.0):
    i = int(t*SR); n = min(len(s), len(mix)-i)
    if n > 0: mix[i:i+n, 0] += s[:n]*g*(1-pan); mix[i:i+n, 1] += s[:n]*g*(1+pan)
def tt(d): return np.arange(int(d*SR))/SR
def tone(f, d, a=.005, k=6.0):
    t = tt(d); return np.sin(2*np.pi*f*t)*np.minimum(1, t/a)*np.exp(-k*t)
def pad(f, d):
    t = tt(d); s = sum(np.sin(2*np.pi*f*m*t + p)/m for m, p in ((1, 0), (1.004, 1), (2, 2)))
    return s*np.minimum(1, t/.6)*np.minimum(1, (d-t)/.6)
def noise(d, lo, hi):
    x = rng.standard_normal(int(d*SR)); f = np.fft.rfft(x); q = np.fft.rfftfreq(len(x), 1/SR); f[(q < lo) | (q > hi)] = 0
    y = np.fft.irfft(f, len(x)); return y/np.abs(y).max()
def whoosh(d=.55): 
    t = tt(d); return noise(d, 300, 5000)*np.sin(np.pi*t/d)**3
def kick(): 
    t = tt(.3); return np.sin(2*np.pi*(45*t + 40*(1-np.exp(-t*30))/30*2.2))*np.exp(-t*13)
def click(): return noise(.02, 2500, 9000)*np.exp(-tt(.02)*220)
def pop(f=520):
    t = tt(.12); return np.sin(2*np.pi*(f*t + f*2*t*t))*np.exp(-t*30)
# 120 BPM, one chord per two bars
for i, ch in enumerate([(220, 277.2, 329.6), (185, 220, 277.2), (146.8, 220, 293.7), (164.8, 246.9, 329.6), (220, 277.2, 329.6)]):
    for f in ch: add(i*4, pad(f/1, 4.4), .022)
for i in range(40):
    t = i*.5
    if 1.5 <= t < 4.5 or 6 <= t < 14.9: add(t, kick(), .28)
    if 6 <= t < 14.9: add(t+.25, noise(.05, 6000, 12000)*np.exp(-tt(.05)*90), .045, .3)
    if 1.5 <= t < 14.9: add(t+.25, tone([440, 554.4, 659.3, 554.4][i % 4], .35, k=11), .06, -.25)
for i, at in enumerate((1.55, 1.8, 2.05, 2.3, 2.55, 2.8, 3.05)): add(at, pop(380+i*55), .2, (-1)**i*.4)
add(3.95, whoosh(.9), .32); add(4.75, tone(880, 1.4, k=2.6), .14); add(4.75, tone(1318.5, 1.4, k=3), .08); add(4.75, kick(), .4)
add(5.8, whoosh(), .2)
for i in range(10): add(6.1+i*.05, click(), .12, (i-5)/8)
add(6.65, pop(300), .25); add(7.2, click(), .5)
for a, n, cps in ((7.15, 30, 26), (8.1, 24, 40), (9.0, 23, 44)):
    for i in range(0, n, 2): add(a+i/cps, click(), .14)
add(9.6, whoosh(.45), .22); add(9.9, tone(987.8, .9, k=5), .16); add(10.02, tone(1318.5, 1.0, k=4), .14)
for at in (10.75, 12.45, 13.65): add(at, whoosh(.45), .24)
add(11.0, kick(), .5)
for a, n in ((15.1, 9), (15.6, 9), (16.1, 7), (16.9, 16)):
    for i in range(n): add(a+i/30, click(), .2)
add(17.55, whoosh(.5), .2); add(17.9, kick(), .55)
for f in (220, 329.6, 554.4, 880): add(17.9, tone(f, 2.1, a=.02, k=1.5), .085)
mix[-int(SR*.4):] *= np.linspace(1, 0, int(SR*.4))[:, None]
mix = np.tanh(mix/np.abs(mix).max()*1.2)*.85
with wave.open("audio.wav", "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes((mix*32767).astype("<i2").tobytes())

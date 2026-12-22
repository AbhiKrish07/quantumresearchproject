"""Original score and effects, synthesised. Times match film.html."""
import numpy as np, wave
SR = 48000; DUR = 46.0; mix = np.zeros((int(SR*DUR), 2)); rng = np.random.default_rng(3)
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
# 120 BPM bed, ducked under the voice later
for i, ch in enumerate([(220, 277.2, 329.6), (185, 220, 277.2), (146.8, 220, 293.7), (164.8, 246.9, 329.6)]*3):
    if i*4 < DUR:
        for f in ch: add(i*4, pad(f, 4.4), .02)
for i in range(int(DUR*2)):
    t = i*.5
    if 3.5 <= t < 8 or 10.5 <= t < 37: add(t, kick(), .22)
    if 10.5 <= t < 37: add(t+.25, noise(.05, 6000, 12000)*np.exp(-tt(.05)*90), .035, .3)
    if 3.5 <= t < 41: add(t+.25, tone([440, 554.4, 659.3, 554.4][i % 4], .35, k=11), .04, -.25)
for i, at in enumerate((3.55, 3.95, 4.3, 4.75, 5.15, 5.55, 5.9, 6.2, 6.5, 6.8)): add(at, pop(340+i*48), .16, (-1)**i*.4)
add(7.8, whoosh(.9), .3); add(8.6, tone(880, 1.4, k=2.6), .1); add(9.05, tone(1318.5, 1.4, k=3), .07); add(8.6, kick(), .35)
for at in (10.05, 16.15, 18.85, 22.2, 23.55, 24.25, 26.1, 31.85, 36.9, 41.5): add(at, whoosh(.5), .2)
for i in range(10): add(10.3+i*.055, click(), .1, (i-5)/8)
for a, n, cps in ((10.75, 36, 42), (11.8, 17, 34), (16.35, 30, 36)):
    for i in range(0, n, 2): add(a+i/cps, click(), .1)
for i in range(52): add(22.45+i*.035, click(), .09, .2*np.sin(i))
for i, at in enumerate((13.1, 13.85, 14.6)): add(at, tone([659.3, 784, 987.8][i], .6, k=7), .11)
for at in (16.45, 16.87, 17.29, 19.45, 20.17, 20.89, 33.0, 33.55, 34.1, 35.3): add(at, pop(520), .13)
add(28.8, kick(), .5); add(28.8, tone(110, 1.2, k=3), .2); add(30.05, tone(311, .8, k=4), .12); add(30.05, tone(329.6, .8, k=4), .12)
for at, n in ((37.5, 9), (38.25, 9), (39.0, 7)):
    for i in range(n): add(at+i/26, click(), .15)
add(41.75, kick(), .5)
for f in (220, 329.6, 554.4, 880): add(41.75, tone(f, 4.2, a=.02, k=.8), .07)
mix[-int(SR*.4):] *= np.linspace(1, 0, int(SR*.4))[:, None]
mix = np.tanh(mix/np.abs(mix).max()*1.2)*.8
with wave.open("music.wav", "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes((mix*32767).astype("<i2").tobytes())

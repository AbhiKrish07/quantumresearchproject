# Qubit Research: showcase film (script + storyboard)

SHORT CUT: ~75 s. Deliverables: 16:9 (1920x1080) and 9:16 (1080x1920), 60 fps, 120 BPM. Same timeline; the 9:16 version re-frames each screen (UI stacked, camera pushes on the active panel, captions inside the centre 1080x1420). Voice-over text: showcase_voiceover.txt. The long 95 s storyboard below is the full version; the short cut keeps scenes 1, 2+3 (merged), 4 (5a-5e compressed, still with 3D, charts, protocols, encryption), 5 (Review/Reports merged) and 6 (end card), as timed in the voice-over file.
Every screen is rebuilt from the running app (http://localhost:8000/app): real layout, real colours (teal accent, app light/dark theme), real text. Nothing invented: every number below comes from a real run of the app.

## Through-line object: the photon dot
One teal dot. It is the cursor in scene 1, the "send" button, a data point on a chart, a photon in the 3D fibre, the pet's eye, and finally the dot of the logo on the end card. Each scene begins with the dot turning into the next UI element.

Rules (from your styles): one typeface, teal used only on the dot and the key word, springs with small overshoot, nothing appears from nothing (grow / unfold / mask-reveal), camera always drifting 1.00 to 1.04 and each scene starts at the previous zoom, something changes every beat, no holds over 0.5 s, no glows, particles or crossfades. Sound: one distinct effect per event, never reused.

---

## Script (voice-over) and storyboard

### 0. Hook (0:00 to 0:08, bars 1-4)
**On screen:** huge type "Research takes weeks." The dot drops in and cuts through the word "weeks", leaving "Research takes" and the dot sitting in a search box.
**VO:** "Quantum research is slow. Papers pile up, simulators don't talk to each other, and nobody checks the claims."
**SFX:** soft kick on every beat; single "tick" when the dot interrupts the word.

### 1. Ask (0:08 to 0:18)
**Screen:** Chat page. The dot becomes the text cursor, types: *"How does BB84 detect an eavesdropper?"* The dot is the send button, ripple, message becomes a bubble.
**VO:** "Meet Qubit Research, an agentic assistant for quantum research. Ask a question in plain language."
**SFX:** keystroke ticks (typing), send pop.

### 2. Sources (0:18 to 0:30)
**Screen:** Agent steps unfold one by one (plan, search papers, read, verify). Source cards with real OpenAlex-style titles slide out of a mask; inline citations [1][2] light up; a "grounded" check appears.
**VO:** "It plans the search, reads real papers, and answers with citations you can click, not guesses."
**SFX:** step "tock" per step, soft swoosh per card, confirm tone on the check.

### 3. Circuit simulator (0:30 to 0:42)
**Screen:** Simulator page. The dot becomes a qubit on the wire; a Hadamard gate is dragged in, CNOT added; the state probabilities and Bloch sphere update; noise slider moves and the bars blur toward uniform.
**VO:** "Build circuits by dragging gates. Measure, add noise, and inspect every state."
**SFX:** gate drop click, CNOT latch, slider detent ticks.

### 4. Qiskit lab and advantage (0:42 to 0:54)
**Screen:** Code panel types a short Qiskit snippet; run; a comparison card shows quantum versus classical cost for the same task; the "advantage" verdict stamps in.
**VO:** "Write real Qiskit, run it, and let the app tell you honestly whether quantum helps at all."
**SFX:** run beep, whoosh on card slide, low stamp on the verdict.

### 5. Communication simulator, the heart (0:54 to 1:18, longest scene)
**5a Slash command (0:54):** the pet (the dot's eye) opens the chat; user types `/communicate`, chips appear; user types *"Metro fibre link, 40 km, 3% noise, an eavesdropper on half the photons"*, Enter.
**5b 3D scene (1:00):** right panel unfolds; the dot becomes a photon leaving Alice, crossing the city scene, Eve's box turns red, photons dim along the fibre where losses happen; loss histogram builds under it.
**5c Charts (1:08):** tabs Charts / Explanation / Evidence: QBER-versus-noise lines, Eve-versus-noise heatmap, loss-budget bars; the QBER bar crosses the abort threshold and a red "ABORT" tag drops in.
**5d Protocols and network (1:13):** quick match-cuts: B92 (25% conclusive), E91 (S = 2.83 then falls to 1.41 under Eve), QRNG with NIST test rows ticking green, trusted-node network where one link turns red and the key reroutes.
**5e Secure message (1:17):** clean run, final key forms, ciphertext scrambles, Bob decrypts, tamper test rejects.
**VO:** "Describe any scenario and the agent simulates it. See where every photon is lost, how an eavesdropper shows up as errors, how noise differs from an attack, then compare B92, E91, a quantum random number generator and a trusted-node network. When the key survives, it encrypts a real message, and a tampered one is rejected."
**SFX:** photon "zip" per pass, alarm blip for Eve, drop-in thud for ABORT, per-test soft click for NIST rows, key-lock sound, decrypt chime.

### 6. Review, Library, Reports (1:18 to 1:28)
**Screen:** Review page: claims checked with verdicts; Library grid of saved runs; Reports opens an evidence bundle (CSV, manifest hash, figures).
**VO:** "Every run is saved with its seed, data and checksums, so results can be reviewed and reproduced."
**SFX:** page-turn tick, folder slide, stamp.

### 7. Workspace and benchmark (1:28 to 1:36)
**Screen:** Artifact window: a report assembled live next to chat; a benchmark table fills with scores.
**VO:** "Results become reports, and a built-in benchmark keeps the assistant honest."
**SFX:** build whoosh, table row ticks.

### 8. End card (1:36 to 1:45)
**Screen:** the dot flies to the logo position, becomes the mark; wordmark wipes out from behind it: **Qubit Research**; below, one line: "Ask. Simulate. Prove it."
**VO:** "Qubit Research. Ask, simulate, prove it."
**SFX:** sparkle on the mark, final kick on the biggest beat.

---

## Asset list (all pulled from the running app)
Real screenshots/DOM of: Chat, Simulator, Communication simulator (lab, living room, metro fibre, data centre, hospital, space), 3D canvas recordings, Charts tab, Explanation tab, Evidence tab, Review, Library, Reports, workspace/artifact panel, pet. Logo from the app header. Music composed in code (kick on every beat, hit on scene changes) unless you give a track. SFX: ~25 distinct synthesised or downloaded one-shots, each used once.

## What I need from you
1. The voice-over audio (I'll time scenes to it; if it runs long, scenes stretch, the beat grid stays).
2. Confirm length: ~95 s as above, or shorter.
3. Whether you want a 9:16 cutdown too.

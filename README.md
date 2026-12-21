# Qubit Research

Quantum-only research agent: papers, maths, simulation, and computed reproducibility verdicts. See ../STATUS.md for what is and is not done.

## Run
    pip install -r requirements.txt
    cp .env.example .env        # then put your keys in .env
    uvicorn server:app --port 8000      # open http://localhost:8000

## Keys (.env, this folder)
GEMINI_API_KEY, GROQ_API_KEY (cloud engines), IQM_API_KEY (optional, IQM Resonance real hardware; also `pip install --no-deps qiskit-iqm iqm-client`).
With no keys it falls back to local Ollama models if installed.

## Test
    python3 -m unittest discover -s tests -v

## Train the in-house model (Apple Silicon)
    pip install mlx-lm
    bash train/finetune_mlx.sh                       # data -> baseline eval -> LoRA -> tuned eval -> fuse
    python3 -m mlx_lm server --model train/fused --port 8081   # the app detects it and uses it for JSON-producing steps

## Layout
agent.py (research supervisor and subagents) | circuit_agent.py | reproduce.py | experiments.py | sim.py | algorithms.py | backends.py | llm.py (engine router, cache, streaming) | tools.py (retrieval) | server.py | ui/ | train/ | tests/

### Public beta

Public-beta protections are opt-in. See [deployment and release gate](docs/PUBLIC_BETA.md) and [local validation evidence](docs/BETA_LOCAL_EVIDENCE.md) before enabling registration.

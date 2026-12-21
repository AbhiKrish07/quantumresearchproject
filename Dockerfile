FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY requirements.txt .
RUN pip install -r requirements.txt "uvicorn[standard]" \
 && (pip install qiskit-iqm || echo "IQM hardware backend not installed; the app still runs without it")
# Bundled small open-weight model (keyless operation). llama.cpp ships as a prebuilt CPU wheel: no compiler needed. Set --build-arg QRA_MODEL_SIZE=small for the 0.5B model.
RUN pip install llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu --only-binary=:all: \
 || echo "llama.cpp runtime not installed; the app falls back to the offline engine"
COPY scripts/fetch_model.py scripts/fetch_model.py
ARG QRA_MODEL_SIZE=base
RUN QRA_MODEL_SIZE=$QRA_MODEL_SIZE python scripts/fetch_model.py || echo "model not downloaded; the app falls back to the offline engine"
COPY . .
# Keys come from environment variables, never the image: GROQ_API_KEY, GEMINI_API_KEY, OPENALEX_API_KEY, IQM_API_KEY ...
# runs/ holds the SQLite database and saved runs: mount a volume at /app/runs. One process only (SQLite).
RUN groupadd --gid 10001 qra && useradd --uid 10001 --gid 10001 --no-create-home qra \
 && mkdir -p /app/runs /app/.cache && chown -R qra:qra /app/runs /app/.cache
# Starts as root only to chown the mounted volume, then drops to the unprivileged qra user (see scripts/entrypoint.py).
EXPOSE 8000
CMD ["python", "scripts/entrypoint.py"]

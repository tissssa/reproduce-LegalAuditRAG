#!/usr/bin/env bash
set -euo pipefail

# Entry point to run the current state of the project:
# 1. Ensure Python venv and dependencies
# 2. Select/check LLM provider
# 3. Optionally run tests locally (via venv)
# 4. Start GraphDB and bootstrap its repository
# 5. Build and start the remaining services via Docker Compose

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${ROOT_DIR}"
export PYTHONPATH="${ROOT_DIR}:${PYTHONPATH:-}"

echo "==> Using project root: ${ROOT_DIR}"

if [ -f ".env" ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

REQUESTED_PROVIDER="${1:-${LLM_PROVIDER:-ollama}}"
LLM_PROVIDER="$(printf '%s' "${REQUESTED_PROVIDER}" | tr '[:upper:]' '[:lower:]')"
case "${LLM_PROVIDER}" in
  ollama|gemini|openrouter|claude|anthropic)
    export LLM_PROVIDER
    ;;
  -h|--help|help)
    echo "Usage: ./run.sh [ollama|gemini|openrouter|claude]"
    echo "       ./run.sh ollama       # local Ollama backend"
    echo "       ./run.sh gemini       # Gemini API backend; requires GEMINI_API_KEY in .env"
    echo "       ./run.sh openrouter   # OpenRouter API backend; requires OPENROUTER_API_KEY in .env"
    echo "       ./run.sh claude       # Anthropic Claude API backend; requires ANTHROPIC_API_KEY or CLAUDE_API_KEY in .env"
    exit 0
    ;;
  *)
    echo "Error: unsupported LLM provider '${REQUESTED_PROVIDER}'." >&2
    echo "Usage: ./run.sh [ollama|gemini|openrouter|claude]" >&2
    exit 1
    ;;
esac
echo "==> LLM provider: ${LLM_PROVIDER}"

PYTHON_BIN="${PYTHON:-python3}"

if ! command -v "${PYTHON_BIN}" >/dev/null 2>&1; then
  echo "Error: ${PYTHON_BIN} not found in PATH." >&2
  echo "Please install Python 3 and try again." >&2
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "==> Creating virtual environment (.venv)"
  "${PYTHON_BIN}" -m venv .venv
fi

echo "==> Installing Python dependencies"
.venv/bin/python -m pip install -r requirements.txt

if [ "${LLM_PROVIDER}" = "ollama" ]; then
  echo "==> Checking Ollama availability"
  OLLAMA_URL="${OLLAMA_BASE_URL:-http://localhost:11434}"
  if curl -s --connect-timeout 5 "${OLLAMA_URL}/api/tags" >/dev/null 2>&1; then
    echo "    Ollama is running at ${OLLAMA_URL}"
  else
    echo "WARNING: Ollama is not reachable at ${OLLAMA_URL}" >&2
    echo "         The LLM service will not function without Ollama." >&2
    echo "         Please start Ollama with: ollama serve" >&2
    echo "         Continuing anyway..." >&2
  fi
elif [ "${LLM_PROVIDER}" = "gemini" ]; then
  echo "==> Checking Gemini API key"
  if [ -z "${GEMINI_API_KEY:-}" ] || [ "${GEMINI_API_KEY:-}" = "replace_with_your_gemini_key" ]; then
    echo "Error: GEMINI_API_KEY is not set in .env." >&2
    echo "       Add your key to .env, then run: ./run.sh gemini" >&2
    exit 1
  fi
elif [ "${LLM_PROVIDER}" = "openrouter" ]; then
  echo "==> Checking OpenRouter API key"
  if [ -z "${OPENROUTER_API_KEY:-}" ] || [ "${OPENROUTER_API_KEY:-}" = "replace_with_your_openrouter_key" ]; then
    echo "Error: OPENROUTER_API_KEY is not set in .env." >&2
    echo "       Add your key to .env, then run: ./run.sh openrouter" >&2
    exit 1
  fi
elif [ "${LLM_PROVIDER}" = "claude" ] || [ "${LLM_PROVIDER}" = "anthropic" ]; then
  echo "==> Checking Anthropic API key"
  CLAUDE_KEY="${ANTHROPIC_API_KEY:-${CLAUDE_API_KEY:-}}"
  if [ -z "${CLAUDE_KEY}" ] || [ "${CLAUDE_KEY}" = "replace_with_your_anthropic_key" ]; then
    echo "Error: ANTHROPIC_API_KEY or CLAUDE_API_KEY is not set in .env." >&2
    echo "       Add your key to .env, then run: ./run.sh claude" >&2
    exit 1
  fi
fi

if [ "${EMBED_BACKEND:-sentence_transformers}" = "openai" ]; then
  echo "==> Checking OpenAI API key for embeddings"
  if [ -z "${OPENAI_API_KEY:-}" ]; then
    echo "Error: OPENAI_API_KEY is not set." >&2
    echo "       Set it in your shell before running: export OPENAI_API_KEY=..." >&2
    exit 1
  fi
fi

if [ "${RUN_TESTS:-0}" = "1" ]; then
  echo "==> Running Python tests (host environment)"
  if ! .venv/bin/python -m pytest; then
    echo "Error: tests failed. Fix tests before continuing." >&2
    exit 1
  fi
else
  echo "==> Skipping Python tests. Set RUN_TESTS=1 to run them before startup."
fi

echo "==> Ingestion flow (configuration-only check)"
.venv/bin/python scripts/describe_ingestion_flow.py || {
  echo "Warning: ingestion flow configuration script failed." >&2
}

echo "==> Starting GraphDB container"
docker compose up -d graphdb

echo "==> Bootstrapping GraphDB repository"
bash scripts/bootstrap_graphdb.sh || {
  echo "Warning: GraphDB bootstrap script failed." >&2
  echo "         Check GraphDB logs with: docker compose logs --tail=120 graphdb" >&2
}

echo "==> Building and starting services via Docker Compose"
echo
echo "    Core Services:"
echo "    - Gateway API        http://localhost:8000"
echo "    - NLU Service        http://localhost:8002"
echo "    - Reasoner Service   http://localhost:8001"
echo "    - RAG Service        http://localhost:8003"
echo "    - LLM Service        http://localhost:8004"
echo "    - Validator Service  http://localhost:8005"
echo "    - Audit Service      http://localhost:8006"
echo "    - Ingestion Service  http://localhost:8007"
echo "    - Vector Service     http://localhost:8008"
echo
echo "    Data Stores:"
echo "    - GraphDB            http://localhost:7200"
echo "    - Qdrant             http://localhost:6333"
echo
echo "    User Interfaces:"
echo "    - Web GUI            http://localhost:4173"
echo
echo "    Use Ctrl+C to stop the stack."

docker compose up --build

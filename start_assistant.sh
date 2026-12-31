#!/usr/bin/env bash
# Starts the local voice assistant on Linux / macOS.
# Linux/macOS counterpart of "Start Assistant.bat".
#
#   ./start_assistant.sh                      # same defaults as the .bat file
#   ./start_assistant.sh --name Friday        # pick a name (remembered for next time)
#   ./start_assistant.sh --checkin 30 --quiet 22-7
#   ./start_assistant.sh --wake none          # later options override the defaults below
#
# Say "Hey Jarvis" or hold Right Ctrl to talk. Press Ctrl+C in this terminal to quit.

set -euo pipefail

# Run from the folder this script lives in, so the voice file and the Assistant folder are found.
cd "$(dirname "$(readlink -f "$0")")"

MODEL="gemma4:e2b"
VOICE="en_US-hfc_female-medium.onnx"
OLLAMA_URL="http://localhost:11434"

# Use a virtual environment if one exists next to the script.
if [ -f ".venv/bin/activate" ]; then
    # shellcheck disable=SC1091
    source ".venv/bin/activate"
elif [ -f "venv/bin/activate" ]; then
    # shellcheck disable=SC1091
    source "venv/bin/activate"
fi

PYTHON="$(command -v python3 || command -v python || true)"
if [ -z "$PYTHON" ]; then
    echo "Python 3 was not found. Install Python 3.10+ first (see README.md)." >&2
    exit 1
fi

if ! command -v ollama >/dev/null 2>&1; then
    echo "Ollama was not found. Install it from https://ollama.com/download (see README.md)." >&2
    exit 1
fi

# Start the Ollama server if it isn't already running.
if ! curl -fsS "$OLLAMA_URL/api/tags" >/dev/null 2>&1; then
    echo "Starting Ollama server..."
    nohup ollama serve >/tmp/ollama-assistant.log 2>&1 &
    for _ in $(seq 1 20); do
        sleep 1
        curl -fsS "$OLLAMA_URL/api/tags" >/dev/null 2>&1 && break
    done
fi

# Pull the model on first run.
if ! ollama list | awk '{print $1}' | grep -qx "$MODEL"; then
    echo "Downloading $MODEL (first run only)..."
    ollama pull "$MODEL"
fi

if [ ! -f "$VOICE" ]; then
    echo "Piper voice '$VOICE' not found in $(pwd)." >&2
    echo "Download it with:  $PYTHON -m piper.download_voices ${VOICE%.onnx}" >&2
    exit 1
fi

# A small extra model that finds the memory notes a question needs (optional: it works without, slower).
if ! ollama list | awk '{print $1}' | grep -qx "embeddinggemma:latest"; then
    echo "Downloading embeddinggemma (first run only)..."
    ollama pull embeddinggemma || echo "That didn't work; the assistant will be a little slower." >&2
fi

exec "$PYTHON" src/assistant.py --timings --stt whisper --voice "$VOICE" --wake hey_jarvis "$@"

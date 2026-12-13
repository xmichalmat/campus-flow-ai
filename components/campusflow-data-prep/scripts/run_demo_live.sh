#!/usr/bin/env bash
set -euo pipefail

# Mode A: Short live extraction demonstration over 1-2 representative PDFs using local Ollama.
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PDF_1="${1:-data/demo/input/syllabi/MOCK-122105.pdf}"
PDF_2="${2:-data/demo/input/syllabi/MOCK-122107.pdf}"
PROVIDER="${PROVIDER:-ollama}"
MODEL="${MODEL:-qwen3.5:9b}"
TEMPERATURE="${TEMPERATURE:-0.01}"

.venv/bin/campusflow-prep live-demo "$PDF_1" "$PDF_2" \
  --provider "$PROVIDER" \
  --model "$MODEL" \
  --temperature "$TEMPERATURE"

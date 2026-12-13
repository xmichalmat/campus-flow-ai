#!/usr/bin/env bash
set -euo pipefail

# Mode B: Prepared full demonstration reusing frozen 25-PDF extraction results +
# deterministic supplementary CSV/JSON tables + verified manual corrections -> CampusFlow v1.0 ZIP.
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

INPUT_DIR="${1:-data/demo/input}"
OUTPUT_DIR="${2:-data/demo/output}"
RUNS_DIR="${RUNS_DIR:-data/output/runs}"
REUSE_RUN_ID="${REUSE_RUN_ID:-demo_seed42_matched_25pdf_v1}"
CORRECTIONS="${CORRECTIONS:-data/demo/input/manual_corrections.json}"

.venv/bin/campusflow-prep --runs-dir "$RUNS_DIR" demo \
  --input "$INPUT_DIR" \
  --output "$OUTPUT_DIR" \
  --reuse-run-id "$REUSE_RUN_ID" \
  --corrections "$CORRECTIONS"

.venv/bin/campusflow-prep validate-package "$OUTPUT_DIR/campusflow_dataset_v1.zip"

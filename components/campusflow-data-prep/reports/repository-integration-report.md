# Data preparation repository integration

Release `1.0.0-demo`, Python package `1.0.0.dev0`. Standalone readiness remains **READY_WITH_LIMITATIONS**.

## Import

The `format-prepper` branch starts from `origin/format-prepper` at
`4b9bf84b66f2363ca73e83b4d81f370df5c3debc`. The component lives under
`components/campusflow-data-prep/` with its original resource layout. The
root README and existing branches were preserved.

- The delivery ZIP passed CRC, path, case-insensitive uniqueness, and type
  checks for all 256 entries. Its 1,384,057 bytes had SHA-256
  `a264f4b1c536c7f3df049c48568fd66d1242ace2f44cb2f5818607d56a02004c`.
- The supplied handoff document had SHA-256
  `64c237d5623ea608739b78c69c857ffb4ae2a42d5e1b71e11bc529f3e195c3ea`.
  It and the original delivery manifest are copied verbatim to
  [docs/delivery](../docs/delivery/).
- The import retains the CLI, setup, dependency declarations, runtime
  configuration, prompts, schemas, tests, synthetic fixtures, 25 illustrative
  syllabi, supplementary tables, manual corrections, frozen run, examples
  and integration documentation. Only the producer-local `source_path`
  field in each of 25 extracted document records was changed to a path
  relative to the component root. Frozen predictions, checksums and runtime
  configuration were preserved.
- The component ignore rules explicitly allow the audited demo ZIP and
  frozen run. Generated egg metadata, distribution and evidence archives,
  evaluation witnesses, evaluation-only ground truth, the benchmark corpus,
  private inputs, local runtime state and credentials are excluded. The
  small synthetic expected-value fixture remains available to offline unit
  tests. Intake screening checked paths, text, readable PDF content and the
  nested archive for common credential patterns. Two deliberate redaction
  test literals were verified as fixtures. No unresolved secret findings
  remained.

## Verification

The nested demo ZIP was preserved byte for byte. It passed CRC and all 11
catalog member hashes matched the manifest. The synthetic dataset is
`DEMO:SEED42:MATCHED`, format `campusflowai/1.0`, revision 2.

| Demo property | Verified value |
| --- | --- |
| ZIP SHA-256 | `8bcf655f380b78f475562d1f174ed57849453933b704ecabe45ff07e577f6431` |
| Manifest SHA-256 | `5b3b4b3abf1a33d5163fe5b4b1c351f96a746acc70750afd11703c15f9756f10` |
| Events, sections, components | 54, 29, 29 |
| Rooms, teachers, students | 13, 7, 50 |
| Groups, agents, buildings | 5, 5, 2 |
| Calendar | 5 days, 6 periods per day |

From the imported component root, a disposable Python 3.12.16 environment
was seeded with local dependencies. The editable install
(`pip install --no-build-isolation -e '.[dev]'` with `PIP_NO_INDEX=1`) and
`pip check` passed. The import path resolved to the target worktree.

| Command from the component root | Observed result |
| --- | --- |
| `python -I -m pytest -q -p no:cacheprovider --basetemp "$JOB/pytest"` | 46 passed |
| `campusflow-prep doctor` | Correct release and package versions. Prompt, schema and contract found. Ollama `qwen3.5:9b`, requested temperature `0.01`, concurrency 1, local-only defaults confirmed. |
| `campusflow-prep validate-package data/demo/output/campusflow_dataset_v1.zip` | `ACCEPTED` |
| `campusflow-prep check-feasibility data/demo/output/campusflow_dataset_v1.zip --no-ortools --timeout 15` | `FEASIBLE` using the built-in MRV CSP solver. Independent H01–H11 checks passed. All 54 distinct event IDs were assigned, with zero missing events, duplicates or hard-constraint violations. |

A prepared job used disposable copies of the input and frozen run. The
command was run with the installed CLI and absolute job paths.

```sh
campusflow-prep --runs-dir "$JOB/runs" demo \
  --input "$JOB/input" --output "$JOB/output" \
  --reuse-run-id demo_seed42_matched_25pdf_v1 \
  --corrections "$JOB/input/manual_corrections.json"
campusflow-prep validate-package "$JOB/output/campusflow_dataset_v1.zip"
```

The job reported `prepared_reused_predictions`. It inspected 25 PDFs,
verified frozen input checksums and applied three audited corrections.
Validation returned `ACCEPTED`. The regenerated manifest and all 11 data
members were byte-identical to the delivered data. The tracked reference run
was checked against the reviewed import, and no witness file was generated.

## Remaining limitations

The component declares dependency ranges and ships without a pinned
lockfile. Package-index installation and live Ollama inference were outside
this verification. Effective provider temperature remains unconfirmed.
Inputs are synthetic and OCR remains unsupported. Compatibility with the
main CampusFlow importer and integration with its engine, HTTP backend and
UI remain pending.

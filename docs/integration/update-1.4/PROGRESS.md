# CampusFlow AI Update 1.4 — Persistent Handover & Progress Log

- **Workspace**: `/Users/xmatonoh/campus-flow-ai`
- **Branch**: `update/1.4-simple-ux` (created from verified Update 1.3 tip `7d53d6b`)
- **Baseline commits**:
  - `main`: `7d53d6b` (`docs(update-1.3): record production recovery verification and delivery`, preserved untouched because operator's Vite server PID 43441 was running on `:5173`)
  - `update/1.3-conflict-resolution`: `7d53d6b`
  - `origin/main` / `update/1.2`: `96be29d`
- **Update 1.4 Checkpoint Commits**:
  - `3dcc8b3`: `feat(update-1.4): add automatic last-chance search and scoped continuation after deferral`
  - `a6f20fe`: `feat(update-1.4): simplify Czech UI, click-only conflict actions and humanized monitor`
  - `1f61052`: `fix(update-1.4): polish button labels, analytics display and child-run transition`
- **Milestone Status**:
  - M0 (Baseline & persistent handover): `PASS`
  - M1 (Automatic last-chance free-slot search): `PASS`
  - M2 (Simple human conflict actions & real continuation after deferral): `PASS`
  - M3 (Complete UI simplification): `PASS`
  - M4 (Build & targeted regression verification): `PASS`
  - M5 (Real browser walkthrough & screenshots): `PASS`
  - M6 (Final delivery, Git & reports): `PASS` (classification: `READY_WITH_LIMITATIONS`)

## Reference Dataset (Verified, Read-Only, Not Committed)
- **Absolute path**: `/Users/xmatonoh/campus-flow-ai/docs/integration/update-1.4/MENDELU_LARGE_campusflow_v1.zip`
- **Size**: `27469` bytes
- **ZIP SHA-256**: `06e165ad558f0ff760a413e36bb1d1b3f43a3879c4c5263fa01a9a9376536f3d`
- **Format**: `campusflowai/1.0`
- **Dataset ID**: `MENDELU:LARGE:SEED42:EXPANDED-LECTURE`
- **Revision**: `1`
- **Data kind**: `hybrid`
- **Dataset fingerprint**: `ed857063442536a9462b8812d210e9b771f9e17851d9bed1376743931ecfc59b`
- **Entity counts**: `4` buildings, `40` rooms, `36` teachers, `20` groups, `1000` students, `132` courses, `194` sections, `268` events, `20` agents
- **Import validation**: `ACCEPTED`, 0 issues; archive unmodified and excluded from Git via `*.zip`.

## Source-Verified Hard vs Soft Constraints
- **Hard (H01–H11, never relaxed)**: completeness/IDs, `allowed_room_ids` & `room_type`, capacity, equipment (`pc`, `chemistry`, `electro`, `isolated_circuit`), room/teacher/student collisions, explicit `unavailable_slots`, `distinct_days`, directed same-day building travel, immutable locks, `protected`, `HostPolicy` ownership/consent/veto, `peer_preferences`.
- **Soft (may be relaxed in `LAST_CHANCE_SEARCH` with logged deviations)**: `Teacher.preferred_periods`, `Runtime.early_slots` (`EARLY` strategy narrowing), quality potential objectives.
- **Update 1.3 legacy source hash added to `LEGACY_READ_SOURCES`**: `2b650c32dde294c83c7301423ca62e4f4fcbb812007d371ea135de21a32cf8f3`.

## Verification Summary
- Engine & HTTP backend (`tests/`): `129 passed, 8 skipped` (legacy external validator skips), exit `0`
- Format Prepper (`components/campusflow-data-prep`): `49 passed`, exit `0`
- Frontend (`ui/`): `8 files, 33 passed`, `tsc --noEmit && vite build` PASS
- Live SMALL (`qwen3.5:4b`, isolated `:18140`): `54/54`, `valid=True`, `complete=True`, `PRODUCT_HYBRID_COMPLETE`, `llm_consumed=5`, `fallback_commits=0`, export CRC OK
- Live MENDELU LARGE in real Google Chrome CDP (`qwen3.5:4b`, isolated `:15241`/`:18141`):
  - `268/268`, `valid=True`, `complete=True`, `PRODUCT_HYBRID_COMPLETE`, `llm_consumed=20` (19/19 owners), `quality_model_guided_probes=24`, `last_chance_attempts=12`, `last_chance_commits=5` (+6 events, 2 outside `preferred_periods`, 2 relocations), `fallback_commits=0`, `0` hard violations
  - Export ZIP: `3439` bytes, SHA-256 `393d20ad43da5bb0da0b05c147206a6665b22b44ee1372975aeef22ba1cf698c`, CRC OK
- Live synthetic conflict deferral in real Google Chrome CDP (`SYN:UPDATE14:CONFLICT-DEMO`, `qwen3.5:4b`):
  - Parent `4/5` (`HUMAN_HANDOFF`) -> click-only `Vynechat a pokračovat` (no typed text) -> child `4/4` in adjusted scope (`4/5` original, `1` deferred: `event:Algoritmy:1`), `retained_scope_validation.valid=True`, `original complete=False`, `0` hard violations (H02–H11)
  - Export ZIP: `3431` bytes, SHA-256 `506e6a2f447bc5e6a482e271a737d9386cf8c4eac46bd80b2b2f03b731aaf12b`, includes `deferred-events.json`, CRC OK
- Browser tooling & quality checks: headless Google Chrome CDP (`1440×960` + `768×960` narrow check: `horizontalOverflow=false`), `0` JS console errors, 17 visually inspected screenshots (`01-login.png`..`17-synth-timetable.png`).
- Task-owned background processes (`task-257` isolated server, `task-251` headless Chrome) cleanly stopped; operator's existing server untouched.

## Delivery Artifacts (under `docs/integration/update-1.4/`)
- `docs/integration/update-1.4/campusflow-update-1.4-walkthrough.zip` (standalone walkthrough + 17 relative screenshots)
- `docs/integration/update-1.4/campusflow-update-1.4-evidence.zip` (technical evidence, reports, OpenAPI 1.4, sanitized run logs)
- `docs/integration/update-1.4/delivery-manifest-update-1.4.json` (hashes, inventories, gates, git refs)
- `docs/integration/update-1.4/{REPORT,TEST-RESULTS,QUICKSTART,PROGRESS,TASK}.md` and `docs/integration/update-1.4/walkthrough/WALKTHROUGH.md`

## Next Action for Operator
- Review `campusflow-update-1.4-walkthrough.zip` and `REPORT.md`.
- When ready to deploy (after stopping any running server on `:8000`/`:5173`): `git checkout main && git merge --ff-only update/1.4-simple-ux && bash setup.sh && bash start.sh`. Do not push unless intended.

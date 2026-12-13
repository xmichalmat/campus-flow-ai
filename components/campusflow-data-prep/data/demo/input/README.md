# CampusFlow Data Preparation — Illustrative Demo Input (`small/seed-42-matched`)

This directory is a self-contained demonstration input combining:

1. **LLM-parsed syllabi (`syllabi/*.pdf`):** 25 synthetic university syllabus PDFs copied read-only from `data/mock/scenarios/small/seed-42-matched/input/`. These provide academic course codes, names, credits, teaching component types, teachers, weekly block frequencies, durations, room types, section counts, and distinct-day constraints.
2. **Deterministically imported supplementary scheduling tables (CSV/JSON):**
   - `dataset_meta.json` — dataset identity, academic period, `data_kind: "synthetic"`, and provenance notes.
   - `academic_calendar.json` — 5-day × 6-period weekly grid (75-minute blocks, 30 slots).
   - `buildings.csv` & `building_travel.csv` — 2 campus buildings (`B:MAIN`, `B:LAB`) and travel-time matrix.
   - `rooms.csv` — 13 rooms across `BASIC`, `COMPUTER`, `CHEMISTRY`, `ELECTRO` with capacities and equipment.
   - `teachers.csv` — teacher IDs, availability slots, and soft period preferences.
   - `groups.csv` & `agents.csv` — 5 student cohorts (`G:1`..`G:5`) and their 1:1 planning agents (`A:1`..`A:5`).
   - `students.csv` — 50 pseudonymized synthetic students (`U:001`..`U:050`) enrolled in sections.
   - `study_plans.csv` — group-specific priorities (`P`, `PV`, `V`) per course component.
   - `sections.csv` — section group assignments and explicit `allowed_room_ids`.
   - `planning_ownership.csv` — component owner agents and teacher bindings.

## Provenance & Missing Original Source Data Notice

The original MENDELU CampusFlow supplementary dataset (`mendelu-v0.3-hybrid-campusflow.zip` / `scenarios/small/seed-42-matched/campusflow/*.json`) is **not present in this workspace**. Therefore:
- All supplementary CSV/JSON tables in this directory are **clearly labelled synthetic demonstration tables** (`data_kind: "synthetic"`) generated via `scripts/generate_demo_supplementary.py` strictly from the extracted/reviewed syllabus drafts without touching any `ground_truth/` file.
- If the original `campusflow/*.json` source files are provided later, they can replace these synthetic supplementary tables directly without changing the pipeline.

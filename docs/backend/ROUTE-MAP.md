# Mapping to the available CampusFlow contracts

The separate `campus-flow-ai/ui` checkout uses the mock implementation of `Api`. This backend provides the canonical HTTP API under `/api/v1`. The [UI handoff](UI-INTEGRATION.md) maps the existing interface fields and [OpenAPI](openapi.json) defines the HTTP DTOs.

| UI workflow | HTTP API | Backend authority |
| --- | --- | --- |
| Import and catalog | POST /datasets/import, GET /imports/{id}, GET /datasets, GET /datasets/{id}, POST /datasets/{id}/check-run | Strict public importer, immutable snapshot registry and run admission |
| Planner | POST /runs, GET /runs and /runs/{id} | HybridBackend.prepare and execute, H68_ACTIVE |
| Progress and timetable | GET /runs/{id}/events, /events/stream, /schedule | HMAC-verified committed snapshot and monotonic cursor |
| Control | POST /runs/{id}/commands | Cooperative pause, resume, cancel with expected seq/revision |
| Escalation | GET /runs/{id}/cases/{id}, POST /decision | Authenticated bounded human action |
| Feedback | POST /runs/{id}/feedback/preview or /approve, GET /jobs/{id} | Group-gap preference compiler and approval-bound child |
| Final | GET /runs/{id}/result or /export | Independent checker and existing public export bytes |
| Settings | GET/POST /settings/config and POST /settings/providers/{provider}/test | Private revisioned settings, live metadata and zero-cost fixed synthetic probe |
| Hybrid authorization | POST /imports/{id}/local-simulation-grant and /local-simulation-grant/revoke | Verified stored snapshot and authenticated decision-maker |
| Syllabus preparation | POST /preparation/bulk and /preparation/bulk/{id}/build | Standalone parser, explicit profile, canonical import and separate feasibility |
| Supplementary download | GET /preparation/bulk/{id}/supplementary and /supplementary/{name} | Current checksum-verified generation |
| Conflict recovery and advisory work | GET /runs/{id}/cases/{case} and POST /runs/{id}/cases/{case}/work | Signed scope evidence, bounded round authorization, independent validation and exact consent |
| Manual review scope | POST /runs/{id}/cases/{case}/work with EXCLUDE_FOR_MANUAL_WORK and GET /runs/{child}/result or /export | Read-only child with original denominator and signed provenance |

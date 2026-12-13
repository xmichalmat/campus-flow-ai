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
| Settings | GET /settings/providers and /settings/models | Host configuration and loopback Ollama inventory |

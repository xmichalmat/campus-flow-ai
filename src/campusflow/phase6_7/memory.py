"""P1-C Part 2: Structured episodic and negotiation memory with exact dedup and typed feature retrieval."""
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path

DETERMINISTIC_TERMINAL = frozenset(
    {"INFEASIBLE", "NO_PROGRESS", "SCOPE_DENIED", "CONSENT_DENIED", "NO_QUALITY_GAIN", "MOVE_LIMIT", "OWNER_LIMIT", "INDIVIDUAL_TRAVEL_FAIRNESS", "GROUP_TRAVEL_FAIRNESS"}
)


@dataclass(frozen=True)
class EpisodeRecord:
    dataset_fp: str
    run_id: str
    actor: str
    conflict_id: str
    revision: int
    state_hash: str
    scope: tuple[str, ...]
    objective: str
    terms_key: str
    solver_cfg_key: str
    solver_status: str
    tx_status: str
    veto_reason: str | None
    gain_delta: int
    source: str
    evidence_ids: tuple[str, ...]
    candidate_hash: str | None = None
    shareable: bool = False  # Cross-owner sharing limited to explicitly shareable conflict facts


class EpisodicMemory:
    """
    Structured, revision-aware episodic memory (no embedding dependency).
    Isolates per dataset/run/owner rights; never exports institutional records externally.
    """

    def __init__(self, dataset_fp: str, run_id: str, *, journal_path: Path | None = None):
        self.dataset_fp = dataset_fp
        self.run_id = run_id
        self.journal_path = Path(journal_path) if journal_path else None
        self.entries: list[EpisodeRecord] = []
        self._dedup_index: dict[tuple, EpisodeRecord] = {}
        self.stats = {
            "writes": 0,
            "dedup_hits": 0,
            "unknown_retries_allowed": 0,
            "retrievals": 0,
            "stale_filtered": 0,
            "memory_prompt_bytes": 0,
        }

    @staticmethod
    def terms_signature(terms) -> str:
        return json.dumps(
            {
                "avoid": sorted(list(s) for s in terms.avoid_slots),
                "protect": sorted(terms.protect_events),
                "room": terms.required_room,
                "cap": terms.max_mandatory_moves,
                "obj": terms.objective,
            },
            sort_keys=True,
            separators=(",", ":"),
        )

    def check_dedup(self, state_hash: str, scope: tuple[str, ...], terms_key: str, objective: str, solver_cfg_key: str) -> EpisodeRecord | None:
        """
        Exact dedup ONLY for identical state, scope, terms, objective, and deterministic solver config
        when prior outcome was deterministic. UNKNOWN/WALL_LIMIT may be retried if budget/seed changed!
        """
        key = (state_hash, tuple(sorted(scope)), terms_key, objective, solver_cfg_key)
        prior = self._dedup_index.get(key)
        if prior is None:
            return None
        if prior.solver_status in ("UNKNOWN", "WALL_LIMIT") or prior.tx_status in ("UNKNOWN", "WALL_LIMIT"):
            self.stats["unknown_retries_allowed"] += 1
            return None
        if prior.tx_status in DETERMINISTIC_TERMINAL or prior.solver_status in DETERMINISTIC_TERMINAL:
            self.stats["dedup_hits"] += 1
            return prior
        return None

    def record(self, rec: EpisodeRecord) -> None:
        if rec.dataset_fp != self.dataset_fp or rec.run_id != self.run_id:
            raise ValueError("Memory isolation violation: mismatched dataset_fp or run_id")
        self.entries.append(rec)
        self.stats["writes"] += 1
        key = (rec.state_hash, tuple(sorted(rec.scope)), rec.terms_key, rec.objective, rec.solver_cfg_key)
        self._dedup_index[key] = rec
        if self.journal_path is not None:
            self.journal_path.parent.mkdir(parents=True, exist_ok=True)
            row = asdict(rec) | {"timestamp_utc": datetime.now(timezone.utc).isoformat()}
            with self.journal_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")

    def retrieve(
        self,
        actor: str,
        conflict_id: str,
        focus_events: tuple[str, ...],
        *,
        current_revision: int,
        event_to_ref: dict[str, str],
        k: int = 5,
    ) -> list[dict]:
        """
        Retrieve compact top-k prior episodes using typed feature similarity (no embeddings).
        Enforces owner isolation (own records or explicitly shareable conflict facts only) and
        revalidates references against current observation refs (stale entries are marked/filtered).
        """
        self.stats["retrievals"] += 1
        focus_set = set(focus_events)
        scored = []
        for idx, rec in enumerate(self.entries):
            if rec.dataset_fp != self.dataset_fp or rec.run_id != self.run_id:
                continue
            if rec.actor != actor and not rec.shareable:
                continue
            scope_set = set(rec.scope)
            overlap = len(scope_set & focus_set)
            same_conflict = int(rec.conflict_id == conflict_id)
            same_rev = int(rec.revision == current_revision)
            if not same_conflict and overlap == 0:
                continue
            visible_scope = [event_to_ref[e] for e in rec.scope if e in event_to_ref]
            if not visible_scope:
                self.stats["stale_filtered"] += 1
                continue
            score = same_conflict * 10 + same_rev * 4 + overlap * 3 + (1 if rec.tx_status == "COMMITTED" else 0)
            scored.append((score, idx, rec, visible_scope))

        scored.sort(key=lambda x: (-x[0], -x[1]))
        out = []
        for _score, _idx, rec, visible_scope in scored[:k]:
            out.append(
                {
                    "same_revision": rec.revision == current_revision,
                    "scope_refs": visible_scope,
                    "objective": rec.objective,
                    "solver_status": rec.solver_status,
                    "outcome": rec.tx_status,
                    "veto": rec.veto_reason,
                    "gain": rec.gain_delta,
                    "hint_only": True,
                }
            )
        self.stats["memory_prompt_bytes"] += len(json.dumps(out, separators=(",", ":")).encode("utf-8"))
        return out

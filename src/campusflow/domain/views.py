from dataclasses import dataclass
from .models import Campus

@dataclass(frozen=True)
class ProblemView:
    campus: Campus
    event_ids: tuple[str, ...]
    agent_id: str | None

    @classmethod
    def for_agent(cls, campus, agent_id):
        return cls(campus, campus.owned(agent_id), agent_id)

    @classmethod
    def central(cls, campus):
        return cls(campus, tuple(sorted(campus.events)), None)

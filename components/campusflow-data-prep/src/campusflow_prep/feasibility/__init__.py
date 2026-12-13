"""Independent CampusFlow v1.0 schedule feasibility verifier and H01-H11 checker."""

from campusflow_prep.feasibility.checker import (
    ScheduleAssignment,
    ScheduleCheckReport,
    ScheduleViolation,
    validate_schedule,
)
from campusflow_prep.feasibility.solver import (
    FeasibilityResult,
    FeasibilityStatus,
    check_feasibility,
)

__all__ = [
    "FeasibilityResult",
    "FeasibilityStatus",
    "ScheduleAssignment",
    "ScheduleCheckReport",
    "ScheduleViolation",
    "check_feasibility",
    "validate_schedule",
]

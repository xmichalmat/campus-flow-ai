"""A separate synthetic mechanism case derived from the Phase 5 development control."""
from dataclasses import replace
from campusflow.phase5.controls import competing_preferences
from campusflow.phase5.proof import digest


def preference_trade():
    case=competing_preferences(veto=True)
    profiles=dict(case.profiles)
    peer=profiles['S2']
    profiles['S2']=peer.model_copy(update={'soft':peer.soft.model_copy(update={'preferred_periods':(2,)})})
    # Placement preference and negotiated concession are separate inputs. S2 likes period 2
    # academically, but its unit has a binding concession limit on that move.
    return replace(case,scenario_id='CF6-X01',scenario_sha=digest({'parent':case.scenario_sha,'profile':'period-2'}),
                   profiles=profiles)

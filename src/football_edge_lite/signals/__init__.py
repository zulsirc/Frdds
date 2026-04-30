from football_edge_lite.signals.base import BaseSignal, SignalBet, SignalRule
from football_edge_lite.signals.steam_move import SteamMove
from football_edge_lite.signals.sharp_leads_soft import SharpLeadsSoft
from football_edge_lite.signals.stale_odds import StaleOdds
from football_edge_lite.signals.consensus_confirmation import ConsensusConfirmation
from football_edge_lite.signals.reverse_line_movement import ReverseLineMovement
from football_edge_lite.signals.odds_drift import OddsDrift
from football_edge_lite.signals.late_correction import LateCorrection

REGISTRY: dict[str, type[BaseSignal]] = {
    "steam_move": SteamMove,
    "sharp_leads_soft": SharpLeadsSoft,
    "stale_odds": StaleOdds,
    "consensus_confirmation": ConsensusConfirmation,
    "reverse_line_movement": ReverseLineMovement,
    "odds_drift": OddsDrift,
    "late_correction": LateCorrection,
}

__all__ = [
    "BaseSignal", "SignalBet", "SignalRule", "REGISTRY",
    "SteamMove", "SharpLeadsSoft", "StaleOdds",
    "ConsensusConfirmation", "ReverseLineMovement",
    "OddsDrift", "LateCorrection",
]

"""Evidence-based activity screening bands for early candidate triage."""

import math


PROMISING_LABEL = "Predicted Active"
POSSIBLE_LABEL = "Possible Activity"
WEAK_LABEL = "Predicted Inactive"
UNAVAILABLE_LABEL = "Unavailable"


def classify_activity_signal(
    probability,
    promising_threshold: float = 0.50,
    possible_threshold: float = 0.40,
) -> str:
    """Classify a model score without treating borderline evidence as inactivity."""
    try:
        promising_threshold, possible_threshold = float(promising_threshold), float(possible_threshold)
    except (TypeError, ValueError) as exc:
        raise ValueError("Activity thresholds must be finite values between 0 and 1.") from exc
    if not (math.isfinite(promising_threshold) and math.isfinite(possible_threshold)
            and 0 <= possible_threshold <= promising_threshold <= 1):
        raise ValueError("Require 0 <= possible_threshold <= promising_threshold <= 1.")

    try:
        value = float(probability)
    except (TypeError, ValueError):
        return UNAVAILABLE_LABEL

    if not math.isfinite(value) or not 0 <= value <= 1:
        return UNAVAILABLE_LABEL
    if value >= promising_threshold:
        return PROMISING_LABEL
    if value >= possible_threshold:
        return POSSIBLE_LABEL
    return WEAK_LABEL


def consensus_activity_points(label: str) -> int:
    """Return conservative consensus points for the three activity bands."""
    return {
        PROMISING_LABEL: 2,
        POSSIBLE_LABEL: 1,
        WEAK_LABEL: 0,
    }.get(str(label), 0)

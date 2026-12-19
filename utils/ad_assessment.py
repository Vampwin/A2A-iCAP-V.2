"""Univariate descriptor-range coverage, not a similarity applicability domain.

The supplied reference has descriptor min/max values only. It cannot measure
nearest-neighbor fingerprint similarity, calibration, or prediction reliability.
Every required reference feature must be observed before a status is assigned.
"""

import math
import numpy as np
import pandas as pd

HIGH_COVERAGE = "High descriptor coverage"
PARTIAL_COVERAGE = "Partial descriptor coverage"
LOW_COVERAGE = "Low descriptor coverage"
UNAVAILABLE_COVERAGE = "Unavailable"


def assess_single_compound_ad(feature_row, ad_reference):
    checked, outside, missing = [], [], []
    for name, stats in ad_reference.items():
        try:
            value = float(feature_row[name])
            lower, upper = float(stats["min"]), float(stats["max"])
            if not all(math.isfinite(x) for x in (value, lower, upper)) or lower > upper:
                raise ValueError("Non-finite value or invalid reference interval")
        except (KeyError, TypeError, ValueError, OverflowError):
            missing.append(name)
            continue
        checked.append(name)
        if value < lower or value > upper:
            outside.append(name)

    complete = bool(ad_reference) and not missing
    inside_ratio = (len(checked) - len(outside)) / len(checked) if complete else np.nan
    if not complete:
        status, legacy_status = UNAVAILABLE_COVERAGE, "AD not available"
    elif inside_ratio >= .90:
        status, legacy_status = HIGH_COVERAGE, "Inside AD"
    elif inside_ratio >= .75:
        status, legacy_status = PARTIAL_COVERAGE, "Borderline AD"
    else:
        status, legacy_status = LOW_COVERAGE, "Outside AD"
    return {
        "descriptor_coverage_status": status,
        # Kept for external scripts; the UI should use the descriptive name above.
        "applicability_domain": legacy_status,
        "ad_method": "Univariate descriptor min-max coverage (heuristic)",
        "ad_inside_ratio": inside_ratio,
        "ad_features_checked": len(checked),
        "ad_features_required": len(ad_reference),
        "ad_reference_coverage": len(checked) / len(ad_reference) if ad_reference else 0.0,
        "ad_missing_features_count": len(missing),
        "ad_missing_features_preview": ", ".join(missing[:8]),
        "ad_outside_features_count": len(outside),
        "ad_outside_features_preview": ", ".join(outside[:8]),
    }


def assess_applicability_domain_for_features(X_model, ad_reference):
    rows = [assess_single_compound_ad(row, ad_reference) for _, row in X_model.iterrows()]
    if not rows:
        return pd.DataFrame(columns=list(assess_single_compound_ad({}, ad_reference)), index=X_model.index)
    return pd.DataFrame(rows, index=X_model.index)

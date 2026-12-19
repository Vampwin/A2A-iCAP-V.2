"""Critical evidence-boundary tests for the live demonstration workflow."""
import json
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from utils.activity_screening import classify_activity_signal, UNAVAILABLE_LABEL
from utils.ad_assessment import assess_single_compound_ad, assess_applicability_domain_for_features
from utils.ml_features import calculate_ml_features_from_smiles
from utils import workflow

CAFFEINE = "Cn1c(=O)c2c(ncn2C)n(C)c1=O"


@pytest.fixture
def compounds():
    return pd.DataFrame({"compound_id": ["a", "b"], "compound_name": ["Same name", "Same name"],
                         "smiles": [CAFFEINE, "CCO"]})


@pytest.fixture
def complete_stages(compounds):
    identity = workflow.prepare_compounds(compounds)[workflow.IDENTITY]
    ml = identity.assign(active_probability=[.8, .45], ml_prediction=["Predicted Active", "Possible Activity"],
                         prediction_status="Calculated", active_cutoff=.50, possible_cutoff=.40,
                         descriptor_coverage_status="High descriptor coverage", ad_inside_ratio=1.0,
                         ad_features_checked=72, ad_features_required=72)
    drugs = workflow.calculate_developability(compounds)
    evidence = identity.assign(CNNscore=.8, minimizedAffinity=-8.0)
    docking = workflow.import_docking_evidence(compounds, evidence, source_label="test fixture only", method="GNINA")
    return ml, docking, drugs


def test_blank_smiles_and_nonfinite_descriptors_cannot_get_predictions(monkeypatch):
    features, valid = calculate_ml_features_from_smiles(["", " ", None, "bad_smiles", CAFFEINE], ["SlogP", "TPSA"])
    assert valid.tolist() == [False, False, False, False, True]
    assert features.shape == (5, 2)
    frame, valid_empty = calculate_ml_features_from_smiles([], ["SlogP"])
    assert frame.empty and valid_empty.empty
    monkeypatch.setattr("utils.ml_features.calculate_descriptor_features", lambda mol: {"SlogP": np.nan})
    _, valid_failed = calculate_ml_features_from_smiles([CAFFEINE], ["SlogP"])
    assert valid_failed.tolist() == [False]


@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf, None, "bad"])
def test_descriptor_reference_is_fail_closed(value):
    result = assess_single_compound_ad({"a": 1, "b": value}, {"a": {"min": 0, "max": 2}, "b": {"min": 0, "max": 2}})
    assert result["descriptor_coverage_status"] == "Unavailable"
    assert result["ad_features_checked"] == 1
    assert np.isnan(result["ad_inside_ratio"])


def test_missing_and_invalid_reference_bounds_are_not_skipped():
    reference = {"a": {"min": 0, "max": 2}, "missing": {"min": 0, "max": 2}}
    assert assess_single_compound_ad({"a": 1}, reference)["descriptor_coverage_status"] == "Unavailable"
    result = assess_single_compound_ad({"a": 1}, {"a": {"min": 2, "max": 0}})
    assert result["descriptor_coverage_status"] == "Unavailable"
    frame = assess_applicability_domain_for_features(pd.DataFrame({"a": [1]}, index=[15]), {"a": {"min": 0, "max": 2}})
    assert frame.index.tolist() == [15]


def test_only_valid_molecules_are_predicted_and_active_class_order_is_respected(monkeypatch):
    fake = Mock()
    fake.classes_ = np.array([1, 0])
    fake.predict_proba.return_value = np.array([[.73, .27]])
    # A simple object avoids Mock fabricating a feature_names_in_ attribute.
    class Model:
        classes_ = fake.classes_
        def predict_proba(self, x):
            assert len(x) == 1
            return fake.predict_proba(x)
    monkeypatch.setattr(workflow, "load_model_artifacts", lambda: {
        "model": Model(), "feature_names": ["SlogP"], "threshold": .5, "possible_threshold": .4,
        "threshold_data": {"active_class_label": 1}, "ad_reference": {"SlogP": {"min": -5, "max": 10}}})
    result = workflow.predict_compounds(pd.DataFrame({"compound_id": ["ok", "bad", "blank"], "smiles": [CAFFEINE, "bad", ""]}))
    assert result.active_probability.iloc[0] == .73
    assert result.active_probability.iloc[1:].isna().all()
    assert result.descriptor_coverage_status.tolist()[1:] == ["Unavailable", "Unavailable"]


@pytest.mark.parametrize("score", [-.1, 1.1, np.inf, np.nan])
def test_out_of_range_activity_scores_are_unavailable(score):
    assert classify_activity_signal(score) == UNAVAILABLE_LABEL


@pytest.mark.parametrize("active,possible", [(np.nan, .4), (1.1, .4), (.5, -.1), (.3, .4)])
def test_invalid_thresholds_fail(active, possible):
    with pytest.raises(ValueError):
        classify_activity_signal(.8, active, possible)


def test_duplicate_names_do_not_create_cartesian_matches(compounds, complete_stages):
    ml, dock, drugs = complete_stages
    result = workflow.rank_candidates(ml, dock, drugs)
    assert len(result) == len(compounds)
    assert set(result.compound_id) == {"a", "b"}
    assert result.set_index("compound_id").loc["a", "tier"] == "Demo Tier 1"
    assert result.set_index("compound_id").loc["b", "tier"] == "Demo Tier 2"
    with pytest.raises(ValueError, match="unique"):
        workflow.prepare_compounds(compounds.assign(compound_id="same"))


def test_missing_docking_never_gets_tier_from_other_strong_signals(compounds, complete_stages):
    ml, _, drugs = complete_stages
    result = workflow.rank_candidates(ml, workflow.unavailable_docking(compounds), drugs)
    assert result.tier.eq("Untiered").all()
    assert result["rank"].isna().all()
    assert result.tier_reason.str.contains("docking evidence").all()


def test_missing_coverage_or_properties_never_gets_tier(complete_stages):
    ml, dock, drugs = complete_stages
    ml.loc[0, "ad_features_checked"] = 71
    drugs.loc[1, "mw"] = np.nan
    result = workflow.rank_candidates(ml, dock, drugs)
    assert result.tier.eq("Untiered").all()


def test_stale_structure_and_duplicate_stage_are_rejected(complete_stages):
    ml, dock, drugs = complete_stages
    stale = dock.copy()
    stale.loc[0, "structure_sha256"] = "different structure"
    with pytest.raises(ValueError, match="Stale"):
        workflow.rank_candidates(ml, stale, drugs)
    with pytest.raises(ValueError, match="duplicate"):
        workflow.rank_candidates(ml, pd.concat([dock, dock.iloc[:1]]), drugs)


def test_docking_requires_both_id_and_structure(compounds):
    with pytest.raises(ValueError, match="canonical_smiles or structure_sha256"):
        workflow.import_docking_evidence(compounds, pd.DataFrame({"compound_id": ["a"], "CNNscore": [.8], "minimizedAffinity": [-8]}), source_label="test")
    with pytest.raises(ValueError, match="does not match"):
        workflow.import_docking_evidence(compounds, pd.DataFrame({"compound_id": ["a"], "canonical_smiles": ["CCO"], "CNNscore": [.8], "minimizedAffinity": [-8]}), source_label="test")
    with pytest.raises(ValueError, match="Unknown"):
        workflow.import_docking_evidence(compounds, pd.DataFrame({"compound_id": ["other"], "canonical_smiles": ["CCO"]}), source_label="test")


def test_gnina_best_pose_does_not_mix_two_different_poses(compounds):
    data = pd.DataFrame({"compound_id": ["a", "a"], "canonical_smiles": [CAFFEINE, CAFFEINE],
                         "CNNscore": [.9, .6], "minimizedAffinity": [-6, -10], "pose_id": ["1", "2"]})
    result = workflow.import_docking_evidence(compounds, data, source_label="test")
    row = result.set_index("compound_id").loc["a"]
    assert row["cnn_score"] == .9 and row["vina_affinity_kcal_mol"] == -6
    assert not row["docking_gate_pass"]
    assert row["docking_poses_supplied"] == 2
    assert result.set_index("compound_id").loc["b", "docking_status"] == "Missing"


@pytest.mark.parametrize("cnn", [1.2, -.1, "invalid", np.inf])
def test_bad_docking_numbers_are_rejected(compounds, cnn):
    with pytest.raises(ValueError):
        workflow.import_docking_evidence(compounds, pd.DataFrame({"compound_id": ["a"], "canonical_smiles": [CAFFEINE], "CNNscore": [cnn], "minimizedAffinity": [-8]}), source_label="test")


def test_missing_cnn_stays_missing_and_vina_remains_a_separate_method(compounds, complete_stages):
    ml, _, drugs = complete_stages
    data = workflow.prepare_compounds(compounds)[workflow.IDENTITY].assign(vina_affinity_kcal_mol=-8.0)
    gnina = workflow.import_docking_evidence(compounds, data, source_label="test", method="GNINA")
    assert gnina.docking_status.eq("Missing").all()
    vina = workflow.import_docking_evidence(compounds, data, source_label="test", method="Vina")
    assert vina.cnn_score.isna().all()
    ranked = workflow.rank_candidates(ml, vina, drugs)
    assert set(ranked.tier) == {"Exploratory priority", "Exploratory review"}
    assert not ranked.tier.str.contains("Tier").any()


def test_custom_rf_cutoff_is_used_consistently_for_ranking(complete_stages):
    ml, dock, drugs = complete_stages
    ml["active_cutoff"] = .9
    result = workflow.rank_candidates(ml, dock, drugs).set_index("compound_id")
    assert result.loc["a", "tier"] == "Demo Tier 2"


def test_cns_mpo_curves_and_missing_property_policy(compounds):
    favorable = workflow.cns_mpo_components(logp=3, logd7_4=2, mw=360, tpsa=60, hbd=.5, pka=8)
    assert sum(favorable.values()) == pytest.approx(6)
    unfavorable = workflow.cns_mpo_components(logp=5, logd7_4=4, mw=500, tpsa=120, hbd=3.5, pka=10)
    assert sum(unfavorable.values()) == pytest.approx(0)
    middle = workflow.cns_mpo_components(logp=4, logd7_4=3, mw=430, tpsa=30, hbd=2, pka=9)
    assert set(middle.values()) == {.5}
    result = workflow.calculate_developability(compounds)
    assert result.cns_mpo.isna().all()
    supplied = workflow.calculate_developability(compounds.assign(logd7_4=1, pka=7, cns_input_source="test inputs"))
    assert supplied.cns_mpo.between(0, 6).all()
    assert supplied.cns_input_source.eq("test inputs").all()
    partial = workflow.calculate_developability(compounds.assign(logd7_4=1))
    assert partial.cns_mpo.isna().all()


def test_real_artifact_model_contract_and_portable_manifest(compounds):
    artifacts = workflow.load_model_artifacts()
    assert len(artifacts["feature_names"]) == artifacts["model"].n_features_in_ == 1096
    assert artifacts["provenance"]["frozen_knime_parity_verified"] is False
    ml = workflow.predict_compounds(compounds)
    assert ml.active_probability.between(0, 1).all()
    drugs = workflow.calculate_developability(compounds)
    docking = workflow.unavailable_docking(compounds)
    ranked = workflow.rank_candidates(ml, docking, drugs)
    manifest = workflow.build_run_manifest(compounds, ml, docking, drugs, ranked)
    assert json.loads(json.dumps(manifest, allow_nan=False))["counts"]["submitted"] == 2
    assert manifest["counts"]["tiered_or_exploratory"] == 0
    assert len(manifest["model_provenance"]["artifact_sha256"]["model"]) == 64
    assert manifest["results"]["docking"][0]["cnn_score"] is None

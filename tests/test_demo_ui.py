"""End-to-end local demonstration and input/session integrity regressions."""
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import zipfile

import pandas as pd
from streamlit.testing.v1 import AppTest

from utils.demo_session import (commit_compounds, csv_bytes, input_fingerprint,
    is_demo_mode, load_demo_compounds, reset_workspace, validate_compounds)

ROOT = Path(__file__).resolve().parents[1]


class InputIntegrityTests(unittest.TestCase):
    def test_invalid_rows_are_separate_and_not_silently_scored(self):
        valid, rejected = validate_compounds(pd.DataFrame({
            "compound_name": ["Caffeine", "Empty", "Invalid"],
            "canonical_smiles": ["Cn1cnc2c1c(=O)n(C)c(=O)n2C", None, "not-a-molecule"],
        }))
        self.assertEqual(len(valid), 1)
        self.assertEqual(len(rejected), 2)
        self.assertEqual(rejected["source_row"].tolist(), [3, 4])
        self.assertEqual(valid.iloc[0]["status"], "Valid structure")

    def test_duplicate_names_get_distinct_stable_ids(self):
        raw = pd.DataFrame({"compound_name": ["Same name", "Same name"], "canonical_smiles": ["CCO", "CCN"]})
        first, _ = validate_compounds(raw)
        second, _ = validate_compounds(raw)
        self.assertEqual(first["compound_id"].tolist(), second["compound_id"].tolist())
        self.assertEqual(first["compound_id"].nunique(), 2)
        self.assertEqual(input_fingerprint(first), input_fingerprint(second))

    def test_duplicate_supplied_ids_are_rejected(self):
        raw = pd.DataFrame({"compound_id": ["duplicate", "duplicate"], "compound_name": ["A", "B"], "canonical_smiles": ["CCO", "CCN"]})
        with self.assertRaisesRegex(ValueError, "unique"):
            validate_compounds(raw)

    def test_new_inputs_clear_all_derived_evidence_but_keep_auth(self):
        state = {"sb_access_token": "retained", "ml_result_df": "old", "ml_settings": {},
                 "docking_df": "old", "druglikeness_df": "old", "consensus_df": "old",
                 "run_manifest": {}, "report_zip": b"old", "candidate_report": "old"}
        commit_compounds(load_demo_compounds(), source="test", state=state)
        for key in ("ml_result_df", "docking_df", "druglikeness_df", "consensus_df", "run_manifest", "report_zip", "candidate_report"):
            self.assertNotIn(key, state)
        self.assertEqual(state["sb_access_token"], "retained")
        self.assertEqual(len(state["compound_df"]), 3)
        reset_workspace(state)
        self.assertNotIn("compound_df", state)
        self.assertIn("sb_access_token", state)

    def test_csv_export_retains_numeric_scores_and_neutralizes_text_formula(self):
        frame = pd.DataFrame({"compound_name": ["=1+1"], "affinity": [-7.5], "logd7_4": ["-0.5"]})
        roundtrip = pd.read_csv(io.BytesIO(csv_bytes(frame)))
        self.assertEqual(roundtrip.loc[0, "compound_name"], "'=1+1")
        self.assertEqual(roundtrip.loc[0, "affinity"], -7.5)
        self.assertEqual(roundtrip.loc[0, "logd7_4"], -0.5)

    def test_local_mode_is_an_explicit_server_opt_in(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(is_demo_mode())
        with patch.dict(os.environ, {"A2A_DEMO_MODE": "1"}):
            self.assertTrue(is_demo_mode())


class DemoAppTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {"A2A_DEMO_MODE": "1"})
        self.environment.start()
        self.no_account = patch("utils.auth._get_supabase", side_effect=AssertionError("Local demo must not connect to Supabase"))
        self.no_account.start()

    def tearDown(self):
        self.no_account.stop()
        self.environment.stop()

    def assert_clean(self, app):
        self.assertEqual([element.message for element in app.exception], [])
        self.assertEqual([element.value for element in app.error], [])

    def start_reference_run(self):
        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
        self.assert_clean(app)
        app.button(key="hero_screening_cta").click().run()
        app.button(key="load_demo_compounds").click().run()
        self.assert_clean(app)
        self.assertEqual(len(app.session_state["compound_df"]), 3)
        app.switch_page("pages/2_ML_Prediction.py").run()
        app.button(key="run_ml").click().run()
        self.assert_clean(app)
        self.assertEqual(app.session_state["ml_result_df"]["active_probability"].notna().sum(), 3)
        return app

    def finish_report(self, app):
        app.switch_page("pages/4_Drug_Likeness.py").run()
        app.button(key="run_properties").click().run()
        self.assert_clean(app)
        app.switch_page("pages/5_Consensus_Ranking.py").run()
        app.button(key="build_report").click().run()
        self.assert_clean(app)
        return app

    def test_five_step_missing_evidence_path_and_export(self):
        app = self.start_reference_run()
        app.switch_page("pages/3_Docking_Evidence.py").run()
        app.radio(key="docking_source_mode").set_value("Continue without docking").run()
        app.button(key="skip_docking").click().run()
        self.assert_clean(app)
        app = self.finish_report(app)
        self.assertEqual(set(app.session_state["consensus_df"]["tier"]), {"Untiered"})
        self.assertTrue(app.session_state["consensus_df"]["rank"].isna().all())
        self.assertTrue(app.session_state["druglikeness_df"]["cns_mpo"].isna().all())
        with zipfile.ZipFile(io.BytesIO(app.session_state["report_zip"])) as bundle:
            self.assertEqual(set(bundle.namelist()), {"candidate_inputs.csv", "model_results.csv", "docking_evidence.csv",
                "molecular_properties.csv", "evidence_report.csv", "run_manifest.json", "README.txt"})
            manifest = json.loads(bundle.read("run_manifest.json"))
            self.assertEqual(manifest["counts"]["submitted"], 3)
            self.assertEqual(manifest["counts"]["docking_available"], 0)
        # A valid replacement input must not retain any of the completed report.
        app.switch_page("pages/1_Compound_Input.py").run()
        app.radio(key="input_source_mode").set_value("Paste SMILES").run()
        app.text_input(key="input_name").set_value("New candidate")
        app.text_area(key="input_smiles").set_value("CCO")
        next(button for button in app.button if button.label == "Validate and save candidate").click().run()
        self.assert_clean(app)
        self.assertEqual(len(app.session_state["compound_df"]), 1)
        for key in ("ml_result_df", "docking_df", "druglikeness_df", "consensus_df", "report_zip"):
            self.assertNotIn(key, app.session_state)

    def test_changed_cutoff_invalidates_saved_model_result(self):
        app = self.start_reference_run()
        app.number_input(key="ml_active_cutoff").set_value(0.70).run()
        self.assert_clean(app)
        self.assertNotIn("ml_result_df", app.session_state)
        app.button(key="run_ml").click().run()
        self.assert_clean(app)
        self.assertEqual(app.session_state["ml_settings"]["active_cutoff"], .70)

    def test_cutoff_survives_navigation_without_invalidating_results(self):
        app = self.start_reference_run()
        app.number_input(key="ml_active_cutoff").set_value(.70).run()
        app.button(key="run_ml").click().run()
        app.button(key="continue_2").click().run()
        app.switch_page("pages/2_ML_Prediction.py").run()
        self.assert_clean(app)
        self.assertEqual(app.number_input(key="ml_active_cutoff").value, .70)
        self.assertIn("ml_result_df", app.session_state)

    def test_recorded_vina_path_uses_real_fixture(self):
        if not (ROOT / "data" / "demo_vina_evidence.csv").exists():
            self.skipTest("Recorded Vina fixture not yet available")
        app = self.start_reference_run()
        app.switch_page("pages/3_Docking_Evidence.py").run()
        app.button(key="load_recorded_docking").click().run()
        self.assert_clean(app)
        self.assertEqual(set(app.session_state["docking_df"]["docking_method"]), {"Vina"})
        self.assertTrue(app.session_state["docking_df"]["cnn_score"].isna().all())
        app = self.finish_report(app)
        self.assertTrue(app.session_state["consensus_df"]["tier"].str.startswith("Exploratory").all())
        self.assertEqual(app.session_state["run_manifest"]["counts"]["docking_available"], 3)


class HostedAuthTests(unittest.TestCase):
    def test_account_clients_are_session_scoped(self):
        from utils.auth import _get_supabase, require_login
        first, second = object(), object()
        with patch("utils.auth.create_client", side_effect=[first, second]) as factory, patch("utils.auth.st.secrets", {"supabase": {"url": "https://example.invalid", "key": "test-key"}}):
            with patch("utils.auth.st.session_state", {}):
                self.assertIs(_get_supabase(), first)
                self.assertIs(_get_supabase(), first)
            with patch("utils.auth.st.session_state", {}):
                self.assertIs(_get_supabase(), second)
            self.assertEqual(factory.call_count, 2)
        with patch.dict(os.environ, {"A2A_DEMO_MODE": "1"}), patch("utils.auth.create_client") as factory:
            self.assertIsNone(require_login())
            factory.assert_not_called()

    def test_missing_hosted_configuration_does_not_enable_local_mode(self):
        with patch.dict(os.environ, {"A2A_DEMO_MODE": "0"}), patch("utils.auth._get_supabase", side_effect=RuntimeError("No config")):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
            app.switch_page("pages/1_Compound_Input.py").run()
            self.assertEqual([e.message for e in app.exception], [])
            self.assertTrue(any("not configured" in e.value for e in app.error))
            self.assertFalse(any(button.key == "load_demo_compounds" for button in app.button))


if __name__ == "__main__":
    unittest.main()

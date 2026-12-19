"""Wager et al. 2010, DOI 10.1021/cn100008c. Synthetic inputs only."""
import io
import zipfile

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from utils.workflow import cns_mpo_components, calculate_developability

BASE = dict(logp=4, logd7_4=3, mw=430, tpsa=60, hbd=2, pka=9)


@pytest.mark.parametrize("key,lo,hi", [
    ("logp", 3, 5), ("logd7_4", 2, 4), ("mw", 360, 500), ("hbd", .5, 3.5), ("pka", 8, 10)])
def test_wager_monotone(key, lo, hi):
    for value, expected in [(lo-.5, 1), (lo, 1), ((lo+hi)/2, .5), (hi, 0), (hi+1, 0)]:
        assert cns_mpo_components(**{**BASE, key: value})[key] == pytest.approx(expected)


def test_hump_sum_and_missing():
    for x, expected in [(0,0), (20,0), (30,.5), (40,1), (90,1), (105,.5), (120,0), (140,0)]:
        parts = cns_mpo_components(**{**BASE, "tpsa": x})
        assert parts["tpsa"] == pytest.approx(expected)
        assert sum(parts.values()) == pytest.approx(2.5 + expected)
    for k in BASE:
        for missing in [None, float("inf"), float("nan"), ""]:
            with pytest.raises(ValueError):
                cns_mpo_components(**{**BASE, k: missing})


def test_source_required_and_partial_preserved():
    fixture = pd.DataFrame([dict(compound_id="fixture", canonical_smiles="CCO", logd7_4=0, pka=9)])
    row = calculate_developability(fixture).iloc[0]
    assert pd.isna(row.cns_mpo) and row.logd7_4 == 0
    assert pd.isna(calculate_developability(fixture.assign(cns_input_source=" ")).iloc[0].cns_mpo)


def test_interactive_mpo(monkeypatch):
    monkeypatch.setenv("A2A_DEMO_MODE", "1")
    a = AppTest.from_file("../app.py", default_timeout=60).run()
    a.switch_page("pages/4_Drug_Likeness.py").run()
    a.radio(key="property_mode").set_value("Illustrative CNS MPO example").run()
    assert a.metric[0].value == "3.50 / 6"
    a.number_input(key="practice_logd").set_value(2.).run()
    assert a.metric[0].value == "4.00 / 6"
    assert "druglikeness_df" not in a.session_state
    a.switch_page("pages/1_Compound_Input.py").run()
    a.radio(key="input_source_mode").set_value("Paste SMILES").run()
    a.text_input(key="input_name").set_value("UI fixture")
    a.text_area(key="input_smiles").set_value("CCO")
    next(b for b in a.button if b.label == "Validate and save candidate").click().run()
    a.switch_page("pages/2_ML_Prediction.py").run()
    a.button(key="run_ml").click().run()
    a.switch_page("pages/4_Drug_Likeness.py").run()
    a.button(key="run_properties").click().run()
    def submit():
        next(b for b in a.button if b.label.startswith("Save inputs")).click().run()
        assert not a.exception
    def props():
        return a.session_state["druglikeness_df"].iloc[0]
    before = props()
    a.text_input[0].set_value("0")
    submit()
    assert a.error and pd.isna(props().cns_mpo)
    a.text_input[1].set_value("fixture A")
    submit()
    assert pd.isna(props().cns_mpo) and props().logd7_4 == 0
    a.text_input[2].set_value("9")
    a.text_input[3].set_value("fixture B")
    submit()
    assert not a.error and props().cns_mpo == pytest.approx(1 + 1 + 1 + (20.23 - 20)/20 + 5/6 + .5)
    assert props().lipinski_pass == before.lipinski_pass
    a.button(key="continue_4").click().run()
    a.button(key="build_report").click().run()
    assert not a.exception
    with zipfile.ZipFile(io.BytesIO(a.session_state["report_zip"])) as archive:
        r = pd.read_csv(archive.open("evidence_report.csv")).iloc[0]
        assert r.logd7_4_source == "fixture A" and r.pka_source == "fixture B"
        assert r.cns_mpo == pytest.approx(props().cns_mpo)
    a.switch_page("pages/4_Drug_Likeness.py").run()
    a.text_input[2].set_value("")
    submit()
    assert pd.isna(props().cns_mpo) and "report_zip" not in a.session_state



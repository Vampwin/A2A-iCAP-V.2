"""On-demand inference from the shipped, explicitly identified RF baseline."""
import streamlit as st

from utils.demo_session import (candidate_selector, csv_bytes, invalidate_results,
    render_step_footer, require_compounds, save_result)
from utils.molecule_drawer import render_molecule_2d
from utils.ui_style import render_workflow_page, render_badge_row, status_badge, summary_tiles
from utils.workflow import load_model_artifacts, predict_compounds

render_workflow_page(2, "AI target screen", "Calculate a Random Forest score for each molecule and check how its descriptors compare with the reference ranges.")
compounds = require_compounds()
st.caption("Local computation · The bundled scikit-learn model is separate from the KNIME research model. Scores are uncalibrated and cannot establish binding or antagonism.")

try:
    artifacts = load_model_artifacts()
except Exception as exc:
    st.error(f"Model artifacts could not be loaded: {exc}")
    st.caption("Check the installation and bundled models before continuing. No replacement scores have been generated.")
    st.stop()

saved_settings = st.session_state.get("ml_settings", {})
with st.expander("Screening cutoffs and model provenance"):
    left, right = st.columns(2)
    active_cutoff = left.number_input("Active-class cutoff", min_value=0.01, max_value=1.0,
        value=float(saved_settings.get("active_cutoff", artifacts["threshold"])), step=0.05, key="ml_active_cutoff")
    possible_cutoff = right.number_input("Possible-activity cutoff", min_value=0.0, max_value=0.99,
        value=float(saved_settings.get("possible_cutoff", artifacts["possible_threshold"])), step=0.05, key="ml_possible_cutoff")
    st.caption("These are review thresholds for this demonstration. Changing them does not create a new validated classifier.")
    st.json(artifacts["provenance"], expanded=False)

settings = {"active_cutoff": active_cutoff, "possible_cutoff": possible_cutoff}
if "ml_settings" in st.session_state and st.session_state["ml_settings"] != settings:
    invalidate_results("ml")
    st.info("The cutoff settings changed. Run the screen again to refresh its results and combined report.")

valid_settings = possible_cutoff < active_cutoff
if not valid_settings:
    st.error("The possible-activity cutoff must be lower than the Active-class cutoff.")
if "ml_result_df" not in st.session_state:
    st.write(f"**{len(compounds)} structures** · Active cutoff {active_cutoff:.2f} · Possible activity cutoff {possible_cutoff:.2f}")
if st.button("Run AI screen", type="secondary" if "ml_result_df" in st.session_state else "primary", disabled=not valid_settings, key="run_ml"):
    try:
        with st.spinner(f"Calculating descriptors and model scores for {len(compounds)} candidates…"):
            result = predict_compounds(compounds, **settings)
        save_result("ml", result, {"model": artifacts["provenance"], "cutoffs": settings, "origin": "Computed in this session"})
        st.session_state["ml_settings"] = settings
        st.rerun()
    except Exception as exc:
        st.error(f"The model screen could not finish: {exc}")

if "ml_result_df" in st.session_state:
    result = st.session_state["ml_result_df"]
    summary, advance = st.columns([3, 2], vertical_alignment="center")
    with summary:
        st.subheader("Model results")
        st.caption(st.session_state["ml_manifest"]["origin"])
    if advance.button("Continue to docking →", type="primary", width="stretch", key="continue_2"):
        st.switch_page("pages/3_Docking_Evidence.py")
    counts = result["ml_prediction"].value_counts()
    summary_tiles([
        ("Predicted Active", int(counts.get("Predicted Active", 0)), f"at or above {active_cutoff:.2f}"),
        ("Possible Activity", int(counts.get("Possible Activity", 0)), f"{possible_cutoff:.2f} to below {active_cutoff:.2f}"),
        ("Scores available", f'{int(result["active_probability"].notna().sum())} of {len(result)}', "candidates screened"),
    ])
    columns = ["compound_name", "active_probability", "ml_prediction", "descriptor_coverage_status", "ad_inside_ratio", "compound_id"]
    st.dataframe(result[[c for c in columns if c in result]], hide_index=True, width="stretch",
        column_config={"compound_name": "Candidate", "ml_prediction": "Screening band", "compound_id": "Candidate ID",
                       "descriptor_coverage_status": "Coverage",
                       "active_probability": st.column_config.ProgressColumn("RF score", format="%.3f", min_value=0, max_value=1),
                       "ad_inside_ratio": st.column_config.NumberColumn("Fraction in range", format="%.3f")})
    row = candidate_selector(result, key="candidate_ml")
    picture, explanation = st.columns([1, 2])
    with picture:
        render_molecule_2d(row["canonical_smiles"], caption=row["compound_name"], width=340, height=240)
    with explanation:
        render_badge_row([
            status_badge("RF Active-class score", f"{row['active_probability']:.3f}" if row["prediction_status"] == "Calculated" else "Unavailable", "info"),
            status_badge("Screening band", row["ml_prediction"]),
            status_badge("Descriptor coverage", row.get("descriptor_coverage_status", "Unavailable")),
        ])
        st.write("Coverage is the fraction of descriptors inside the reference ranges. It does not measure structural similarity or prediction uncertainty.")
    with st.expander("All model output fields"):
        st.dataframe(result, hide_index=True, width="stretch")
    st.download_button("Download model results CSV", csv_bytes(result), "a2a_model_results.csv", "text/csv")
    render_step_footer(2)
else:
    st.caption("Results appear here after running the model; none are loaded from the reference compound names.")

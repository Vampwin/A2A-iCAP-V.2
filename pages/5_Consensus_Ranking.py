"""Evidence-aware reporting, without silently inventing missing evidence."""
import io
import zipfile

import pandas as pd
import streamlit as st

from utils.demo_session import (candidate_selector, csv_bytes, docking_origin, json_bytes,
    require_compounds, utc_now)
from utils.ui_style import render_workflow_page, summary_tiles
from utils.workflow import build_run_manifest, rank_candidates, unavailable_docking

render_workflow_page(5, "Evidence report", "Compare candidates within each docking method. Export the evidence, review rules and source records together.")
compounds = require_compounds()
has_ml = "ml_result_df" in st.session_state
has_properties = "druglikeness_df" in st.session_state
has_docking = "docking_df" in st.session_state

def available_count(frame, column):
    return int(frame[column].notna().sum()) if frame is not None and column in frame else 0

ml = st.session_state.get("ml_result_df")
drug = st.session_state.get("druglikeness_df")
docking = st.session_state.get("docking_df", unavailable_docking(compounds))
origin = docking_origin(st.session_state.get("docking_manifest"))
summary = pd.DataFrame([
    {"Evidence stream": "Random Forest score", "Origin": "Computed in this session" if has_ml else "Not run", "Candidates": available_count(ml, "active_probability")},
    {"Evidence stream": "Docking", "Origin": origin, "Candidates": int(docking["docking_status"].eq("Available").sum())},
    {"Evidence stream": "Molecular properties", "Origin": "Computed in this session" if has_properties else "Not run", "Candidates": available_count(drug, "mw")},
])
has_report = "consensus_df" in st.session_state
if not has_report:
    st.dataframe(summary, hide_index=True, width="stretch")

if not has_ml:
    st.info("Run the model in Step 2 before building the report.")
    st.page_link("pages/2_ML_Prediction.py", label="Open Step 2 · AI target screen")
if not has_properties:
    st.info("Calculate molecular properties in Step 4 before building the report.")
    st.page_link("pages/4_Drug_Likeness.py", label="Open Step 4 · Early developability")
if not has_docking or docking["docking_status"].eq("Missing").any():
    st.info("Missing docking evidence will remain visible. A candidate without required evidence stays untiered.")

report_area = st.container()
if st.button("Rebuild evidence report" if has_report else "Build evidence report",
             type="secondary" if has_report else "primary", disabled=not (has_ml and has_properties), key="build_report"):
    try:
        ranked = rank_candidates(ml, docking, drug)
        manifest = build_run_manifest(compounds, ml_df=ml, docking_df=docking, drug_df=drug, ranked_df=ranked)
        manifest["ui_run"] = {
            "report_created_at_utc": utc_now(),
            "input": st.session_state.get("input_manifest"),
            "model": st.session_state.get("ml_manifest"),
            "docking": st.session_state.get("docking_manifest", {"origin": "Not supplied"}),
            "developability": st.session_state.get("developability_manifest"),
        }
        bundle = io.BytesIO()
        with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, frame in [("candidate_inputs.csv", compounds), ("model_results.csv", ml),
                ("docking_evidence.csv", docking), ("molecular_properties.csv", drug), ("evidence_report.csv", ranked)]:
                archive.writestr(name, csv_bytes(frame))
            archive.writestr("run_manifest.json", json_bytes(manifest))
            archive.writestr("README.txt", "A2A-iCAP demonstration evidence bundle\n\nInputs, computed results, docking provenance and the rule-based report are preserved in this archive.\nThe bundled RF and descriptor-range coverage are a demonstration baseline, not the published KNIME workflow.\nVina-only evidence is exploratory. Missing evidence stays missing; no experimental activity, BBB or safety conclusion is implied.\nSee run_manifest.json for artifact hashes, versions, cutoffs and evidence sources.\n")
        st.session_state["consensus_df"] = ranked
        st.session_state["run_manifest"] = manifest
        st.session_state["report_zip"] = bundle.getvalue()
        st.rerun()
    except (ValueError, KeyError, TypeError) as exc:
        st.error(f"The report could not be built: {exc}")

if not has_report:
    st.stop()

with report_area:
    ranked = st.session_state["consensus_df"]
    st.markdown("**Model and properties** · Computed in this session")
    st.markdown(f"**Docking** · {origin}")
    left, middle, right = st.columns(3)
    left.download_button("Evidence report CSV", csv_bytes(ranked), "a2a_evidence_report.csv", "text/csv", width="stretch")
    middle.download_button("Run manifest JSON", json_bytes(st.session_state["run_manifest"]), "a2a_run_manifest.json", "application/json", width="stretch")
    right.download_button("Complete evidence ZIP", st.session_state["report_zip"], "a2a_evidence_bundle.zip", "application/zip", type="primary", width="stretch")
    summary_tiles([
        ("Candidates", len(ranked), "in this report"),
        ("Untiered", int(ranked["tier"].eq("Untiered").sum()), "required evidence missing"),
        ("With docking evidence", f'{int(docking["docking_status"].eq("Available").sum())} of {len(ranked)}', "needed for a tier"),
    ])
    columns = ["rank", "compound_name", "tier", "active_probability", "vina_affinity_kcal_mol", "developability_status"]
    st.dataframe(ranked[[c for c in columns if c in ranked]], hide_index=True, width="stretch",
        column_config={"rank": "Rank", "compound_name": "Candidate", "tier": "Review category", "developability_status": "Property filters",
                       "active_probability": st.column_config.NumberColumn("RF score", format="%.3f"),
                       "vina_affinity_kcal_mol": st.column_config.NumberColumn("Docking · kcal/mol", format="%.3f")})
    row = candidate_selector(ranked, key="candidate_report")
    st.markdown(f"**{row['compound_name']} · {row['tier']}**")
    st.write(row["tier_reason"])
    if pd.notna(row.get("cns_mpo")):
        st.text(f"CNS MPO {row['cns_mpo']:.2f} / 6 · RDKit descriptors · logD source {row['logd7_4_source']} · pKa source {row['pka_source']}")
        st.caption("[Wager et al. (2010)](https://doi.org/10.1021/cn100008c) · Descriptive only. Excluded from ranking.")
    else:
        st.caption("CNS MPO unavailable for this candidate. Review the inputs and sources in Step 4.")
    st.caption("Categories are workflow review aids. They do not reproduce the published C6 research tiers or constitute laboratory validation.")
    with st.expander("Evidence sources and review rules"):
        st.dataframe(summary, hide_index=True, width="stretch")
        st.caption("The ZIP includes the input structures, model scores, docking evidence, properties, report and run manifest.")
        st.dataframe(ranked, hide_index=True, width="stretch")
        st.json(st.session_state["run_manifest"], expanded=False)

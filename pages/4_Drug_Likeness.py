"""Transparent molecular-property filters with explicit CNS input requirements."""
import pandas as pd
import streamlit as st

from utils.demo_session import candidate_selector, csv_bytes, render_step_footer, require_compounds, save_result
from utils.molecule_drawer import render_molecule_2d
from utils.ui_style import render_workflow_page, render_badge_row, status_badge, summary_tiles
from utils.workflow import calculate_developability

from utils.cns_panel import input_form, practice_example, show_breakdown

render_workflow_page(4, "Early developability", "Check the Lipinski and Veber filters and inspect the six CNS MPO contributions.")
mode = st.radio("Property workspace", ["Candidate properties", "Illustrative CNS MPO example"], horizontal=True, label_visibility="collapsed", key="property_mode")
if mode == "Illustrative CNS MPO example":
    practice_example()
    st.stop()

compounds = require_compounds()


def compute_properties(edits):
    inputs = compounds.copy()
    for cid, properties in edits.items():
        mask = inputs["compound_id"].astype(str).eq(cid)
        for field, value in properties.items():
            if field not in inputs:
                if field.endswith("_source") and "cns_input_source" in inputs:
                    inputs[field] = inputs["cns_input_source"]
                else:
                    inputs[field] = None
            inputs[field] = inputs[field].astype(object)
            inputs.loc[mask, field] = value
    result = calculate_developability(inputs)
    save_result("developability", result, {"origin": "Computed in this session",
        "method": "RDKit molecular descriptors; Lipinski and Veber rules",
        "cns_mpo_edits": edits})
    st.session_state["mpo_entries"] = edits
    st.rerun()


if "druglikeness_df" not in st.session_state:
    st.write(f"**{len(compounds)} structures** · Local calculation of molecular weight, lipophilicity, polar surface area, hydrogen bonding and rotatable bonds.")
    st.caption("Optional CNS MPO requires supplied logD at pH 7.4 and basic pKa. Missing inputs remain blank.")
if st.button("Calculate molecular properties", type="secondary" if "druglikeness_df" in st.session_state else "primary", key="run_properties"):
    try:
        compute_properties(st.session_state.get("mpo_entries", {}))
    except (ValueError, RuntimeError) as exc:
        st.error(f"Molecular properties could not be calculated: {exc}")

if "druglikeness_df" in st.session_state:
    result = st.session_state["druglikeness_df"]
    summary, advance = st.columns([3, 2], vertical_alignment="center")
    with summary:
        st.subheader("Property filters")
        st.caption(st.session_state["developability_manifest"]["origin"] + " · RDKit")
    if advance.button("Continue to report →", type="primary", width="stretch", key="continue_4"):
        st.switch_page("pages/5_Consensus_Ranking.py")
    summary_tiles([
        ("Pass both filters", int(result["developability_status"].eq("Pass").sum()), "Lipinski and Veber"),
        ("Needs review", int(result["developability_status"].eq("Review").sum()), "one or more filters"),
        ("CNS MPO available", f'{int(result["cns_mpo"].notna().sum())} of {len(result)}', "needs logD and pKa with sources"),
    ])
    columns = ["compound_name", "developability_status", "mw", "logp", "tpsa", "cns_mpo", "compound_id"]
    st.dataframe(result[columns], hide_index=True, width="stretch",
        column_config={"compound_name": "Candidate", "compound_id": "Candidate ID", "developability_status": "Filters",
                       "cns_mpo": st.column_config.NumberColumn("CNS MPO", format="%.2f"),
                       "mw": st.column_config.NumberColumn("MW · g/mol", format="%.2f"),
                       "logp": st.column_config.NumberColumn("cLogP", format="%.2f"),
                       "tpsa": st.column_config.NumberColumn("TPSA · Å²", format="%.2f")})
    row = candidate_selector(result, key="mpo_subject")
    changes = input_form(row)
    if changes is not None:
        compute_properties({**st.session_state.get("mpo_entries", {}), row["compound_id"]: changes})
    if pd.isna(row["cns_mpo"]):
        st.info("No saved score yet. Both values and their sources are required along with the four RDKit descriptors.")
    else:
        summary_tiles([("Saved CNS MPO", f"{row['cns_mpo']:.2f} / 6", "six contributions, 0 to 6")])
    show_breakdown(row)
    picture, profile = st.columns([1, 2])
    with picture:
        render_molecule_2d(row["canonical_smiles"], caption=row["compound_name"], width=340, height=250)
    with profile:
        def filter_label(value):
            if pd.isna(value):
                return "Unavailable"
            return "Pass" if value else "Review"

        render_badge_row([
            status_badge("Lipinski", filter_label(row["lipinski_pass"]), "info"),
            status_badge("Veber", filter_label(row["veber_pass"]), "info"),
        ])
        if row["developability_status"] != "Unavailable":
            st.caption(f"Hydrogen bond donors {row['hbd']:.0f} · Acceptors {row['hba']:.0f} · Rotatable bonds {row['rotatable_bonds']:.0f}")
    with st.expander("Filter definitions and complete output"):
        st.markdown("**Lipinski:** no more than one violation among MW ≤ 500, calculated LogP ≤ 5, HBD ≤ 5 and HBA ≤ 10.\n\n**Veber:** rotatable bonds ≤ 10 and TPSA ≤ 140 Å².\n\n**CNS MPO:** optional six-component desirability score; it is not a BBB permeability measurement.")
        st.dataframe(result, hide_index=True, width="stretch")
    st.download_button("Download molecular properties CSV", csv_bytes(result), "a2a_molecular_properties.csv", "text/csv")
    render_step_footer(4)
else:
    st.caption("Run the calculation to populate the property evidence used in Step 5.")

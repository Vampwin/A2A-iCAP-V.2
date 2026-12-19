"""Small, state-aware guide for the five-step scientific evidence workflow."""
import streamlit as st

STEPS = {
    1: ("Add candidates", "compound_df", ["Load the public reference structures, paste a SMILES or upload a CSV.", "Review structure validation before saving candidates."]),
    2: ("Run the AI screen", "ml_result_df", ["Run the bundled Random Forest on the saved structures.", "Review its score and descriptor coverage; neither establishes antagonism."]),
    3: ("Add docking evidence", "docking_df", ["Import results with matching compound IDs and structures, or use the recorded reference run.", "If no docking is available, record that gap explicitly."]),
    4: ("Calculate properties", "druglikeness_df", ["Calculate Lipinski and Veber property checks.", "CNS MPO requires supplied logD at pH 7.4 and pKa values."]),
    5: ("Export the evidence report", "consensus_df", ["Build the report from the evidence currently available.", "Download its CSV and run manifest to preserve settings and provenance."]),
}


def init_wizard():
    return None


def render_wizard_sidebar(current_step: int | None = None):
    with st.sidebar:
        completed = sum(key in st.session_state for _, key, _ in STEPS.values())
        st.progress(completed / len(STEPS), text=f"{completed} of 5 steps saved")
        if current_step in STEPS:
            with st.expander("Guide for this step"):
                for action in STEPS[current_step][2]:
                    st.write(action)

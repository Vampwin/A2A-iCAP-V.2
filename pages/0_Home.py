"""Screening overview and entry point for the public reference walkthrough."""
import base64
import streamlit as st

from utils.auth import get_auth_state, render_sidebar_user
from utils.demo_session import ROOT, is_demo_mode, load_demo_compounds
from utils.molecule_drawer import molecule_to_svg
from utils.ui_style import apply_poster_style, render_dynamic_logo, render_glossary_sidebar
from utils.wizard import render_wizard_sidebar

sb, signed_in = get_auth_state()
apply_poster_style()
if signed_in:
    render_sidebar_user(sb)
    render_wizard_sidebar()
else:
    st.sidebar.caption("Sign in to use the research workspace.")
render_glossary_sidebar()

with st.container(key="intro"):
    copy, visual = st.columns([1.2, 1], vertical_alignment="center", gap="medium")
    with copy:
        st.caption("A₂A-iCAP   /   LOCAL DEMO" if is_demo_mode() else "A₂A-iCAP   /   RESEARCH WORKSPACE")
        st.title("A₂A receptor screening", anchor=False)
        st.write("Compare candidate structures, review the evidence for each molecule and export a shortlist for follow-up.")
        if st.button("Open screening workspace", type="primary", key="hero_screening_cta", icon=":material/arrow_forward:", icon_position="right"):
            st.switch_page("pages/1_Compound_Input.py")
    with visual:
        assets = ROOT / "assets"
        if not render_dynamic_logo(str(assets / "logo_animation.mp4"), max_width="520px",
                                   still_path=str(assets / "logo_animation_still.webp")):
            st.image(str(assets / "a2a_icap_logo.png"), width="stretch")

st.subheader("What the walkthrough shows", anchor=False)
st.write("Start with caffeine, adenosine and istradefylline from the public reference set, or bring your own SMILES or CSV.")
with st.expander("View the istradefylline reference structure"):
    try:
        references = load_demo_compounds()
        reference = references.loc[references["compound_id"] == "DEMO-ISTRADEFYLLINE"].iloc[0]
        svg = molecule_to_svg(reference["canonical_smiles"], 500, 222)
        image = base64.b64encode(svg.encode()).decode()
        st.html(f'<figure class="structure"><img alt="Istradefylline molecular structure" src="data:image/svg+xml;base64,{image}"><figcaption>Istradefylline · PubChem CID {int(reference["pubchem_cid"])}</figcaption></figure>')
    except (OSError, ValueError, KeyError, IndexError, RuntimeError):
        st.caption("Reference structure unavailable.")
with st.container(key="sources"):
    for col, label, title, detail in zip(st.columns(3), ["Computed locally", "Recorded replay", "Computed locally"],
            ["Activity screen", "Docking poses", "Property filters"],
            ["Run the bundled Random Forest and inspect descriptor coverage.",
             "Review saved Vina poses for the three references using a 5IU4-derived receptor.",
             "Check Lipinski and Veber rules. CNS MPO also needs supplied logD and pKa."]):
        with col:
            st.caption(label)
            st.markdown(f"**{title}**")
            st.write(detail)
with st.expander("How to interpret the evidence"):
    st.write("The demonstration model and descriptor coverage check have a separate validation scope from the research KNIME classifier. Binding predictions cannot establish antagonism. Property filters cannot establish brain exposure or safety.")
    st.write("Vina categories are exploratory. Imported GNINA evidence uses separate demonstration rules. Missing required evidence leaves a candidate untiered. Experimental confirmation is essential.")
    st.write("Download the final ZIP for the evidence tables and run manifest before ending this session.")
st.divider()
affiliation, supporter = st.columns([3, 1])
with affiliation:
    st.markdown("**Faculty of Pharmaceutical Sciences, Chulalongkorn University**")
    st.caption("Center of Excellence in Natural Products for Ageing and Chronic Diseases")
with supporter:
    st.image(str(ROOT / "assets" / "ai_longevity_logo.jpg"), width=135)
    st.caption("AI Longevity Co., Ltd.")

"""Candidate input: validated structures, explicit exclusions, stable identities."""
import json
from urllib.parse import quote
from urllib.request import urlopen

import pandas as pd
import streamlit as st

from utils.demo_session import (ROOT, candidate_selector, commit_compounds, csv_bytes,
    load_demo_compounds, read_csv_upload, render_step_footer, validate_compounds)
from utils.molecule_drawer import render_molecule_2d
from utils.ui_style import render_workflow_page

render_workflow_page(1, "Add candidates", "Start with the public reference set or add your own molecules. Each structure gets a stable ID for matching evidence.")



def clear_pending():
    st.session_state.pop("pending_candidates", None)


def save_candidates(frame, source, excluded=0):
    commit_compounds(frame, source=source, rejected_count=excluded)
    st.session_state.pop("pending_candidates", None)
    st.rerun()


def validate_and_save(raw, source):
    st.session_state.pop("pending_candidates", None)
    try:
        valid, invalid = validate_compounds(raw)
    except ValueError as exc:
        st.error(str(exc))
        return
    if valid.empty:
        st.error("No valid structures were found. The saved workspace has not changed.")
        st.dataframe(invalid, hide_index=True, width="stretch")
    elif not invalid.empty:
        st.session_state["pending_candidates"] = {"valid": valid, "invalid": invalid, "source": source}
    else:
        save_candidates(valid, source)


has_result = "compound_df" in st.session_state
with st.expander("Replace candidates") if has_result else st.container():
    if has_result:
        st.caption("Saving a set clears all previous results and the report. Download any work you want to keep first.")
    source_mode = st.radio("Input source", ["Public reference set", "Paste SMILES", "Upload CSV", "PubChem lookup (online)"],
        horizontal=True, key="input_source_mode",
        on_change=clear_pending)

    if source_mode == "Public reference set":
        demo = load_demo_compounds()
        st.write("These three PubChem structures contain no activity labels. Step 2 calculates their model scores locally.")
        st.dataframe(demo[["compound_name", "molecular_formula", "pubchem_cid", "compound_id"]], hide_index=True, width="stretch",
            column_config={"compound_name": "Candidate", "molecular_formula": "Formula", "pubchem_cid": "PubChem CID", "compound_id": "Candidate ID"})
        action, download = st.columns([1, 1])
        with action:
            if st.button("Load public reference set", type="primary", key="load_demo_compounds", width="stretch"):
                save_candidates(demo, "Bundled public reference structures · PubChem")
        with download:
            st.download_button("Download example input CSV", (ROOT / "data" / "demo_compounds.csv").read_bytes(),
                "demo_compounds.csv", "text/csv", width="stretch")
        st.caption("Structure sources: [Caffeine · CID 2519](https://pubchem.ncbi.nlm.nih.gov/compound/2519), [Adenosine · CID 60961](https://pubchem.ncbi.nlm.nih.gov/compound/60961), [Istradefylline · CID 5311037](https://pubchem.ncbi.nlm.nih.gov/compound/5311037). No expected activity labels are included.")

    elif source_mode == "Paste SMILES":
        with st.form("smiles_input"):
            name = st.text_input("Candidate name", placeholder="My candidate", key="input_name")
            smiles = st.text_area("SMILES", placeholder="Paste one molecular structure", key="input_smiles")
            submitted = st.form_submit_button("Validate and save candidate", type="primary")
        if submitted:
            validate_and_save(pd.DataFrame([{"compound_name": name, "canonical_smiles": smiles}]), "User-entered SMILES")

    elif source_mode == "Upload CSV":
        st.write("Use a name column and a SMILES column. An optional unique `compound_id` links external evidence. Optional `logd7_4` and `pka` columns enable CNS MPO calculation.")
        upload = st.file_uploader("Candidate CSV · UTF-8, up to 10 MB", type=["csv"], key="input_csv",
            on_change=clear_pending)
        if upload is not None:
            try:
                raw = read_csv_upload(upload)
                columns = list(raw.columns)
                st.dataframe(raw.head(10), hide_index=True, width="stretch")
                name_default = next((c for c in ["compound_name", "name", "Name"] if c in columns), columns[0])
                smiles_default = next((c for c in ["canonical_smiles", "smiles", "SMILES"] if c in columns), columns[-1])
                left, right = st.columns(2)
                name_col = left.selectbox("Candidate name column", columns, index=columns.index(name_default), on_change=clear_pending)
                smiles_col = right.selectbox("SMILES column", columns, index=columns.index(smiles_default), on_change=clear_pending)
                provided_ids = st.checkbox("Use the CSV's compound_id values", value=True, on_change=clear_pending) if "compound_id" in raw else False
                if name_col == smiles_col:
                    st.warning("Choose a different column for names and structures.")
                if st.button("Validate CSV", type="primary", disabled=name_col == smiles_col):
                    mapped = raw.copy()
                    mapped["compound_name"] = raw[name_col]
                    mapped["canonical_smiles"] = raw[smiles_col]
                    if not provided_ids:
                        mapped = mapped.drop(columns=["compound_id"], errors="ignore")
                    validate_and_save(mapped, f"Uploaded CSV: {upload.name}")
            except ValueError as exc:
                st.error(str(exc))

    else:
        st.info("This optional lookup contacts PubChem. The reference set and SMILES/CSV inputs work offline.")
        with st.form("pubchem_input"):
            query = st.text_input("Compound name or CAS number", key="pubchem_query")
            search = st.form_submit_button("Look up structure")
        if search:
            if not query.strip():
                st.error("Enter a compound name or CAS number.")
            else:
                try:
                    url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{quote(query.strip(), safe='')}/property/IsomericSMILES,MolecularFormula/JSON"
                    with st.spinner("Looking up the public structure…"):
                        with urlopen(url, timeout=12) as response:
                            records = json.load(response)["PropertyTable"]["Properties"]
                    if len(records) != 1:
                        st.error("PubChem returned multiple structures. Use a specific CID or paste the intended SMILES instead.")
                    else:
                        record = records[0]
                        structure = record.get("SMILES", record.get("IsomericSMILES", record.get("CanonicalSMILES", "")))
                        validate_and_save(pd.DataFrame([{"compound_name": query.strip(), "canonical_smiles": structure,
                            "pubchem_cid": record["CID"], "source_url": f"https://pubchem.ncbi.nlm.nih.gov/compound/{record['CID']}"}]), f"PubChem lookup: {query.strip()}")
                except Exception:
                    st.error("PubChem could not resolve this request. Check the identifier, or use SMILES/CSV input to continue offline.")

pending = st.session_state.get("pending_candidates")
if pending:
    st.warning(f"{len(pending['invalid'])} invalid rows need attention. The saved candidates are unchanged.")
    st.caption(f"Pending import: {pending['source']}")
    st.dataframe(pending["invalid"], hide_index=True, width="stretch")
    st.download_button("Download rejected rows", csv_bytes(pending["invalid"]), "rejected_candidates.csv", "text/csv")
    if st.button(f"Save {len(pending['valid'])} valid candidates and exclude {len(pending['invalid'])} invalid rows", type="primary"):
        save_candidates(pending["valid"], pending["source"], len(pending["invalid"]))

if "compound_df" in st.session_state:
    frame = st.session_state["compound_df"]
    summary, advance = st.columns([3, 2], vertical_alignment="center")
    with summary:
        st.subheader(f"Saved structures · {len(frame)}")
        st.caption(st.session_state["input_manifest"]["source"])
    if advance.button("Continue to AI screen →", type="primary", width="stretch", key="continue_1"):
        st.switch_page("pages/2_ML_Prediction.py")
    if frame["canonical_smiles"].duplicated().any():
        st.info("Some candidates have identical structures. They remain separate records with distinct IDs.")
    st.dataframe(frame[["compound_name", "status", "compound_id", "canonical_smiles"]], hide_index=True, width="stretch",
        column_config={"compound_name": "Candidate", "status": "Validation", "compound_id": "Candidate ID", "canonical_smiles": "Canonical SMILES"})
    row = candidate_selector(frame, key="candidate_input")
    structure, details = st.columns([1, 2])
    with structure:
        render_molecule_2d(row["canonical_smiles"], caption=row["compound_name"], width=340, height=230)
    with details:
        st.markdown(f"**{row['molecular_formula']}** · {row['molecular_weight']:.2f} g/mol")
        st.code(row["canonical_smiles"], language=None)
        st.caption("Canonical isomeric SMILES; supplied stereochemistry, charges and fragments are retained.")
        if row.get("structure_note"):
            st.warning(row["structure_note"])
    render_step_footer(1)

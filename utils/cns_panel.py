"""Step 4 CNS MPO controls. Practice data never enter the candidate workflow."""
import math

import pandas as pd
import streamlit as st

from utils.workflow import CNS_MPO_SOURCE, cns_mpo_components

LABELS = {"logp": "cLogP", "logd7_4": "logD at pH 7.4", "mw": "MW (g/mol)",
          "tpsa": "TPSA (Å²)", "hbd": "H-bond donors", "pka": "Most basic pKa"}
SUPPLIED = ("logd7_4", "pka")


def show_breakdown(row, *, practice=False):
    rows = []
    for key, label in LABELS.items():
        source = row.get(key + "_source") if key in SUPPLIED else "RDKit · local calculation"
        rows.append({"Property": label, "Input": row.get(key),
                     "Contribution": row.get("cns_component_" + key),
                     "Source": "Illustrative input" if practice else source})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
        "Input": st.column_config.NumberColumn(format="%.4g"),
        "Contribution": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.3f")})
    st.markdown(f"[Wager et al., ACS Chemical Neuroscience (2010)]({CNS_MPO_SOURCE}) · "
                "Six equally weighted contributions, each from 0 to 1. The total ranges from 0 to 6.")
    st.caption("CNS MPO describes a property profile. It does not predict brain exposure or affect the ranking.")
    with st.expander("How the six contributions are calculated"):
        st.write("Each decreasing curve gives 1 up to the first value and 0 at or above the second. "
                 "Values between them follow a straight line.")
        st.markdown("- cLogP 3 to 5 · logD₇.₄ 2 to 4 · MW 360 to 500 g/mol\n"
                    "- Hydrogen bond donors 0.5 to 3.5 · most basic pKa 8 to 10")
        st.write("TPSA rises linearly from 0 at 20 Å² to 1 at 40 Å², stays at 1 through 90 Å², "
                 "then falls linearly to 0 at 120 Å². Outside that range it contributes 0.")
        st.caption("The original work used calculated properties. Different descriptor software or measured inputs can change the result. Totals use unrounded contributions.")


def practice_example():
    st.subheader("Illustrative CNS MPO calculator")
    st.info("Fictional property values for practice only. No molecule is assigned. This example stays out of the report and exports.")
    vals = dict(logp=4., mw=430., tpsa=60., hbd=2)
    left, right = st.columns(2)
    vals["logd7_4"] = left.number_input("Illustrative logD at pH 7.4", value=3., step=.1, key="practice_logd")
    vals["pka"] = right.number_input("Illustrative most basic pKa", value=9., step=.1, key="practice_pka")
    try:
        parts = cns_mpo_components(**vals)
    except ValueError as exc:
        st.warning(str(exc))
        return
    st.metric("Illustrative score", f"{sum(parts.values()):.2f} / 6")
    show_breakdown({**vals, **{"cns_component_" + k: v for k, v in parts.items()}}, practice=True)


def input_form(row):
    """Return explicit edits only on submission. Blank fields remove saved values."""
    cid = row["compound_id"]
    st.subheader("CNS MPO")
    st.text(f"{row['compound_name']} · {cid}")
    st.caption("Enter measured or calculated values and cite the source or method for each. Leave unknown values blank. Saving replaces this candidate’s inputs and clears any previous report.")
    values = {}
    with st.form(f"mpo_form_{cid}"):
        for col, field in zip(st.columns(2), SUPPLIED):
            with col:
                value = row.get(field)
                source = row.get(field + "_source")
                raw = st.text_input(LABELS[field], value="" if pd.isna(value) else str(value),
                                    key=f"mpo_{field}_{cid}", placeholder="Unknown").strip()
                source = st.text_input("logD source" if field == "logd7_4" else "pKa source",
                                       value="" if pd.isna(source) else str(source),
                                       key=f"mpo_{field}_source_{cid}", placeholder="Reference or software version").strip()
                values[field] = raw
                values[field + "_source"] = source if raw else ""
        submitted = st.form_submit_button("Save inputs and calculate CNS MPO", type="primary")
    if not submitted:
        return None
    for field in SUPPLIED:
        if not values[field]:
            values[field] = None
            continue
        try:
            values[field] = float(values[field])
            if not math.isfinite(values[field]):
                raise ValueError
        except ValueError:
            st.error(f"Enter a finite number for {LABELS[field]} or leave it blank. Saved results are unchanged.")
            return None
        if values[field + "_source"].lower() in ("", "not supplied", "nan", "none"):
            st.error(f"Add the source for {LABELS[field]}. Saved results are unchanged.")
            return None
    return values

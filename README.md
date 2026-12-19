# Aâ‚‚A-iCAP Â· demonstration edition

![Aâ‚‚A-iCAP logo](assets/a2a_icap_logo.png)

A local, five-step demonstration of evidence-aware compound screening for team
**iCAP Â· IBEC26-37**. The application calculates molecular features, runs the
bundled Random Forest, attaches structure-matched docking evidence, computes
molecular-property filters, and exports an auditable evidence report.

**This checkout is a demonstrable software workflow. The bundled legacy RF,
descriptor-range check and local ranking rules have not been shown to reproduce
the frozen KNIME research pipeline or its reported benchmark metrics.** Historical
research findings belong to their own source datasets, protocol versions and
presentation evidence. They are not regenerated merely by running this app.

## Quick start

The complete reference walkthrough works offline after installation. It uses
three public structures and archived **actual Vina calculations** with poses,
logs and checksums. RF inference and molecular-property calculations run when
you click their buttons. Docking replay is explicitly labelled as recorded.

**Tested environment:** CPython **3.12.16 on Linux**. The original repository's
`runtime.txt` specifies Python 3.11; that hosted deployment declaration is retained.
Use Python 3.12 and the pinned demonstration requirements for this edition.
Windows launch scripts are supplied, but Windows live docking has not been tested.

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-demo.txt
.\.venv\Scripts\python.exe launch_demo.py
```

After setup, `start_demo.bat` selects `.venv\Scripts\python.exe`. An existing
alternative interpreter can be selected with `--python` or the `A2A_PYTHON`
environment variable. No activation step is required.

### Linux or macOS

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-demo.txt
.venv/bin/python launch_demo.py
```

After setup, `./start_demo.sh` selects `.venv/bin/python`. macOS package installation
and live docking have not been independently tested in this revision.

The launcher checks dependencies, model artifacts, recorded data and the backend
before opening **http://127.0.0.1:8501**. It enables local demonstration mode for
that process only. No Supabase project, login, secrets file, external account or
network lookup is needed. Press **Ctrl+C** to stop.

The launcher and start scripts **do not install packages automatically**.
`requirements.txt` remains the legacy hosted dependency file; use
`requirements-demo.txt` for this tested local setup, rather than installing both
into the same environment.

```bash
# Check the chosen environment without starting the web server.
python launch_demo.py --python /path/to/venv/bin/python --check-only

# Use a different local port; useful if another app is using 8501.
python launch_demo.py --python /path/to/venv/bin/python --port 8502

# Machine-readable diagnostic report.
python scripts/demo_doctor.py --json
```

See the demo guide in the local release bundle for the exact rehearsal clicks, expected
reference results, export contents and answers to likely judge questions.

## What the five steps do

| Step | Calculation or action | Evidence boundary |
|---|---|---|
| 1 Â· Add candidates | Parse and canonicalize isomeric SMILES; assign unique IDs; retain charges, fragments and supplied stereo | Invalid rows are shown explicitly; no hidden structure replacement or pH-state enumeration |
| 2 Â· AI target screen | Shipped sklearn RF; 1,024 RDKit path-fingerprint bits plus 72 descriptors, in stored order | RF class score is not a calibrated binding probability or proof of antagonism |
| 3 Â· Docking evidence | Replay the bundled recorded Vina output, import GNINA/Vina CSV, run local Vina, or retain missing evidence | Vina never produces a synthetic GNINA CNN score; imported results must match both compound ID and structure |
| 4 Â· Early developability | RDKit MW/cLogP/TPSA/HBD/HBA/rotatable bonds; explicit Lipinski and Veber filters | Property filters do not establish ADME, safety or brain exposure |
| 5 Â· Evidence report | Transparent rules, within-method ranks, candidate reasons, CSV/JSON/ZIP export | Missing required evidence remains Untiered; Vina receives separate exploratory categories |

A changed candidate set clears dependent results. Changed ML cutoffs clear its
scores and the combined report. Joins use unique compound IDs and molecular
hashes, so repeated display names cannot cross-match different structures.

### Model and coverage contract

The artifact is `RandomForestClassifier`, loaded with **scikit-learn 1.8.0**.
Its current repository feature contract uses **RDKit path fingerprints** (1â€“7
bonds, 1,024 bits), not the research Morgan representation. The app does not
substitute fingerprint types or claim that the original KNIME weights have been
recovered. Unknown features, invalid molecules and non-finite descriptors are
rejected or made unavailable; they are never treated as valid all-zero chemistry.

The default RF score bands come from `models/threshold.json`: **Active â‰¥ 0.50**,
**Possible 0.40â€“<0.50**, and **Inactive < 0.40**. These thresholds describe this
artifact and differ from other research configurations. Their validity for
prospective use is not established here.

The supplied reference stores 72 descriptor minimum/maximum intervals. With
**all 72 values available**, the app labels the fraction inside those intervals:
**high â‰¥90%**, **partial 75â€“<90%**, **low <75%**. Missing reference values make
coverage unavailable. This is a univariate range heuristic; it cannot measure
fingerprint similarity, calibration or model uncertainty.

### Local demonstration categories

These rules are implemented in [`utils/workflow.py`](utils/workflow.py) and
written into every run manifest. They replace the former compensating weighted
score; strong values in other columns cannot conceal missing evidence.

| Evidence method | Category | Exact local rule |
|---|---|---|
| GNINA import | Demo Tier 1 | Active RF band + high descriptor coverage + GNINA gate + property filters |
| GNINA import | Demo Tier 2 | Active/Possible RF band + GNINA gate + property filters; Tier 1 not met |
| GNINA import | Demo Tier 3 | Other candidates with all required evidence present |
| Vina | Exploratory priority | Active RF band + high descriptor coverage + Vina gate + property filters |
| Vina | Exploratory review | Other candidates with complete Vina evidence |
| Any method | Untiered | Missing/invalid RF, descriptor coverage, docking or required properties |

The **GNINA local gate** uses the same selected pose's CNNscore â‰¥0.65 and
minimized affinity â‰¤âˆ’7.4 kcal/mol. The **Vina exploratory gate** is affinity
â‰¤âˆ’7.5 kcal/mol. Multiple GNINA poses are selected by highest CNNscore, then
lowest affinity; Vina selects lowest affinity. Values from different poses are
never combined to pass a gate. These are review heuristics, not the published C6
tiers. Methods are not placed into a shared cross-engine ranking.

The property filter permits at most one Lipinski violation among MWâ‰¤500,
cLogPâ‰¤5, HBDâ‰¤5 and HBAâ‰¤10, and also requires rotatable bondsâ‰¤10 and TPSAâ‰¤140 Ã…Â².
CNS MPO is optional and descriptive: its six desirability curves use RDKit
cLogP/MW/TPSA/HBD plus explicitly supplied `logd7_4` and most-basic `pka`.
Supply each value and its source in Step 4 or upload them by CSV. Missing inputs or sources remain **Not computed**, and the score is not a BBB probability
or a local category gate. Curve reference: [Wager et al., 2010, DOI
10.1021/cn100008c](https://doi.org/10.1021/cn100008c). Different property-estimation
tools can yield different scores.

## Recorded demonstration and optional live docking

The bundled public structures are caffeine, adenosine and istradefylline, with
[PubChem source identifiers](data/demo_compounds_sources.json). They are a small
software walkthrough set, not a validation set or prospective discovery result.

The recorded replay uses Vina 1.2.7, Meeko 0.9.0, the bundled 5IU4-derived receptor,
a 22.5 Ã… grid, exhaustiveness 4, three poses, CPU 2 and fixed seed 20261219. Its
ligand preparation preserves supplied states; it does not enumerate pH states.
The archive retains real outputs and provenance in
[`data/demo_vina_manifest.json`](data/demo_vina_manifest.json).

**The receptor/grid is exploratory.** This demonstration does not repeat the
research redocking qualification, enrichment benchmark or receptor-selection
QC. Recorded affinities are computational outputs, not experimental affinity
measurements. They carry no GNINA CNN evidence.

For optional live Python Vina on a supported machine:

```bash
python -m pip install -r requirements-docking.txt
python scripts/demo_doctor.py --require-docking
```

Run these commands using the same virtual-environment interpreter as the app.
The normal presentation walkthrough needs none of these optional packages.
Python Vina/Meeko is preferred; a separately installed Vina/Open Babel CLI is
also supported by the runner. Live calls have bounded timeouts, isolated run
directories, verified score/pose consistency and recorded seeds/hashes. Failed
preparation, timeout or non-finite output produces missing evidence.

## Input and export formats

A candidate CSV requires a name column and a SMILES column. Optional unique
`compound_id` values can link external evidence. Optional `logd7_4`, `pka` and
`cns_input_source` record the inputs used for CNS MPO. Use `logd7_4_source` and `pka_source` for separate citations. A score requires both values and sources. Step 4 edits apply to the session and export to the property table. The illustrative example is isolated from reports. The UI supports up to
5,000 rows and 10 MB per interactive upload.

A docking CSV requires `compound_id` and either `canonical_smiles` or
`structure_sha256`. GNINA accepts `CNNscore`, `minimizedAffinity`, optional
`CNNaffinity` and `pose_id`; Vina accepts `vina_affinity_kcal_mol`. Step 3 supplies
an import template matched to the current structures. Names alone are rejected.

The final evidence ZIP contains candidate inputs, model scores, docking results,
properties, the report, a manifest and explanatory README. The manifest records
artifact hashes, exact software versions, cutoffs, structure handling, evidence
sources and rule definitions. It distinguishes replay, imported evidence and
newly calculated results.

## Verification and development

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
python scripts/demo_doctor.py
```

Tests exercise feature identity, model input width, invalid chemistry, partial
reference data, stale structure matches, unique joins, missing docking, CNS
input boundaries, UI state invalidation, offline exports, preparation failure,
non-finite scores, stale output files and worker/descendant timeouts. Process
fixtures in unit tests are isolated from the archived physical Vina calculations.

The original `verify_consensus.py`, `verify_featurisation.py` and
`validation_controls.py` scripts remain for historical source-data analysis.
They require the corresponding workbooks/training tables, which are not bundled.
Their presence does not reproduce reported research numbers or verify this
artifact's parity with those results.

## Files and provenance

| Location | Purpose |
|---|---|
| `app.py`, `pages/` | Streamlit navigation and five-step interface |
| `utils/workflow.py` | Evidence validation, live RF/properties, local rules and manifest |
| `utils/ml_features.py`, `utils/ad_assessment.py` | Fixed feature contract and descriptor-range coverage |
| `utils/vina_runner.py`, `utils/vina_worker.py` | Optional bounded Vina execution |
| `utils/demo_session.py` | Input validation, local session and invalidation boundaries |
| `models/` | Legacy artifacts and checksums; no original frozen KNIME weights |
| `data/demo_*` | Public structures, actual recorded outputs and provenance |
| `assets/` | Original repository logos and locally bundled viewer asset |
| `launch_demo.py`, `start_demo.*` | Explicit local-mode launch, without silent installation |
| `scripts/demo_doctor.py` | Readiness and integrity checks |

Project source retains its existing [LICENSE](LICENSE). Original asset ownership
and third-party notices remain with their sources. Commercial screening-library
structures and private research workbooks are not added to this demonstration.
The locally bundled 3D viewer includes its [third-party notice](assets/vendor/3Dmol-LICENSE.txt).

Local mode is intended for a rehearsal on the presenter's machine. The launcher
binds to loopback. Without explicit local-mode configuration, the existing
account boundary remains; this revision does not provision an account backend
or deploy the application publicly.

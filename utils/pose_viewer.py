"""Offline molecular pose viewer using the bundled BSD-licensed 3Dmol.js.

PDBQT is parsed directly: no Open Babel, CDN, PubChem or other network request.
Only the first (best-ranked) pose is displayed, matching the recorded score.
"""
from pathlib import Path
import json
import shlex
import streamlit.components.v1 as components
from utils.vina_runner import PROJECT_ROOT, get_shell_path, run_shell_command


def convert_pdbqt_to_pdb_with_obabel(input_pdbqt, output_pdb):
    """Legacy explicit conversion helper; the viewer itself does not need it."""
    input_pdbqt, output_pdb = Path(input_pdbqt), Path(output_pdb)
    if not input_pdbqt.is_file():
        raise FileNotFoundError(f"Docked pose file not found: {input_pdbqt}")
    output_pdb.unlink(missing_ok=True)
    command = f"obabel {shlex.quote(get_shell_path(input_pdbqt))} -O {shlex.quote(get_shell_path(output_pdb))}"
    returncode, stdout, stderr = run_shell_command(command, timeout=60)
    if returncode or not output_pdb.is_file() or not output_pdb.stat().st_size:
        raise RuntimeError(f"Ligand conversion failed: {stderr[-1500:]}")
    return output_pdb


def _read_project_file(path):
    path = Path(path)
    path = path if path.is_absolute() else PROJECT_ROOT / path
    if not path.is_file():
        raise FileNotFoundError(f"Structure file is not available: {path.name}")
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        raise ValueError(f"Structure file is empty: {path.name}")
    return text


def first_pose(pdbqt):
    lines = []
    for line in pdbqt.splitlines():
        if line.startswith("ENDMDL"):
            break
        lines.append(line)
    text = "\n".join(lines) + "\n"
    if not any(line.startswith(("ATOM  ", "HETATM")) for line in lines):
        raise ValueError("Docked pose contains no atom coordinates.")
    return text


def build_pose_viewer_html(receptor_pdb_path, ligand_pose_pdbqt_path, height=600):
    receptor = _read_project_file(receptor_pdb_path)
    ligand = first_pose(_read_project_file(ligand_pose_pdbqt_path))
    library = _read_project_file("assets/vendor/3Dmol-3.0.0-min.js")
    if not isinstance(height, int) or not 200 <= height <= 1200:
        raise ValueError("Viewer height must be an integer from 200 to 1200.")
    # JSON-escape input so even adversarial structure remarks cannot escape script.
    receptor_json = json.dumps(receptor).replace("<", "\\u003c")
    ligand_json = json.dumps(ligand).replace("<", "\\u003c")
    library = library.replace("</script", "<\\/script")
    return f"""<!doctype html><html><head><meta charset="utf-8">
<style>html,body{{margin:0;overflow:hidden;font:14px system-ui;color:#344054}}#a2a-pose{{height:{height}px;position:relative;width:100%;background:#fff;border-radius:10px}}#error{{padding:16px}}#error:empty{{padding:0}}</style>
</head><body><div id="a2a-pose" aria-label="Recorded molecular docking pose"></div><div id="error"></div>
<script>
// 3Dmol zooms on wheel, which swallows the scroll and traps the reader at this
// frame, and a frame with scrolling="no" does not pass the scroll to the page
// on its own. Take the event before 3Dmol sees it and scroll the page instead.
// Drag still rotates the pose.
window.addEventListener("wheel", function (e) {{
  e.stopPropagation();
  try {{
    var doc = window.parent.document;
    var main = doc.querySelector(".stMain") || doc.scrollingElement;
    var step = e.deltaMode === 1 ? 16 : (e.deltaMode === 2 ? main.clientHeight : 1);
    main.scrollTop += e.deltaY * step;
    e.preventDefault();
  }} catch (err) {{ /* no access to the page: leave the browser's own behaviour */ }}
}}, {{capture: true, passive: false}});
</script>
<script>{library}</script>
<script>
try {{
  const viewer = $3Dmol.createViewer(document.getElementById("a2a-pose"), {{backgroundColor:"white"}});
  viewer.addModel({receptor_json}, "pdb");
  viewer.setStyle({{model:0}}, {{cartoon:{{color:"#93c5d1",opacity:0.85}}}});
  viewer.addModel({ligand_json}, "pdbqt");
  viewer.setStyle({{model:1}}, {{stick:{{colorscheme:"magentaCarbon",radius:0.24}}}});
  viewer.addStyle({{model:0,within:{{distance:4.5,sel:{{model:1}}}}}}, {{stick:{{colorscheme:"grayCarbon",radius:0.10}}}});
  viewer.zoomTo({{model:1}}); viewer.zoom(0.65); viewer.render();
  window.__a2aPoseAtomCounts = [viewer.getModel(0).selectedAtoms({{}}).length, viewer.getModel(1).selectedAtoms({{}}).length];
}} catch (error) {{
  document.getElementById("a2a-pose").style.display = "none";
  document.getElementById("error").textContent = "3D view is unavailable in this browser. Use a browser with WebGL, or inspect the exported PDBQT pose.";
  window.__a2aPoseError = String(error);
}}
</script></body></html>"""


def render_docking_pose_3d(receptor_pdb_path="data/5IU4_final_aligned.pdb", ligand_pose_pdbqt_path=None, height=600):
    if not ligand_pose_pdbqt_path:
        components.html("<p>No docked ligand pose is available.</p>", height=80)
        return
    try:
        html = build_pose_viewer_html(receptor_pdb_path, ligand_pose_pdbqt_path, height)
    except (OSError, ValueError) as exc:
        import html as html_module
        components.html(f"<p>{html_module.escape(str(exc))}</p>", height=100)
        return
    components.html(html, height=height + 30, scrolling=False)

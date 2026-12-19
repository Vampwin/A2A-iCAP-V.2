"""Private subprocess entry point, so native Vina has a real time limit."""
from __future__ import annotations
import importlib.metadata
import json
import math
import sys
from pathlib import Path
from utils.vina_runner import (_external, convert_sdf_to_pdbqt_with_obabel,
                               generate_3d_ligand_sdf, get_shell_path,
                               parse_vina_best_affinity)


def main(request_file):
    request = json.loads(Path(request_file).read_text(encoding="utf-8"))
    cfg, paths = request["config"], request["paths"]
    generate_3d_ligand_sdf(request["canonical_smiles"], paths["ligand_sdf"])
    if request["engine"] == "python":
        from meeko import MoleculePreparation, PDBQTWriterLegacy
        from rdkit import Chem
        from vina import Vina
        mol = next(iter(Chem.SDMolSupplier(paths["ligand_sdf"], removeHs=False)))
        setups = MoleculePreparation().prepare(mol)
        if len(setups) != 1:
            raise ValueError("This demo requires exactly one prepared ligand representation.")
        pdbqt, success, error = PDBQTWriterLegacy.write_string(setups[0])
        if not success or not pdbqt.strip():
            raise ValueError(f"Meeko preparation failed: {error}")
        Path(paths["ligand_pdbqt"]).write_text(pdbqt, encoding="utf-8")
        engine = Vina(sf_name="vina", cpu=cfg["cpu"], seed=cfg["seed"], verbosity=1)
        engine.set_receptor(cfg["receptor_pdbqt"])
        engine.set_ligand_from_file(paths["ligand_pdbqt"])
        engine.compute_vina_maps(center=[cfg[f"center_{axis}"] for axis in "xyz"],
                                 box_size=[cfg[f"size_{axis}"] for axis in "xyz"])
        engine.dock(exhaustiveness=cfg["exhaustiveness"], n_poses=cfg["num_modes"])
        energies = engine.energies(n_poses=cfg["num_modes"], energy_range=cfg["energy_range"])
        if len(energies) == 0:
            raise RuntimeError("Vina returned no poses.")
        affinity = float(energies[0][0])
        engine.write_poses(paths["output_pose_pdbqt"], n_poses=cfg["num_modes"],
                           energy_range=cfg["energy_range"], overwrite=True)
        result = {"engine_version": importlib.metadata.version("vina"),
                  "preparation_engine": "RDKit + Meeko",
                  "preparation_version": importlib.metadata.version("meeko"),
                  "pose_energies_kcal_mol": [float(row[0]) for row in energies]}
    else:
        convert_sdf_to_pdbqt_with_obabel(paths["ligand_sdf"], paths["ligand_pdbqt"])
        version = _external(["vina", "--version"], timeout=10)
        if version.returncode:
            raise RuntimeError("Vina executable is unavailable.")
        args = ["vina", "--receptor", get_shell_path(cfg["receptor_pdbqt"]),
                "--ligand", get_shell_path(paths["ligand_pdbqt"])]
        for field in ("center_x", "center_y", "center_z", "size_x", "size_y", "size_z", "exhaustiveness", "num_modes", "energy_range", "cpu", "seed"):
            args.extend([f"--{field}", str(cfg[field])])
        args.extend(["--out", get_shell_path(paths["output_pose_pdbqt"])])
        completed = _external(args, timeout=175)
        print(completed.stdout)
        print(completed.stderr, file=sys.stderr)
        if completed.returncode:
            raise RuntimeError("Vina CLI failed; inspect the calculation log.")
        affinity = parse_vina_best_affinity(completed.stdout, paths["output_pose_pdbqt"])
        result = {"engine_version": (version.stdout or version.stderr).strip(),
                  "preparation_engine": "RDKit + Open Babel"}
    if affinity is None or not math.isfinite(affinity):
        raise RuntimeError("Vina score was missing or non-finite.")
    result["vina_affinity_kcal_mol"] = affinity
    Path(paths["worker_result"]).write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])

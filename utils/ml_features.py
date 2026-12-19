"""Features for the shipped legacy RF artifact (not the frozen KNIME C6 model).

Keep the 1,024-bit RDKit path fingerprint and the stored feature order unchanged.
The repository does not contain the original KNIME training workflow/weights needed
for parity with published research predictions. Invalid rows never get predicted.
"""

import numpy as np
import pandas as pd
from rdkit import Chem, DataStructs
from rdkit.Chem import Crippen, Lipinski, rdMolDescriptors
from rdkit.Chem.rdFingerprintGenerator import GetRDKitFPGenerator

FP_MIN_PATH = 1
FP_MAX_PATH = 7
FP_NBITS = 1024
FP_USE_CHIRALITY = False

_SCALAR_DESCRIPTORS = {
    "SlogP": Crippen.MolLogP,
    "TPSA": rdMolDescriptors.CalcTPSA,
    "NumHBD": Lipinski.NumHDonors,
    "NumHBA": Lipinski.NumHAcceptors,
    "NumAmideBonds": rdMolDescriptors.CalcNumAmideBonds,
    "NumHeteroAtoms": rdMolDescriptors.CalcNumHeteroatoms,
    "NumStereocenters": rdMolDescriptors.CalcNumAtomStereoCenters,
    "NumUnspecifiedStereocenters": rdMolDescriptors.CalcNumUnspecifiedAtomStereoCenters,
    "NumRings": rdMolDescriptors.CalcNumRings,
    "NumAromaticRings": rdMolDescriptors.CalcNumAromaticRings,
    "NumSaturatedRings": rdMolDescriptors.CalcNumSaturatedRings,
    "NumAliphaticRings": rdMolDescriptors.CalcNumAliphaticRings,
    "NumAromaticHeterocycles": rdMolDescriptors.CalcNumAromaticHeterocycles,
    "NumSaturatedHeterocycles": rdMolDescriptors.CalcNumSaturatedHeterocycles,
    "NumAliphaticHeterocycles": rdMolDescriptors.CalcNumAliphaticHeterocycles,
    "NumAromaticCarbocycles": rdMolDescriptors.CalcNumAromaticCarbocycles,
    "NumAliphaticCarbocycles": rdMolDescriptors.CalcNumAliphaticCarbocycles,
    "HallKierAlpha": rdMolDescriptors.CalcHallKierAlpha,
    "kappa3": rdMolDescriptors.CalcKappa3,
}
_ARRAY_DESCRIPTORS = {
    "slogp_VSA": (rdMolDescriptors.SlogP_VSA_, 12),
    "smr_VSA": (rdMolDescriptors.SMR_VSA_, 10),
    "peoe_VSA": (rdMolDescriptors.PEOE_VSA_, 14),
    "MQN": (rdMolDescriptors.MQNs_, 42),
}
SUPPORTED_FEATURES = frozenset(_SCALAR_DESCRIPTORS) | frozenset(
    f"{prefix}{i}" for prefix, (_, length) in _ARRAY_DESCRIPTORS.items()
    for i in range(1, length + 1)
) | frozenset(f"bitvector{i}" for i in range(FP_NBITS))


def safe_value(func, mol, default=np.nan):
    """A failed descriptor is missing, never silently a chemically meaningful zero."""
    try:
        value = float(func(mol))
        return value if np.isfinite(value) else default
    except (TypeError, ValueError, RuntimeError, OverflowError):
        return default


def calculate_descriptor_features(mol):
    features = {name: safe_value(func, mol) for name, func in _SCALAR_DESCRIPTORS.items()}
    for prefix, (func, length) in _ARRAY_DESCRIPTORS.items():
        try:
            values = func(mol)
        except (ValueError, RuntimeError, OverflowError):
            values = []
        for i in range(length):
            try:
                value = float(values[i])
                features[f"{prefix}{i + 1}"] = value if np.isfinite(value) else np.nan
            except (IndexError, TypeError, ValueError, OverflowError):
                features[f"{prefix}{i + 1}"] = np.nan
    return features


def calculate_fingerprint_bitvector(mol, min_path=FP_MIN_PATH, max_path=FP_MAX_PATH,
                                    n_bits=FP_NBITS):
    """RDKit path fingerprint used by the current repository's feature contract."""
    generator = GetRDKitFPGenerator(
        minPath=min_path, maxPath=max_path, fpSize=n_bits,
        useHs=True, branchedPaths=True, useBondOrder=True, numBitsPerFeature=2,
        countSimulation=False,
    )
    fp = generator.GetFingerprint(mol)
    arr = np.zeros((n_bits,), dtype=int)
    DataStructs.ConvertToNumpyArray(fp, arr)
    return {f"bitvector{i}": int(value) for i, value in enumerate(arr)}


# Compatibility alias only. This function produces a path fingerprint, not Morgan.
calculate_morgan_bitvector = calculate_fingerprint_bitvector


def validate_feature_names(feature_names):
    names = list(feature_names)
    if not names or any(not isinstance(name, str) for name in names):
        raise ValueError("The model feature schema must contain named features.")
    if len(names) != len(set(names)):
        raise ValueError("The model feature schema contains duplicate names.")
    unsupported = sorted(set(names) - SUPPORTED_FEATURES)
    if unsupported:
        raise ValueError("Unsupported model features: " + ", ".join(unsupported[:8]))
    return names


def calculate_ml_features_from_smiles(smiles_list, feature_names):
    """Return ordered features and a validity mask.

    Invalid/empty molecules and failed descriptors are marked False. Their zero
    placeholders maintain row alignment only; callers must exclude them from ML.
    An incompatible feature schema is an error, never padded with guessed zeros.
    """
    names = validate_feature_names(feature_names)
    rows, validity = [], []
    for smiles in smiles_list:
        mol = Chem.MolFromSmiles(smiles.strip()) if isinstance(smiles, str) and smiles.strip() else None
        valid = mol is not None and mol.GetNumAtoms() > 0
        if valid:
            combined = calculate_descriptor_features(mol)
            combined.update(calculate_fingerprint_bitvector(mol))
            row = [combined[name] for name in names]
            valid = bool(np.isfinite(np.asarray(row, dtype=float)).all())
        if not valid:
            row = [0.0] * len(names)
        rows.append(row)
        validity.append(valid)
    return (
        pd.DataFrame(rows, columns=names, dtype=float),
        pd.Series(validity, name="valid_smiles", dtype=bool),
    )

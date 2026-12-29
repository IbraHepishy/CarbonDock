"""Physicochemical descriptors and drug-likeness filtering for ligand series."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
from pathlib import Path
import subprocess
from typing import Any

from carbondock.chemistry.structure import StructureInfo
from carbondock.core.models import LigandDescriptors
from carbondock.core.paths import ToolRegistry

logger = logging.getLogger(__name__)


@dataclass
class FilterCriteria:
    """Filtering rules for pre-docking ligand library triage."""

    max_mw: float | None = 500.0
    max_logp: float | None = 5.0
    max_hbd: int | None = 5
    max_hba: int | None = 10
    max_tpsa: float | None = 140.0
    max_rot_bonds: int | None = 10
    max_lipinski_violations: int | None = 1
    max_heavy_atoms: int | None = 100
    min_qed: float | None = None
    min_fsp3: float | None = None
    exclude_pains: bool = False
    exclude_brenk: bool = False


_PAINS_CATALOG = None
_BRENK_CATALOG = None


def _get_pains_catalog():
    global _PAINS_CATALOG
    if _PAINS_CATALOG is None:
        from rdkit.Chem import FilterCatalog

        params = FilterCatalog.FilterCatalogParams()
        params.AddCatalog(FilterCatalog.FilterCatalogParams.FilterCatalogs.PAINS)
        _PAINS_CATALOG = FilterCatalog.FilterCatalog(params)
    return _PAINS_CATALOG


def _get_brenk_catalog():
    global _BRENK_CATALOG
    if _BRENK_CATALOG is None:
        from rdkit.Chem import FilterCatalog

        params = FilterCatalog.FilterCatalogParams()
        params.AddCatalog(FilterCatalog.FilterCatalogParams.FilterCatalogs.BRENK)
        _BRENK_CATALOG = FilterCatalog.FilterCatalog(params)
    return _BRENK_CATALOG


def _catalog_matches(mol, catalog) -> list[str]:
    try:
        matches = catalog.GetMatches(mol)
        seen: list[str] = []
        for entry in matches:
            desc = str(entry.GetDescription() or "alert").strip()
            if desc and desc not in seen:
                seen.append(desc)
        return seen
    except Exception:  # noqa: BLE001
        return []


_MORGAN_GENERATOR: Any = None


def morgan_fingerprint(mol: Any) -> Any:
    """Compute a Morgan (radius=2, 2048-bit) fingerprint via cached RDKit MorganGenerator."""
    global _MORGAN_GENERATOR
    try:
        if _MORGAN_GENERATOR is None:
            from rdkit.Chem import rdFingerprintGenerator

            _MORGAN_GENERATOR = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
        return _MORGAN_GENERATOR.GetFingerprint(mol)
    except Exception:  # noqa: BLE001
        from rdkit.Chem import AllChem

        allchem: Any = AllChem
        return allchem.GetMorganFingerprintAsBitVect(mol, 2, nBits=2048)


_morgan_fp = morgan_fingerprint


def compute_tanimoto_similarity(
    mol_or_smiles_a,
    mol_or_smiles_b,
) -> float | None:
    """Compute Morgan (radius=2, 2048-bit) Tanimoto similarity between two molecules or SMILES."""
    try:
        from rdkit import Chem, DataStructs
    except ImportError:
        return None

    def _to_mol(obj):
        if obj is None:
            return None
        if isinstance(obj, str):
            return Chem.MolFromSmiles(obj.strip())
        if isinstance(obj, Path):
            return _load_rdkit_mol(obj, None)
        return obj

    try:
        mol_a = _to_mol(mol_or_smiles_a)
        mol_b = _to_mol(mol_or_smiles_b)
        if mol_a is None or mol_b is None:
            return None
        fp_a = _morgan_fp(_neutralize_mol(Chem.RemoveHs(mol_a)))
        fp_b = _morgan_fp(_neutralize_mol(Chem.RemoveHs(mol_b)))
        return round(float(DataStructs.TanimotoSimilarity(fp_a, fp_b)), 3)
    except Exception:  # noqa: BLE001
        return None


def annotate_tanimoto_vs_reference(
    ligands,
    reference_path: Path | str | None = None,
    reference_smiles: str | None = None,
) -> None:
    """Populate ligand.descriptors.tanimoto_ref against a reference ligand file or SMILES."""
    try:
        from rdkit import Chem, DataStructs
    except ImportError:
        return
    ref_mol = _load_rdkit_mol(Path(reference_path) if reference_path else None, reference_smiles)
    if ref_mol is None:
        return
    try:
        ref_fp = _morgan_fp(_neutralize_mol(Chem.RemoveHs(ref_mol)))
    except Exception:  # noqa: BLE001
        return

    for lig in ligands:
        mol = None
        if lig.smiles:
            mol = _load_rdkit_mol(None, lig.smiles)
        if mol is None:
            for cand in (lig.prepared_pdb, lig.source_path):
                if cand is not None and Path(cand).is_file():
                    mol = _load_rdkit_mol(Path(cand), None)
                    if mol is not None:
                        break
        if mol is None:
            lig.descriptors.tanimoto_ref = None
            continue
        try:
            fp = _morgan_fp(_neutralize_mol(Chem.RemoveHs(mol)))
            lig.descriptors.tanimoto_ref = round(float(DataStructs.TanimotoSimilarity(ref_fp, fp)), 3)
        except Exception:  # noqa: BLE001
            lig.descriptors.tanimoto_ref = None


_MOL2_TWO_LETTER_ELEMENTS: dict[str, str] = {
    "CL": "Cl",
    "BR": "Br",
    "SI": "Si",
    "NA": "Na",
    "MG": "Mg",
    "FE": "Fe",
    "ZN": "Zn",
    "CA": "Ca",
    "SE": "Se",
    "AL": "Al",
    "CU": "Cu",
    "MN": "Mn",
    "CO": "Co",
    "NI": "Ni",
    "AS": "As",
    "LI": "Li",
    "AG": "Ag",
    "AU": "Au",
    "HG": "Hg",
    "PB": "Pb",
    "PT": "Pt",
    "PD": "Pd",
    "RU": "Ru",
    "RH": "Rh",
    "SN": "Sn",
    "TE": "Te",
    "SB": "Sb",
    "BI": "Bi",
    "BA": "Ba",
    "CS": "Cs",
    "SR": "Sr",
    "TI": "Ti",
    "CR": "Cr",
    "MO": "Mo",
    "GA": "Ga",
    "GE": "Ge",
    "IN": "In",
    "TL": "Tl",
    "CD": "Cd",
    "BE": "Be",
    "RB": "Rb",
}


def _normalize_mol2_text(text: str) -> str:
    """Normalize uppercase SYBYL two-letter element types (e.g. CL -> Cl) for RDKit."""
    out_lines: list[str] = []
    in_atom_block = False
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith("@<TRIPOS>"):
            in_atom_block = stripped.upper() == "@<TRIPOS>ATOM"
            out_lines.append(line)
            continue
        if in_atom_block and stripped:
            parts = line.split()
            if len(parts) >= 6:
                atype = parts[5]
                head, sep, tail = atype.partition(".")
                norm = _MOL2_TWO_LETTER_ELEMENTS.get(head.upper())
                if norm is not None and head != norm:
                    new_type = f"{norm}{sep}{tail}" if sep else norm
                    # Preserve spacing by replacing only the atom-type token at its column offset
                    idx = -1
                    pos = 0
                    for tok_i, tok in enumerate(parts):
                        found = line.find(tok, pos)
                        if tok_i == 5:
                            idx = found
                            break
                        pos = found + len(tok)
                    if idx >= 0:
                        line = line[:idx] + new_type + line[idx + len(atype) :]
        out_lines.append(line)
    return "".join(out_lines)


def _run_obabel_convert(
    ligand_path: Path,
    out_fmt: str,
    obabel_bin: Path | None = None,
) -> str | None:
    """Convert a ligand file to SDF or canonical SMILES text via Open Babel (no chdir)."""
    exe = obabel_bin or ToolRegistry().find_executable("obabel")
    if exe is None or not ligand_path.is_file():
        return None
    env = {**os.environ, "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS", "1")}
    run_kwargs: dict[str, object] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": 30,
        "env": env,
    }
    if os.name == "nt":
        run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run([str(exe), str(ligand_path), f"-o{out_fmt}"], **run_kwargs)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    return proc.stdout


def _obabel_convert_to_sdf(ligand_path: Path, obabel_bin: Path | None = None) -> str | None:
    """Convert a 3D ligand file (.pdb, .pdbqt, .mol2) to an SDF block with perceived bond orders."""
    sdf = _run_obabel_convert(ligand_path, "sdf", obabel_bin=obabel_bin)
    if sdf and "M  END" in sdf:
        return sdf
    return None


def _obabel_perceive_smiles(ligand_path: Path, obabel_bin: Path | None = None) -> str | None:
    """Perceive canonical SMILES for a ligand file via Open Babel."""
    out = _run_obabel_convert(ligand_path, "can", obabel_bin=obabel_bin)
    if not out:
        out = _run_obabel_convert(ligand_path, "smi", obabel_bin=obabel_bin)
    if not out:
        return None
    for line in out.splitlines():
        toks = line.strip().split()
        if toks:
            return toks[0]
    return None


def _neutralize_mol(mol):
    """Return an uncharged copy of an RDKit Mol so Lipinski/Crippen descriptors match neutral forms."""
    try:
        from rdkit.Chem.MolStandardize import rdMolStandardize

        return rdMolStandardize.Uncharger().uncharge(mol)
    except Exception:  # noqa: BLE001
        return mol


def _is_3d_conformer(mol) -> bool:
    """Return True only if mol has an actual 3D conformer (with non-zero Z depth)."""
    if mol.GetNumConformers() <= 0:
        return False
    conf = mol.GetConformer()
    if not conf.Is3D():
        return False
    return any(abs(conf.GetAtomPosition(i).z) > 1e-4 for i in range(mol.GetNumAtoms()))


def _load_rdkit_mol(ligand_path: Path | None, smiles: str | None, obabel_bin: Path | None = None):
    """Best-effort RDKit Mol loader with bond-order perception for PDB/PDBQT/MOL2."""
    try:
        from rdkit import Chem, RDLogger
    except ImportError:
        return None

    try:
        if smiles:
            mol = Chem.MolFromSmiles(smiles)
            if mol is not None:
                return mol

        if ligand_path is None or not ligand_path.is_file():
            return None

        ext = ligand_path.suffix.lower()
        if ext in {".sdf", ".sd", ".mol"}:
            return Chem.MolFromMolFile(str(ligand_path), removeHs=False)

        if ext in {".pdb", ".pdbqt"}:
            sdf_block = _obabel_convert_to_sdf(ligand_path, obabel_bin=obabel_bin)
            if sdf_block:
                mol = Chem.MolFromMolBlock(sdf_block, removeHs=False)
                if mol is not None:
                    return mol
            smi = _obabel_perceive_smiles(ligand_path, obabel_bin=obabel_bin)
            if smi:
                mol = Chem.MolFromSmiles(smi)
                if mol is not None:
                    return mol
            if ext == ".pdb":
                mol = Chem.MolFromPDBFile(str(ligand_path), removeHs=False)
                if mol is not None:
                    try:
                        from rdkit.Chem import rdDetermineBonds

                        rdDetermineBonds.DetermineBonds(mol)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("RDKit DetermineBonds failed for %s: %s", ligand_path, exc)
                return mol
            return None

        if ext == ".mol2":
            sdf_block = _obabel_convert_to_sdf(ligand_path, obabel_bin=obabel_bin)
            if sdf_block:
                mol = Chem.MolFromMolBlock(sdf_block, removeHs=False)
                if mol is not None:
                    return mol
            raw_text = ligand_path.read_text(encoding="utf-8", errors="replace")
            normalized = _normalize_mol2_text(raw_text)
            rd_logger: Any = RDLogger
            rd_logger.DisableLog("rdApp.warning")
            try:
                return Chem.MolFromMol2Block(normalized, removeHs=False)
            finally:
                rd_logger.EnableLog("rdApp.warning")

        if ext in {".smi", ".smiles"}:
            first = ligand_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
            if first:
                return Chem.MolFromSmiles(first[0].split()[0])
    except Exception:  # noqa: BLE001
        return None
    return None


def perceive_smiles(
    ligand_path: Path | str | None = None,
    smiles: str | None = None,
    obabel_bin: Path | str | None = None,
) -> str | None:
    """Perceive a canonical neutral SMILES string from a ligand file or SMILES input."""
    if smiles and smiles.strip():
        return smiles.strip()
    if ligand_path is None:
        return None
    lpath = Path(ligand_path)
    obabel_path = Path(obabel_bin) if obabel_bin is not None else None
    mol = _load_rdkit_mol(lpath, None, obabel_bin=obabel_path)
    if mol is not None:
        try:
            from rdkit import Chem

            neutral = _neutralize_mol(Chem_remove_hs(mol))
            can = Chem.MolToSmiles(neutral, canonical=True)
            if can:
                return can
        except Exception as exc:  # noqa: BLE001
            logger.debug("RDKit canonical SMILES perception failed for %s: %s", lpath, exc)
    return _obabel_perceive_smiles(lpath, obabel_bin=obabel_path)


def compute_descriptors(
    ligand_path: Path | str | None = None,
    smiles: str | None = None,
    structure_path: Path | str | None = None,
    obabel_bin: Path | str | None = None,
    *,
    reference_path: Path | str | None = None,
    reference_smiles: str | None = None,
) -> LigandDescriptors:
    """Compute molecular descriptors using RDKit (on neutral perceived topology) + 3D StructureInfo."""
    desc = LigandDescriptors()
    lpath = Path(ligand_path) if ligand_path is not None else None
    spath = Path(structure_path) if structure_path is not None else lpath
    obabel_path = Path(obabel_bin) if obabel_bin is not None else None

    mol = _load_rdkit_mol(lpath, smiles, obabel_bin=obabel_path)
    if mol is None and spath is not None and spath != lpath:
        mol = _load_rdkit_mol(spath, None, obabel_bin=obabel_path)
    if mol is not None:
        try:
            from rdkit import Chem
            from rdkit.Chem import Descriptors, Lipinski, QED, rdMolDescriptors

            desc_mod: Any = Descriptors
            lipinski_mod: Any = Lipinski
            no_h = Chem_remove_hs(mol)
            neutral = _neutralize_mol(no_h)
            mw = float(desc_mod.MolWt(neutral))
            logp = float(desc_mod.MolLogP(neutral))
            hbd = int(lipinski_mod.NumHDonors(neutral))
            hba = int(lipinski_mod.NumHAcceptors(neutral))
            tpsa = float(rdMolDescriptors.CalcTPSA(neutral))
            rot_bonds = int(lipinski_mod.NumRotatableBonds(neutral))
            heavy_atoms = int(neutral.GetNumHeavyAtoms())

            violations = 0
            if mw > 500.0:
                violations += 1
            if logp > 5.0:
                violations += 1
            if hbd > 5:
                violations += 1
            if hba > 10:
                violations += 1

            desc.mw = round(mw, 3)
            desc.logp = round(logp, 3)
            desc.hbd = hbd
            desc.hba = hba
            desc.tpsa = round(tpsa, 3)
            desc.rot_bonds = rot_bonds
            desc.heavy_atoms = heavy_atoms
            desc.lipinski_violations = violations

            try:
                desc.qed = round(float(QED.qed(neutral)), 3)
            except Exception:  # noqa: BLE001
                desc.qed = None
            try:
                desc.fsp3 = round(float(rdMolDescriptors.CalcFractionCSP3(neutral)), 3)
            except Exception:  # noqa: BLE001
                desc.fsp3 = None
            try:
                desc.pains_alerts = _catalog_matches(neutral, _get_pains_catalog())
            except Exception:  # noqa: BLE001
                desc.pains_alerts = []
            try:
                desc.brenk_alerts = _catalog_matches(neutral, _get_brenk_catalog())
            except Exception:  # noqa: BLE001
                desc.brenk_alerts = []
            try:
                centers = Chem.FindMolChiralCenters(neutral, includeUnassigned=True)
                desc.unspecified_chiral_centers = sum(1 for _idx, label in centers if label == "?")
            except Exception:  # noqa: BLE001
                desc.unspecified_chiral_centers = 0

            if reference_path is not None or reference_smiles is not None:
                ref_mol = _load_rdkit_mol(
                    Path(reference_path) if reference_path is not None else None,
                    reference_smiles,
                    obabel_bin=obabel_path,
                )
                if ref_mol is not None:
                    desc.tanimoto_ref = compute_tanimoto_similarity(neutral, ref_mol)

            if _is_3d_conformer(no_h):
                desc.radius_of_gyration = float(rdMolDescriptors.CalcRadiusOfGyration(no_h))
        except Exception as exc:  # noqa: BLE001
            logger.debug("RDKit descriptor calculation failed for %s: %s", lpath, exc)

    if spath is not None and spath.is_file() and spath.suffix.lower() in {".pdb", ".pdbqt"}:
        try:
            info = StructureInfo(spath)
            ha = info.heavy_atom_count()
            if ha > 0:
                if desc.heavy_atoms <= 0:
                    desc.heavy_atoms = ha
                if desc.radius_of_gyration <= 0.0:
                    desc.radius_of_gyration = info.radius_of_gyration()
        except Exception as exc:  # noqa: BLE001
            logger.debug("StructureInfo descriptor fallback failed for %s: %s", spath, exc)

    return desc


def Chem_remove_hs(mol):
    from rdkit import Chem

    return Chem.RemoveHs(mol)


def has_pains_alert(ligand_path: Path | str | None = None, smiles: str | None = None) -> bool:
    """Check whether a molecule triggers an RDKit PAINS filter (False if RDKit unavailable)."""
    try:
        from rdkit.Chem import FilterCatalog  # noqa: F401
    except ImportError:
        return False

    lpath = Path(ligand_path) if ligand_path is not None else None
    mol = _load_rdkit_mol(lpath, smiles)
    if mol is None:
        return False

    return bool(_get_pains_catalog().HasMatch(mol))


def has_brenk_alert(ligand_path: Path | str | None = None, smiles: str | None = None) -> bool:
    """Check whether a molecule triggers an RDKit Brenk structural alert (False if RDKit unavailable)."""
    try:
        from rdkit.Chem import FilterCatalog  # noqa: F401
    except ImportError:
        return False

    lpath = Path(ligand_path) if ligand_path is not None else None
    mol = _load_rdkit_mol(lpath, smiles)
    if mol is None:
        return False

    return bool(_get_brenk_catalog().HasMatch(mol))


def evaluate_filter(
    descriptors: LigandDescriptors,
    criteria: FilterCriteria,
    pains_match: bool = False,
    brenk_match: bool = False,
) -> tuple[bool, list[str]]:
    """Evaluate LigandDescriptors against FilterCriteria, returning (passed, reasons)."""
    reasons: list[str] = []

    if criteria.max_heavy_atoms is not None and descriptors.heavy_atoms > criteria.max_heavy_atoms:
        reasons.append(f"heavy_atoms={descriptors.heavy_atoms} > {criteria.max_heavy_atoms}")
    if criteria.max_mw is not None and descriptors.mw is not None and descriptors.mw > criteria.max_mw:
        reasons.append(f"mw={descriptors.mw:.1f} > {criteria.max_mw}")
    if criteria.max_logp is not None and descriptors.logp is not None and descriptors.logp > criteria.max_logp:
        reasons.append(f"logp={descriptors.logp:.2f} > {criteria.max_logp}")
    if criteria.max_hbd is not None and descriptors.hbd is not None and descriptors.hbd > criteria.max_hbd:
        reasons.append(f"hbd={descriptors.hbd} > {criteria.max_hbd}")
    if criteria.max_hba is not None and descriptors.hba is not None and descriptors.hba > criteria.max_hba:
        reasons.append(f"hba={descriptors.hba} > {criteria.max_hba}")
    if criteria.max_tpsa is not None and descriptors.tpsa is not None and descriptors.tpsa > criteria.max_tpsa:
        reasons.append(f"tpsa={descriptors.tpsa:.1f} > {criteria.max_tpsa}")
    if (
        criteria.max_rot_bonds is not None
        and descriptors.rot_bonds is not None
        and descriptors.rot_bonds > criteria.max_rot_bonds
    ):
        reasons.append(f"rot_bonds={descriptors.rot_bonds} > {criteria.max_rot_bonds}")
    if (
        criteria.max_lipinski_violations is not None
        and descriptors.lipinski_violations is not None
        and descriptors.lipinski_violations > criteria.max_lipinski_violations
    ):
        reasons.append(
            f"lipinski_violations={descriptors.lipinski_violations} > {criteria.max_lipinski_violations}"
        )
    if criteria.min_qed is not None and descriptors.qed is not None and descriptors.qed < criteria.min_qed:
        reasons.append(f"qed={descriptors.qed:.3f} < {criteria.min_qed:.2f}")
    if criteria.min_fsp3 is not None and descriptors.fsp3 is not None and descriptors.fsp3 < criteria.min_fsp3:
        reasons.append(f"fsp3={descriptors.fsp3:.3f} < {criteria.min_fsp3:.2f}")
    if criteria.exclude_pains and (pains_match or bool(descriptors.pains_alerts)):
        reasons.append("PAINS alert")
    if criteria.exclude_brenk and (brenk_match or bool(descriptors.brenk_alerts)):
        reasons.append("Brenk alert")

    return (len(reasons) == 0), reasons

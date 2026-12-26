"""Ligand 3D generation, standardization, protonation, and PDBQT preparation.

Ingestion, format validation, Paste SMILES, and stereoisomer expansion live in
``carbondock.chemistry.ligand_ingest`` and are re-exported here for compatibility.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
from typing import Any, Callable

from carbondock.chemistry.filters import compute_descriptors, perceive_smiles
from carbondock.chemistry.ligand_ingest import (
    SUPPORTED_LIGAND_FORMATS,
    ParsedSmilesEntry,
    _BIOPOLYMER_MOL2_TYPES,
    _NUCLEIC_RESIDUES,
    _expand_inputs,
    _parse_smiles_file,
    _parse_tabular_smiles,
    _sanitize_name,
    _split_mol2,
    _split_pasted_smiles_line,
    _split_sdf,
    _unique_name,
    _validate_mol2_block,
    _validate_sdf_block,
    enumerate_stereoisomers_smiles,
    expand_undefined_stereoisomers,
    ingest_ligands,
    ingest_pasted_smiles,
    parse_pasted_smiles,
    validate_ligand_file,
)
from carbondock.chemistry.pose_reconstruct import compute_inchikey
from carbondock.chemistry.structure import StructureInfo, sanitize_ligand_pdbqt
from carbondock.core.models import LigandItem, LigandStatus, Project

__all__ = [
    "SUPPORTED_LIGAND_FORMATS",
    "ParsedSmilesEntry",
    "_BIOPOLYMER_MOL2_TYPES",
    "_NUCLEIC_RESIDUES",
    "_expand_inputs",
    "_parse_smiles_file",
    "_parse_tabular_smiles",
    "_sanitize_name",
    "_split_mol2",
    "_split_pasted_smiles_line",
    "_split_sdf",
    "_unique_name",
    "_validate_mol2_block",
    "_validate_sdf_block",
    "compute_descriptors",
    "compute_inchikey",
    "enumerate_stereoisomers_smiles",
    "expand_undefined_stereoisomers",
    "ingest_ligands",
    "ingest_pasted_smiles",
    "parse_pasted_smiles",
    "perceive_smiles",
    "prepare_ligand",
    "prepare_ligand_batch",
    "validate_ligand_file",
]
from carbondock.core.paths import ToolRegistry
from carbondock.core.runner import BatchExecutor, TaskResult, TaskRunner, TaskSpec


def _standardize_rdkit_mol(
    mol,
    *,
    strip_salts: bool = True,
    standardize_tautomers: bool = True,
):
    """Normalize functional groups, optionally strip counterions, and canonicalize tautomer."""
    try:
        from rdkit.Chem.MolStandardize import rdMolStandardize

        mol = rdMolStandardize.Cleanup(mol)
        if strip_salts:
            mol = rdMolStandardize.LargestFragmentChooser(preferOrganic=True).choose(mol)
        if standardize_tautomers:
            te = rdMolStandardize.TautomerEnumerator()
            te.SetRemoveSp3Stereo(False)
            te.SetRemoveBondStereo(False)
            te.SetMaxTautomers(256)
            te.SetMaxTransforms(256)
            mol = te.Canonicalize(mol)
    except Exception:  # noqa: BLE001
        pass
    return mol


def _rdkit_embed_3d_sdf(
    smiles: str | None,
    src: Path,
    out_sdf: Path,
    *,
    strip_salts: bool = True,
    standardize_tautomers: bool = True,
) -> bool:
    """Standardize and use RDKit ETKDGv3 + MMFF94/UFF when available to generate a 3D SDF."""
    try:
        from rdkit import Chem
        from rdkit.Chem import AllChem
    except ImportError:
        return False

    try:
        mol = Chem.MolFromSmiles(smiles) if smiles else None
        if mol is None and src.suffix.lower() in {".sdf", ".sd", ".mol"}:
            mol = Chem.MolFromMolFile(str(src), removeHs=False)
        if mol is None:
            return False

        mol = _standardize_rdkit_mol(
            mol,
            strip_salts=strip_salts,
            standardize_tautomers=standardize_tautomers,
        )
        allchem: Any = AllChem
        mol = Chem.AddHs(mol)
        params = allchem.ETKDGv3()
        params.randomSeed = 42
        if allchem.EmbedMolecule(mol, params) != 0:
            if allchem.EmbedMolecule(mol, useRandomCoords=True) != 0:
                return False
        if allchem.MMFFHasAllMoleculeParams(mol):
            allchem.MMFFOptimizeMolecule(mol)
        else:
            allchem.UFFOptimizeMolecule(mol)

        writer = Chem.SDWriter(str(out_sdf))
        writer.write(mol)
        writer.close()
        return out_sdf.is_file() and out_sdf.stat().st_size > 0
    except Exception:  # noqa: BLE001
        return False


def _is_2d_mol_file(path: Path) -> bool:
    """Detect whether an MDL .sdf / .mol file lacks 3D Z coordinates."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 5:
        return False
    if len(lines[1]) >= 22 and lines[1][20:22].strip().upper() == "2D":
        return True
    counts_line = lines[3]
    try:
        num_atoms = int(counts_line[:3].strip())
    except ValueError:
        return False
    z_coords: list[float] = []
    for atom_line in lines[4 : 4 + num_atoms]:
        parts = atom_line.split()
        if len(parts) >= 3:
            try:
                z_coords.append(float(parts[2]))
            except ValueError:
                pass
    return bool(z_coords) and all(abs(z) < 1e-6 for z in z_coords)


def _meeko_pdbqt_with_reason(input_sdf_or_pdb: Path, out_pdbqt: Path) -> tuple[bool, str | None]:
    """Generate PDBQT with Meeko if RDKit + Meeko are installed, returning (ok, reason)."""
    try:
        from meeko import MoleculePreparation, PDBQTWriterLegacy
        from rdkit import Chem
    except ImportError as exc:
        return False, f"missing dependency ({exc})"

    try:
        ext = input_sdf_or_pdb.suffix.lower()
        mol = None
        if ext in {".sdf", ".sd", ".mol"}:
            mol = Chem.MolFromMolFile(str(input_sdf_or_pdb), removeHs=False)
        elif ext == ".pdb":
            mol = Chem.MolFromPDBFile(str(input_sdf_or_pdb), removeHs=False)
        if mol is None:
            return False, f"RDKit could not parse {input_sdf_or_pdb.name}"

        prep = MoleculePreparation()
        setups = prep.prepare(mol)
        if not setups:
            return False, "Meeko returned no molecule setup"
        pdbqt_str, is_ok, err = PDBQTWriterLegacy.write_string(setups[0])
        if not is_ok or not pdbqt_str.strip():
            return False, f"Meeko write failed ({err or 'empty output'})"
        out_pdbqt.write_text(pdbqt_str, encoding="utf-8")
        return True, None
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def _meeko_pdbqt(input_sdf_or_pdb: Path, out_pdbqt: Path) -> bool:
    """Generate PDBQT with Meeko if RDKit + Meeko are installed."""
    ok, _reason = _meeko_pdbqt_with_reason(input_sdf_or_pdb, out_pdbqt)
    return ok


def _standardize_smiles_rdkit(
    smiles: str,
    *,
    strip_salts: bool = True,
    standardize_tautomers: bool = True,
) -> str:
    """Standardize a SMILES string (salt stripping + canonical tautomer) via RDKit if available."""
    if not smiles or not smiles.strip():
        return smiles
    try:
        from rdkit import Chem

        mol = Chem.MolFromSmiles(smiles.strip())
        if mol is None:
            return smiles.strip()
        mol = _standardize_rdkit_mol(
            mol,
            strip_salts=strip_salts,
            standardize_tautomers=standardize_tautomers,
        )
        return Chem.MolToSmiles(mol, isomericSmiles=True)
    except Exception:  # noqa: BLE001
        return smiles.strip()


def _protonate_smiles_dimorphite(smiles: str, ph: float) -> tuple[str | None, str | None]:
    """Protonate SMILES at target pH using dimorphite_dl (v2 or v1), returning (smiles, error)."""
    if not smiles or not smiles.strip():
        return None, "no SMILES available"
    try:
        import dimorphite_dl  # type: ignore[import-not-found]
    except ImportError as exc:
        return None, f"dimorphite-dl not installed ({exc})"

    ph_min = max(0.0, float(ph) - 0.5)
    ph_max = min(14.0, float(ph) + 0.5)
    try:
        if hasattr(dimorphite_dl, "protonate_smiles"):
            variants = dimorphite_dl.protonate_smiles(
                smiles.strip(),
                ph_min=ph_min,
                ph_max=ph_max,
                max_variants=1,
            )
            if variants and variants[0]:
                return str(variants[0]).strip(), None
            return None, "dimorphite-dl returned no protonation variants"
        dl_cls = getattr(dimorphite_dl, "DimorphiteDL", None)
        if dl_cls is not None:
            dl = dl_cls(min_ph=ph_min, max_ph=ph_max, max_variants=1)
            variants = dl.protonate(smiles.strip())
            if variants and variants[0]:
                return str(variants[0]).strip(), None
            return None, "dimorphite-dl returned no protonation variants"
        return None, "unsupported dimorphite-dl API"
    except Exception as exc:  # noqa: BLE001
        return None, f"dimorphite-dl failed ({exc})"


def prepare_ligand(
    item: LigandItem,
    work_dir: Path | str,
    ph: float = 7.4,
    protonate: bool = True,
    strip_salts: bool = True,
    standardize_tautomers: bool = True,
    protonation_backend: str = "auto",
    tools: ToolRegistry | None = None,
    runner: TaskRunner | None = None,
    project: Project | None = None,
) -> LigandItem:
    """Prepare a single LigandItem into standardized/protonated 3D SDF, PDB, PDBQT, and descriptors."""
    wdir = Path(work_dir)
    wdir.mkdir(parents=True, exist_ok=True)
    tools = tools or ToolRegistry()
    runner = runner or TaskRunner()
    item.status = LigandStatus.PREPARING
    item.error = None
    item.prep_note = ""

    try:
        src = Path(item.source_path)
        if not src.is_file():
            raise FileNotFoundError(f"Missing ligand file: {src}")

        if item.format == "pdbqt" and not item.needs_preparation:
            prepared_pdbqt = wdir / f"{item.name}.pdbqt"
            if src.resolve() != prepared_pdbqt.resolve():
                shutil.copy2(src, prepared_pdbqt)
            sanitize_ligand_pdbqt(prepared_pdbqt)
            prepared_pdb = wdir / f"{item.name}_h.pdb"
            StructureInfo(prepared_pdbqt).save_as_pdb(prepared_pdb)
            item.prepared_pdbqt = prepared_pdbqt
            item.prepared_pdb = prepared_pdb
            item.protonation_backend = "prebuilt"
            item.prep_backend = "prebuilt"
            item.prep_note = ""
            obabel_bin = tools.find_executable("obabel")
            if not item.smiles:
                item.smiles = perceive_smiles(prepared_pdb, obabel_bin=obabel_bin) or perceive_smiles(
                    prepared_pdbqt, obabel_bin=obabel_bin
                )
            item.descriptors = compute_descriptors(
                ligand_path=prepared_pdb,
                smiles=item.smiles,
                structure_path=prepared_pdbqt,
                obabel_bin=obabel_bin,
                reference_path=project.reference_ligand if project is not None else None,
            )
            item.status = LigandStatus.READY
            return item

        obabel = tools.find_executable("obabel")
        if obabel is None:
            raise RuntimeError("Open Babel ('obabel') executable not found in PATH or bundled tools")

        req_prot_backend = (protonation_backend or "auto").strip().lower()
        notes: list[str] = []
        used_dimorphite = False
        dimorphite_sdf: Path | None = None

        if not protonate:
            item.protonation_backend = "disabled"
        elif req_prot_backend in {"auto", "dimorphite_dl"}:
            cand_smi = item.smiles or perceive_smiles(src, obabel_bin=obabel)
            std_smi = _standardize_smiles_rdkit(
                cand_smi or "",
                strip_salts=strip_salts,
                standardize_tautomers=standardize_tautomers,
            )
            prot_smi, dl_err = _protonate_smiles_dimorphite(std_smi, ph)
            if prot_smi:
                dl_out = wdir / f"{item.name}_dimorphite_3d.sdf"
                if _rdkit_embed_3d_sdf(
                    prot_smi,
                    src,
                    dl_out,
                    strip_salts=strip_salts,
                    standardize_tautomers=False,
                ):
                    used_dimorphite = True
                    dimorphite_sdf = dl_out
                    item.protonation_backend = "dimorphite_dl"
                    if not item.original_smiles and cand_smi:
                        item.original_smiles = cand_smi
                    item.smiles = _standardize_smiles_rdkit(
                        prot_smi,
                        strip_salts=strip_salts,
                        standardize_tautomers=False,
                    )
                    if project is not None:
                        project.record_tool("dimorphite-dl")
                        project.record_tool("rdkit")
                elif req_prot_backend == "dimorphite_dl":
                    notes.append("Dimorphite-DL fallback: RDKit 3D embedding failed")
            elif req_prot_backend == "dimorphite_dl" and dl_err:
                notes.append(f"Dimorphite-DL fallback: {dl_err}")

        obabel_env = {**os.environ, "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS", "1")}
        prepared_sdf = wdir / f"{item.name}_h.sdf"
        has_prepared_sdf = False
        current_input = src
        needs_3d = item.format in {"smi", "smiles", "csv", "tsv", "cml"}

        if used_dimorphite and dimorphite_sdf is not None:
            shutil.copy2(dimorphite_sdf, prepared_sdf)
            has_prepared_sdf = True
            needs_3d = False
            current_input = prepared_sdf
        else:
            if protonate:
                item.protonation_backend = "obabel"
            is_mdl = item.format in {"sdf", "sd", "mol"}
            is_2d_mdl = is_mdl and _is_2d_mol_file(src)
            if needs_3d or is_2d_mdl:
                rdkit_sdf = wdir / f"{item.name}_3d.sdf"
                if _rdkit_embed_3d_sdf(
                    item.smiles,
                    src,
                    rdkit_sdf,
                    strip_salts=strip_salts,
                    standardize_tautomers=standardize_tautomers,
                ):
                    current_input = rdkit_sdf
                    needs_3d = False
                    if project is not None:
                        project.record_tool("rdkit")
                elif is_2d_mdl:
                    needs_3d = True

            # Open Babel ignores -p deprotonation when --gen3d runs in the same command, so
            # materialize 3D coordinates first when RDKit embedding did not run.
            if needs_3d:
                obabel_3d_sdf = wdir / f"{item.name}_3d.sdf"
                cmd_3d = [str(obabel), str(current_input), "-O", str(obabel_3d_sdf), "--gen3d"]
                if strip_salts:
                    cmd_3d.append("-r")
                res_3d = runner.run(TaskSpec(name=f"obabel_3d:{item.id}", command=cmd_3d, cwd=wdir, env=obabel_env))
                if (
                    res_3d.ok
                    and obabel_3d_sdf.is_file()
                    and obabel_3d_sdf.stat().st_size > 0
                    and "M  END" in obabel_3d_sdf.read_text(encoding="utf-8", errors="replace")
                ):
                    current_input = obabel_3d_sdf
                    needs_3d = False
                    if project is not None:
                        project.record_tool("obabel")

            # Generate pH-protonated (and optionally desalted) 3D SDF first so Meeko receives
            # the exact protonated 3D state with full bond orders; then derive PDB from it.
            cmd_sdf = [str(obabel), str(current_input), "-O", str(prepared_sdf)]
            if needs_3d:
                cmd_sdf.append("--gen3d")
            if strip_salts:
                cmd_sdf.append("-r")
            if protonate:
                cmd_sdf.extend(["-p", f"{ph:.2f}"])
            else:
                cmd_sdf.append("-h")

            res_sdf = runner.run(TaskSpec(name=f"obabel_sdf:{item.id}", command=cmd_sdf, cwd=wdir, env=obabel_env))
            has_prepared_sdf = (
                res_sdf.ok
                and prepared_sdf.is_file()
                and prepared_sdf.stat().st_size > 0
                and "M  END" in prepared_sdf.read_text(encoding="utf-8", errors="replace")
            )

        prepared_pdb = wdir / f"{item.name}_h.pdb"
        if has_prepared_sdf:
            cmd_pdb = [str(obabel), str(prepared_sdf), "-O", str(prepared_pdb)]
        else:
            cmd_pdb = [str(obabel), str(current_input), "-O", str(prepared_pdb)]
            if needs_3d:
                cmd_pdb.append("--gen3d")
            if strip_salts:
                cmd_pdb.append("-r")
            if protonate:
                cmd_pdb.extend(["-p", f"{ph:.2f}"])
            else:
                cmd_pdb.append("-h")

        res_pdb = runner.run(TaskSpec(name=f"obabel_pdb:{item.id}", command=cmd_pdb, cwd=wdir, env=obabel_env))
        if not res_pdb.ok or not prepared_pdb.is_file() or prepared_pdb.stat().st_size == 0:
            raise RuntimeError(res_pdb.stderr or res_pdb.error or "Failed to generate 3D PDB")
        if project is not None:
            project.record_tool("obabel")

        prepared_pdbqt = wdir / f"{item.name}_h.pdbqt"
        qt_source = prepared_sdf if has_prepared_sdf else prepared_pdb
        meeko_ok, meeko_reason = _meeko_pdbqt_with_reason(qt_source, prepared_pdbqt)
        if meeko_ok:
            item.prep_backend = "meeko"
            if project is not None:
                project.record_tool("meeko")
        else:
            cmd_pdbqt = [str(obabel), str(qt_source), "-O", str(prepared_pdbqt)]
            res_qt = runner.run(TaskSpec(name=f"obabel_pdbqt:{item.id}", command=cmd_pdbqt, cwd=wdir, env=obabel_env))
            if not res_qt.ok or not prepared_pdbqt.is_file() or prepared_pdbqt.stat().st_size == 0:
                raise RuntimeError(res_qt.stderr or res_qt.error or "Failed to generate PDBQT")
            item.prep_backend = "obabel"
            notes.append(f"Meeko fallback: {meeko_reason}" if meeko_reason else "Meeko fallback")
            if project is not None:
                project.record_tool("obabel")
        item.prep_note = "; ".join(notes)

        sanitize_ligand_pdbqt(prepared_pdbqt)
        item.prepared_pdb = prepared_pdb
        item.prepared_sdf = prepared_sdf if has_prepared_sdf else None
        item.prepared_pdbqt = prepared_pdbqt
        desc_src = prepared_sdf if has_prepared_sdf else src
        perceived = perceive_smiles(desc_src, obabel_bin=obabel) or perceive_smiles(prepared_pdb, obabel_bin=obabel)
        if not item.original_smiles and item.smiles:
            item.original_smiles = item.smiles
        if perceived and not used_dimorphite and (not item.smiles or strip_salts or standardize_tautomers):
            item.smiles = perceived
        if not item.parent_id:
            item.parent_id = item.id
        if not item.state_label:
            item.state_label = "parent"
        if item.smiles:
            item.standardized_smiles = item.smiles
        if not item.state_id:
            item.state_id = f"{item.effective_parent_id}:{item.state_label}"
        if not item.conformer_id:
            item.conformer_id = "conf_01"
        if not item.atom_map_id:
            basis = (item.standardized_smiles or item.smiles or "") + "|"
            if has_prepared_sdf and prepared_sdf.is_file():
                basis += prepared_sdf.read_text(encoding="utf-8", errors="replace")[:4000]
            item.atom_map_id = hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]
        refreshed_ik = ""
        if has_prepared_sdf:
            refreshed_ik = compute_inchikey(mol_path=desc_src)
        if not refreshed_ik:
            refreshed_ik = compute_inchikey(smiles=item.smiles, mol_path=desc_src)
        if refreshed_ik:
            item.inchikey = refreshed_ik
        item.descriptors = compute_descriptors(
            ligand_path=desc_src,
            smiles=item.smiles,
            structure_path=prepared_pdb,
            obabel_bin=obabel,
            reference_path=project.reference_ligand if project is not None else None,
        )
        item.status = LigandStatus.READY
        return item

    except Exception as exc:  # noqa: BLE001
        item.status = LigandStatus.FAILED
        item.error = str(exc)
        return item


def prepare_ligand_batch(
    items: list[LigandItem],
    project: Project,
    ph: float = 7.4,
    protonate: bool = True,
    strip_salts: bool = True,
    standardize_tautomers: bool = True,
    protonation_backend: str = "auto",
    max_workers: int = 1,
    skip_failed: bool = True,
    tools: ToolRegistry | None = None,
    cancel_event: Any | None = None,
    on_progress: Callable[[int, int, TaskResult], None] | None = None,
) -> list[LigandItem]:
    """Prepare a series of ligands concurrently or sequentially via BatchExecutor."""
    tools = tools or ToolRegistry()
    executor = BatchExecutor(max_workers=max_workers, skip_failed=skip_failed, cancel_event=cancel_event)
    tasks: list[TaskSpec] = []
    for item in items:
        if item.status == LigandStatus.SKIPPED:
            continue
        work_dir = project.ligand_input_dir(item.id)
        tasks.append(
            TaskSpec(
                name=f"prep_ligand:{item.id}",
                callable_fn=prepare_ligand,
                args=(item, work_dir),
                kwargs={
                    "ph": ph,
                    "protonate": protonate,
                    "strip_salts": strip_salts,
                    "standardize_tautomers": standardize_tautomers,
                    "protonation_backend": protonation_backend,
                    "tools": tools,
                    "project": project,
                },
            )
        )
    executor.run_all(tasks, on_progress=on_progress)
    return items

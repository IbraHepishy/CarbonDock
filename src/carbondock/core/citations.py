"""Scientific citation registry and per-project citation export for CarbonDock."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

from carbondock import __version__
from carbondock.core.models import DockingProgram

if TYPE_CHECKING:
    from carbondock.analysis.plip_models import PLIPReport
    from carbondock.core.models import Project


@dataclass(frozen=True)
class CitationEntry:
    """Reference metadata for an engine, library, or external tool used by CarbonDock."""

    key: str
    name: str
    short_ref: str
    citation: str
    url: str
    is_paper: bool = True


CITATIONS: dict[str, CitationEntry] = {
    "carbondock": CitationEntry(
        key="carbondock",
        name="CarbonDock",
        short_ref=f"Hepishy (CarbonDock {__version__})",
        citation=(
            f"Hepishy IM. CarbonDock (version {__version__}): "
            "Local-First Medicinal Chemistry Docking & Analysis Workbench."
        ),
        url="https://github.com/IbraHepishy/CarbonDock",
        is_paper=False,
    ),
    "vina": CitationEntry(
        key="vina",
        name="AutoDock Vina",
        short_ref="Eberhardt et al. (2021)",
        citation=(
            "Eberhardt J, Santos-Martins D, Tillack AF, Forli S. "
            "AutoDock Vina 1.2.0: New Docking Methods, Expanded Force Field, and Python Bindings. "
            "J Chem Inf Model 61(8), 3891-3898 (2021)."
        ),
        url="https://doi.org/10.1021/acs.jcim.1c00203",
    ),
    "smina": CitationEntry(
        key="smina",
        name="Smina",
        short_ref="Koes et al. (2013)",
        citation=(
            "Koes DR, Baumgartner MP, Camacho CJ. "
            "Lessons learned in empirical scoring with smina from the CSAR 2011 benchmarking exercise. "
            "J Chem Inf Model 53(8), 1893-1904 (2013)."
        ),
        url="https://doi.org/10.1021/ci300604z",
    ),
    "gnina": CitationEntry(
        key="gnina",
        name="GNINA",
        short_ref="McNutt et al. (2021)",
        citation=(
            "McNutt AT, Francoeur P, Aggarwal R, Masuda T, Meli R, Ragoza M, Sunseri J, Koes DR. "
            "GNINA 1.0: molecular docking with deep learning. "
            "J Cheminform 13, 43 (2021)."
        ),
        url="https://doi.org/10.1186/s13321-021-00522-2",
    ),
    "autodock4": CitationEntry(
        key="autodock4",
        name="AutoDock4 / AutoGrid4",
        short_ref="Morris et al. (2009)",
        citation=(
            "Morris GM, Huey R, Lindstrom W, Sanner MF, Belew RK, Goodsell DS, Olson AJ. "
            "AutoDock4 and AutoGrid4: Automated docking with selective receptor flexibility. "
            "J Comput Chem 30(16), 2785-2791 (2009)."
        ),
        url="https://doi.org/10.1002/jcc.21256",
    ),
    "autodock4zn": CitationEntry(
        key="autodock4zn",
        name="AutoDock4Zn (AD4Zn.dat)",
        short_ref="Santos-Martins et al. (2014)",
        citation=(
            "Santos-Martins D, Forli S, Ramos MJ, Olson AJ. "
            "AutoDock4(Zn): An Improved AutoDock Force Field for Small-Molecule Docking to Zinc Metalloproteins. "
            "J Chem Inf Model 54(8), 2371-2379 (2014)."
        ),
        url="https://doi.org/10.1021/ci500209e",
    ),
    "obabel": CitationEntry(
        key="obabel",
        name="Open Babel",
        short_ref="O'Boyle et al. (2011)",
        citation=(
            "O'Boyle NM, Banck M, James CA, Morley C, Vandermeersch T, Hutchison GR. "
            "Open Babel: An open chemical toolbox. "
            "J Cheminform 3, 33 (2011)."
        ),
        url="https://doi.org/10.1186/1758-2946-3-33",
    ),
    "pdb2pqr": CitationEntry(
        key="pdb2pqr",
        name="PDB2PQR / PROPKA",
        short_ref="Jurrus et al. (2018)",
        citation=(
            "Jurrus E, Engel D, Star K, Monson K, Brandi J, Felberg LE, Brookes DH, Wilson L, Chen J, "
            "Liles K, Chun M, Li P, Gohara DW, Dolinsky T, Konecny R, Koes DR, Nielsen JE, Head-Gordon T, "
            "Geng W, Krasny R, Wei GW, Holst MJ, McCammon JA, Baker NA. "
            "Improvements to the APBS biomolecular solvation software suite. "
            "Protein Sci 27(1), 112-128 (2018)."
        ),
        url="https://doi.org/10.1002/pro.3280",
    ),
    "pdbfixer": CitationEntry(
        key="pdbfixer",
        name="PDBFixer / OpenMM",
        short_ref="Eastman et al. (2017)",
        citation=(
            "Eastman P, Swails J, Chodera JD, McGibbon RT, Zhao Y, Beauchamp KA, Wang LP, "
            "Simmonett AC, Harrigan MP, Stern CD, Wiewiora RP, Brooks BR, Pande VS. "
            "OpenMM 7: Rapid development of high performance algorithms for molecular dynamics. "
            "PLoS Comput Biol 13(7), e1005659 (2017)."
        ),
        url="https://doi.org/10.1371/journal.pcbi.1005659",
    ),
    "plip": CitationEntry(
        key="plip",
        name="PLIP",
        short_ref="Adasme et al. (2021)",
        citation=(
            "Adasme MF, Linnemann KL, Bolz SN, Kaiser F, Salentin S, Haupt VJ, Schroeder M. "
            "PLIP 2021: expanding the scope of the protein-ligand interaction profiler to DNA and RNA. "
            "Nucleic Acids Res 49(W1), W530-W534 (2021)."
        ),
        url="https://doi.org/10.1093/nar/gkab294",
    ),
    "prolif": CitationEntry(
        key="prolif",
        name="ProLIF",
        short_ref="Bouysset & Fiorucci (2021)",
        citation=(
            "Bouysset C, Fiorucci S. "
            "ProLIF: a library to encode molecular interactions as fingerprints. "
            "J Cheminform 13, 72 (2021)."
        ),
        url="https://doi.org/10.1186/s13321-021-00548-6",
    ),
    "3dmol": CitationEntry(
        key="3dmol",
        name="3Dmol.js",
        short_ref="Rego & Koes (2015)",
        citation=(
            "Rego N, Koes D. "
            "3Dmol.js: molecular visualization with WebGL. "
            "Bioinformatics 31(8), 1322-1324 (2015)."
        ),
        url="https://doi.org/10.1093/bioinformatics/btu829",
    ),
    "pykvfinder": CitationEntry(
        key="pykvfinder",
        name="pyKVFinder",
        short_ref="Guerra et al. (2021)",
        citation=(
            "Guerra JVdS, Ribeiro-Filho HV, Jara GE, Bortot LO, Pereira JGdC, Lopes-de-Oliveira PS. "
            "pyKVFinder: an efficient and integrable Python package for biomolecular cavity detection and characterization in data science. "
            "BMC Bioinformatics 22, 607 (2021)."
        ),
        url="https://doi.org/10.1186/s12859-021-04519-4",
    ),
    "fpocket": CitationEntry(
        key="fpocket",
        name="fpocket",
        short_ref="Le Guilloux et al. (2009)",
        citation=(
            "Le Guilloux V, Schmidtke P, Tuffery P. "
            "Fpocket: an open source platform for ligand pocket detection. "
            "BMC Bioinformatics 10, 168 (2009)."
        ),
        url="https://doi.org/10.1186/1471-2105-10-168",
    ),
    "p2rank": CitationEntry(
        key="p2rank",
        name="P2Rank",
        short_ref="Krivak & Hoksza (2018)",
        citation=(
            "Krivak R, Hoksza D. "
            "P2Rank: machine learning based tool for rapid and accurate prediction of ligand binding sites from protein structure. "
            "J Cheminform 10, 39 (2018)."
        ),
        url="https://doi.org/10.1186/s13321-018-0285-8",
    ),
    "gemmi": CitationEntry(
        key="gemmi",
        name="Gemmi",
        short_ref="Wojdyr (2022)",
        citation=(
            "Wojdyr M. "
            "GEMMI: A library for structural biology. "
            "J Open Source Softw 7(73), 4200 (2022)."
        ),
        url="https://doi.org/10.21105/joss.04200",
    ),
    "alphafold": CitationEntry(
        key="alphafold",
        name="AlphaFold Protein Structure Database",
        short_ref="Varadi et al. (2024)",
        citation=(
            "Varadi M, Bertoni D, Magana P, Paramval U, Pidruchna I, Radhakrishnan M, et al. "
            "AlphaFold Protein Structure Database in 2024: providing structure coverage for over 214 million protein sequences. "
            "Nucleic Acids Res 52(D1), D368-D375 (2024)."
        ),
        url="https://doi.org/10.1093/nar/gkad1011",
    ),
    "posebusters": CitationEntry(
        key="posebusters",
        name="PoseBusters",
        short_ref="Buttenschoen et al. (2024)",
        citation=(
            "Buttenschoen M, Morris GM, Deane CM. "
            "PoseBusters: AI-based docking methods fail to generate physically valid poses or generalise to novel sequences. "
            "Chem Sci 15, 3130-3139 (2024)."
        ),
        url="https://doi.org/10.1039/D3SC04185A",
    ),
    "spyrmsd": CitationEntry(
        key="spyrmsd",
        name="spyrmsd",
        short_ref="Meli & Biggin (2020)",
        citation=(
            "Meli R, Biggin PC. "
            "spyrmsd: symmetry-corrected RMSD calculations in Python. "
            "J Cheminform 12, 49 (2020)."
        ),
        url="https://doi.org/10.1186/s13321-020-00455-2",
    ),
    "dimorphite_dl": CitationEntry(
        key="dimorphite_dl",
        name="Dimorphite-DL",
        short_ref="Ropp et al. (2019)",
        citation=(
            "Ropp PJ, Kaminsky JC, Yablonski S, Durrant JD. "
            "Dimorphite-DL: an open-source program for enumerating the ionization states of drug-like small molecules. "
            "J Cheminform 11, 14 (2019)."
        ),
        url="https://doi.org/10.1186/s13321-019-0336-9",
    ),
    "admet_ai": CitationEntry(
        key="admet_ai",
        name="ADMET-AI",
        short_ref="Swanson et al. (2024)",
        citation=(
            "Swanson K, Walther P, Leitz J, Mukherjee S, Wu JC, Shivnaraine RV, Zou J. "
            "ADMET-AI: a machine learning ADMET platform for evaluation of large-scale chemical libraries. "
            "Bioinformatics 40(7), btae416 (2024)."
        ),
        url="https://doi.org/10.1093/bioinformatics/btae416",
    ),
    "rdkit": CitationEntry(
        key="rdkit",
        name="RDKit",
        short_ref="Landrum et al. (RDKit)",
        citation="Landrum G. RDKit: Open-source cheminformatics software.",
        url="https://www.rdkit.org",
        is_paper=False,
    ),
    "meeko": CitationEntry(
        key="meeko",
        name="Meeko",
        short_ref="Forli Lab (Meeko)",
        citation="Forli Lab, Scripps Research. Meeko: Preparation of small molecules and receptors for AutoDock.",
        url="https://github.com/forlilab/Meeko",
        is_paper=False,
    ),
    "biopython": CitationEntry(
        key="biopython",
        name="Biopython",
        short_ref="Cock et al. (2009)",
        citation=(
            "Cock PJA, Antao T, Chang JT, Chapman BA, Cox CJ, Dalke A, Friedberg I, Hamelryck T, "
            "Kauff F, Wilczynski B, de Hoon MJL. "
            "Biopython: freely available Python tools for computational molecular biology and bioinformatics. "
            "Bioinformatics 25(11), 1422-1423 (2009)."
        ),
        url="https://doi.org/10.1093/bioinformatics/btp163",
    ),
    "pymol": CitationEntry(
        key="pymol",
        name="PyMOL",
        short_ref="Schrodinger (PyMOL)",
        citation="Schrodinger, LLC. The PyMOL Molecular Graphics System.",
        url="https://pymol.org",
        is_paper=False,
    ),
    "pyside6": CitationEntry(
        key="pyside6",
        name="PySide6 (Qt for Python)",
        short_ref="The Qt Company (PySide6)",
        citation="The Qt Company. Qt for Python (PySide6).",
        url="https://doc.qt.io/qtforpython-6/",
        is_paper=False,
    ),
    "numpy": CitationEntry(
        key="numpy",
        name="NumPy",
        short_ref="Harris et al. (2020)",
        citation=(
            "Harris CR, Millman KJ, van der Walt SJ, Gommers R, Virtanen P, Cournapeau D, et al. "
            "Array programming with NumPy. Nature 585, 357-362 (2020)."
        ),
        url="https://doi.org/10.1038/s41586-020-2649-2",
    ),
    "scipy": CitationEntry(
        key="scipy",
        name="SciPy",
        short_ref="Virtanen et al. (2020)",
        citation=(
            "Virtanen P, Gommers R, Oliphant TE, Haberland M, Reddy T, Cournapeau D, et al. "
            "SciPy 1.0: fundamental algorithms for scientific computing in Python. "
            "Nature Methods 17, 261-272 (2020)."
        ),
        url="https://doi.org/10.1038/s41592-019-0686-2",
    ),
    "pandas": CitationEntry(
        key="pandas",
        name="pandas",
        short_ref="pandas Project",
        citation="The pandas development team. pandas: Python Data Analysis Library.",
        url="https://pandas.pydata.org/",
        is_paper=False,
    ),
    "lxml": CitationEntry(
        key="lxml",
        name="lxml",
        short_ref="Behnel et al. (lxml)",
        citation="Behnel S, Faassen M, Bicking I. lxml: XML and HTML with Python.",
        url="https://lxml.de",
        is_paper=False,
    ),
    "xlsxwriter": CitationEntry(
        key="xlsxwriter",
        name="XlsxWriter",
        short_ref="McNamara (XlsxWriter)",
        citation="McNamara J. XlsxWriter: A Python module for creating Excel XLSX files.",
        url="https://xlsxwriter.readthedocs.io",
        is_paper=False,
    ),
}

_ALIASES: dict[str, str] = {
    "carbon-dock": "carbondock",
    "openbabel": "obabel",
    "openbabel-wheel": "obabel",
    "autogrid4": "autodock4",
    "ad4": "autodock4",
    "ad4zn": "autodock4zn",
    "ad4zn.dat": "autodock4zn",
    "pykvfinder": "pykvfinder",
    "bio": "biopython",
    "biopython": "biopython",
    "pyside6": "pyside6",
    "pyside6-webengine": "pyside6",
    "pdb2pqr30": "pdb2pqr",
    "prank": "p2rank",
    "dimorphite-dl": "dimorphite_dl",
    "admet-ai": "admet_ai",
    "3dmol.js": "3dmol",
}

_PROGRAM_TO_KEYS: dict[DockingProgram, tuple[str, ...]] = {
    DockingProgram.VINA: ("vina",),
    DockingProgram.SMINA: ("smina",),
    DockingProgram.GNINA: ("gnina",),
    DockingProgram.AD4: ("autodock4",),
    DockingProgram.AD4ZN: ("autodock4", "autodock4zn"),
}

_DISPLAY_ORDER: tuple[str, ...] = (
    "carbondock",
    "vina",
    "smina",
    "gnina",
    "autodock4",
    "autodock4zn",
    "pdb2pqr",
    "pdbfixer",
    "rdkit",
    "meeko",
    "obabel",
    "pykvfinder",
    "fpocket",
    "p2rank",
    "posebusters",
    "spyrmsd",
    "dimorphite_dl",
    "admet_ai",
    "gemmi",
    "alphafold",
    "plip",
    "prolif",
    "3dmol",
    "pymol",
    "biopython",
    "numpy",
    "scipy",
    "pandas",
    "lxml",
    "xlsxwriter",
    "pyside6",
)


def canonical_tool_key(component: str) -> str:
    """Normalize a tool/package/alias name into a canonical CITATIONS key."""
    norm = (component or "").strip().lower()
    return _ALIASES.get(norm, norm)


def get_citation(component: str) -> CitationEntry | None:
    """Return the CitationEntry for a tool or Python package name, or None."""
    return CITATIONS.get(canonical_tool_key(component))


def collect_used_citations(
    project: Project | None,
    reports: list[PLIPReport] | None = None,
    *,
    include_xlsx: bool = False,
    extra_tools: Iterable[str] = (),
    papers_only: bool = True,
) -> list[CitationEntry]:
    """Collect deduplicated citations strictly for packages/tools used by the project/export."""
    keys: set[str] = {"carbondock"}

    if project is not None:
        engines = project.effective_engines() if hasattr(project, "effective_engines") else [project.program]
        for eng in engines:
            for k in _PROGRAM_TO_KEYS.get(eng, ()):
                keys.add(k)

        for raw in getattr(project, "used_tools", []) or []:
            canon = canonical_tool_key(raw)
            if canon in CITATIONS:
                keys.add(canon)

        # Infer tools safely from existing project artifacts if not explicitly recorded
        for rec in (project.target, project.offtarget):
            if rec is None:
                continue
            if rec.pqr_path is not None:
                keys.add("pdb2pqr")
            if rec.prepared_pdbqt is not None and rec.needs_preparation:
                keys.add("obabel")

        if any(lig.prepared_pdbqt is not None and lig.needs_preparation for lig in project.ligands):
            if not ({"obabel", "meeko", "rdkit"} & keys):
                keys.add("obabel")

        def _iter_all_poses(lig_item):
            yield from lig_item.target_poses
            yield from lig_item.offtarget_poses
            for plist in (lig_item.engine_poses or {}).values():
                yield from plist
            for plist in (lig_item.offtarget_engine_poses or {}).values():
                yield from plist

        has_plip_reports = any(getattr(r, "version", "") != "prolif" for r in (reports or []))
        has_prolif_reports = any(getattr(r, "version", "") == "prolif" for r in (reports or []))
        has_plip = has_plip_reports or any(
            bool(lig.plip_summary)
            or any(p.plip_report_path is not None for p in _iter_all_poses(lig))
            for lig in project.ligands
        )
        if has_plip:
            keys.add("plip")
            keys.add("obabel")
            keys.add("lxml")

        if has_prolif_reports or any(
            bool(p.prolif_summary) for lig in project.ligands for p in _iter_all_poses(lig)
        ):
            keys.add("prolif")

        if any(
            isinstance(lig.admet_profile, dict)
            and (
                lig.admet_profile.get("backend") == "admet-ai"
                or lig.admet_profile.get("basis") == "admet_ai"
            )
            for lig in project.ligands
        ):
            keys.add("admet_ai")

        if any("dimorphite" in (lig.protonation_backend or "").lower() for lig in project.ligands):
            keys.add("dimorphite_dl")
    elif reports:
        if any(getattr(r, "version", "") == "prolif" for r in reports):
            keys.add("prolif")
        if any(getattr(r, "version", "") != "prolif" for r in reports):
            keys.add("plip")
            keys.add("lxml")

    if include_xlsx:
        keys.add("xlsxwriter")

    for raw in extra_tools:
        canon = canonical_tool_key(raw)
        if canon in CITATIONS:
            keys.add(canon)

    def _include_entry(key: str) -> bool:
        return key in CITATIONS and (not papers_only or key == "carbondock" or CITATIONS[key].is_paper)

    ordered: list[CitationEntry] = [
        CITATIONS[k]
        for k in _DISPLAY_ORDER
        if k in keys and _include_entry(k)
    ]
    for k in sorted(keys):
        if _include_entry(k) and CITATIONS[k] not in ordered:
            ordered.append(CITATIONS[k])
    return ordered


def format_citations_text(entries: list[CitationEntry], project_name: str | None = None) -> str:
    """Render a plain-text citations report listing only the supplied entries."""
    header = "CarbonDock — Citations for Used Scientific Tools"
    if project_name:
        header += f" ({project_name})"
    lines = [
        header,
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "=" * len(header),
        "",
    ]
    for idx, entry in enumerate(entries, start=1):
        lines.append(f"[{idx}] {entry.name}")
        lines.append(f"    {entry.citation}")
        lines.append(f"    Link: {entry.url}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def export_citations_txt(
    project: Project | None,
    output_path: Path | str,
    reports: list[PLIPReport] | None = None,
    *,
    include_xlsx: bool = False,
    extra_tools: Iterable[str] = (),
) -> Path:
    """Write a ``citations.txt`` file containing only the packages used in the project/export."""
    entries = collect_used_citations(
        project,
        reports=reports,
        include_xlsx=include_xlsx,
        extra_tools=extra_tools,
    )
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    proj_name = project.name if project is not None else None
    out.write_text(format_citations_text(entries, project_name=proj_name), encoding="utf-8")
    return out

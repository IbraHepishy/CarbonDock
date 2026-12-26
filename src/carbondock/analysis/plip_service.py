"""Native in-process PLIP interaction profiling service (single pose & batch)."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import threading
from typing import Any, Callable

from carbondock.analysis.ifp_heatmap import export_ifp_heatmap_svg
from carbondock.analysis.complex_builder import build_complex_pdb
from carbondock.analysis.plip_export import (
    export_report_csv,
    export_report_json,
    export_report_xlsx,
    export_series_csv,
    export_series_xlsx,
    pose_export_prefix,
    series_export_prefix,
)
from carbondock.analysis.plip_models import PLIPReport, parse_plip_xml
from carbondock.core.citations import export_citations_txt
from carbondock.core.config import PLIPConfig
from carbondock.core.models import LigandItem, LigandStatus, Project, sort_poses
from carbondock.core.paths import ToolRegistry
from carbondock.core.runner import BatchExecutor, TaskResult, TaskRunner, TaskSpec


def _has_inprocess_plip() -> bool:
    try:
        return importlib.util.find_spec("plip.structure.preparation") is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def _has_xlsxwriter() -> bool:
    try:
        return importlib.util.find_spec("xlsxwriter") is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


_PLIP_LOCK = threading.Lock()


def _decode_xml(raw: Any) -> str:
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw)


class PLIPService:
    """Run PLIP synchronously/in-process or via CLI fallback without race conditions."""

    def __init__(
        self,
        config: PLIPConfig | None = None,
        tools: ToolRegistry | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self.config = config or PLIPConfig()
        self.tools = tools or ToolRegistry()
        self.cancel_event = cancel_event or threading.Event()

    def _run_inprocess_plip(self, complex_pdb: Path, out_dir: Path) -> Path:
        from plip.basic import config as plip_cfg
        from plip.exchange.report import StructureReport
        from plip.structure.preparation import PDBComplex

        xml_target = out_dir / "report.xml"
        with _PLIP_LOCK:
            plip_cfg.OUTPATH = str(out_dir)
            plip_cfg.PYMOL = bool(self.config.generate_pse)
            mol = PDBComplex()
            mol.output_path = str(out_dir) + os.sep
            mol.load_pdb(str(complex_pdb))
            if not mol.ligands:
                raise RuntimeError(f"PLIP could not detect any ligand in complex PDB: {complex_pdb}")
            # Analyze only the docked ligand (normalized to LIG:Z by complex_builder) when present
            # so receptor crystallographic ions/cofactors do not slow down per-pose profiling.
            target_ligs = [
                lig
                for lig in mol.ligands
                if getattr(lig, "hetid", "") == "LIG" and getattr(lig, "chain", "") == "Z"
            ] or list(mol.ligands)
            for ligand in target_ligs:
                mol.characterize_complex(ligand)

            streport = StructureReport(mol, outputprefix="report")
            xml_text = ""
            get_xml = getattr(streport, "get_xml", None)
            if callable(get_xml):
                try:
                    xml_text = _decode_xml(get_xml())
                except Exception:  # noqa: BLE001
                    xml_text = ""

            if not xml_text.strip():
                buf = io.StringIO()
                try:
                    with contextlib.redirect_stdout(buf):
                        returned = streport.write_xml(as_string=True)
                    xml_text = _decode_xml(returned).strip() or buf.getvalue()
                except TypeError:
                    xml_text = ""

            if xml_text.strip():
                xml_target.write_text(xml_text, encoding="utf-8")
            else:
                streport.write_xml(as_string=False)
                for fallback in (
                    Path.cwd() / "report.xml",
                    out_dir.parent / f"{out_dir.name}report.xml",
                ):
                    if not xml_target.is_file() and fallback.is_file():
                        shutil.move(str(fallback), str(xml_target))
                        break

            if self.config.generate_pse:
                try:
                    from plip.basic.remote import VisualizerData
                    from plip.visualization.visualize import visualize_in_pymol

                    plip_cfg.PYMOL = True
                    for site in sorted(mol.interaction_sets):
                        if len(mol.interaction_sets[site].interacting_res) > 0:
                            visualize_in_pymol(VisualizerData(mol, site))
                except Exception:  # noqa: BLE001
                    pass

        return xml_target

    def _run_cli_plip(
        self,
        complex_pdb: Path,
        out_dir: Path,
        runner: TaskRunner,
    ) -> Path:
        plip_bin = self.tools.find_executable("plip")
        if plip_bin is None:
            raise RuntimeError(
                "PLIP is not installed in the Python 3 environment and 'plip' CLI was not found. "
                "Install with: pip install -e '.[plip]'"
            )
        flags = "-x"
        if self.config.generate_pse:
            flags += "py"
        cmd = [str(plip_bin), "-f", str(complex_pdb), "-o", str(out_dir), flags]
        res = runner.run(TaskSpec(name=f"plip:{complex_pdb.stem}", command=cmd, cwd=out_dir))
        if not res.ok:
            raise RuntimeError(res.error or res.stderr or "PLIP CLI execution failed")
        return out_dir / "report.xml"

    def analyze_pose(
        self,
        receptor_pdb: Path | str,
        ligand_pose_path: Path | str,
        output_dir: Path | str,
        ligand_id: str = "",
        ligand_name: str = "",
        receptor_name: str = "",
        pose_id: int = 1,
        runner: TaskRunner | None = None,
        project: Project | None = None,
        *,
        ligand_sdf_path: Path | str | None = None,
    ) -> PLIPReport:
        """Build complex PDB deterministically (preserving CONECT bonds), run PLIP, parse XML, and export."""
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        runner = runner or TaskRunner(cancel_event=self.cancel_event)

        complex_pdb = out_dir / f"complex_{ligand_name or ligand_id or 'pose'}_pose{pose_id:02d}.pdb"
        build_complex_pdb(receptor_pdb, ligand_pose_path, complex_pdb, ligand_sdf_path=ligand_sdf_path)

        if _has_inprocess_plip():
            xml_path = self._run_inprocess_plip(complex_pdb, out_dir)
        else:
            xml_path = self._run_cli_plip(complex_pdb, out_dir, runner=runner)

        if not xml_path.is_file():
            raise FileNotFoundError(f"PLIP did not produce expected XML report: {xml_path}")

        report = parse_plip_xml(
            xml_path,
            ligand_id=ligand_id,
            ligand_name=ligand_name,
            receptor_name=receptor_name,
            pose_id=pose_id,
            complex_pdb=complex_pdb,
        )

        # Look for generated PyMOL session if present
        pse_matches = sorted(out_dir.glob("*.pse"))
        if pse_matches:
            report.pse_path = pse_matches[0]

        stem = pose_export_prefix(receptor_name, ligand_name, ligand_id, pose_id)
        export_report_json(report, out_dir / f"{stem}_plip.json")
        export_report_csv(report, out_dir / f"{stem}_plip.csv")
        wrote_xlsx = False
        if self.config.generate_xlsx and _has_xlsxwriter():
            export_report_xlsx(report, out_dir / f"{stem}_plip.xlsx")
            wrote_xlsx = True
        extra = ["pymol"] if report.pse_path is not None else []
        if project is not None:
            project.record_tool("plip")
            project.record_tool("lxml")
            if report.pse_path is not None:
                project.record_tool("pymol")
        export_citations_txt(
            project,
            out_dir / f"{stem}_citations.txt",
            reports=[report],
            include_xlsx=wrote_xlsx,
            extra_tools=extra,
        )

        return report

    def analyze_batch(
        self,
        project: Project,
        top_n_ligands: int | None = None,
        top_k_poses: int | None = None,
        max_workers: int = 1,
        skip_failed: bool = True,
        on_progress: Callable[[int, int, TaskResult], None] | None = None,
    ) -> list[PLIPReport]:
        """Run PLIP profiling across ranked completed ligands in a Project."""
        if project.target is None:
            raise ValueError("Project has no target receptor")
        receptor_pdb = project.target.prepared_pdb or project.target.source_path
        if not Path(receptor_pdb).is_file():
            raise FileNotFoundError(f"Target receptor PDB not found: {receptor_pdb}")

        k_poses = top_k_poses if top_k_poses is not None else max(1, self.config.top_n_poses)
        completed: list[LigandItem] = [
            lig
            for lig in project.ligands
            if lig.status == LigandStatus.COMPLETED and lig.target_poses
        ]
        completed.sort(key=lambda l: l.best_target_pose.affinity_kcal)  # type: ignore[union-attr]
        if top_n_ligands is not None:
            completed = completed[:top_n_ligands]

        tasks: list[TaskSpec] = []
        pose_refs: list[tuple[LigandItem, int]] = []
        for lig in completed:
            sorted_poses = sort_poses(lig.target_poses)[:k_poses]
            for pose_idx, pose in enumerate(sorted_poses):
                if pose.pdb_path is None or not Path(pose.pdb_path).is_file():
                    continue
                plip_dir = project.ligand_results_dir(lig.id) / "plip" / f"pose_{pose.pose_id:02d}"
                tasks.append(
                    TaskSpec(
                        name=f"plip:{lig.id}:pose{pose.pose_id}",
                        callable_fn=self.analyze_pose,
                        kwargs={
                            "receptor_pdb": receptor_pdb,
                            "ligand_pose_path": pose.pdb_path,
                            "ligand_sdf_path": pose.sdf_path,
                            "output_dir": plip_dir,
                            "ligand_id": lig.id,
                            "ligand_name": lig.name,
                            "receptor_name": project.target.name,
                            "pose_id": pose.pose_id,
                            "project": project,
                        },
                    )
                )
                pose_refs.append((lig, pose.pose_id))

        executor = BatchExecutor(
            max_workers=max_workers,
            skip_failed=skip_failed,
            cancel_event=self.cancel_event,
        )
        results = executor.run_all(tasks, on_progress=on_progress)

        reports: list[PLIPReport] = []
        for (lig, pose_id), res in zip(pose_refs, results):
            if res.ok and isinstance(res.value, PLIPReport):
                rep: PLIPReport = res.value
                reports.append(rep)
                matched_pdb: Path | None = None
                for pose in lig.target_poses:
                    if pose.pose_id == pose_id:
                        pose.plip_report_path = rep.xml_path
                        matched_pdb = Path(pose.pdb_path) if pose.pdb_path else None
                for eng_poses in lig.engine_poses.values():
                    for epose in eng_poses:
                        if epose.pose_id == pose_id and (
                            matched_pdb is None
                            or (epose.pdb_path and Path(epose.pdb_path).resolve() == matched_pdb.resolve())
                        ):
                            epose.plip_report_path = rep.xml_path
                if not lig.plip_summary:
                    lig.plip_summary = rep.total_counts()

        if reports:
            project.record_tool("plip")
            project.record_tool("lxml")
            prefix = series_export_prefix(project, reports)
            export_series_csv(project, reports, project.results_dir, prefix=prefix)
            wrote_xlsx = False
            if self.config.generate_xlsx and _has_xlsxwriter():
                export_series_xlsx(project, reports, project.results_dir / f"{prefix}_summary.xlsx")
                wrote_xlsx = True
            export_ifp_heatmap_svg(reports, project.results_dir / f"{prefix}_ifp_heatmap.svg")
            export_citations_txt(
                project,
                project.results_dir / f"{prefix}_citations.txt",
                reports=reports,
                include_xlsx=wrote_xlsx,
            )

        return reports

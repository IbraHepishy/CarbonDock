"""Export options dialog and export/IO controller for the Step 8 Results panel."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from carbondock.analysis.admet_service import export_admet_csv, project_has_admet
from carbondock.analysis.html_report import export_html_report
from carbondock.analysis.ifp_heatmap import export_ifp_heatmap_svg
from carbondock.analysis.plip_export import export_series_csv, export_series_xlsx, series_export_prefix
from carbondock.analysis.plip_models import PLIPReport, parse_plip_xml
from carbondock.analysis.plip_service import _has_xlsxwriter
from carbondock.analysis.pymol_bridge import generate_results_pml
from carbondock.analysis.sar_charts import export_sar_chart_svg
from carbondock.core.citations import export_citations_txt
from carbondock.core.models import rank_ligands
from carbondock.core.project_io import load_project, save_project
from carbondock.core.repro import export_reproducibility_bundle

if TYPE_CHECKING:
    from carbondock.gui.results.results_panel import ResultsTab


class _ExportOptionsDialog(QDialog):
    """Choose which series export files to write (CSV is optional for scripting tools)."""

    def __init__(
        self,
        parent: QWidget | None,
        *,
        has_xlsx: bool,
        has_reports: bool,
        has_admet: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export Series Options")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)

        intro = QLabel(
            "Select the formats to export. Plain-text CSV files are optional and mainly intended "
            "for downstream scripting or cheminformatics tools (R, Python, DataWarrior, KNIME).",
            self,
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self.xlsx_cb = QCheckBox(
            "Excel Workbook (.xlsx — Docking Results, Ligand Properties, IFP, Interactions)",
            self,
        )
        self.xlsx_cb.setChecked(has_xlsx)
        self.xlsx_cb.setEnabled(has_xlsx)
        if not has_xlsx:
            self.xlsx_cb.setToolTip("Requires XlsxWriter (install via Environment -> Python (pip)).")

        self.html_cb = QCheckBox("Interactive HTML Report (.html)", self)
        self.html_cb.setChecked(True)

        self.svg_cb = QCheckBox("Interaction Fingerprint Heatmap (.svg)", self)
        self.svg_cb.setChecked(has_reports)
        self.svg_cb.setEnabled(has_reports)
        if not has_reports:
            self.svg_cb.setToolTip("Run PLIP on at least one pose (or Batch PLIP) first.")

        self.cit_cb = QCheckBox("Citations (.txt)", self)
        self.cit_cb.setChecked(True)

        self.csv_cb = QCheckBox("Plain-text CSV tables (.csv — for R / Python / DataWarrior / KNIME)", self)
        self.csv_cb.setChecked(False)

        self.admet_csv_cb = QCheckBox("ADMET Predictions Table (.csv)", self)
        self.admet_csv_cb.setChecked(has_admet)
        self.admet_csv_cb.setEnabled(has_admet)
        if not has_admet:
            self.admet_csv_cb.setToolTip("Run ADMET on the ADMET & Developability tab first.")

        for cb in (self.xlsx_cb, self.html_cb, self.svg_cb, self.cit_cb, self.admet_csv_cb, self.csv_cb):
            lay.addWidget(cb)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def selected_options(self) -> dict[str, bool]:
        return {
            "xlsx": self.xlsx_cb.isChecked(),
            "html": self.html_cb.isChecked(),
            "svg": self.svg_cb.isChecked(),
            "citations": self.cit_cb.isChecked(),
            "admet_csv": self.admet_csv_cb.isChecked(),
            "csv": self.csv_cb.isChecked(),
        }


class ResultsExportController:
    """Handle project load/save, default persistence, report collection, and artifact exports."""

    def __init__(self, tab: ResultsTab) -> None:
        self._tab = tab

    def export_repro_bundle(self) -> None:
        tab = self._tab
        if tab._project is None:
            QMessageBox.warning(tab, "No Project", "Open or run a docking project first.")
            return
        default_path = str(tab._project.work_dir / f"{tab._project.name}.carbondock.zip")
        chosen, _ = QFileDialog.getSaveFileName(
            tab,
            "Export Reproducibility Bundle",
            default_path,
            "CarbonDock Repro Bundles (*.carbondock.zip);;Zip Archives (*.zip)",
        )
        if not chosen:
            return
        try:
            saved = export_reproducibility_bundle(tab._project, chosen, config=tab._config)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(tab, "Export Failed", str(exc))
            return
        tab.log_message.emit("success", f"Exported reproducibility bundle: {saved}")
        QMessageBox.information(
            tab,
            "Reproducibility Bundle Exported",
            f"Saved verifiable bundle to:\n{saved}\n\nVerify anytime with:\n  carbondock-cli reproduce \"{saved}\" --verify-only",
        )

    def load_project_dialog(self) -> None:
        tab = self._tab
        path_str, _ = QFileDialog.getOpenFileName(
            tab,
            "Open CarbonDock Project",
            "",
            "CarbonDock Projects (*.cdock *.carbondock.json *.json);;All Files (*)",
        )
        if not path_str:
            return
        path = Path(path_str)
        proj = load_project(path)
        tab.set_project(proj)
        tab.project_loaded.emit(proj)
        tab.log_message.emit("success", f"Loaded project: {path}")

    def save_project(self) -> None:
        tab = self._tab
        if tab._project is None:
            return
        saved = save_project(tab._project)
        tab.log_message.emit("success", f"Saved project manifest: {saved}")

    def save_as_default(self) -> None:
        tab = self._tab
        tab._config.plip.generate_xlsx = tab.plip_xlsx_cb.isChecked()
        tab._config.plip.generate_xml = tab.plip_xml_cb.isChecked()
        tab._config.plip.generate_pse = tab.plip_pse_cb.isChecked()
        tab._config.plip.top_n_poses = tab.plip_batch_spin.value()
        tab._config.consensus.pose_rmsd_cutoff = tab.rmsd_cutoff_spin.value()
        tab._config.consensus.method = str(tab.consensus_method_combo.currentData() or "ecr")
        tab._config.prolif.interaction_preset = str(tab.prolif_preset_combo.currentData() or "default")
        tab._config.prolif.vicinity_cutoff = tab.prolif_vicinity_spin.value()
        tab._config.admet.backend = str(tab.admet_backend_combo.currentData() or "auto")
        tab._config.save()
        tab.config_default_saved.emit(tab._config)
        tab.log_message.emit("info", "Saved Step 8 results & interaction defaults to config.json.")

    def collect_all_plip_reports(self) -> list[PLIPReport]:
        """Collect all PLIP reports from cache or on-disk report.xml files for the active project."""
        tab = self._tab
        if tab._project is None:
            return list(tab._reports_cache.values())

        reports: list[PLIPReport] = []
        seen_keys: set[tuple[str, int]] = set()
        rec_name = tab._project.target.name if tab._project.target else ""

        for lig in rank_ligands(tab._project.ligands):
            all_poses = (
                *lig.target_poses,
                *lig.offtarget_poses,
                *(p for ep in lig.engine_poses.values() for p in ep),
            )
            for pose in all_poses:
                key = (lig.id, pose.pose_id)
                if key in seen_keys:
                    continue
                cached = tab._reports_cache.get(key)
                if cached is not None:
                    seen_keys.add(key)
                    reports.append(cached)
                    continue

                candidates: list[Path] = []
                if pose.plip_report_path:
                    candidates.append(Path(pose.plip_report_path))
                candidates.append(
                    tab._project.ligand_results_dir(lig.id)
                    / "plip"
                    / f"pose_{pose.pose_id:02d}"
                    / "report.xml"
                )
                xml_file = next((c for c in candidates if c.is_file()), None)
                if xml_file is None:
                    continue
                try:
                    rep = parse_plip_xml(
                        xml_file,
                        ligand_id=lig.id,
                        ligand_name=lig.name,
                        receptor_name=rec_name,
                        pose_id=pose.pose_id,
                    )
                except Exception:
                    continue
                tab._reports_cache[key] = rep
                if not pose.plip_report_path:
                    pose.plip_report_path = xml_file
                seen_keys.add(key)
                reports.append(rep)

        for key, rep in tab._reports_cache.items():
            if key not in seen_keys:
                seen_keys.add(key)
                reports.append(rep)

        return reports

    def export_selected_artifacts(self, selection: dict[str, bool]) -> None:
        """Export the artifacts selected inside the Exports & Reproducibility sub-page."""
        tab = self._tab
        if tab._project is None:
            QMessageBox.warning(tab, "No Project", "Open or run a docking project first.")
            return
        if not any(selection.values()):
            QMessageBox.information(tab, "Nothing Selected", "Select at least one artifact to export.")
            return
        folder = QFileDialog.getExistingDirectory(tab, "Select Export Directory", str(tab._project.results_dir))
        if not folder:
            return
        out_dir = Path(folder)
        reports = self.collect_all_plip_reports()
        prefix = series_export_prefix(tab._project, reports)
        has_xlsx = _has_xlsxwriter()
        exported: list[str] = []
        notes: list[str] = []

        if selection.get("xlsx") and has_xlsx:
            exported.append(str(export_series_xlsx(tab._project, reports, out_dir / f"{prefix}_summary.xlsx")))
        if selection.get("html"):
            exported.append(
                str(export_html_report(tab._project, out_dir / f"{prefix}_report.html", reports=reports, theme=tab._theme))
            )
        if selection.get("figures_pymol"):
            sar_map = {
                f"{prefix}_efficiency_scatter.svg": tab.sar_panel.eff_card.svg_xml(),
                f"{prefix}_engine_correlation.svg": tab.sar_panel.corr_card.svg_xml(),
                f"{prefix}_descriptor_dist.svg": tab.sar_panel.dist_card.svg_xml(),
                f"{prefix}_interaction_hotspots.svg": tab.sar_panel.hotspot_card.svg_xml(),
            }
            for fname, xml in sar_map.items():
                if xml:
                    exported.append(str(export_sar_chart_svg(xml, out_dir / fname)))
            if reports:
                exported.append(str(export_ifp_heatmap_svg(reports, out_dir / f"{prefix}_ifp_heatmap.svg")))
            else:
                notes.append("SVG IFP heatmap skipped — run PLIP on at least one pose first.")
            rec_cand = (
                (tab._project.target.prepared_pdb or tab._project.target.source_path)
                if tab._project.target is not None
                else None
            )
            top_poses: list[Path | str] = [
                p_file
                for lig in rank_ligands(tab._project.ligands)[:5]
                if lig.best_target_pose is not None
                and (p_file := (lig.best_target_pose.sdf_path or lig.best_target_pose.pdb_path)) is not None
                and Path(p_file).is_file()
            ]
            if rec_cand is not None and Path(rec_cand).is_file() and top_poses:
                exported.append(str(generate_results_pml(rec_cand, top_poses, out_dir / f"{prefix}_results.pml")))
        if selection.get("repro_bundle"):
            exported.append(
                str(export_reproducibility_bundle(tab._project, out_dir / f"{prefix}.carbondock.zip", config=tab._config))
            )
        if selection.get("csv_raw"):
            summary_csv, ifp_csv = export_series_csv(tab._project, reports, out_dir, prefix=prefix)
            exported.extend([str(summary_csv), str(ifp_csv)])
        want_admet = bool(selection.get("admet_csv")) or (bool(selection.get("csv_raw")) and project_has_admet(tab._project))
        if want_admet:
            if project_has_admet(tab._project):
                exported.append(str(export_admet_csv(tab._project, out_dir / f"{prefix}_admet.csv")))
            else:
                notes.append("ADMET CSV skipped — run ADMET on the ADMET & Developability tab first.")

        msg = "Exported:\n" + "\n".join(f"- {p}" for p in exported) if exported else "No files were exported."
        if notes:
            msg += "\n" + "\n".join(f"Note: {n}" for n in notes)
        tab.log_message.emit("success", msg)
        QMessageBox.information(tab, "Export Complete", msg)

    def export_series(self) -> None:
        tab = self._tab
        if tab._project is None:
            return
        reports = self.collect_all_plip_reports()
        has_xlsx = _has_xlsxwriter()
        has_admet = project_has_admet(tab._project)
        dlg = _ExportOptionsDialog(tab, has_xlsx=has_xlsx, has_reports=bool(reports), has_admet=has_admet)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        opts = dlg.selected_options()
        if not any(opts.values()):
            QMessageBox.information(tab, "Nothing Selected", "Select at least one export format.")
            return
        folder = QFileDialog.getExistingDirectory(tab, "Select Export Directory", str(tab._project.results_dir))
        if not folder:
            return
        out_dir = Path(folder)
        prefix = series_export_prefix(tab._project, reports)
        exported: list[str] = []
        notes: list[str] = []

        if opts["xlsx"] and has_xlsx:
            xlsx = export_series_xlsx(tab._project, reports, out_dir / f"{prefix}_summary.xlsx")
            exported.append(str(xlsx))
        if opts["csv"]:
            summary_csv, ifp_csv = export_series_csv(tab._project, reports, out_dir, prefix=prefix)
            exported.append(str(summary_csv))
            exported.append(str(ifp_csv))
        if opts.get("admet_csv") or (opts["csv"] and has_admet):
            if has_admet:
                exported.append(str(export_admet_csv(tab._project, out_dir / f"{prefix}_admet.csv")))
            else:
                notes.append("ADMET CSV skipped — run ADMET on the ADMET & Developability tab first.")
        if opts["svg"]:
            if reports:
                svg_path = export_ifp_heatmap_svg(reports, out_dir / f"{prefix}_ifp_heatmap.svg")
                exported.append(str(svg_path))
            else:
                notes.append("SVG IFP heatmap skipped — run PLIP on at least one pose (or Batch PLIP) first.")
        if opts["citations"]:
            cit_txt = export_citations_txt(
                tab._project,
                out_dir / f"{prefix}_citations.txt",
                reports=reports,
                include_xlsx=bool(opts["xlsx"] and has_xlsx),
            )
            exported.append(str(cit_txt))
        if opts["html"]:
            html_path = export_html_report(
                tab._project,
                out_dir / f"{prefix}_report.html",
                reports=reports,
                theme=tab._theme,
            )
            exported.append(str(html_path))

        msg = "Exported:\n" + "\n".join(f"- {p}" for p in exported) if exported else "No files were exported."
        if notes:
            msg += "\n" + "\n".join(f"Note: {n}" for n in notes)
        tab.log_message.emit("success", msg)
        QMessageBox.information(tab, "Export Complete", msg)

    def export_html_report(self) -> None:
        tab = self._tab
        if tab._project is None:
            QMessageBox.warning(tab, "No Project", "Load or run a docking project first.")
            return
        reports = self.collect_all_plip_reports()
        prefix = series_export_prefix(tab._project, reports)
        default_path = tab._project.results_dir / f"{prefix}_report.html"
        path_str, _ = QFileDialog.getSaveFileName(
            tab,
            "Export Self-Contained HTML Report",
            str(default_path),
            "HTML Reports (*.html);;All Files (*)",
        )
        if not path_str:
            return
        written = export_html_report(
            tab._project,
            path_str,
            reports=reports,
            theme=tab._theme,
        )
        msg = f"Exported interactive HTML report:\n- {written}"
        tab.log_message.emit("success", msg)
        QMessageBox.information(tab, "HTML Report Exported", msg)

    def export_citations(self) -> None:
        tab = self._tab
        if tab._project is None:
            return
        reports = self.collect_all_plip_reports()
        prefix = series_export_prefix(tab._project, reports)
        default_path = tab._project.results_dir / f"{prefix}_citations.txt"
        path_str, _ = QFileDialog.getSaveFileName(
            tab,
            "Export Citations for Used Packages",
            str(default_path),
            "Text Files (*.txt);;All Files (*)",
        )
        if not path_str:
            return
        cit_txt = export_citations_txt(
            tab._project,
            path_str,
            reports=reports,
            include_xlsx=(tab._project.results_dir / f"{prefix}_summary.xlsx").is_file(),
        )
        msg = f"Exported citations for used packages:\n- {cit_txt}"
        tab.log_message.emit("success", msg)
        QMessageBox.information(tab, "Citations Exported", msg)

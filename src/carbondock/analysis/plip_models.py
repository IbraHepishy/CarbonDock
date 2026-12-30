"""Canonical PLIP interaction data models and stdlib XML report parser."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET


@dataclass
class InteractionRecord:
    """Single non-covalent protein-ligand interaction detected by PLIP."""

    kind: str  # hbond, hydrophobic, water_bridge, salt_bridge, pi_stack, pi_cation, halogen, metal
    res_type: str
    res_nr: str
    res_chain: str
    distance: float
    angle: float | None = None
    detail: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def residue_label(self) -> str:
        return f"{self.res_type}{self.res_nr}:{self.res_chain}"

    @property
    def fingerprint_key(self) -> str:
        return f"{self.res_type}{self.res_nr}_{self.res_chain}:{self.kind}"


@dataclass
class BindingSiteProfile:
    """Interactions and metadata for one PLIP-detected binding site."""

    bsid: str
    ligand_name: str
    ligand_type: str
    chain: str
    position: str
    molweight: float | None = None
    smiles: str | None = None
    interactions: list[InteractionRecord] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        hbonds = [i for i in self.interactions if i.kind == "hbond"]
        hbond_back = sum(1 for i in hbonds if not i.extra.get("sidechain", True))
        hbond_nonback = len(hbonds) - hbond_back
        hydrophobics = sum(1 for i in self.interactions if i.kind == "hydrophobic")
        wbridges = sum(1 for i in self.interactions if i.kind == "water_bridge")
        sbridges = sum(1 for i in self.interactions if i.kind == "salt_bridge")
        pistacks = sum(1 for i in self.interactions if i.kind == "pi_stack")
        pications = sum(1 for i in self.interactions if i.kind == "pi_cation")
        halogens = sum(1 for i in self.interactions if i.kind == "halogen")
        metal = sum(1 for i in self.interactions if i.kind == "metal")
        return {
            "hbonds": len(hbonds),
            "hbond_back": hbond_back,
            "hbond_nonback": hbond_nonback,
            "hydrophobics": hydrophobics,
            "wbridges": wbridges,
            "sbridges": sbridges,
            "pistacks": pistacks,
            "pications": pications,
            "halogens": halogens,
            "metal": metal,
            "total": len(self.interactions),
        }


@dataclass
class PLIPReport:
    """Parsed PLIP report for a docked ligand pose."""

    ligand_id: str
    ligand_name: str
    receptor_name: str
    pose_id: int = 1
    complex_pdb: Path | None = None
    pdbid: str = ""
    version: str = ""
    binding_sites: list[BindingSiteProfile] = field(default_factory=list)
    xml_path: Path | None = None
    pse_path: Path | None = None

    def all_interactions(self) -> list[InteractionRecord]:
        return [inter for bsite in self.binding_sites for inter in bsite.interactions]

    def total_counts(self) -> dict[str, int]:
        keys = (
            "hbonds",
            "hbond_back",
            "hbond_nonback",
            "hydrophobics",
            "wbridges",
            "sbridges",
            "pistacks",
            "pications",
            "halogens",
            "metal",
            "total",
        )
        totals = {k: 0 for k in keys}
        for bsite in self.binding_sites:
            c = bsite.counts()
            for k in keys:
                totals[k] += c[k]
        return totals

    def to_dict(self) -> dict[str, Any]:
        return {
            "ligand_id": self.ligand_id,
            "ligand_name": self.ligand_name,
            "receptor_name": self.receptor_name,
            "pose_id": self.pose_id,
            "complex_pdb": str(self.complex_pdb) if self.complex_pdb else None,
            "pdbid": self.pdbid,
            "version": self.version,
            "xml_path": str(self.xml_path) if self.xml_path else None,
            "pse_path": str(self.pse_path) if self.pse_path else None,
            "total_counts": self.total_counts(),
            "binding_sites": [
                {
                    "bsid": bs.bsid,
                    "ligand_name": bs.ligand_name,
                    "ligand_type": bs.ligand_type,
                    "chain": bs.chain,
                    "position": bs.position,
                    "molweight": bs.molweight,
                    "smiles": bs.smiles,
                    "counts": bs.counts(),
                    "interactions": [asdict(i) for i in bs.interactions],
                }
                for bs in self.binding_sites
            ],
        }


def _txt(el: ET.Element | None, tag: str, default: str = "") -> str:
    if el is None:
        return default
    child = el.find(tag)
    if child is None or child.text is None:
        return default
    return child.text.strip()


def _flt(el: ET.Element | None, tag: str, default: float = 0.0) -> float:
    raw = _txt(el, tag, "")
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _opt_flt(el: ET.Element | None, tag: str) -> float | None:
    raw = _txt(el, tag, "")
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _bool(el: ET.Element | None, tag: str, default: bool = False) -> bool:
    raw = _txt(el, tag, "").lower()
    if raw in {"true", "1", "yes"}:
        return True
    if raw in {"false", "0", "no"}:
        return False
    return default


def _parse_xyz(el: ET.Element | None, tag: str) -> tuple[float, float, float] | None:
    if el is None:
        return None
    node = el.find(tag)
    if node is None:
        return None
    xs, ys, zs = _opt_flt(node, "x"), _opt_flt(node, "y"), _opt_flt(node, "z")
    if xs is None or ys is None or zs is None:
        return None
    return (xs, ys, zs)


def parse_plip_xml(
    xml_path: Path | str,
    ligand_id: str = "",
    ligand_name: str = "",
    receptor_name: str = "",
    pose_id: int = 1,
    complex_pdb: Path | None = None,
) -> PLIPReport:
    """Parse a PLIP report.xml into a PLIPReport using stdlib xml.etree.ElementTree."""
    xfile = Path(xml_path)
    tree = ET.parse(xfile)
    root = tree.getroot()

    version = _txt(root, "plipversion") or root.attrib.get("version", "")
    pdbid = _txt(root, "pdbid")

    binding_sites: list[BindingSiteProfile] = []
    for bs_el in root.findall("bindingsite"):
        bsid = bs_el.attrib.get("id", "")
        ident = bs_el.find("identifiers")
        props = bs_el.find("lig_properties")
        longname = _txt(ident, "longname") or _txt(ident, "hetid") or ligand_name
        hetid = _txt(ident, "hetid")
        chain = _txt(ident, "chain")
        position = _txt(ident, "position")
        ligtype = _txt(ident, "ligtype") or "SMALLMOLECULE"
        if not bsid:
            bsid = f"{hetid}:{chain}:{position}".strip(":")

        interactions: list[InteractionRecord] = []
        inter_el = bs_el.find("interactions")
        if inter_el is not None:
            for hb in inter_el.findall("./hydrogen_bonds/hydrogen_bond"):
                sidechain = _bool(hb, "sidechain", default=True)
                protisdon = _bool(hb, "protisdon")
                hb_extra: dict[str, Any] = {
                    "sidechain": sidechain,
                    "protisdon": protisdon,
                    "lig_atom_type": _txt(hb, "acceptortype") if protisdon else _txt(hb, "donortype"),
                    "lig_role": "acceptor" if protisdon else "donor",
                }
                lig_coo = _parse_xyz(hb, "ligcoo")
                if lig_coo is not None:
                    hb_extra["lig_coord"] = lig_coo
                interactions.append(
                    InteractionRecord(
                        kind="hbond",
                        res_type=_txt(hb, "restype"),
                        res_nr=_txt(hb, "resnr"),
                        res_chain=_txt(hb, "reschain"),
                        distance=_flt(hb, "dist_d-a") or _flt(hb, "dist_h-a"),
                        angle=_opt_flt(hb, "don_angle"),
                        detail="Sidechain" if sidechain else "Backbone",
                        extra=hb_extra,
                    )
                )

            for hy in inter_el.findall("./hydrophobic_interactions/hydrophobic_interaction"):
                lig_idx = _txt(hy, "ligcarbonidx")
                prot_idx = _txt(hy, "protcarbonidx")
                hy_extra: dict[str, Any] = {
                    "ligcarbonidx": lig_idx,
                    "protcarbonidx": prot_idx,
                    "lig_atom_type": "C",
                }
                lig_coo = _parse_xyz(hy, "ligcoo")
                if lig_coo is not None:
                    hy_extra["lig_coord"] = lig_coo
                interactions.append(
                    InteractionRecord(
                        kind="hydrophobic",
                        res_type=_txt(hy, "restype"),
                        res_nr=_txt(hy, "resnr"),
                        res_chain=_txt(hy, "reschain"),
                        distance=_flt(hy, "dist"),
                        detail=f"Lig:{lig_idx} - Prot:{prot_idx}",
                        extra=hy_extra,
                    )
                )

            for wb in inter_el.findall("./water_bridges/water_bridge"):
                dist_aw = _flt(wb, "dist_a-w")
                dist_dw = _flt(wb, "dist_d-w")
                protisdon = _bool(wb, "protisdon")
                wb_extra: dict[str, Any] = {
                    "dist_d_w": dist_dw,
                    "dist_a_w": dist_aw,
                    "protisdon": protisdon,
                    "lig_atom_type": _txt(wb, "acceptortype") if protisdon else _txt(wb, "donortype"),
                }
                lig_coo = _parse_xyz(wb, "ligcoo")
                if lig_coo is not None:
                    wb_extra["lig_coord"] = lig_coo
                interactions.append(
                    InteractionRecord(
                        kind="water_bridge",
                        res_type=_txt(wb, "restype"),
                        res_nr=_txt(wb, "resnr"),
                        res_chain=_txt(wb, "reschain"),
                        distance=dist_dw or dist_aw,
                        angle=_opt_flt(wb, "don_angle"),
                        detail=f"d_dw={dist_dw:.2f}, d_aw={dist_aw:.2f}",
                        extra=wb_extra,
                    )
                )

            for sb in inter_el.findall("./salt_bridges/salt_bridge"):
                protispos = _bool(sb, "protispos")
                lig_group = _txt(sb, "lig_group")
                sb_extra: dict[str, Any] = {
                    "protispos": protispos,
                    "lig_group": lig_group,
                    "lig_atom_type": lig_group or ("Anion" if protispos else "Cation"),
                }
                lig_coo = _parse_xyz(sb, "ligcoo")
                if lig_coo is not None:
                    sb_extra["lig_coord"] = lig_coo
                interactions.append(
                    InteractionRecord(
                        kind="salt_bridge",
                        res_type=_txt(sb, "restype"),
                        res_nr=_txt(sb, "resnr"),
                        res_chain=_txt(sb, "reschain"),
                        distance=_flt(sb, "dist"),
                        detail=f"{'Positive' if protispos else 'Negative'} ({lig_group})",
                        extra=sb_extra,
                    )
                )

            for ps in inter_el.findall("./pi_stacks/pi_stack"):
                offset = _opt_flt(ps, "offset")
                stack_type = _txt(ps, "type")
                ps_extra: dict[str, Any] = {
                    "offset": offset,
                    "type": stack_type,
                    "lig_atom_type": "Ring",
                }
                lig_coo = _parse_xyz(ps, "ligcoo")
                if lig_coo is not None:
                    ps_extra["lig_coord"] = lig_coo
                interactions.append(
                    InteractionRecord(
                        kind="pi_stack",
                        res_type=_txt(ps, "restype"),
                        res_nr=_txt(ps, "resnr"),
                        res_chain=_txt(ps, "reschain"),
                        distance=_flt(ps, "centdist"),
                        angle=_opt_flt(ps, "angle"),
                        detail=f"{stack_type} offset={offset}" if offset is not None else stack_type,
                        extra=ps_extra,
                    )
                )

            for pc in inter_el.findall("./pi_cation_interactions/pi_cation_interaction"):
                offset = _opt_flt(pc, "offset")
                protcharged = _bool(pc, "protcharged")
                pc_extra: dict[str, Any] = {
                    "offset": offset,
                    "protcharged": protcharged,
                    "lig_atom_type": "Ring" if protcharged else "Cation",
                }
                lig_coo = _parse_xyz(pc, "ligcoo")
                if lig_coo is not None:
                    pc_extra["lig_coord"] = lig_coo
                interactions.append(
                    InteractionRecord(
                        kind="pi_cation",
                        res_type=_txt(pc, "restype"),
                        res_nr=_txt(pc, "resnr"),
                        res_chain=_txt(pc, "reschain"),
                        distance=_flt(pc, "dist"),
                        detail=f"{'Protein' if protcharged else 'Ligand'} charged",
                        extra=pc_extra,
                    )
                )

            for hal in inter_el.findall("./halogen_bonds/halogen_bond"):
                acc_angle = _opt_flt(hal, "acc_angle")
                hal_extra: dict[str, Any] = {
                    "acc_angle": acc_angle,
                    "lig_atom_type": _txt(hal, "donortype") or "Hal",
                }
                lig_coo = _parse_xyz(hal, "ligcoo")
                if lig_coo is not None:
                    hal_extra["lig_coord"] = lig_coo
                interactions.append(
                    InteractionRecord(
                        kind="halogen",
                        res_type=_txt(hal, "restype"),
                        res_nr=_txt(hal, "resnr"),
                        res_chain=_txt(hal, "reschain"),
                        distance=_flt(hal, "dist"),
                        angle=_opt_flt(hal, "don_angle"),
                        detail=f"acc_angle={acc_angle}" if acc_angle is not None else "",
                        extra=hal_extra,
                    )
                )

            for mc in inter_el.findall("./metal_complexes/metal_complex"):
                metal_type = _txt(mc, "metal_type")
                geom = _txt(mc, "geometry")
                mc_extra: dict[str, Any] = {
                    "metal_type": metal_type,
                    "geometry": geom,
                    "lig_atom_type": _txt(mc, "target_type") or "Coord",
                }
                lig_coo = _parse_xyz(mc, "ligcoo")
                if lig_coo is not None:
                    mc_extra["lig_coord"] = lig_coo
                interactions.append(
                    InteractionRecord(
                        kind="metal",
                        res_type=_txt(mc, "restype"),
                        res_nr=_txt(mc, "resnr"),
                        res_chain=_txt(mc, "reschain"),
                        distance=_flt(mc, "dist"),
                        detail=f"{metal_type} ({geom})".strip(),
                        extra=mc_extra,
                    )
                )

        binding_sites.append(
            BindingSiteProfile(
                bsid=bsid,
                ligand_name=longname,
                ligand_type=ligtype,
                chain=chain,
                position=position,
                molweight=_opt_flt(props, "molweight"),
                smiles=_txt(props, "smiles") or None,
                interactions=interactions,
            )
        )

    return PLIPReport(
        ligand_id=ligand_id,
        ligand_name=ligand_name or (binding_sites[0].ligand_name if binding_sites else ""),
        receptor_name=receptor_name,
        pose_id=pose_id,
        complex_pdb=complex_pdb,
        pdbid=pdbid,
        version=version,
        binding_sites=binding_sites,
        xml_path=xfile,
    )

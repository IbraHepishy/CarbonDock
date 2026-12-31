"""Download and validate receptor structures from the RCSB PDB by 4-character PDB ID."""

from __future__ import annotations

import json
from pathlib import Path
import re
import tempfile
from typing import Any
import urllib.error
import urllib.request


PDB_CODE_RE = re.compile(r"^[0-9][A-Za-z0-9]{3}$")
_RCSB_DOWNLOAD_URL = "https://files.rcsb.org/download/{code}.{ext}"
_USER_AGENT = "CarbonDock/1.0"


def _strip_pdb_prefix(value: str) -> str:
    raw = (value or "").strip()
    if raw.lower().startswith("pdb:"):
        raw = raw[4:].strip()
    return raw


def is_pdb_code(value: str) -> bool:
    """Return True if value matches a 4-character PDB ID (with optional 'pdb:' prefix)."""
    return bool(PDB_CODE_RE.match(_strip_pdb_prefix(value)))


def normalize_pdb_code(value: str) -> str:
    """Normalize a PDB code to uppercase 4-character format, raising ValueError if invalid."""
    code = _strip_pdb_prefix(value).upper()
    if not PDB_CODE_RE.match(code):
        raise ValueError(
            f"Invalid PDB code '{value}'. Expected a 4-character RCSB PDB ID (e.g. '4ASD')."
        )
    return code


def _download_text(url: str, timeout: float) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        raw = resp.read()
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw)


def _has_atom_records(pdb_text: str) -> bool:
    return any(line.startswith(("ATOM  ", "HETATM")) for line in pdb_text.splitlines())


def _cif_text_to_pdb(cif_text: str, code: str, out_pdb: Path) -> bool:
    """Convert mmCIF text to PDB using Gemmi (preferred) or BioPython fallback."""
    with tempfile.NamedTemporaryFile("w", suffix=".cif", encoding="utf-8", delete=False) as tmp:
        tmp.write(cif_text)
        tmp_path = Path(tmp.name)
    try:
        try:
            import gemmi  # type: ignore[import-not-found]

            st = gemmi.read_structure(str(tmp_path))
            st.shorten_chain_names()
            st.write_pdb(str(out_pdb))
            if out_pdb.is_file() and out_pdb.stat().st_size > 0:
                return True
        except Exception:  # noqa: BLE001
            pass

        try:
            from Bio.PDB.MMCIFParser import MMCIFParser
            from Bio.PDB.PDBIO import PDBIO
        except ImportError:
            return False

        parser = MMCIFParser(QUIET=True)
        structure = parser.get_structure(code, str(tmp_path))
        io = PDBIO()
        io.set_structure(structure)
        io.save(str(out_pdb))
        return out_pdb.is_file() and out_pdb.stat().st_size > 0
    except Exception:  # noqa: BLE001
        return False
    finally:
        tmp_path.unlink(missing_ok=True)


def fetch_pdb_from_rcsb(
    pdb_code: str,
    dest_dir: Path | str,
    timeout: float = 30.0,
) -> Path:
    """Fetch a receptor structure from RCSB PDB and save it as `<dest_dir>/<CODE>.pdb`.

    Falls back to downloading the mmCIF entry and converting to PDB via BioPython
    when a legacy `.pdb` file is unavailable (HTTP 404).
    """
    code = normalize_pdb_code(pdb_code)
    out_dir = Path(dest_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_pdb = out_dir / f"{code}.pdb"

    pdb_url = _RCSB_DOWNLOAD_URL.format(code=code, ext="pdb")
    try:
        text = _download_text(pdb_url, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise RuntimeError(f"Failed to download PDB '{code}' from RCSB (HTTP {exc.code}).") from exc
        cif_url = _RCSB_DOWNLOAD_URL.format(code=code, ext="cif")
        try:
            cif_text = _download_text(cif_url, timeout=timeout)
        except urllib.error.HTTPError as cif_exc:
            if cif_exc.code == 404:
                raise FileNotFoundError(f"PDB entry '{code}' was not found on RCSB PDB.") from cif_exc
            raise RuntimeError(
                f"Failed to download mmCIF '{code}' from RCSB (HTTP {cif_exc.code})."
            ) from cif_exc
        if not _cif_text_to_pdb(cif_text, code, out_pdb):
            raise FileNotFoundError(
                f"PDB entry '{code}' has no legacy .pdb file on RCSB PDB and could not be converted from mmCIF."
            )
        if not _has_atom_records(out_pdb.read_text(encoding="utf-8", errors="replace")):
            out_pdb.unlink(missing_ok=True)
            raise ValueError(f"Downloaded entry '{code}' contains no ATOM/HETATM records.")
        return out_pdb
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error while downloading PDB '{code}' from RCSB: {exc.reason}") from exc

    if not _has_atom_records(text):
        raise ValueError(f"Downloaded PDB '{code}' contains no ATOM/HETATM records.")

    out_pdb.write_text(text, encoding="utf-8")
    return out_pdb


UNIPROT_RE = re.compile(r"^[OPQ][0-9][A-Z0-9]{3}[0-9]$|^[A-NR-Z][0-9]([A-Z][A-Z0-9]{2}[0-9]){1,2}$", re.IGNORECASE)
_ALPHAFOLD_API_URL = "https://alphafold.ebi.ac.uk/api/prediction/{uid}"
_ALPHAFOLD_VERSIONS = ("v6", "v4")
_ALPHAFOLD_URL = "https://alphafold.ebi.ac.uk/files/AF-{uid}-F1-model_{ver}.{ext}"


def _strip_af_prefix(value: str) -> str:
    raw = (value or "").strip()
    for prefix in ("af:", "alphafold:", "uniprot:"):
        if raw.lower().startswith(prefix):
            raw = raw[len(prefix) :].strip()
            break
    return raw


def is_uniprot_id(value: str) -> bool:
    """Return True if value matches a standard UniProt accession (optionally prefixed with 'AF:')."""
    return bool(UNIPROT_RE.match(_strip_af_prefix(value)))


def normalize_uniprot_id(value: str) -> str:
    """Normalize a UniProt accession to uppercase, raising ValueError if invalid."""
    uid = _strip_af_prefix(value).upper()
    if not UNIPROT_RE.match(uid):
        raise ValueError(f"Invalid UniProt ID '{value}'. Example: 'P00533' or 'AF:P00533'.")
    return uid


def _resolve_alphafold_urls(uid: str, timeout: float) -> tuple[list[str], list[str]]:
    """Query the EBI AlphaFold API for current PDB/mmCIF URLs, falling back to v6/v4 templates."""
    api_url = _ALPHAFOLD_API_URL.format(uid=uid)
    api_pdb_url: str | None = None
    api_cif_url: str | None = None
    try:
        raw = _download_text(api_url, timeout=timeout)
        payload = json.loads(raw)
        if isinstance(payload, list) and payload and isinstance(payload[0], dict):
            entry = payload[0]
            if isinstance(entry.get("pdbUrl"), str) and entry["pdbUrl"].strip():
                api_pdb_url = entry["pdbUrl"].strip()
            if isinstance(entry.get("cifUrl"), str) and entry["cifUrl"].strip():
                api_cif_url = entry["cifUrl"].strip()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise FileNotFoundError(f"AlphaFold model for UniProt '{uid}' was not found.") from exc
    except (urllib.error.URLError, json.JSONDecodeError, ValueError, TypeError):
        # Fall back to versioned file URLs (e.g. mocked tests or transient API metadata failure).
        pass

    pdb_urls = [api_pdb_url] if api_pdb_url else [_ALPHAFOLD_URL.format(uid=uid, ver=v, ext="pdb") for v in _ALPHAFOLD_VERSIONS]
    cif_urls = [api_cif_url] if api_cif_url else [_ALPHAFOLD_URL.format(uid=uid, ver=v, ext="cif") for v in _ALPHAFOLD_VERSIONS]
    return pdb_urls, cif_urls


def fetch_alphafold_from_ebi(
    uniprot_id: str,
    dest_dir: Path | str,
    timeout: float = 30.0,
) -> Path:
    """Download a predicted model from the AlphaFold DB as ``AF-<UID>.pdb`` (or ``.cif``)."""
    uid = normalize_uniprot_id(uniprot_id)
    out_dir = Path(dest_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_pdb = out_dir / f"AF-{uid}.pdb"

    pdb_urls, cif_urls = _resolve_alphafold_urls(uid, timeout=timeout)

    for pdb_url in pdb_urls:
        try:
            text = _download_text(pdb_url, timeout=timeout)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                continue
            raise RuntimeError(f"Failed to download AlphaFold '{uid}' (HTTP {exc.code}).") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Network error while downloading AlphaFold '{uid}': {exc.reason}") from exc
        if not _has_atom_records(text):
            raise ValueError(f"AlphaFold entry '{uid}' contains no ATOM/HETATM records.")
        out_pdb.write_text(text, encoding="utf-8")
        return out_pdb

    for cif_url in cif_urls:
        try:
            cif_text = _download_text(cif_url, timeout=timeout)
        except urllib.error.HTTPError as cif_exc:
            if cif_exc.code == 404:
                continue
            raise RuntimeError(f"Failed to download AlphaFold mmCIF '{uid}' (HTTP {cif_exc.code}).") from cif_exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Network error while downloading AlphaFold '{uid}': {exc.reason}") from exc
        if _cif_text_to_pdb(cif_text, f"AF-{uid}", out_pdb):
            return out_pdb
        out_cif = out_dir / f"AF-{uid}.cif"
        out_cif.write_text(cif_text, encoding="utf-8")
        return out_cif

    raise FileNotFoundError(f"AlphaFold model for UniProt '{uid}' was not found.")


# ---------------------------------------------------------------------------
# Co-crystal ligand chemical name lookup (offline HETNAM + optional RCSB CCD)
# ---------------------------------------------------------------------------

_RCSB_CHEMCOMP_URL = "https://data.rcsb.org/rest/v1/core/chemcomp/{code}"
_CCD_NAME_CACHE: dict[str, str] = {}


def _format_chem_name(raw: str) -> str:
    """Normalize whitespace and ALL-CAPS PDB ligand names to readable text."""
    text = re.sub(r"\s+", " ", (raw or "").strip()).strip(";,")
    if not text:
        return ""
    if text.isupper() and len(text) >= 4:
        # Preserve chemical symbols / short bracket tokens while title-casing simple drug names.
        if re.match(r"^[A-Z0-9 \-']+$", text):
            return text.title()
    return text


def extract_pdb_hetnam(pdb_path: Path | str | None) -> dict[str, str]:
    """Parse offline ``HETNAM`` (and concise ``HETSYN``) records from a local PDB file."""
    if pdb_path is None:
        return {}
    path = Path(pdb_path)
    if not path.is_file() or path.suffix.lower() not in {".pdb", ".ent"}:
        return {}

    hetnam_parts: dict[str, list[str]] = {}
    hetsyn_parts: dict[str, list[str]] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}

    for line in lines:
        rec = line[:6]
        if rec == "HETNAM" and len(line) >= 16:
            res_id = line[11:14].strip().upper()
            text = line[15:70].strip()
            if res_id and text:
                hetnam_parts.setdefault(res_id, []).append(text)
        elif rec == "HETSYN" and len(line) >= 16:
            res_id = line[11:14].strip().upper()
            text = line[15:70].strip()
            if res_id and text:
                hetsyn_parts.setdefault(res_id, []).append(text)

    out: dict[str, str] = {}
    for res_id, parts in hetnam_parts.items():
        # Join continuation lines cleanly without introducing spurious spaces after hyphens.
        joined = ""
        for chunk in parts:
            if not joined:
                joined = chunk
            elif joined.endswith("-"):
                joined += chunk
            else:
                joined += " " + chunk
        out[res_id] = _format_chem_name(joined)

    # Prefer a short readable HETSYN drug/INN name over a very long IUPAC HETNAM when available.
    for res_id, parts in hetsyn_parts.items():
        syn_raw = " ".join(parts)
        for token in re.split(r"[;,]", syn_raw):
            cand = _format_chem_name(token)
            if 3 <= len(cand) <= 32 and re.match(r"^[A-Za-z][A-Za-z0-9\- ]+$", cand):
                existing = out.get(res_id, "")
                if not existing or len(existing) > 36:
                    out[res_id] = cand
                break
    return out


def _pick_ccd_display_name(payload: dict) -> str:
    """Choose the clearest concise display name from an RCSB chemcomp JSON payload."""
    # 1. Check structured synonyms list for concise INN / common drug name.
    synonyms: list[str] = []
    for entry in payload.get("rcsb_chem_comp_synonyms") or []:
        if isinstance(entry, dict):
            name = str(entry.get("name") or "").strip()
            if name:
                synonyms.append(name)
    _raw_cc = payload.get("chem_comp")
    chem_comp: dict[str, Any] = _raw_cc if isinstance(_raw_cc, dict) else {}
    raw_pdbx_syn = chem_comp.get("pdbx_synonyms")
    if isinstance(raw_pdbx_syn, str) and raw_pdbx_syn.strip():
        for tok in re.split(r"[;,]", raw_pdbx_syn):
            if tok.strip():
                synonyms.append(tok.strip())

    # Prefer a short clean drug name (e.g. "Erlotinib", "Sorafenib", "Imatinib").
    for syn in synonyms:
        cleaned = _format_chem_name(syn)
        if 3 <= len(cleaned) <= 32 and re.match(r"^[A-Za-z][A-Za-z0-9\- ]*$", cleaned):
            # Skip pure catalog codes like "OSI-774" when a full name exists later
            if not re.match(r"^[A-Z]{2,5}[- ]?\d+$", syn.strip()):
                return cleaned

    full_name = _format_chem_name(str(chem_comp.get("name") or ""))
    if full_name:
        return full_name
    for syn in synonyms:
        cleaned = _format_chem_name(syn)
        if cleaned:
            return cleaned
    return ""


def fetch_ccd_ligand_name(comp_id: str, *, timeout: float = 4.0) -> str:
    """Fetch a co-crystallized ligand's common/chemical name from RCSB CCD REST API.

    Returns ``""`` gracefully when offline, timed out, or unknown. Never raises.
    """
    code = (comp_id or "").strip().upper()
    if not code or not re.match(r"^[A-Z0-9]{1,5}$", code):
        return ""
    if code in _CCD_NAME_CACHE:
        return _CCD_NAME_CACHE[code]

    url = _RCSB_CHEMCOMP_URL.format(code=code)
    try:
        raw = _download_text(url, timeout=timeout)
        payload = json.loads(raw)
    except Exception:  # noqa: BLE001
        return ""
    if not isinstance(payload, dict):
        return ""
    name = _pick_ccd_display_name(payload)
    if name:
        _CCD_NAME_CACHE[code] = name
    return name


def resolve_cocrystal_name(
    comp_id: str,
    pdb_path: Path | str | None = None,
    *,
    allow_online: bool = True,
    timeout: float = 4.0,
) -> str:
    """Resolve a co-crystal ligand residue code to a human-readable chemical name.

    Order: in-memory cache → online RCSB CCD (when ``allow_online=True``, preferring
    concise INN/common name) → local PDB ``HETNAM``/``HETSYN`` fallback → ``""``.
    """
    code = (comp_id or "").strip().upper()
    if not code:
        return ""
    if code in _CCD_NAME_CACHE:
        return _CCD_NAME_CACHE[code]
    local_name = extract_pdb_hetnam(pdb_path).get(code, "")
    if allow_online:
        online_name = fetch_ccd_ligand_name(code, timeout=timeout)
        if online_name:
            # Prefer online concise drug name over long raw IUPAC HETNAM.
            if not local_name or len(online_name) <= len(local_name) or len(local_name) > 36:
                return online_name
    return local_name

"""Download and validate receptor structures from the RCSB PDB by 4-character PDB ID."""

from __future__ import annotations

import json
from pathlib import Path
import re
import tempfile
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
            st.write_pdb(str(out_pdb))
            if out_pdb.is_file() and out_pdb.stat().st_size > 0:
                return True
        except Exception:  # noqa: BLE001
            pass

        try:
            from Bio.PDB import MMCIFParser, PDBIO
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

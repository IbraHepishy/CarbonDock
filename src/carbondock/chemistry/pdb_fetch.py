"""Download and validate receptor structures from the RCSB PDB by 4-character PDB ID."""

from __future__ import annotations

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
    """Convert mmCIF text to PDB using BioPython if installed."""
    try:
        from Bio.PDB import MMCIFParser, PDBIO
    except ImportError:
        return False

    with tempfile.NamedTemporaryFile("w", suffix=".cif", encoding="utf-8", delete=False) as tmp:
        tmp.write(cif_text)
        tmp_path = Path(tmp.name)
    try:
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

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

from carbondock.chemistry.pdb_fetch import fetch_pdb_from_rcsb, is_pdb_code, normalize_pdb_code
from carbondock.core.workflow import _resolve_receptor_source


_SAMPLE_PDB = (
    "ATOM      1  N   ALA A   1      10.000  11.000  12.000  1.00 20.00           N  \n"
    "ATOM      2  CA  ALA A   1      11.000  11.500  12.500  1.00 20.00           C  \n"
    "END\n"
)


class _FakeHTTPResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *_args: object) -> bool:
        return False


class TestPdbFetch(unittest.TestCase):
    def test_is_pdb_code_and_normalize(self) -> None:
        self.assertTrue(is_pdb_code("4ASD"))
        self.assertTrue(is_pdb_code("4asd"))
        self.assertTrue(is_pdb_code(" pdb:1abc "))
        self.assertEqual(normalize_pdb_code("4asd"), "4ASD")
        self.assertEqual(normalize_pdb_code("pdb:1a2b"), "1A2B")

        for bad in ("", "ABCD", "4AS", "4ASDX", "/tmp/4asd.pdb", "4ASD.pdb"):
            self.assertFalse(is_pdb_code(bad), f"Expected invalid PDB code: {bad}")
            with self.assertRaises(ValueError):
                normalize_pdb_code(bad)

    def test_fetch_pdb_from_rcsb_success_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "receptors"

            with patch(
                "carbondock.chemistry.pdb_fetch.urllib.request.urlopen",
                return_value=_FakeHTTPResponse(_SAMPLE_PDB.encode("utf-8")),
            ) as mock_open:
                out = fetch_pdb_from_rcsb("4asd", dest)
                self.assertEqual(out, dest / "4ASD.pdb")
                self.assertTrue(out.is_file())
                self.assertIn("ALA A   1", out.read_text(encoding="utf-8"))
                req = mock_open.call_args[0][0]
                self.assertEqual(req.full_url, "https://files.rcsb.org/download/4ASD.pdb")

            # Reject HTML / non-PDB response
            with patch(
                "carbondock.chemistry.pdb_fetch.urllib.request.urlopen",
                return_value=_FakeHTTPResponse(b"<html><body>Not a PDB</body></html>"),
            ):
                with self.assertRaises(ValueError):
                    fetch_pdb_from_rcsb("1abc", dest)

            # 404 on both .pdb and .cif raises FileNotFoundError
            err_404 = urllib.error.HTTPError(
                url="https://files.rcsb.org/download/9ZZZ.pdb",
                code=404,
                msg="Not Found",
                hdrs=None,  # type: ignore[arg-type]
                fp=None,
            )
            with patch(
                "carbondock.chemistry.pdb_fetch.urllib.request.urlopen",
                side_effect=err_404,
            ):
                with self.assertRaises(FileNotFoundError):
                    fetch_pdb_from_rcsb("9ZZZ", dest)

    def test_workflow_resolve_receptor_source_local_vs_pdb_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            local_file = root / "local_rec.pdb"
            local_file.write_text(_SAMPLE_PDB, encoding="utf-8")
            rec_dir = root / "receptors"

            # Existing local file takes precedence without network fetch
            with patch("carbondock.core.workflow.fetch_pdb_from_rcsb") as mock_fetch:
                resolved = _resolve_receptor_source("local_rec.pdb", root, rec_dir)
                self.assertEqual(resolved, local_file.resolve())
                mock_fetch.assert_not_called()

            # Valid 4-char PDB code triggers RCSB fetch into receptors_dir
            fetched_path = rec_dir / "4ASD.pdb"
            with patch("carbondock.core.workflow.fetch_pdb_from_rcsb", return_value=fetched_path) as mock_fetch:
                resolved_code = _resolve_receptor_source("4asd", root, rec_dir)
                self.assertEqual(resolved_code, fetched_path)
                mock_fetch.assert_called_once_with("4asd", rec_dir)


if __name__ == "__main__":
    unittest.main()

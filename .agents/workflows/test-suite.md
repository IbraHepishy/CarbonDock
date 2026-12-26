---
description: Run CarbonDock's offscreen pytest suite, optional ruff/import checks, and a carbondock-cli smoke check.
---

# /test-suite

Run the canonical local verification gate before committing or pushing.

## Steps
1. Run static lint and type checks:
   ```bash
   ruff check src/ tests/
   pyright
   ```
2. Run the test suite in the `carbondock` Conda environment with offscreen Qt (`pytest` + `pytest-qt`):
   ```bash
   QT_QPA_PLATFORM=offscreen pytest -m unit -q
   QT_QPA_PLATFORM=offscreen pytest -v
   ```
3. Verify headless CLI imports and environment diagnostics:
   ```bash
   carbondock-cli --help
   carbondock-cli check-env
   ```
4. If pushing to GitHub, verify `README.md` and `Doc/` are updated to reflect any user-facing changes (standing project rule).
5. Report exact Ruff/Pyright diagnostics, pass/fail/skip counts, warnings, and CLI smoke output.

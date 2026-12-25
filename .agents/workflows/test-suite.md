---
description: Run CarbonDock's offscreen pytest suite, optional ruff/import checks, and a carbondock-cli smoke check.
---

# /test-suite

Run the canonical local verification gate before committing or pushing.

## Steps
1. Run the full test suite in the `carbondock` Conda environment with offscreen Qt:
   ```bash
   QT_QPA_PLATFORM=offscreen pytest -v
   ```
   *(Quick targeted variant: `QT_QPA_PLATFORM=offscreen pytest -q`.)*
2. If `ruff` is installed, run lint/syntax checks (do not fail if `ruff` is not yet installed):
   ```bash
   ruff check src/ tests/
   ```
3. Verify headless CLI imports and environment diagnostics:
   ```bash
   carbondock-cli --help
   carbondock-cli env
   ```
4. If pushing to GitHub, verify `README.md` and `Doc/` are updated to reflect any user-facing changes (standing project rule).
5. Report exact pass/fail/skip counts, warnings, and CLI smoke output.

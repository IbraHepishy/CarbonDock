---
icon: lucide/cpu
---

# Engines, Plugins & Setup Guide

CarbonDock ships with a **4-tab First-Start Setup Guide** (`Core Required`, `Recommended Engines & Validation`, `Optional Extras`, `All Tools`) and a **3-tab Environment Manager** (`Conda / Binaries`, `Python (pip)`, `Plugins`) with 1-click installs, custom path browsing, folder scanning, and tool citations.

---

## Included Tools by Route & Platform

Shared Python core: `RDKit`, `Meeko`, `Open Babel`, `PDB2PQR / PROPKA`, `Gemmi`, `Dimorphite-DL`, `pyKVFinder`, `PLIP`, `XlsxWriter`.

| Route | Vina | AutoDock4 / 4Zn | fpocket | PyMOL |
| :--- | :---: | :---: | :---: | :---: |
| **Installers (`.exe`/`.sh`/`.pkg`)** | yes (`vina.exe` 1.2.7 on Win) | if CI build succeeds | Linux / macOS | no |
| **`environment-linux-macos.yml`** | yes | yes | yes | yes |
| **`environment.yml` (Windows)** | no *(run `install-tool vina`)* | no | no | yes |
| **`pip install -e ".[all]"`** | Linux / macOS | no | no | no |

---

## Tool Tiers

- **Core Required (11):** `vina`, `rdkit`, `openbabel`, `meeko`, `pdb2pqr`, `plip`, `gemmi`, `dimorphite-dl`, `pyKVFinder`, `PySide6-WebEngine`, `xlsxwriter` (+ bundled `AD4Zn.dat`).
- **Recommended Engines & Validation (8):** `gnina`, `smina`, `autodock4`, `autogrid4`, `posebusters`, `spyrmsd`, `pdbfixer` (with `openmm`), `fpocket`.
- **Optional Extras (4):** `prolif`, `admet-ai` (isolated venv; RDKit empirical fallback built in), `p2rank` (Java 11+), `pymol`.

Install any supported component via the Setup Guide, **Environment → Install…**, or:

```bash
carbondock-cli install-tool vina
carbondock-cli install-tool smina
carbondock-cli install-tool gnina
carbondock-cli install-tool posebusters
```

---

## Platform-Specific Notes

- **Windows `smina` & `pymol`:** Installed into isolated `micromamba` environments (`smina_env`, `pymol_env`) so `libboost` never collides with RDKit.
- **Windows `gnina` & `fpocket` (WSL2 Bridge):** 1-click install provisions a private **`CarbonDock-GNINA`** WSL2 instance (minimal Debian + `gnina` + NVIDIA GPU passthrough) accessed via `wsl://` without touching your personal WSL distributions. Remove cleanly with **Uninstall WSL2 Runtime** or `wsl --unregister CarbonDock-GNINA`.
- **macOS:** AutoDock Vina, Smina, AutoDock4/4Zn, and fpocket work natively. **GNINA has no native macOS binary.**
- **`AD4Zn.dat`:** The canonical 2009/2014 AutoDock4Zn force-field parameter file is bundled at `src/carbondock/data/AD4Zn.dat`.

## Tool Discovery Order

1. `CARBONDOCK_BIN_DIR`
2. Bundled `bin/<win|linux|macos>/`
3. Conda `Library/bin` (prioritized on Windows) / `Scripts`
4. System `PATH`
5. `~/.config/carbondock/tools/`
6. Explicit user overrides in `~/.config/carbondock/config.json`

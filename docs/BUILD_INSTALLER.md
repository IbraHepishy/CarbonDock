---
icon: lucide/package
---

# Building & Verifying CarbonDock Installers from Source

You do **not** have to trust pre-built `.exe`, `.pkg`, or `.sh` binaries. Every official release installer is built openly on GitHub Actions from the exact public files in this repository:

- Recipe: [`packaging/constructor/construct.yaml`](https://github.com/IbraHepishy/CarbonDock/blob/main/packaging/constructor/construct.yaml)
- Build helper: [`packaging/build_constructor.py`](https://github.com/IbraHepishy/CarbonDock/blob/main/packaging/build_constructor.py)
- Prefix trimmer: [`packaging/constructor/prune_prefix.py`](https://github.com/IbraHepishy/CarbonDock/blob/main/packaging/constructor/prune_prefix.py)
- CI workflow: [`.github/workflows/release-installers.yml`](https://github.com/IbraHepishy/CarbonDock/blob/main/.github/workflows/release-installers.yml)

---

## 1. Verify Official Release Downloads

Every tagged release published by GitHub Actions includes `SHA256SUMS.txt` and SLSA build provenance attestations.

### Check SHA-256 Checksum
```bash
# Linux / macOS
sha256sum -c SHA256SUMS.txt --ignore-missing
```
```powershell
# Windows (PowerShell)
Get-FileHash .\CarbonDock-*-Windows-x86_64.exe -Algorithm SHA256
# Compare the printed Hash against SHA256SUMS.txt
```

### Verify GitHub Build Provenance (Optional, Requires `gh` CLI)
```bash
gh attestation verify CarbonDock-*-Windows-x86_64.exe --repo IbraHepishy/CarbonDock
```
This cryptographically confirms the installer was built by GitHub Actions directly from `IbraHepishy/CarbonDock` at the tagged commit — not uploaded from a local machine.

---

## 2. Build the Installer Yourself (3 Commands)

Use a clean Conda / Micromamba build environment on the target OS (**Windows x64**, **Linux x64**, or **macOS ARM64**):

```bash
# 1. Create a build environment with constructor
conda create -n carbondock-build -c conda-forge python=3.11 constructor wheel setuptools pip pillow -y
conda activate carbondock-build

# 2. Clone the repository at the release tag you want
git clone --depth 1 https://github.com/IbraHepishy/CarbonDock.git
cd CarbonDock

# 3. Stage the CarbonDock + lean pip wheels and invoke constructor
python packaging/build_constructor.py --offline-wheels --output-dir dist/installers
```

The resulting installer (`CarbonDock-*.exe`, `.sh`, or `.pkg`) is written to `dist/installers/`.

### Optional: Include Locally Compiled `autodock4` / `autogrid4`
Pass `--extra-bin-dir <folder>` containing `autodock4` and `autogrid4` (or `.exe` on Windows):

```bash
python packaging/build_constructor.py --offline-wheels --extra-bin-dir staged_bins --output-dir dist/installers
```

See [`.github/workflows/release-installers.yml`](https://github.com/IbraHepishy/CarbonDock/blob/main/.github/workflows/release-installers.yml) for the exact static MinGW (Windows UCRT64), GCC (Linux), and ARM64 Clang (macOS) build commands used in CI.

---

## 3. Run Directly from Source (No Installer Needed)

If you prefer not to use any packaged installer at all, run directly from a Conda/Micromamba or `venv` environment:

```bash
micromamba env create -f environment.yml
micromamba activate carbondock
carbondock
```

Or with `pip`:
```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[all]"
carbondock
```

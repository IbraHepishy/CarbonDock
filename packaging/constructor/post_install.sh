#!/usr/bin/env bash
set -euo pipefail

PREFIX="${PREFIX:-$(cd "$(dirname "$0")" && pwd)}"
WHEEL_DIR="${PREFIX}/share/carbondock-wheels"
WHEEL_ZIP="${PREFIX}/share/carbondock-wheels.zip"
PRUNE_SCRIPT="${PREFIX}/share/prune_prefix.py"
PY="${PREFIX}/bin/python"
PIP="${PREFIX}/bin/pip"

CHEM_NO_DEPS=(
  "meeko>=0.5"
  "dimorphite-dl>=1.3"
  "loguru>=0.7.2,<0.8"
  "pdb2pqr>=3.6"
  "mmcif-pdbx>=1.1.2"
  "propka>=3.5"
  "typing-extensions>=4.8"
  "pyKVFinder>=0.6"
  "tomlkit>=0.14.0"
  "plip>=2.3.0"
)

if [ -f "${WHEEL_ZIP}" ]; then
  mkdir -p "${WHEEL_DIR}"
  "${PY}" -m zipfile -e "${WHEEL_ZIP}" "${WHEEL_DIR}"
fi

# Copy any bundled native docking binaries (e.g., CI-built autodock4 / autogrid4)
if [ -d "${WHEEL_DIR}/bin" ]; then
  mkdir -p "${PREFIX}/bin"
  for binfile in "${WHEEL_DIR}/bin"/*; do
    if [ -f "${binfile}" ]; then
      cp -f "${binfile}" "${PREFIX}/bin/$(basename "${binfile}")"
      chmod +x "${PREFIX}/bin/$(basename "${binfile}")" || true
    fi
  done
fi

if [ -d "${WHEEL_DIR}" ]; then
  if [ -f "${WHEEL_DIR}/.offline" ]; then
    echo "Installing CarbonDock, PySide6, and chemistry dependencies from bundled offline wheels..."
    "${PIP}" install --no-index --no-deps --no-cache-dir --no-warn-script-location "${WHEEL_DIR}"/*.whl
  else
    echo "Installing CarbonDock wheel and pip dependencies..."
    CARBONDOCK_WHL="$(ls -1 "${WHEEL_DIR}"/carbondock-*.whl 2>/dev/null | head -n 1 || true)"
    if [ -n "${CARBONDOCK_WHL}" ]; then
      "${PIP}" install --no-deps --no-cache-dir --no-warn-script-location "${CARBONDOCK_WHL}"
    fi
    "${PIP}" install --no-cache-dir --no-warn-script-location "PySide6-WebEngine>=6.6"
    "${PIP}" install --no-deps --no-cache-dir --no-warn-script-location "${CHEM_NO_DEPS[@]}"
  fi
fi

# Reclaim disk space: delete wheel archive, unpacked wheel directory, and non-runtime SDK bloat
rm -f "${WHEEL_ZIP}"
rm -rf "${WHEEL_DIR}"
if [ -f "${PRUNE_SCRIPT}" ]; then
  "${PY}" "${PRUNE_SCRIPT}" "${PREFIX}" || true
  rm -f "${PRUNE_SCRIPT}"
fi

# Create OS-appropriate launcher
UNAME_S="$(uname -s 2>/dev/null || echo unknown)"
if [ "${UNAME_S}" = "Linux" ]; then
  APP_DIR="${HOME}/.local/share/applications"
  mkdir -p "${APP_DIR}"
  ICON_PATH="$("${PY}" -c "import importlib.resources as r; p = r.files('carbondock').joinpath('data/carbondock_icon.png'); print(p)" 2>/dev/null || true)"
  if [ -z "${ICON_PATH}" ] || [ ! -f "${ICON_PATH}" ]; then
    if [ -f "${PREFIX}/carbondock_icon.png" ]; then
      ICON_PATH="${PREFIX}/carbondock_icon.png"
    fi
  fi
  DESKTOP_FILE="${APP_DIR}/carbondock.desktop"
  cat > "${DESKTOP_FILE}" <<EOF
[Desktop Entry]
Type=Application
Name=CarbonDock
Comment=Molecular Docking & Interaction Profiling Suite
Exec=${PREFIX}/bin/carbondock %f
Terminal=false
Categories=Science;Chemistry;Biology;
MimeType=application/x-carbondock;
EOF
  if [ -n "${ICON_PATH}" ] && [ -f "${ICON_PATH}" ]; then
    echo "Icon=${ICON_PATH}" >> "${DESKTOP_FILE}"
  fi
  chmod +x "${DESKTOP_FILE}" || true
  MIME_DIR="${HOME}/.local/share/mime/packages"
  mkdir -p "${MIME_DIR}"
  cat > "${MIME_DIR}/carbondock.xml" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-carbondock">
    <comment>CarbonDock Project Database</comment>
    <glob pattern="*.cdock"/>
  </mime-type>
</mime-info>
EOF
  command -v update-mime-database >/dev/null 2>&1 && update-mime-database "${HOME}/.local/share/mime" || true
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "${APP_DIR}" || true
elif [ "${UNAME_S}" = "Darwin" ]; then
  CMD_LAUNCHER="${PREFIX}/CarbonDock.command"
  cat > "${CMD_LAUNCHER}" <<EOF
#!/usr/bin/env bash
exec "${PREFIX}/bin/carbondock" "\$@"
EOF
  chmod +x "${CMD_LAUNCHER}" || true
fi

echo "CarbonDock installation complete. Launch with: ${PREFIX}/bin/carbondock"

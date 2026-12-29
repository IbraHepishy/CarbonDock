#!/usr/bin/env bash
set -euo pipefail

PREFIX="${PREFIX:-$(cd "$(dirname "$0")" && pwd)}"
WHEEL_DIR="${PREFIX}/share/carbondock-wheels"
WHEEL_ZIP="${PREFIX}/share/carbondock-wheels.zip"
PY="${PREFIX}/bin/python"
PIP="${PREFIX}/bin/pip"

PIP_DEPS=(
  "meeko>=0.5"
  "dimorphite-dl>=1.3"
  "pdb2pqr>=3.6"
  "pyKVFinder>=0.6"
  "plip>=2.3.0"
)

if [ -f "${WHEEL_ZIP}" ]; then
  mkdir -p "${WHEEL_DIR}"
  "${PY}" -m zipfile -e "${WHEEL_ZIP}" "${WHEEL_DIR}"
fi

if [ -d "${WHEEL_DIR}" ]; then
  CARBONDOCK_WHL="$(ls -1 "${WHEEL_DIR}"/carbondock-*.whl 2>/dev/null | head -n 1 || true)"
  if [ -f "${WHEEL_DIR}/.offline" ]; then
    echo "Installing CarbonDock and pip dependencies from bundled offline wheels..."
    if [ -n "${CARBONDOCK_WHL}" ]; then
      "${PIP}" install --no-index --find-links "${WHEEL_DIR}" --no-warn-script-location "${CARBONDOCK_WHL}"
    fi
    "${PIP}" install --no-index --find-links "${WHEEL_DIR}" --no-warn-script-location "${PIP_DEPS[@]}"
  else
    echo "Installing CarbonDock wheel and pip dependencies..."
    if [ -n "${CARBONDOCK_WHL}" ]; then
      "${PIP}" install --no-deps --no-warn-script-location "${CARBONDOCK_WHL}"
    fi
    "${PIP}" install --no-warn-script-location "${PIP_DEPS[@]}"
  fi
fi

rm -f "${WHEEL_ZIP}"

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

#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIB_DIR="/usr/local/lib/btplay"
BIN_PATH="/usr/local/bin/btplay"
DESKTOP_PATH="/usr/local/share/applications/btplay.desktop"
ICON_PATH="/usr/local/share/icons/hicolor/scalable/apps/btplay.svg"
POLICY_PATH="/usr/share/polkit-1/actions/dev.btplay.pkexec.policy"
SCRCPY_LIB_DIR="/usr/local/lib/scrcpy"
SCRCPY_BIN_PATH="/usr/local/bin/scrcpy"
SCRCPY_VERSION="5.0.1"
SCRCPY_URL="https://github.com/Genymobile/scrcpy/releases/download/v${SCRCPY_VERSION}/scrcpy-linux-x86_64-v${SCRCPY_VERSION}.tar.gz"
SCRCPY_SHA256="9f969d30cc574816077edecda65719c1c70b0aee1df1ba5fa00779ac07b8fd6e"

run_root() {
    if [[ "${EUID}" -eq 0 ]]; then
        "$@"
    else
        sudo "$@"
    fi
}

usage() {
    cat <<'EOF'
Usage: ./install.sh [--dev | --uninstall] [--no-scrcpy]

  (default)     Install system dependencies, scrcpy v5.0.1 (x86_64), and btplay desktop app
  --dev         Link /usr/local/bin/btplay directly to this repository
  --no-scrcpy   Skip installing/upgrading scrcpy for USB display + audio
  --uninstall   Remove /usr/local/bin/btplay, desktop entry, and installed libraries
EOF
}

MODE="install"
INSTALL_SCRCPY="1"
for arg in "$@"; do
    case "${arg}" in
        --dev)
            MODE="dev"
            ;;
        --uninstall)
            MODE="uninstall"
            ;;
        --no-scrcpy)
            INSTALL_SCRCPY="0"
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            usage
            exit 1
            ;;
    esac
done

if [[ "${MODE}" == "uninstall" ]]; then
    run_root rm -f "${BIN_PATH}" "${SCRCPY_BIN_PATH}" "${DESKTOP_PATH}" "${ICON_PATH}" "${POLICY_PATH}"
    run_root rm -rf "${LIB_DIR}" "${SCRCPY_LIB_DIR}"
    echo "Removed btplay from ${BIN_PATH}"
    exit 0
fi

PYTHONPATH="${REPO_DIR}" python3 -c "from btplay.deps import ensure_dependencies; ensure_dependencies(force=False)"

install_scrcpy_if_needed() {
    local arch
    arch="$(uname -m)"
    if [[ "${arch}" != "x86_64" ]]; then
        echo "Skipping scrcpy binary install (unsupported arch ${arch}; install scrcpy >= 2.0 manually)."
        return 0
    fi

    local current_major=0
    if command -v scrcpy >/dev/null 2>&1; then
        current_major="$(scrcpy --version 2>/dev/null | awk '/^scrcpy /{split($2,a,"."); print a[1]; exit}' || echo 0)"
    fi
    if [[ "${current_major}" -ge 2 ]] && [[ -x "${SCRCPY_BIN_PATH}" || -x "$(command -v scrcpy)" ]]; then
        return 0
    fi

    if ! command -v curl >/dev/null 2>&1 || ! command -v tar >/dev/null 2>&1 || ! command -v sha256sum >/dev/null 2>&1; then
        echo "Warning: curl, tar, or sha256sum missing; skipping scrcpy v${SCRCPY_VERSION} install."
        return 0
    fi

    local tmp_dir archive
    tmp_dir="$(mktemp -d)"
    archive="${tmp_dir}/scrcpy.tar.gz"
    echo "Installing scrcpy v${SCRCPY_VERSION} for USB display + audio mirroring..."
    curl -fsSL "${SCRCPY_URL}" -o "${archive}"
    echo "${SCRCPY_SHA256}  ${archive}" | sha256sum -c -

    run_root rm -rf "${SCRCPY_LIB_DIR}"
    run_root mkdir -p "${SCRCPY_LIB_DIR}"
    run_root tar -xzf "${archive}" --strip-components=1 -C "${SCRCPY_LIB_DIR}"
    run_root chmod 755 "${SCRCPY_LIB_DIR}/scrcpy" "${SCRCPY_LIB_DIR}/adb"
    rm -rf "${tmp_dir}"

    local tmp_scrcpy
    tmp_scrcpy="$(mktemp)"
    cat > "${tmp_scrcpy}" <<EOF
#!/usr/bin/env bash
export SCRCPY_SERVER_PATH="${SCRCPY_LIB_DIR}/scrcpy-server"
export ADB="${SCRCPY_LIB_DIR}/adb"
exec "${SCRCPY_LIB_DIR}/scrcpy" "\$@"
EOF
    run_root install -m 755 "${tmp_scrcpy}" "${SCRCPY_BIN_PATH}"
    rm -f "${tmp_scrcpy}"
    echo "Installed scrcpy v${SCRCPY_VERSION} to ${SCRCPY_BIN_PATH}"
}

if [[ "${INSTALL_SCRCPY}" == "1" ]]; then
    install_scrcpy_if_needed
fi

if [[ "${MODE}" == "dev" ]]; then
    TARGET_PATH="${REPO_DIR}"
    run_root rm -rf "${LIB_DIR}"
else
    TARGET_PATH="${LIB_DIR}"
    run_root rm -rf "${LIB_DIR}"
    run_root mkdir -p "${LIB_DIR}"
    run_root cp -r "${REPO_DIR}/btplay" "${LIB_DIR}/btplay"
    run_root find "${LIB_DIR}" -type d -exec chmod 755 {} +
    run_root find "${LIB_DIR}" -type f -exec chmod 644 {} +
fi

TMP_BIN="$(mktemp)"
cat > "${TMP_BIN}" <<EOF
#!/usr/bin/env python3
import sys

sys.path.insert(0, "${TARGET_PATH}")
from btplay.cli import main

if __name__ == "__main__":
    sys.exit(main())
EOF

run_root install -m 755 "${TMP_BIN}" "${BIN_PATH}"
rm -f "${TMP_BIN}"

if [[ -f "${REPO_DIR}/assets/btplay.desktop" ]]; then
    run_root mkdir -p "$(dirname "${DESKTOP_PATH}")"
    run_root install -m 644 "${REPO_DIR}/assets/btplay.desktop" "${DESKTOP_PATH}"
fi
if [[ -f "${REPO_DIR}/assets/btplay.svg" ]]; then
    run_root mkdir -p "$(dirname "${ICON_PATH}")"
    run_root install -m 644 "${REPO_DIR}/assets/btplay.svg" "${ICON_PATH}"
fi
if [[ -f "${REPO_DIR}/assets/dev.btplay.pkexec.policy" ]]; then
    run_root mkdir -p "$(dirname "${POLICY_PATH}")"
    run_root install -m 644 "${REPO_DIR}/assets/dev.btplay.pkexec.policy" "${POLICY_PATH}"
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    run_root update-desktop-database /usr/local/share/applications >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    run_root gtk-update-icon-cache -q /usr/local/share/icons/hicolor >/dev/null 2>&1 || true
fi

echo "Installed btplay to ${BIN_PATH} (desktop launcher: BTPlay)"
echo "Launch the app from your Applications menu, run 'btplay gui', or use 'sudo btplay start'."

#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIB_DIR="/usr/local/lib/btplay"
BIN_PATH="/usr/local/bin/btplay"

run_root() {
    if [[ "${EUID}" -eq 0 ]]; then
        "$@"
    else
        sudo "$@"
    fi
}

usage() {
    cat <<'EOF'
Usage: ./install.sh [--dev | --uninstall]

  (default)     Install system dependencies and btplay to /usr/local/bin/btplay
  --dev         Link /usr/local/bin/btplay directly to this repository
  --uninstall   Remove /usr/local/bin/btplay and /usr/local/lib/btplay
EOF
}

MODE="install"
if [[ "${#}" -gt 1 ]]; then
    usage
    exit 1
elif [[ "${#}" -eq 1 ]]; then
    case "$1" in
        --dev)
            MODE="dev"
            ;;
        --uninstall)
            MODE="uninstall"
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
fi

if [[ "${MODE}" == "uninstall" ]]; then
    run_root rm -f "${BIN_PATH}"
    run_root rm -rf "${LIB_DIR}"
    echo "Removed btplay from ${BIN_PATH}"
    exit 0
fi

PYTHONPATH="${REPO_DIR}" python3 -c "from btplay.deps import ensure_dependencies; ensure_dependencies(force=False)"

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

echo "Installed btplay to ${BIN_PATH}"
echo "Run 'sudo btplay init' to configure your preset and devices, then 'sudo btplay start'."

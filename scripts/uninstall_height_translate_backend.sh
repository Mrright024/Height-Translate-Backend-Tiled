#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="${SERVICE_NAME:-height-translate-backend}"
UNIT_PATH="${UNIT_PATH:-/etc/systemd/system/${SERVICE_NAME}.service}"
APP_DIR="${APP_DIR:-/opt/height-translate-backend}"
TILES_DIR="${TILES_DIR:-${APP_DIR}/data/tiles}"

REMOVE_APP_DIR=0
REMOVE_TILES_DIR=0

usage() {
  cat <<EOF
Usage: $0 [options]

Uninstall Height Translate Backend (tile interpolation version) from a Linux host.

Options:
  --service-name <name>    systemd service name (default: ${SERVICE_NAME})
  --unit-path <path>       service unit file path (default: ${UNIT_PATH})
  --app-dir <path>         application directory (default: ${APP_DIR})
  --tiles-dir <path>       tile root directory (default: ${TILES_DIR})
  --remove-app-dir         remove application directory
  --remove-tiles-dir       remove tile directory
  --purge                  same as --remove-app-dir + --remove-tiles-dir
  -h, --help               show this help
EOF
}

run_with_optional_sudo() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  else
    if ! command -v sudo >/dev/null 2>&1; then
      echo "sudo is required to run: $*" >&2
      exit 1
    fi
    sudo "$@"
  fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    --service-name)
      SERVICE_NAME="$2"
      UNIT_PATH="/etc/systemd/system/${SERVICE_NAME}.service"
      shift 2
      ;;
    --unit-path)
      UNIT_PATH="$2"
      shift 2
      ;;
    --app-dir)
      APP_DIR="$2"
      shift 2
      ;;
    --tiles-dir)
      TILES_DIR="$2"
      shift 2
      ;;
    --remove-app-dir)
      REMOVE_APP_DIR=1
      shift
      ;;
    --remove-tiles-dir)
      REMOVE_TILES_DIR=1
      shift
      ;;
    --purge)
      REMOVE_APP_DIR=1
      REMOVE_TILES_DIR=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

SERVICE_UNIT="${SERVICE_NAME}.service"
WANTS_LINK="/etc/systemd/system/multi-user.target.wants/${SERVICE_UNIT}"

echo "[1/4] Stop and disable systemd service if present..."
if command -v systemctl >/dev/null 2>&1; then
  if systemctl list-unit-files --type=service --no-legend 2>/dev/null | awk '{print $1}' | grep -qx "${SERVICE_UNIT}"; then
    run_with_optional_sudo systemctl stop "${SERVICE_UNIT}" || true
    run_with_optional_sudo systemctl disable "${SERVICE_UNIT}" || true
  else
    echo "Service ${SERVICE_UNIT} not registered, skip stop/disable."
  fi
else
  echo "systemctl not found, skip service management."
fi

echo "[2/4] Remove systemd unit files..."
if [ -e "${UNIT_PATH}" ]; then
  run_with_optional_sudo rm -f "${UNIT_PATH}"
fi
if [ -L "${WANTS_LINK}" ] || [ -e "${WANTS_LINK}" ]; then
  run_with_optional_sudo rm -f "${WANTS_LINK}"
fi
if command -v systemctl >/dev/null 2>&1; then
  run_with_optional_sudo systemctl daemon-reload
  run_with_optional_sudo systemctl reset-failed || true
fi

echo "[3/4] Remove application files (optional)..."
if [ "${REMOVE_APP_DIR}" -eq 1 ]; then
  if [ -d "${APP_DIR}" ]; then
    run_with_optional_sudo rm -rf "${APP_DIR}"
  else
    echo "App dir not found: ${APP_DIR}"
  fi
else
  echo "Skip app directory removal."
fi

echo "[4/4] Remove tile files (optional)..."
if [ "${REMOVE_TILES_DIR}" -eq 1 ]; then
  if [ -d "${TILES_DIR}" ]; then
    run_with_optional_sudo rm -rf "${TILES_DIR}"
  else
    echo "Tile dir not found: ${TILES_DIR}"
  fi
else
  echo "Skip tile directory removal."
fi

echo
echo "Uninstall completed."
echo "Service name: ${SERVICE_UNIT}"
echo "Unit path: ${UNIT_PATH}"

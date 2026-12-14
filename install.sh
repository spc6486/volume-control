#!/usr/bin/env bash
set -euo pipefail

# ============================================================================
# Volume Control — Installer
#
# Usage:
#   sudo ./install.sh              Install
#   sudo ./install.sh --uninstall  Uninstall
#
# File layout:
#   /opt/volume-control/                Application files
#   /usr/local/bin/volume-control       CLI launcher
#   /etc/xdg/autostart/                 Session autostart
#   /usr/share/applications/            Desktop entry + Uninstall action
#   ~/.config/volume-control/           User config (preserved on uninstall)
# ============================================================================

APP_NAME="volume-control"
INSTALL_DIR="/opt/${APP_NAME}"
LAUNCHER="/usr/local/bin/${APP_NAME}"
AUTOSTART="/etc/xdg/autostart/${APP_NAME}.desktop"
DESKTOP_FILE="/usr/share/applications/${APP_NAME}.desktop"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# Resolve the real user (handles sudo)
USER_REAL="${SUDO_USER:-$USER}"
USER_HOME=$(eval echo "~${USER_REAL}")

# Colours
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

info()  { echo -e "${GREEN}  ✓${NC} $*"; }
warn()  { echo -e "${YELLOW}  ⚠${NC} $*"; }
error() { echo -e "${RED}  ✗${NC} $*" >&2; }

# ── Uninstall ────────────────────────────────────────────────────────────────
if [[ "${1:-}" == "--uninstall" ]]; then
    echo ""
    echo "Uninstalling ${APP_NAME}..."
    echo ""

    # Stop running instance
    pkill -f "${APP_NAME}.py" 2>/dev/null || true

    # Remove files
    rm -f  "${LAUNCHER}"
    rm -f  "${AUTOSTART}"
    rm -f  "${DESKTOP_FILE}"
    rm -rf "${INSTALL_DIR}"

    info "Application removed"
    info "Config preserved at ${USER_HOME}/.config/${APP_NAME}/"
    echo "  To remove config:  rm -rf ~/.config/${APP_NAME}"
    echo ""
    exit 0
fi

# ── Require root ─────────────────────────────────────────────────────────────
if [[ $EUID -ne 0 ]]; then
    error "Run with sudo:  sudo ./install.sh"
    exit 1
fi

echo ""
echo "Installing ${APP_NAME}..."
echo ""

# ── Packages ─────────────────────────────────────────────────────────────────
apt-get update -qq
apt-get install -y -qq \
    python3-gi gir1.2-gtk-3.0 \
    gir1.2-ayatanaappindicator3-0.1 \
    ayatana-indicator-application \
    python3-gpiozero pipewire-bin pulseaudio-utils >/dev/null
info "Dependencies installed"

# ── User groups ──────────────────────────────────────────────────────────────
for grp in gpio; do
    if getent group "$grp" >/dev/null 2>&1; then
        if ! id -nG "$USER_REAL" | grep -qw "$grp"; then
            usermod -aG "$grp" "$USER_REAL"
            warn "Added ${USER_REAL} to '${grp}' group (log out/in to take effect)"
        fi
    fi
done

# ── Stop any running instance ────────────────────────────────────────────────
pkill -f "${APP_NAME}.py" 2>/dev/null || true
sleep 0.5

# ── Install app files ────────────────────────────────────────────────────────
mkdir -p "${INSTALL_DIR}"

for f in volume-control.py \
         install.sh VERSION README.md LICENSE; do
    if [ -f "${SCRIPT_DIR}/$f" ]; then
        cp "${SCRIPT_DIR}/$f" "${INSTALL_DIR}/"
    fi
done

chmod +x "${INSTALL_DIR}/volume-control.py"
chmod +x "${INSTALL_DIR}/install.sh"
info "Application files installed"

# ── CLI launcher ─────────────────────────────────────────────────────────────
# Remove first — breaks stale symlinks that would overwrite the target
rm -f "${LAUNCHER}"
cat > "${LAUNCHER}" <<'LAUNCH'
#!/usr/bin/env bash
# Volume Control launcher
exec python3 /opt/volume-control/volume-control.py "$@"
LAUNCH
chmod +x "${LAUNCHER}"
info "CLI launcher: ${LAUNCHER}"

# ── Desktop entry (applications menu + uninstall action) ─────────────────────
cat > "${DESKTOP_FILE}" <<'DESK'
[Desktop Entry]
Type=Application
Name=Volume Control
Comment=Volume, mute, and headphone amplifier control
Exec=volume-control
Icon=audio-volume-high
Categories=Settings;HardwareSettings;
Terminal=false
StartupNotify=false

[Desktop Action Uninstall]
Name=Uninstall Volume Control
Exec=bash -c 'pkexec /opt/volume-control/install.sh --uninstall'
DESK
info "Desktop entry installed"

# ── Autostart ────────────────────────────────────────────────────────────────
mkdir -p "$(dirname "${AUTOSTART}")"
cat > "${AUTOSTART}" <<'AUTO'
[Desktop Entry]
Type=Application
Name=Volume Control
Comment=Volume, mute, and headphone amplifier control
Exec=bash -c 'sleep 3 && exec volume-control'
Icon=audio-volume-high
X-GNOME-Autostart-enabled=true
NoDisplay=true
AUTO
info "Autostart entry installed"

# ── Done ─────────────────────────────────────────────────────────────────────
echo ""
echo "  ══════════════════════════════════════════"
echo "   Volume Control installed successfully"
echo "  ══════════════════════════════════════════"
echo ""
echo "   App:       ${INSTALL_DIR}/volume-control.py"
echo "   Launcher:  ${LAUNCHER}"
echo "   Autostart: ${AUTOSTART}"
echo "   Config:    ~/.config/${APP_NAME}/config.json"
echo ""
echo "   To start now:  nohup volume-control >/dev/null 2>&1 &"
echo "   To uninstall:  sudo ${INSTALL_DIR}/install.sh --uninstall"
echo ""

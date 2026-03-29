#!/usr/bin/env python3
"""
Volume Control — System tray volume/mute/headphones indicator.

Controls PipeWire volume via wpctl, toggles a GPIO pin for headphone
amplifier enable, and persists all state across reboots.

Install location: /opt/volume-control/
Config location:  ~/.config/volume-control/config.json
"""

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")

from gi.repository import Gtk, Gdk, GLib
from gi.repository import AyatanaAppIndicator3 as AppIndicator3

import os
import sys
import json
import fcntl
import signal
import subprocess
import re

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
APP_ID = "volume-control"
CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".config", APP_ID)
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
LOCK_FILE = os.path.join(CONFIG_DIR, ".lock")

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
DEFAULT_CONFIG = {
    "volume": 70,         # 0-100
    "mute": False,
    "headphones": True,   # True = GPIO HIGH (amp enabled)
    "gpio_pin": 24,       # BCM pin for headphone amp
}

# ---------------------------------------------------------------------------
# Single-instance lock
# ---------------------------------------------------------------------------
_lock_fh = None

def acquire_lock():
    """Prevent multiple instances via fcntl advisory lock."""
    global _lock_fh
    os.makedirs(CONFIG_DIR, exist_ok=True)
    _lock_fh = open(LOCK_FILE, "w")
    try:
        fcntl.flock(_lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(f"{APP_ID}: already running — exiting.", file=sys.stderr)
        sys.exit(0)

# ---------------------------------------------------------------------------
# Config persistence
# ---------------------------------------------------------------------------
def load_config():
    try:
        with open(CONFIG_FILE, "r") as f:
            cfg = json.load(f)
        for k, v in DEFAULT_CONFIG.items():
            cfg.setdefault(k, v)
        return cfg
    except (FileNotFoundError, json.JSONDecodeError):
        return dict(DEFAULT_CONFIG)

def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp = CONFIG_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, CONFIG_FILE)

# ---------------------------------------------------------------------------
# PipeWire / wpctl helpers
# ---------------------------------------------------------------------------
def wpctl_set_volume(pct):
    """Set default sink volume (0-100 mapped to 0.0-1.0)."""
    vol = max(0.0, min(1.0, pct / 100.0))
    try:
        subprocess.run(
            ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{vol:.2f}"],
            check=True, timeout=3
        )
        return True
    except Exception:
        return False

def wpctl_set_mute(muted):
    """Mute or unmute the default sink."""
    val = "1" if muted else "0"
    try:
        subprocess.run(
            ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", val],
            check=True, timeout=3
        )
        return True
    except Exception:
        return False

def wpctl_get_state():
    """
    Query current volume and mute from wpctl.
    Returns (volume_pct: int, muted: bool) or None on failure.
    """
    try:
        out = subprocess.check_output(
            ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
            text=True, timeout=3
        ).strip()
        # Output: "Volume: 0.70" or "Volume: 0.70 [MUTED]"
        m = re.match(r"Volume:\s+([\d.]+)", out)
        if m:
            vol = int(round(float(m.group(1)) * 100))
            muted = "[MUTED]" in out
            return vol, muted
    except Exception:
        pass
    return None

# ---------------------------------------------------------------------------
# GPIO helpers — fully crash-proof
#
# gpiozero is optional.  If it's missing or the pin can't be claimed,
# the app runs normally — headphones checkbox just won't toggle hardware.
# ---------------------------------------------------------------------------
_gpio_device = None
_gpio_available = False

def gpio_init(pin, initial_high):
    """Try to grab GPIO pin as output. Never raises."""
    global _gpio_device, _gpio_available
    try:
        from gpiozero import OutputDevice
        _gpio_device = OutputDevice(pin, active_high=True,
                                    initial_value=initial_high)
        _gpio_available = True
        return True
    except ImportError:
        print(f"{APP_ID}: python3-gpiozero not installed — "
              "headphone GPIO disabled.", file=sys.stderr)
    except Exception as e:
        print(f"{APP_ID}: GPIO {pin} init failed ({e}) — "
              "headphone GPIO disabled.", file=sys.stderr)
    _gpio_available = False
    return False

def gpio_set(high):
    """Set GPIO HIGH or LOW.  Silently no-ops if GPIO unavailable."""
    if not _gpio_available or _gpio_device is None:
        return
    try:
        if high:
            _gpio_device.on()
        else:
            _gpio_device.off()
    except Exception as e:
        print(f"{APP_ID}: GPIO set failed: {e}", file=sys.stderr)

# ---------------------------------------------------------------------------
# Icon name helper
# ---------------------------------------------------------------------------
def volume_icon_name(pct, muted):
    """Return a freedesktop standard audio icon name."""
    if muted or pct == 0:
        return "audio-volume-muted"
    elif pct <= 33:
        return "audio-volume-low"
    elif pct <= 66:
        return "audio-volume-medium"
    else:
        return "audio-volume-high"

# ---------------------------------------------------------------------------
# Touch-friendly CSS (matches brightness control slider styling)
# ---------------------------------------------------------------------------
def apply_touch_css():
    css = b"""
    scale trough { min-width: 480px; min-height: 48px; }
    scale slider { min-width: 48px;  min-height: 48px; }
    """
    prov = Gtk.CssProvider()
    prov.load_from_data(css)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), prov,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )

# ---------------------------------------------------------------------------
# Popup "Volume" window
# ---------------------------------------------------------------------------
class VolumeWindow(Gtk.Window):
    """Small popup with horizontal slider, Mute, and Headphones."""

    def __init__(self, app):
        super().__init__(title="Volume")
        self.app = app
        self.set_border_width(12)
        self.set_keep_above(True)
        self.set_resizable(False)
        self.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self._updating = False

        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add(col)

        # Volume label
        lab = Gtk.Label(label="Volume")
        lab.set_xalign(0.0)
        col.pack_start(lab, False, False, 0)

        # Horizontal slider 0-100
        self.scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0, 100, 1
        )
        self.scale.set_value(app.volume)
        self.scale.set_digits(0)
        self.scale.set_draw_value(True)
        self.scale.connect("value-changed", self._on_volume)
        col.pack_start(self.scale, False, False, 0)

        # Mute + Headphones side-by-side
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)

        self.mute_chk = Gtk.CheckButton.new_with_label("Mute")
        self.mute_chk.set_active(app.mute)
        self.mute_chk.connect("toggled", self._on_mute)
        row.pack_start(self.mute_chk, False, False, 0)

        self.hp_chk = Gtk.CheckButton.new_with_label("Headphones")
        self.hp_chk.set_active(app.headphones)
        self.hp_chk.connect("toggled", self._on_headphones)
        row.pack_start(self.hp_chk, False, False, 0)

        col.pack_start(row, False, False, 0)

        self.connect("delete-event", self._on_close)
        self.show_all()

    def _on_volume(self, widget):
        if self._updating:
            return
        self.app.set_volume(int(widget.get_value()))

    def _on_mute(self, widget):
        if self._updating:
            return
        self.app.set_mute(widget.get_active())

    def _on_headphones(self, widget):
        if self._updating:
            return
        self.app.set_headphones(widget.get_active())

    def _on_close(self, *_):
        self.hide()
        return True  # prevent destroy

    def sync_from_app(self):
        """Push app state into widgets without re-triggering callbacks."""
        self._updating = True
        self.scale.set_value(self.app.volume)
        self.mute_chk.set_active(self.app.mute)
        self.hp_chk.set_active(self.app.headphones)
        self._updating = False

# ---------------------------------------------------------------------------
# Main tray application
# ---------------------------------------------------------------------------
class VolumeControlApp:

    def __init__(self):
        apply_touch_css()

        # Load persisted state
        self.cfg = load_config()
        self.volume = int(self.cfg["volume"])
        self.mute = bool(self.cfg["mute"])
        self.headphones = bool(self.cfg["headphones"])
        self.gpio_pin = int(self.cfg["gpio_pin"])

        # Initialise GPIO (non-fatal if it fails)
        gpio_init(self.gpio_pin, self.headphones)

        # Apply persisted audio state
        wpctl_set_volume(self.volume)
        wpctl_set_mute(self.mute)

        self.win = None
        self._menu_updating = False

        # --- AppIndicator ---
        icon = volume_icon_name(self.volume, self.mute)
        self.ind = AppIndicator3.Indicator.new(
            APP_ID, icon,
            AppIndicator3.IndicatorCategory.HARDWARE
        )
        self.ind.set_status(AppIndicator3.IndicatorStatus.ACTIVE)

        # --- Tray menu ---
        self._build_menu()

        # Periodic sync with PipeWire (catch external volume changes)
        GLib.timeout_add_seconds(5, self._poll_pipewire)

    def _build_menu(self):
        self.menu = Gtk.Menu()

        # "Volume…" opens the popup window
        m_open = Gtk.MenuItem(label="Volume…")
        m_open.connect("activate", self._on_open_window)
        self.menu.append(m_open)

        self.menu.append(Gtk.SeparatorMenuItem())

        # Mute checkbox in menu
        self.m_mute = Gtk.CheckMenuItem(label="Mute")
        self.m_mute.set_active(self.mute)
        self.m_mute.connect("toggled", self._on_menu_mute)
        self.menu.append(self.m_mute)

        # Headphones checkbox in menu
        self.m_hp = Gtk.CheckMenuItem(label="Headphones")
        self.m_hp.set_active(self.headphones)
        self.m_hp.connect("toggled", self._on_menu_headphones)
        self.menu.append(self.m_hp)

        self.menu.append(Gtk.SeparatorMenuItem())

        m_quit = Gtk.MenuItem(label="Quit")
        m_quit.connect("activate", self._on_quit)
        self.menu.append(m_quit)

        self.menu.show_all()
        self.ind.set_menu(self.menu)

    # ------------------------------------------------------------------
    # State setters (called from window and menu)
    # ------------------------------------------------------------------
    def set_volume(self, pct):
        self.volume = max(0, min(100, int(pct)))
        wpctl_set_volume(self.volume)
        self._update_icon()
        self._sync_widgets()
        self._save()

    def set_mute(self, muted):
        self.mute = bool(muted)
        wpctl_set_mute(self.mute)
        self._update_icon()
        self._sync_widgets()
        self._save()

    def set_headphones(self, on):
        self.headphones = bool(on)
        gpio_set(self.headphones)
        self._sync_widgets()
        self._save()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _update_icon(self):
        icon = volume_icon_name(self.volume, self.mute)
        self.ind.set_icon_full(icon, f"Volume: {self.volume}%")

    def _sync_widgets(self):
        """Push state into menu checkboxes and popup window."""
        self._menu_updating = True
        if self.m_mute.get_active() != self.mute:
            self.m_mute.set_active(self.mute)
        if self.m_hp.get_active() != self.headphones:
            self.m_hp.set_active(self.headphones)
        self._menu_updating = False

        if self.win and self.win.get_visible():
            self.win.sync_from_app()

    def _save(self):
        self.cfg["volume"] = self.volume
        self.cfg["mute"] = self.mute
        self.cfg["headphones"] = self.headphones
        save_config(self.cfg)

    def _poll_pipewire(self):
        """Catch volume/mute changes made outside this app."""
        state = wpctl_get_state()
        if state:
            vol, muted = state
            changed = False
            if vol != self.volume:
                self.volume = vol
                changed = True
            if muted != self.mute:
                self.mute = muted
                changed = True
            if changed:
                self._update_icon()
                self._sync_widgets()
                self._save()
        return True  # keep polling

    # ------------------------------------------------------------------
    # Menu / window handlers
    # ------------------------------------------------------------------
    def _on_open_window(self, *_):
        if self.win and self.win.get_visible():
            self.win.present()
            return
        if self.win:
            self.win.destroy()
        self.win = VolumeWindow(self)
        self.win.present()

    def _on_menu_mute(self, widget):
        if self._menu_updating:
            return
        self.set_mute(widget.get_active())

    def _on_menu_headphones(self, widget):
        if self._menu_updating:
            return
        self.set_headphones(widget.get_active())

    def _on_quit(self, *_):
        Gtk.main_quit()

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main():
    acquire_lock()
    Gtk.init([])

    # Graceful shutdown on SIGTERM/SIGINT
    for sig in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig,
                             lambda *_: Gtk.main_quit() or True)

    VolumeControlApp()
    Gtk.main()

if __name__ == "__main__":
    main()

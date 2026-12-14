# Volume Control

**Version 1.2.0**

A Python GTK3 system tray app providing volume control, mute toggle, and
headphone amplifier GPIO switching for Raspberry Pi running Wayland.

## Features

**System tray icon** — standard freedesktop speaker icons that change with
volume level and mute state:

| State              | Icon                   |
|--------------------|------------------------|
| Muted or 0%        | `audio-volume-muted`   |
| 1–33%              | `audio-volume-low`     |
| 34–66%             | `audio-volume-medium`  |
| 67–100%            | `audio-volume-high`    |

**Tray menu:**
- **Volume…** — opens a popup window with a touch-friendly horizontal slider
- **Mute** — checkbox, synced with the popup window
- **Headphones** — checkbox controlling a GPIO pin for headphone amplifier enable
- **Quit**

**Popup window** — horizontal slider (0–100) with touch-sized trough and
thumb, plus Mute and Headphones checkboxes side-by-side.

**Headphones GPIO:**
- Checked → headphones on (speaker off)
- Unchecked → headphones off (speaker on)
- Pin and polarity configurable in `config.json` (default: GPIO 24, active low)
- Active low (default): LOW = headphones on — for detect-pin wiring with a series resistor
- Active high: HIGH = headphones on — for external amplifier enable wiring
- Uses `gpiozero.OutputDevice` (lgpio backend on Pi 5)
- App runs normally if GPIO is unavailable — checkbox state is still persisted

**PipeWire integration:**
- Volume and mute controlled via `wpctl`
- Version 1.2.0 watches sink, card and server changes with `pactl subscribe`
  (pulseaudio-utils). It combines events over 200 ms and reads the default
  output with `wpctl`. Stream events alone do not trigger queries.
- If the subscription exits it reconnects with a 1–30 second backoff.
  A one-minute check covers missed events and missing subscriptions.

**Persistence:**
- Volume, mute, and headphones state saved to `~/.config/volume-control/config.json`
- All state restored on startup

## Requirements

- Raspberry Pi (tested on Pi 5)
- Raspberry Pi OS Bookworm or later (Wayland / labwc)
- PipeWire with WirePlumber (`wpctl`) and PipeWire-Pulse
- `pulseaudio-utils` for `pactl subscribe` (installed by `install.sh`)

## Installation

```bash
sudo ./install.sh
```

To start immediately without rebooting:

```bash
nohup volume-control >/dev/null 2>&1 &
```

The app will also start automatically on next login.

## Upgrade and verify

Quit the previous tray instance, update the checkout and rerun
`sudo ./install.sh`. Start `volume-control` as the desktop user or log in
again. Version 1.2.0 also changes shutdown handling so the tray can exit
when HDMI is off.

```bash
cat /opt/volume-control/VERSION
wpctl get-volume @DEFAULT_AUDIO_SINK@
python3 tests/test_events.py
```

Run the test from the source checkout with the GTK dependencies installed.
It checks the event filter without changing volume or GPIO. To verify live
sync, change the volume from another desktop control and check the tray,
then restore the original level.

## Uninstall

```bash
sudo /opt/volume-control/install.sh --uninstall
```

Or right-click "Volume Control" in the application menu and choose
"Uninstall Volume Control".

Config is preserved at `~/.config/volume-control/` — delete manually if
desired.

## File Layout

| Path                                            | Purpose                        |
|-------------------------------------------------|--------------------------------|
| `/opt/volume-control/volume-control.py`         | Main application               |
| `/opt/volume-control/VERSION`                   | Version number                 |
| `/usr/local/bin/volume-control`                 | CLI launcher                   |
| `/etc/xdg/autostart/volume-control.desktop`     | Session autostart              |
| `/usr/share/applications/volume-control.desktop` | Application menu entry         |
| `~/.config/volume-control/config.json`          | Persisted state                |

## Configuration

`~/.config/volume-control/config.json`:

```json
{
  "volume": 70,
  "mute": false,
  "headphones": true,
  "gpio_pin": 24,
  "gpio_active_high": false
}
```

Updated automatically when controls change. The `gpio_pin` field can be
edited to use a different BCM pin. Set `gpio_active_high` to `true` for
amplifier enable wiring (HIGH = headphones on) or `false` for detect-pin
wiring (LOW = headphones on).

## Troubleshooting

**No tray icon:**
Run in a terminal to see errors: `volume-control`

**Volume changes have no effect:**
Verify wpctl works: `wpctl get-volume @DEFAULT_AUDIO_SINK@`

**GPIO not toggling:**
Ensure your user is in the `gpio` group: `groups`
Test manually: `python3 -c "from gpiozero import OutputDevice; d=OutputDevice(24); d.on(); d.off()"`

**"already running" message:**
Kill the existing instance: `pkill -f volume-control.py`

## License

MIT

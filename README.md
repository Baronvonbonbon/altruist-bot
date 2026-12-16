# Altruist Bot

A small animated robot for your Linux desktop. It shows the air quality from your own sensor, or from any public sensor near you. The robot's face, colors and animations follow the AQI, and every reading has its own color scale and a 3-hour sparkline.

![Robot moods from Good to Hazardous](docs/moods.png)

It works with:

| Network | What it is | How it connects |
|---|---|---|
| **Local device** | A [Robonomics Altruist](https://robonomics.network/devices/altruist) or any airrohr / Sensor.Community firmware device on your network | `http://<device>/data.json`, polled every 30 s. Altruist health (uptime, WiFi, Robonomics datalog/map status) comes from `/status`. |
| **Robonomics** | Public sensors on the [sensors.social](https://sensors.social) map | RoSeMAN API, polled every 5 min, with 3 h history on first load |
| **Sensor.Community** | Over 10,000 public [Sensor.Community](https://sensor.community) stations worldwide | `data.sensor.community` API, polled every 2.5 min |

![A Sensor.Community station and a Robonomics sensor](docs/networks.png)

<details><summary>All the animations</summary>

![Idle actions, reactions, night, cursor tracking, walking and mini mode](docs/actions.png)
</details>

## Features

- **A robot with a life of its own.** About 20 idle actions are chosen at random from a pool that depends on the mood: waving, hopping, spinning, dancing, stretching, yawning, foot tapping, head scratching, peeking and antenna twirls. When the air is bad it sighs, sneezes and has coughing fits. Its eyes wander and blink (single, double or slow), and its antenna is springy.
- **Mood robot.** It's happy and waving when the air is good. As things get worse it looks worried, then puts on a mask and coughs, and at Hazardous it shows X eyes on a flashing screen.
  - It shivers with a frost cap below 0 °C and sweats above 29 °C.
  - The chest equalizer bounces with the noise level, and sound waves appear above 60 dB.
  - The antenna flashes while it fetches. It sleeps ("Zzz") when the sensor is offline.
- **US EPA AQI** worked out from PM2.5 (2024 breakpoints) and PM10, with a 6-color scale.
- **Color coding** for every reading:
  - PM uses AQI bands.
  - Temperature runs cold to hot, humidity runs dry to damp, and noise is in dB bands.
  - Pressure is colored by its 3-hour trend, because sensors report station pressure, not sea-level pressure.
  - WiFi signal is shown as bars.
- **Find sensors.** On first run it scans your network for devices. Or enter a city or postcode, or use 📍 your location (GeoClue), to list the nearest public sensors from both networks, sorted by distance. It warns you when the nearest one is too far away to reflect your air.
- **Notices you.** When the cursor comes near, it makes eye contact and leans toward you. **Pet mode** (optional) makes it walk across the screen to wherever your cursor is.
- **Poke it.** It giggles, wobbles, jumps or spins. Poke it too fast and it gets dizzy. It's startled when the AQI jumps and throws a confetti celebration when the air recovers.
- **Speech bubbles** with short tips from your data, for example "PM2.5 is rising...", "Pressure dropping. Storm?" or "Great air! Open a window?".
- **Day and night.** After sunset at your location it gets sleepy: dimmer colors, a moon and stars, slow blinks and dozing. It wakes up with a stretch in the morning.
- **Minimize, hide and tray.** Minimize it to a small floating head that shows the AQI number. Hide it completely and it keeps watching, then pops back on any alert. A tray icon shows the AQI in color (XApp on Cinnamon, MATE and Xfce; AppIndicator elsewhere).
- **Your colors.** Pick a robot style (classic silver, gold, bubblegum, mint, ocean, retro, midnight, or a light "paper" panel) or set the body, trim, screen, panel and eye colors yourself. The AQI scale has presets too, including a colorblind-friendly one, and each of the six levels can be any color you like.

  ![Robot styles and AQI color scales](docs/skins.png)
- **Alerts.** A desktop notification and a red "!" when AQI or noise crosses your threshold, or when a sensor goes offline.
- **Desktop widget behavior.**
  - Frameless and transparent. Drag it anywhere.
  - Scroll to switch sensors. Double-click to open the sensor's page.
  - Three sizes, a robot-only compact mode, always on top, and start on login.
- History is kept for 24 hours per sensor, so the sparklines survive restarts.

## Install

You need Linux with Python 3.9+ and the GTK 3 Python bindings. Most desktop distributions ship them already.

```bash
git clone https://github.com/Baronvonbonbon/altruist-bot.git
cd altruist-bot
./install.sh --autostart     # or just ./install.sh
```

The installer checks the dependencies and tells you which package to install if one is missing. It then adds **Altruist Bot** to your app menu. You can also run it straight from the checkout with `python3 run.py`.

<details><summary>Installing dependencies by hand</summary>

| Distro | Command |
|---|---|
| Debian / Ubuntu / Mint | `sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0` |
| Fedora | `sudo dnf install python3-gobject python3-cairo gtk3` |
| Arch | `sudo pacman -S python-gobject python-cairo gtk3` |
| openSUSE | `sudo zypper install python3-gobject python3-gobject-cairo typelib-1_0-Gtk-3_0` |

📍 *Use my location* also needs the GeoClue 2 typelib (`gir1.2-geoclue-2.0` / `geoclue2`). Alerts use `notify-send` (`libnotify-bin`). The tray icon needs `gir1.2-xapp-1.0` (Cinnamon, MATE, Xfce) or `gir1.2-ayatanaappindicator3-0.1` (GNOME, Pop!_OS, KDE, others).
</details>

Uninstall with `./install.sh --uninstall`.

## First run

![First-run sensor finder](docs/finder.png)

On first launch the robot asks for a sensor. The finder scans your local network (/24) for devices. Pick one, or type where you are to see the nearest public sensors, then click **Add**. You can add as many as you like and switch between them by scrolling over the robot or from the right-click menu.

**Got an Altruist?** If it's on your network it shows up automatically. If not, its Robonomics map ID is the **Robonomics Address** on the device's web page. Use *Sensors → Add Robonomics sensor by ID…*.

## Controls

| Action | Result |
|---|---|
| Hover | Shows **–** (minimize) and **×** (hide) buttons |
| Click the robot | Poke it |
| Click the mini head | Expand again |
| Drag | Move the widget |
| Scroll | Next / previous sensor |
| Double-click | Open the sensor's web page or map |
| Right-click | Menu: sensors, minimize/hide, find, refresh, size, details panel, Behavior (eyes follow cursor, pet mode, speech bubbles, day/night, tray icon), on top, autostart, colors, settings |
| Tray icon | Click to show or hide the robot; right-click for the menu |

Only one copy runs at a time. Launching Altruist Bot again brings a hidden robot back.

Settings are in `~/.config/altruist-bot/config.json`. History is in `~/.local/share/altruist-bot/`.

## Notes and limits

- **Wayland:** the robot works, but GNOME on Wayland ignores "always on top" and "show on all workspaces". Wayland doesn't let apps move their own windows or read the global cursor position, so pet mode and eye-following only work on X11. Cinnamon, MATE, Xfce and KDE on X11 support them fully.
- **Pop!_OS:** 22.04 (GNOME on X11) supports everything. The tray icon needs `gir1.2-ayatanaappindicator3-0.1`. On 24.04 with COSMIC, which is Wayland only, the Wayland limits above apply.
- **AQI** here is calculated from current PM readings. It isn't the official 24-hour average, so treat it as an at-a-glance guide.
- **Public sensor coverage** varies a lot. Some cities have dozens of sensors within a kilometer, while other areas have none for hundreds of km. The finder shows the distance so you can judge.
- The Robonomics RoSeMAN API is the one sensors.social uses, but it has no documentation and may change.

## Data and credits

- Sensor data: [Sensor.Community](https://sensor.community) (open data, [ODbL](https://opendatacommons.org/licenses/odbl/)), and the Robonomics network via [sensors.social](https://sensors.social).
- Geocoding: [Nominatim](https://nominatim.org) / © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors. Searches are only sent when you press Search, as the usage policy requires.
- Location: GeoClue, only when you press "Use my location".

The widget sends no telemetry. The only network requests are to your sensors and to the public APIs above.

## Development

```bash
python3 run.py                      # run from the checkout
python3 tools/render_previews.py    # regenerate docs/ screenshots (needs a display)
```

The code is split into four modules:
- `altruist_bot/sources.py`: data sources, AQI, discovery and geocoding
- `robot.py`: the Cairo robot
- `app.py`: the window, panel, menus and dialogs
- `tray.py`: the optional tray icon

## License

MIT. See [LICENSE](LICENSE).

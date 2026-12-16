# Changelog

## 0.3.0 (2026-12-16)

- Colors: choose from eight robot styles or pick the body, trim, screen, panel and eye colors yourself, with a live preview (right-click → Colors…).
- AQI color scales: US EPA, colorblind-friendly, pastel, neon, or six custom colors. The robot's mood, the panel and the tray icon all follow them.
- Light panels darken the reading colors so they stay readable.

## 0.2.0 (2026-12-16)

- About 20 idle actions chosen by mood and time of day, with eye saccades, blink variety, a spring-physics antenna and particles (notes, confetti, puffs, z's).
- Poke reactions (giggle, wobble, surprise, spin, dizzy), plus a startle on AQI jumps and a celebration when the air recovers.
- Eyes and head follow the cursor when it's near. Optional pet mode walks the robot to the cursor (X11).
- Speech-bubble tips from live data.
- Day/night mode using the sun's position at your location: sleepy at night, wakes up in the morning.
- Hover buttons to minimize (floating head showing the AQI) and hide (it keeps watching and returns on alerts).
- Tray icon with the AQI number in color (XApp or Ayatana AppIndicator).
- Single instance: launching again shows the hidden robot.

## 0.1.0 (2026-12-14)

First public version.

- Animated Cairo robot with six AQI moods, plus temperature, noise, offline and alert animations.
- Data sources: local Altruist and airrohr devices, Robonomics map sensors (RoSeMAN), and Sensor.Community stations.
- US EPA AQI from PM2.5 (2024 breakpoints) and PM10, with color coding for every reading.
- Sensor finder: local network scan, city or postcode search (Nominatim), GeoClue location, and nearest sensors sorted by distance from both public networks.
- 3-hour sparklines with 24 hours of stored history per sensor.
- Desktop alerts for AQI, noise and offline sensors.
- Frameless draggable widget with three sizes, compact mode, always on top, autostart, and `install.sh`.

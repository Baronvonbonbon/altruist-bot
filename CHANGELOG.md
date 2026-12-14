# Changelog

## 0.1.0 (unreleased)

First public version.

- Animated Cairo robot with six AQI moods, plus temperature, noise, offline and alert animations.
- Data sources: local Altruist and airrohr devices, Robonomics map sensors (RoSeMAN), and Sensor.Community stations.
- US EPA AQI from PM2.5 (2024 breakpoints) and PM10, with color coding for every reading.
- Sensor finder: local network scan, city or postcode search (Nominatim), GeoClue location, and nearest sensors sorted by distance from both public networks.
- 3-hour sparklines with 24 hours of stored history per sensor.
- Desktop alerts for AQI, noise and offline sensors.
- Frameless draggable widget with three sizes, compact mode, always on top, autostart, and `install.sh`.

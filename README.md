# AmpFlux Home Assistant Integration

Connect your **AmpFlux Edge Box** directly to Home Assistant over your local network with **100% local push** control and zero cloud dependency.

## Key Features

- **Zero-Cloud Local Push (`iot_class: local_push`):** Communicates directly with your AmpFlux Edge Box over LAN WebSockets (`_ampflux._tcp.local.`). Internet outages never interrupt energy telemetry or automated load shedding.
- **Explicit Least-Privilege Allowlist:** You choose the exact Home Assistant entities (`switch`, `climate`, `number`, `select`, `input_boolean`) and optional power (`W`) sensors that AmpFlux is permitted to observe and control. Commands targeting non-allowlisted entities are strictly rejected.
- **Manual Override Respect:** Every service call issued by AmpFlux carries a tracked Home Assistant `Context`. If you flip a switch manually in Home Assistant, on a wall switch, or via another automation, AmpFlux immediately detects the override and backs off for that load's configured cooldown period.
- **Failsafe Shed Release:** If the LAN connection to the Edge Box drops beyond your configured `failsafe_timeout_s` (default 60 seconds), telemetry entities transition to `unavailable` and shed locks marked `release_on_disconnect: true` are automatically released.
- **Home Assistant Energy Dashboard Ready:** Exposes live PV, Battery, Grid, and Home Load power (`W`) sensors alongside `total_increasing` cumulative energy counters (`kWh`), connectivity/shedding binary sensors, an Optimizer Master Enable switch, and an Operating Mode selector (`auto`, `grid_backup`, `solar_priority`, `manual`).

---

## Installation

### Home Assistant Marketplace / HACS
1. Open **HACS -> Integrations** (or **Settings -> Marketplace**).
2. Search for **AmpFlux** and click **Download**.
3. Restart Home Assistant.

### Manual Installation
Copy `custom_components/ampflux` into your Home Assistant `/config/custom_components/ampflux` directory and restart Home Assistant.

---

## Setup & Pairing

1. Ensure your **AmpFlux Edge Box** is powered on and connected to the same LAN as Home Assistant.
2. In Home Assistant, go to **Settings -> Devices & Services**:
   - If auto-discovered via Zeroconf (`_ampflux._tcp.local.`), click **Configure** on the discovered AmpFlux Edge Box card; or
   - Click **Add Integration -> AmpFlux** and enter your Edge Box IP address and port (`8088`).
3. Open your Edge Box local dashboard (`http://<edge-ip>:8088`) and click **Generate New Code** to get a single-use 6-digit pairing code (valid for 5 minutes).
4. Enter the 6-digit code in Home Assistant to exchange it for a scoped local bearer token.
5. Select your **Allowlisted Controllable Entities**, optional **Power Sensors**, and **Failsafe Release Timeout (seconds)**.
6. Open the Edge Box dashboard (`http://<edge-ip>:8088`) to assign Priority Tiers (`1` = Critical / Never Shed through `4` = Deferrable), dwell times (`min_on_s` / `min_off_s`), and override cooldowns.

---

## Reconfiguration, Re-authentication & Diagnostics

- **Options Flow:** Update your allowlisted entities, power sensors, or failsafe timeout anytime via **Configure** on the integration card.
- **Reconfigure Flow:** Update the Edge Box LAN IP/port without losing entity history.
- **Re-authentication Flow:** If a local bearer token is revoked on the Edge Box (WebSocket close `4001`), Home Assistant automatically prompts you for a new 6-digit pairing code.
- **Diagnostics:** Download diagnostics from the device page—bearer tokens and pairing codes are automatically redacted.

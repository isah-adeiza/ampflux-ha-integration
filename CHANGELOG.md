# Changelog

All notable changes to the **AmpFlux Home Assistant Integration** are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-12

### Added
- Zeroconf / mDNS auto-discovery for `_ampflux._tcp.local.` Edge Box appliances plus manual LAN host/port onboarding.
- Secure single-use 6-digit local pairing flow (`POST /api/v1/pair/confirm`), plus full `reauth` (on WebSocket close `4001`) and `reconfigure` flows.
- Least-privilege entity allowlist (`switch`, `climate`, `number`, `select`, `input_boolean`) and optional power sensor bindings managed via Config and Options flows.
- Persistent `local_push` WebSocket coordinator with 10s heartbeat, 30s timeout, capped exponential backoff reconnect (2s–30s), and `EntityUnavailable` propagation on disconnect.
- Tracked Home Assistant `Context` actuation with 15s ring buffer for instant `manual_override` detection when homeowners toggle devices manually.
- Configurable failsafe release (`failsafe_timeout_s`, default 60s) releasing shed locks marked `release_on_disconnect: true` if the LAN connection drops.
- Home Assistant Energy Dashboard compatible telemetry sensors, binary status sensors, Optimizer Master Enable switch, Operating Mode selector, and secret-redacted diagnostics.

# Minka Aire ceiling fan (RC400 remote) for Home Assistant

[![Validate](https://github.com/avidrissman/ha-minka-aire-rc400/actions/workflows/validate.yml/badge.svg)](https://github.com/avidrissman/ha-minka-aire-rc400/actions/workflows/validate.yml)

A Home Assistant custom integration for **Minka Aire** ceiling fans controlled by the **RC400** 303.825 MHz RF remote (and optional **WC400** wall control), built on Home Assistant’s native **`radio_frequency`** proxy platform (no Bond Bridge or hardcoded ESPHome YAML scripts required).

## Features

- **Native Home Assistant RF Proxy support:** Works with any `radio_frequency` transmitter/receiver supporting **303.825 MHz ASK/OOK** (such as an inexpensive ESP32 + CC1101 ESPHome RF bridge). Automatically filters RF bridges by frequency.
- **Full 6-speed discrete fan control & reverse:** Direct commands for Fan Off, Speeds 1–6, and Reverse Direction toggle, with state restoration across restarts.
- **Per-fan light configuration:**
  - **Single light:** Exposes one light entity; treats *both* the Top and Bottom light buttons on the physical RC400 remote as toggling that light.
  - **Dual lights:** Exposes separate **Downlight** (`0x01`) and **Uplight** (`0x09`) entities tracked independently.
  - **No light:** Exposes only the fan entity.
- **Automatic remote DIP detection:** During setup, press any button on your physical RC400 remote to auto-detect both its 5-bit DIP switch address and its `Dimmer / On-Off` switch position (or enter them manually).
- **Passive physical remote sync (best-effort):** When paired with an RF receiver entity, Home Assistant listens for your physical RC400 remote presses and attempts to keep fan speed, direction, and light state in sync, including distinguishing short light taps (toggle) from long dim holds. Because different fan receivers require different minimum press lengths to react (and RF packets can occasionally drop), passive sync is best-effort. If you rely on it, use normal, deliberate button presses on the remote rather than very quick taps, and use `minka_aire_rc400.sync_state` if state ever drifts.
- **Assumed-state helpers:**
  - `minka_aire_rc400.sync_state`: Correct HA’s tracked fan speed, direction, or light state without transmitting any RF signal.
  - `minka_aire_rc400.hold_light`: Send a sustained light-button hold burst to ramp brightness on dimmer-enabled fans.

## Prerequisites

1. **Home Assistant 2026.11.0 or newer** (required for the native `radio_frequency` platform with transmitter and receiver support).
2. A **303.825 MHz ASK/OOK RF bridge** exposed to Home Assistant as `radio_frequency` entities.
   - See **[Building an ESPHome 303.825 MHz RF Bridge](docs/RF_BRIDGE.md)** for a parts list, wiring diagram, and copy-paste ESPHome configuration.

## Installation (Home Assistant Marketplace)

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=avidrissman&repository=ha-minka-aire-rc400&category=integration)

Or add it manually:

1. Open **Settings → Marketplace** in Home Assistant.
2. Click **Add from link** in the top right.
3. Enter `https://github.com/avidrissman/ha-minka-aire-rc400` and click **Add**.
4. Open **Minka Aire ceiling fan (RC400 remote)** in the Marketplace and click **Install**.
5. Restart Home Assistant if prompted.

### Manual Installation

Copy `custom_components/minka_aire_rc400` into your Home Assistant `config/custom_components/` directory and restart Home Assistant.

## Configuration

1. Go to **Settings → Devices & services → Add integration**.
2. Search for **Minka Aire ceiling fan (RC400 remote)**.
3. Enter a name for your fan, select your **303.825 MHz RF transmitter** (and optionally your **RF receiver** for remote auto-detection and state sync), and choose your fan’s **light configuration** (`Single light`, `Dual lights`, or `No light`).
4. Either:
   - Choose **Detect automatically from remote** and press any button on your physical RC400 remote, **or**
   - Choose **Enter DIP switches manually** and enter the 5-bit pairing DIP code from inside your remote’s battery compartment (read left to right, `1` = up/on, `0` = down/off, e.g. `11011`) along with the `Dimmer / On-Off` switch state.

Repeat **Add integration** for each RC400 remote-controlled ceiling fan in your home. You can change any fan’s RF bridge, DIP code, dimmer mode, or light configuration later via **Reconfigure** on the integration entry.

## Actions (Services)

### `minka_aire_rc400.sync_state`

Minka Aire fans are 1-way RF devices: they do not report state back to Home Assistant. While pairing an RF receiver keeps HA in sync with physical remote presses, a missed packet or wall-switch power cycle can occasionally invert a toggle state (light on/off or fan direction).

Call `minka_aire_rc400.sync_state` targeting your fan device to update Home Assistant’s tracked `fan_speed`, `direction`, `light_on`, `downlight_on`, or `uplight_on` **without** transmitting any RF signal.

### `minka_aire_rc400.hold_light`

Sends a sustained light-button hold (`750`–`5000 ms`) with Bit 6 (`dimmer_mode`) enabled to ramp brightness on dimmer-capable fans.

## Technical Documentation

- **[RC400 RF Protocol Specification](docs/PROTOCOL.md)**: Reverse-engineered 12-bit pulse-width protocol, complete command table, and timing verification.
- **[ESPHome 303.825 MHz RF Bridge Guide](docs/RF_BRIDGE.md)**: Parts list, GPIO wiring, and ESPHome `ir_rf_proxy` YAML.

## Verified hardware

This integration has been verified as working with the Clean (`F684L`) and Symbio (`F828`) fans using RC400 remotes. It should also work with the optional **WC400** wall-mount control (untested) and these other RC400-compatible fans; please try it out and let me know if it works for you!

- Artemis (`F803DL`)
- Artemis IV (`F903L`)
- Artemis XL5 (`F905L`)
- Barn (`F864L`)
- Bling (`F902L`)
- Cone (`F541L`)
- Dreamstar (`F788`)
- Geant (`F988`)
- Gear (`F736L`)
- Shade (`F683L`)
- Simple 44″ (`F786`)
- Simple 52″ (`F787`)
- Slant (`F410L`)
- Slipstream (`F888L`)
- Spectre (`F726`)
- Swept (`F543L`)
- Timber 68″ (`F747L`)
- Triple (`F832L`)
- Wave II (`F846`)
- Windmollen (`F870`)
- Xtreme (`F887`)
- Xtreme H2O (`F896-65`, `F896-84`)

Have a 3-speed Minka Aire fan using the **RC120** (`DL-4103T02`) remote instead? Check out [spectrumjade/hass-minka-ceiling-fan](https://github.com/spectrumjade/hass-minka-ceiling-fan).

## License

BSD 3-Clause License. See [LICENSE](LICENSE).

# Building an ESPHome 303.825 MHz RF Bridge

This guide walks through building an inexpensive ESP32 + CC1101 RF bridge for Home Assistant's native `radio_frequency` platform, tuned to **303.825 MHz (ASK/OOK)** for Minka Aire RC400 ceiling fans.

![ESP32 + CC1101 RF Bridge](board.jpg)

> [!NOTE]
> Home Assistant's `radio_frequency` platform supports multiple RF bridges side-by-side, both across different frequencies (e.g., alongside an existing 433.92 MHz bridge) and multiple 303.825 MHz bridges in different rooms. Integrations filter transmitters and receivers automatically by frequency, and each fan can be assigned to its closest bridge.

---

## 1. Parts List

- **ESP32 DevKit** (standard 30-pin `esp32dev` module)
- **CC1101 SPI RF transceiver module with SMA antenna**, an **Ebyte E07-M1101D-SMA** or compatible 8-pin CC1101 clone
  - *About 433 MHz boards and range:* Off-the-shelf CC1101 modules are almost exclusively built with a `433 MHz` passive matching network (315 MHz-matched CC1101 boards are effectively unavailable). The CC1101 chip itself tunes down to 300 MHz, so a 433 MHz module works at `303.825 MHz`, but range through walls can be limited with the stock 433 MHz whip antenna. For the best reliability, plan on **one RF bridge per room** (or swapping in a dedicated **315 MHz SMA antenna** if you need extra reach).
- **8× jumper wires**
  - Female-to-female if wiring directly to the ESP32 header pins, **or**
  - Female-to-male if pairing the ESP32 with an optional **30-pin screw-terminal breakout board** (recommended if you want sturdier connections without soldering).
- **USB cable + 5 V USB power supply** (used for initial flashing and ongoing power)

---

## 2. Wiring

> [!CAUTION]
> **Power the CC1101 from `3V3` only.** Connecting `VCC` to `VIN` / `5V` will permanently destroy the CC1101 chip.

On a standard 30-pin ESP32 DevKit (and matching 30-pin screw-terminal breakouts), all 8 pins sit conveniently along the right-hand rail. Check the silkscreen on your CC1101 module carefully, as 2×4 header pin layouts vary between Ebyte boards and clones.

| CC1101 Pin | ESP32 Pin | GPIO | Function |
|---|---|---|---|
| `VCC` | `3V3` | — | **3.3 V power only** |
| `GND` | `GND` | — | Ground |
| `SCK` / `CLK` | `D18` | `GPIO18` | SPI Clock |
| `MISO` / `SO` | `D19` | `GPIO19` | SPI MISO |
| `MOSI` / `SI` | `D23` | `GPIO23` | SPI MOSI |
| `CSN` / `CS` | `D5` | `GPIO5` | SPI Chip Select |
| `GDO0` | `D4` | `GPIO4` | TX data (`remote_transmitter`) |
| `GDO2` | `D21` | `GPIO21` | RX data (`remote_receiver`) |

Screw the SMA antenna onto the CC1101 module **before** powering on the ESP32.

---

## 3. ESPHome Configuration

1. Open **ESPHome Device Builder** in Home Assistant and create a new device (e.g., `rf-proxy-303`, ESP32).
2. Edit its YAML and merge in the configuration below, keeping the auto-generated `api.encryption.key` and `wifi.ap.password` created by the wizard:

```yaml
esphome:
  name: rf-proxy-303
  friendly_name: RF Proxy 303 MHz

esp32:
  variant: esp32

logger:

api:
  encryption:
    key: "YOUR_GENERATED_API_ENCRYPTION_KEY"

ota:
  - platform: esphome

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  ap:
    ssid: RF Proxy Fallback Hotspot
    password: "YOUR_GENERATED_FALLBACK_PASSWORD"

captive_portal:

spi:
  clk_pin: GPIO18
  miso_pin: GPIO19
  mosi_pin: GPIO23

cc1101:
  id: rf_transceiver
  cs_pin: GPIO5
  frequency: 303.825MHz
  modulation_type: ASK/OOK
  output_power: 11

remote_transmitter:
  id: rf_tx
  pin: GPIO4
  carrier_duty_percent: 100%
  on_transmit:
    - cc1101.begin_tx: rf_transceiver
  on_complete:
    - cc1101.begin_rx: rf_transceiver

remote_receiver:
  id: rf_rx
  pin: GPIO21
  filter: 50us
  idle: 10ms

radio_frequency:
  - platform: ir_rf_proxy
    name: "RF Transmitter"
    remote_transmitter_id: rf_tx
    frequency: 303.825MHz
  - platform: ir_rf_proxy
    name: "RF Receiver"
    remote_receiver_id: rf_rx
    frequency: 303.825MHz
```

> [!TIP]
> Notice `radio_frequency` has **two** separate `ir_rf_proxy` entries: one for `remote_transmitter_id` and one for `remote_receiver_id`. ESPHome's `ir_rf_proxy` schema requires each entry to specify exactly one of the two.

---

## 4. Flash & Verify the CC1101

1. Connect the ESP32 to your computer (or Home Assistant host) over USB and click **Install** in ESPHome Device Builder. Subsequent updates can be done wirelessly over **OTA**.
2. Once booted, open **Logs** in ESPHome Device Builder and confirm the CC1101 initialized cleanly over SPI. You should see output similar to:
   - `Chip ID: 0x0014`
   - `Frequency: 303825008 Hz`
   - `Modulation: ASK/OOK`
   - `Output Power: 10.6 dBm`
3. If SPI initialization fails or `Chip ID` reads `0x0000` / `0xFFFF`, unplug USB and double-check `3V3`, `GND`, `SCK` (`GPIO18`), `MISO` (`GPIO19`), `MOSI` (`GPIO23`), and `CSN` (`GPIO5`). A swapped `MISO`/`MOSI` or a loose jumper on the 2×4 CC1101 header is the most common culprit.

---

## 5. Pair with Home Assistant

1. In Home Assistant, go to **Settings → Devices & services**.
2. Your new **RF Proxy 303 MHz** device should appear as a discovered ESPHome device; click **Add**.
   - If it doesn't auto-discover right away, click **Add integration → ESPHome** and enter `rf-proxy-303.local` (or its IP address).
3. Open the **RF Proxy 303 MHz** device page and confirm both native RF entities are present:
   - `radio_frequency.rf_proxy_303_mhz_rf_transmitter`
   - `radio_frequency.rf_proxy_303_mhz_rf_receiver`

---

## 6. Placement & Antenna Orientation

Because 433 MHz-matched CC1101 modules give up some RF efficiency at 303.825 MHz, antenna orientation can make a dramatic difference (easily 6–15 dB):

- **Don't point the tip at the fan:** A whip antenna radiates strongest **perpendicular to the shaft** (a donut-shaped pattern around the rod) and has a deep **null straight off the tip**. Aim the broad side of the whip toward the fan(s).
- **Try horizontal orientation first:** Ceiling fan receivers typically have their wire antenna tucked **horizontally** inside the ceiling canopy. Laying the proxy's whip **horizontally** (parallel to the ceiling, with its broad side facing the far fan) better matches that polarization than standing it straight up vertically. If a fan is still marginal, rotate the horizontal whip 90° to align with the canopy wire's direction.
- **Keep clear of computers and metal enclosures:** Placing the whip within ~25 cm (one quarter-wavelength) of a metal computer chassis, monitor, metal desk, or USB-C/Thunderbolt hub can severely detune the antenna on TX and raise the ASK/OOK noise floor on RX. Mount the bridge in a plastic project box at least a foot or two away from desk electronics.
- **If you need more reach through walls:** Cheap "315 MHz" rubber ducky antennas are frequently relabeled 433 MHz coils. A plain quarter-wave wire cut to **~23.5 cm (9.25 in)** on an SMA connector is tuned directly to 303.825 MHz, or you can simply run a second inexpensive bridge in the other room.

---

## 7. Optional: Quick RX Sanity Check

If you want to verify your bridge is hearing your Minka Aire RC400 remote before installing the integration:

1. Temporarily add `dump: raw` under `remote_receiver:` in your ESPHome YAML and flash over OTA.
2. Open the device's **Logs** viewer and press any button on your RC400 remote.
3. You should see repeated 25-value `Received Raw:` lines composed of pulses around `±333 µs` and `±667 µs` (see [PROTOCOL.md](PROTOCOL.md) for the exact bit layout).
4. Remove `dump: raw` and re-flash over OTA when finished so normal operation doesn't spam logs.

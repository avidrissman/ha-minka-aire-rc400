# Minka Aire RC400 RF Protocol Specification

Reverse-engineered and hardware-verified against two physical Minka Aire ceiling fans using RC400 remotes and an ESPHome CC1101 RF transceiver (`303.875 MHz`).

## 1. RF Physical Layer

| Parameter | Value | Notes |
|---|---|---|
| **Carrier Frequency** | `303.875 MHz` | Fixed carrier; the remote's "frequency" DIP switches set the digital address bits, not the RF carrier. |
| **Modulation** | `ASK / OOK` | On-Off Keying (100% carrier duty cycle on TX). |
| **Base Unit (`1T`)** | `333 µs` | Measured `~325 µs`–`345 µs` across two remotes; drifts up to `~367 µs` during a 4.5 s hold. Receivers tolerate ±15%+. |
| **Long Unit (`2T`)** | `667 µs` | `2 × 1T` |
| **Frame Length** | `12 bits` (`25` raw pulses) | `12.333 ms` nominal (`1T + 12 × 3T = 37T`). |
| **Inter-Frame Gap** | `~11 ms` | Silence (LOW) between repeated frames. |

## 2. Pulse-Width Encoding

Every frame starts with a leading HIGH mark of `1T`, followed by 12 bits transmitted MSB-first. Each bit is a `(LOW, HIGH)` pair of total duration `3T`:

- **Start mark:** `+1T` (`+333 µs`)
- **Bit `0`:** `-2T, +1T` (`-667 µs, +333 µs`)
- **Bit `1`:** `-1T, +2T` (`-333 µs, +667 µs`)

Encoding a 12-bit integer `frame` (bits `b11` down to `b0`) into signed microsecond timings (`+` = HIGH/mark, `-` = LOW/space):

```python
T = 333
T2 = 667  # 2 * T

def encode_frame(dip_5bit: int, dimmer_mode: bool, command_6bit: int) -> list[int]:
    """Encode a 12-bit RC400 frame into signed microsecond raw timings (25 entries)."""
    bits = ((dip_5bit & 0x1F) << 7) | ((1 if dimmer_mode else 0) << 6) | (command_6bit & 0x3F)
    pulses = [T]
    for shift in range(11, -1, -1):
        if (bits >> shift) & 1:
            pulses.extend((-T, T2))
        else:
            pulses.extend((-T2, T))
    return pulses
```

Decoding a 25-pulse raw capture (`pulses[0]` is the start mark; pairs `(pulses[2*i+1], pulses[2*i+2])` for `i in 0..11` are bits `1..12`):
- If `abs(low) < high` (short LOW ~`1T`, long HIGH ~`2T`) → bit `1`
- If `abs(low) > high` (long LOW ~`2T`, short HIGH ~`1T`) → bit `0`
- Use a midpoint threshold around `~480 µs` (or simply compare `abs(low)` vs `high`, which is naturally resilient to RC clock drift!).

## 3. 12-Bit Frame Structure

All 12 bits are accounted for:

```text
Bit:    1   2   3   4   5  |   6    |  7   8   9  10  11  12
      [   5-bit DIP Addr   | Dimmer |     6-bit Command     ]
```

| Field | Bits (1-indexed) | Meaning |
|---|---|---|
| **DIP Address** | `1–5` | Exact 5-bit binary value of the 5 pairing DIP switches inside the battery compartment (left-to-right / 1–5; `1` = up/on, `0` = down/off). |
| **Dimmer Mode** | `6` | Exact state of the `Dimmer / On-Off` DIP switch: `1` = **Dimmer** (CFL/incandescent dimming enabled; hold-to-dim active), `0` = **On/Off** (dimming disabled; light presses act as toggle only). |
| **Command** | `7–12` | 6-bit button code (see table below). |

## 4. Complete Command Table

Verified against all 10 physical buttons on the RC400 remote:

| Button | Bits 7–12 (Binary) | Hex | Notes |
|---|---|---|---|
| **Release** | `000000` | `0x00` | Sent at the end of *every* button press (typically 1–4 frames). |
| **Bottom Light** | `000001` | `0x01` | Lower circle of the snowman light button (downlight). Short tap toggles; hold ramps brightness when Bit 6 = `1`. |
| **Fan Off** | `000010` | `0x02` | Turns fan off. |
| **Reverse** | `000100` | `0x04` | Toggles fan rotation direction (summer/winter). |
| **Speed 1** | `001000` | `0x08` | Lowest speed (1 of 6). |
| **Top Light** | `001001` | `0x09` | Upper circle of the snowman light button (uplight; on single-light fans, toggles the same light as Bottom Light). |
| **Speed 2** | `001010` | `0x0A` | Speed 2 of 6. |
| **Speed 3** | `010000` | `0x10` | Speed 3 of 6. |
| **Speed 4** | `011000` | `0x18` | Speed 4 of 6. |
| **Speed 5** | `100010` | `0x22` | Speed 5 of 6. |
| **Speed 6** | `100000` | `0x20` | Highest speed (6 of 6). |

## 5. Transmission & Timing Behavior

### Normal Button Tap
When a user taps any button on the RC400 remote, it transmits:
1. **Command burst:** Typically `6`–`12` identical frames of `(DIP, Dimmer, Command)`, separated by `~11 ms` LOW gaps.
2. **Release burst:** Immediately followed by `1`–`4` frames of `(DIP, Dimmer, 0x00)` (preserving the same `DIP` and `Dimmer` bits), also separated by `~11 ms` gaps.

**Hardware-verified TX recipe (confirmed working on two separate Minka Aire fans):**
- `8` repetitions of the command frame (`11 ms` inter-frame gap)
- Followed by `2` repetitions of the `0x00` release frame (`11 ms` inter-frame gap)

*(Note: Sending the release frames after a light toggle is important when Bit 6 = `1` so the receiver unambiguously sees a short tap rather than a hold-to-dim.)*

### Hold-to-Dim Behavior
- When holding a light button (`0x01` or `0x09`), the remote repeats the exact same command frame continuously for the duration of the hold (~43 frames/second at `~23.3 ms` per frame+gap), then sends `1`–`4` `0x00` release frames upon button release.
- When the `Dimmer / On-Off` DIP switch is set to `On/Off`, the remote still streams the exact same repeated frames while held, but with **Bit 6 = `0`**, instructing the fan receiver to ignore dimming.

### Worked Example
DIP = `11011` (`0x1B`), Dimmer = `1`, Command = Top Light (`001001` / `0x09`):
- 12-bit payload: `11011 1 001001` (`0xDC9`)
- Raw pulses (25 values, µs):
  ```text
  [333, -333, 667, -333, 667, -667, 333, -333, 667, -333, 667, -333, 667,
   -667, 333, -667, 333, -333, 667, -667, 333, -667, 333, -333, 667]
  ```
- Release payload: `11011 1 000000` (`0xDC0`)
- Raw release pulses (25 values, µs):
  ```text
  [333, -333, 667, -333, 667, -667, 333, -333, 667, -333, 667, -333, 667,
   -667, 333, -667, 333, -667, 333, -667, 333, -667, 333, -667, 333]
  ```

## 6. Home Assistant Core `radio_frequency` Integration Notes

Target architecture: a HACS custom integration built on Home Assistant Core's native `radio_frequency` platform (introduced in HA Core 2026.x, backed by ESPHome's `radio_frequency: platform: ir_rf_proxy`).

### RF Proxy Setup (Reference ESPHome Config)
An ESP32 + CC1101 module configured with `frequency: 303.875MHz`, `modulation_type: ASK/OOK`, `output_power: 10`, and two `radio_frequency` `ir_rf_proxy` entries (one for `remote_transmitter_id` and one for `remote_receiver_id`—ESPHome's `ir_rf_proxy` schema requires exactly one per entry) exposes two native entities in HA:
- `radio_frequency.<device>_rf_transmitter`
- `radio_frequency.<device>_rf_receiver`

### Integration Design Considerations
1. **Transmitter / Receiver Selection (Config Flow):**
   - Query `radio_frequency` entities whose `supported_frequency_ranges` include `303.875 MHz` (303,875,000 Hz) so multi-frequency homes with multiple RF proxies automatically filter to the right 303 MHz bridge.
   - Allow optionally pairing an RX entity (`radio_frequency.*_rf_receiver`) alongside the TX entity.
2. **Passive RX State Sync:**
   - Because Minka Aire fans are 1-way RF (no telemetry back from the fan), listening to incoming raw frames on the paired `rf_receiver` lets the integration decode physical RC400 remote presses matching a configured fan's 5-bit DIP address and keep HA's optimistic state in sync (fan speed/power, direction toggle, light toggle).
   - Deduplicate consecutive identical frames within a single button press burst (and use the trailing `0x00` release frames or a debounce timeout to distinguish a tap from a hold!).
   - Also filter/ignore self-transmitted frames if the proxy echoes or if multiple receivers are nearby.
3. **Device / Entity Modeling:**
   - **Config per fan:** Name, 5-bit DIP code (`00000`–`11111`), `dimmer_mode` boolean (Bit 6 default), light configuration (none / single downlight / uplight + downlight).
   - **Fan entity (`fan`):** 6 discrete speeds (`speed_count = 6`, percentage steps), `TURN_ON` / `TURN_OFF` / `SET_SPEED` / `DIRECTION` (`Reverse` is a toggle command—store optimistic direction, plus provide a way to re-sync if out of sync).
   - **Light entity (`light`):** Toggle-only RF command (`0x01` / `0x09`) means HA tracks optimistic `is_on` state (with `assumed_state = True`, or user-selectable optimistic toggle / state resync action). Dimming via RF is open-loop ramp-while-held, so starting with clean on/off toggle (and optional dim-step / hold actions later) avoids drift.
4. **HACS Readiness:**
   - Standard `custom_components/<domain>/` layout with `manifest.json` (declaring `"dependencies": ["radio_frequency"]`), `config_flow.py`, `hacs.json`, tests (`pytest-homeassistant-custom-component`), and `PROTOCOL.md`.

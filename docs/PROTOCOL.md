# Minka Aire RC400 RF Protocol Specification

Reverse-engineered and hardware-verified against two physical Minka Aire ceiling fans using RC400 remotes (`CHQ7084T` and `2AHC3CR400T`) and an ESPHome CC1101 RF transceiver (`303.825 MHz`).

## 1. RF Physical Layer

| Parameter | Value | Notes |
|---|---|---|
| **Carrier Frequency** | `303.825 MHz` | Fixed carrier; the remote’s “frequency” DIP switches set the digital address bits, not the RF carrier. |
| **Modulation** | `ASK / OOK` | On-Off Keying (100% carrier duty cycle on TX). |
| **Base Unit (`1T`)** | `333 µs` | Measured `~325 µs`–`345 µs` across two remotes; drifts up to `~367 µs` during a 4.5 s hold. Receivers tolerate ±15%+. |
| **Long Unit (`2T`)** | `667 µs` | `2 × 1T` |
| **Frame Length** | `12 bits` (`25` raw pulses) | `12.333 ms` nominal (`1T + 12 × 3T = 37T`). |
| **Inter-Frame Gap** | `~11 ms` | Silence (LOW) between repeated frames. |

> [!IMPORTANT]
> The frequency `303.825 MHz` is **not** a typo for `303.875 MHz`. Although the Champ-Ray ([`2AHC3CR400T`](https://fccid.io/2AHC3CR400T)) FCC filing lists `303.875 MHz` on its cover page (and the Rhine Electronic [`CHQ7084T`](https://fccid.io/CHQ7084T) filing simply lists `303 MHz`), the Rohde & Schwarz analyzer measurements inside both reports tell a different story:
> - `2AHC3CR400T` measured a fundamental peak at **`303.808 MHz`** with a `51 kHz` 20 dB bandwidth (`303.782–303.833 MHz`, putting `303.875 MHz` outside its own passband).
> - `CHQ7084T` measured a fundamental peak at **`303.820 MHz`** with a `132 kHz` 20 dB bandwidth (`303.762–303.894 MHz`, midpoint `303.828 MHz`).
>
> `303.825 MHz` (a standard SAW resonator frequency) sits squarely inside both measured passbands and proved noticeably more reliable in testing than `303.875 MHz`.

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

> [!NOTE]
> **Bit-mask structure & other Minka Aire remotes (speculative / untested):**
> Notice that six commands are single-bit values (`0x01` Bottom Light, `0x02` Fan Off, `0x04` Reverse, `0x08` Speed 1, `0x10` Speed 3, `0x20` Speed 6), while the remaining four are 2-bit combinations (`0x09` = `0x08 | 0x01`, `0x0A` = `0x08 | 0x02`, `0x18` = `0x10 | 0x08`, `0x22` = `0x20 | 0x02`). That strongly suggests this 6-speed protocol evolved from an earlier 3-speed single-bit-per-button layout, and if true would also explain why Speed 5 (`0x22`) is numerically higher than Speed 6 (`0x20`) and why single-light receivers respond to both light buttons (both set bit `0x01`).
>
> **Only the RC400** (`CHQ7084T` / `2AHC3CR400T`) has been tested and verified for correctness. It is _purely speculative_ whether older 3-speed 303.825 MHz Minka Aire / Rhine remotes share this exact wire protocol. It may be worth trying if you own one, but there are no guarantees. Minka Aire remotes with different DIP-switch counts (e.g., 4-DIP `RC210`, 8-DIP `RC213`, or 10-DIP `RC700L` / `RC1000`) almost certainly use different address/frame layouts.

## 5. Transmission & Timing Behavior

### Normal Button Tap
When a user taps any button on the RC400 remote, it transmits:
1. **Command burst:** Typically `6`–`12` identical frames of `(DIP, Dimmer, Command)`, separated by `~11 ms` LOW gaps.
2. **Release burst:** Immediately followed by `1`–`4` frames of `(DIP, Dimmer, 0x00)` (preserving the same `DIP` and `Dimmer` bits), also separated by `~11 ms` gaps.

**Hardware-verified TX recipe (confirmed working on two separate Minka Aire fans):**
- `16` repetitions of the command frame (`11 ms` inter-frame gap, `~373 ms`) sits cleanly above both receivers’ minimum activation thresholds (`3`–`12` frames) while staying well below the `~600 ms` hold-to-dim transition zone
- Followed by `4` repetitions of the `0x00` release frame (`11 ms` inter-frame gap, `~93 ms`)

*(Note: Sending the release frames after a light toggle is important when Bit 6 = `1` so the receiver unambiguously sees a short tap rather than a hold-to-dim.)*

### Minimum Activation Threshold (Observed Variance Across Receivers)
Empirical frame-count sweeps on light toggles (`dimmer_mode = 1`) showed a notable difference between receiver generations:
- **Symbio (`F828`, shipped with the Rhine `CHQ7084T`):** `1`–`2` command frames are ignored; **`3` command frames** (`~70 ms`) + at least `1` release frame (or `4` command frames with `0` release frames) reliably toggles the light.
- **Clean (`F684L`, shipped with the Champ Ray `2AHC3CR400T`):** `2`–`10` command frames are ignored; `11` frames (`~256 ms`) is borderline; **`12+` command frames** (`~280 ms+`) + release frames reliably toggles the light.

Because different Minka Aire receiver generations require anywhere from `~3` to `~12` frames before acting on a press, passive RF reception is inherently **best-effort**: a very brief tap on a physical remote can be decoded by a nearby CC1101 receiver while still being too short for the ceiling fan to react.

### Hold-to-Dim Behavior
- When holding a light button (`0x01` or `0x09`), the remote repeats the exact same command frame continuously for the duration of the hold (~43 frames/second at `~23.3 ms` per frame+gap), then sends `1`–`4` `0x00` release frames upon button release.
- **Measured tap vs. dim-ramp threshold:** Empirical testing against two physical Minka Aire fans (Symbio and Clean) showed the transition from toggle to brightness ramping occurs right around **`25`–`27` consecutive frames (`~580`–`630 ms`)**:
  - Below `~25` frames (`~580 ms`): toggles the light on/off.
  - Around `26` frames (`~606 ms`): borderline; either toggles or ramps depending on exact timing/unit.
  - `27+` frames (`~630 ms+`): enters brightness ramping instead of toggling.
  - *Note:* This threshold is empirically measured on two units and is **not guaranteed** to be identical across all Minka Aire receivers; small variations in each receiver’s internal RC oscillator or analog timing circuitry can shift the boundary by a few frames. Leave generous safety margins on both sides (e.g., `≤ 16` frames for reliable taps, `≥ 32` frames / `≥ 750 ms` for reliable dimming).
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


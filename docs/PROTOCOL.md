# Serike V2 TKL — USB HID protocol notes

What is known about the lighting protocol, where each fact comes from, and what is still a guess.

**Sources**
- **[pcap]** Two USBPcap captures of the Newskill software setting solid red, green and blue. Decode them with `tools/decode_capture.py`.
- **[hw]** Behavior seen while developing the SignalRGB plugin on a real keyboard.
- **[guess]** Hypotheses that still need testing.

---

## Transport

| | |
|---|---|
| Device | VID `0x05AC`, PID `0x024F` (Apple's IDs, reused by the controller) |
| Endpoint | Interface 1, HID collection 6 (`Col06`), usage page `0xFF00` / usage `0x0001` |
| Transfer | HID **feature reports** over the control endpoint, report ID `0x06`, always **520 bytes** |

On Windows, interface 1 exposes three collections with the same usage: `Col03` (0-byte feature report), `Col05` (6 bytes) and `Col06` (520 bytes). Only `Col06` accepts these reports. A 520-byte report sent to the other two fails or blocks SignalRGB's HID thread **[hw]**.

Every report starts with an 8-byte header:

```
byte 0   0x06        report ID
byte 1   command     see the table below
byte 2-3 00 00
byte 4   0x01
byte 5   0x00
byte 6-7 length      little-endian payload length
```

## Commands

| Cmd | Name | Length | Payload | Source |
|---|---|---|---|---|
| `0x84` | Read config | `0x0080` | none (zeros) | **[pcap]** |
| `0x04` | Write config | `0x0080` | 128-byte config block | **[pcap]** |
| `0x06` | Zone colors | `0x0180` | 3 masks × 126 bytes | **[pcap]** |
| `0x08` | Direct RGB | `0x017A` | 126 slots × 3 bytes (R, G, B) | **[hw]**, not in the captures |

### `0x84` — read config
Writing `0x84` changes nothing. It asks the keyboard to load its current config block into the feature-report buffer. A `GET_FEATURE_REPORT` then returns:

```
06 84 00 00 01 00 80 00  + 128-byte config block
```

The Newskill software does this before every change **[pcap]**. `python newskill_rgb.py info` does the same and prints the result.

What else is known about reads **[hw]**:
- **A read returns the block *stored* in the keyboard, not what is active in RAM.** With the SignalRGB plugin running, which sets custom mode in RAM, the read still returned a built-in effect.
- **The feature-report buffer holds the last thing written.** If another program (SignalRGB) writes between the `0x84` and the `GET`, the answer is that program's frame (for example `06 08 …`). The CLI retries and, if it keeps failing, asks you to close SignalRGB.

### `0x04` — write config
The payload is the 128-byte config block. The last two bytes of a stored block are always **`5A A5`**: the keyboard returns them on every read **[pcap]**.

- **With `5A A5`:** the block is saved to flash. It survives unplugging: the config written in the first capture was still there at the start of the second **[pcap]**. While developing the plugin, the keyboard rebooted and dropped off USB after each such write **[hw]**.
- **Without `5A A5`:** the block is applied in RAM only, with no reboot. The SignalRGB plugin and the CLI always write this way **[hw]**.

#### Config block (128 bytes)

```
offset  0: 00 03 03 01 00 00 04 04 07 MM EE 20 01 00 00 00
offset 16: 00 00 01 00 04 04 00 ff 04 00 00 00 00 00 00 00
offset 32: 00 .. 00                                         (24 bytes)
offset 56: 00 00 00 00 00 00 00 00 ff ff 04 47 04 47 04 47
offset 72: 04 47 x 20 ... 07 47 07 47 07 44 x 7 ... 04 x 10
offset126: 5a a5                                            signature
```

Values observed so far:

| Offset | Factory **[pcap]** | After the OEM app set a color **[pcap]** | Read from the keyboard on 2026-12-07 **[hw]** | Meaning **[guess]** |
|---|---|---|---|---|
| 3 | `01` | `01` | `03` | brightness or speed? |
| 9 (`MM`) | `00` | `01` | `00` | mode: `00` built-in effect (confirmed **[hw]**), `01` custom colors |
| 10 (`EE`) | `06` | `15` | `0b` | effect number |

The keyboard's built-in effect (effect `0x0b`, byte 3 = `03`) was probably chosen with Fn key combinations, and the keyboard saved it to flash on its own. Likely candidates for brightness, speed and direction are the repeated `04 47` / `07 44` pairs (per-profile or per-effect settings?) and bytes 11–31 **[guess]**.

### `0x06` — zone colors
The payload holds three 126-byte masks, one per slot of the electrical matrix. `FF` means the slot is on in that zone. In the captures:

| Color set in the software | Zone 0 | Zone 1 | Zone 2 |
|---|---|---|---|
| Red | all keys | — | — |
| Green | — | all keys | — |
| Blue | — | — | all keys |

So the zones are most likely the **R, G and B channels**, on or off. That gives only 8 colors per key, which is why the plugin uses `0x08` instead **[guess]**.

"All keys" is exactly the 86 slots in `vLeds`, and none of the 16 unused ones. This confirms the key map is complete: there is no hidden LED, and the knob has no light of its own **[pcap]**.

### `0x08` — direct RGB
Payload: 126 slots × 3 bytes. A key's color goes at `8 + slot × 3`. Only the 86 slots in `vLeds` light anything. This is what the plugin streams every frame, after switching to custom mode with an unsigned `0x04` **[hw]**.

---

## Electrical matrix
17 columns × 6 rows = 102 slots, `slot = 6 × column + row`. The table of all 86 keys is in the [README](../README.md#hardware-key-matrix-reference). Unused slots: `6, 23, 29, 41, 47, 70, 71, 77, 80, 84, 87, 88, 90, 93, 99, 100`.

---

### Tested on the keyboard: restoring its own effect
On 2026-12-07, with SignalRGB closed, the exact sequence of the plugin's **On Exit → Keyboard Effect** option was sent from Python **[hw]**:
1. Custom mode (unsigned `0x04`, mode `01`) and solid red with `0x08`, as SignalRGB leaves the keyboard.
2. `0x84` + `GET`: stored block, mode `00`, effect `0x0b`, signed.
3. The same block written back with `0x04` and **without** `5A A5`.

The keyboard went back to its own built-in effect at once, with no reboot. This confirms that mode `00` means "built-in effect" and that an unsigned write is enough to leave custom mode. The full path through SignalRGB (turning the option on and quitting from the tray) sends the same bytes (see `tests/plugin_harness.mjs`) but has not been run by hand yet.

## Still unknown

| Topic | How to find out |
|---|---|
| What byte 3 means | Change brightness and speed with the Fn keys, running `info` after each change |
| Brightness | Capture while moving the brightness slider in the Newskill software |
| Built-in effects and speed | Capture while picking 2–3 different effects and speeds |

## How to make a new capture

1. Install [Wireshark](https://www.wireshark.org/) and enable **USBPcap** during setup.
2. Close SignalRGB so that only the Newskill software talks to the keyboard.
3. Start Wireshark, choose the USBPcap interface for the keyboard's controller, and start capturing.
4. In the Newskill software, make **one change at a time** and wait about 5 seconds between changes. Write down the order, for example: brightness 100 → 50 → 0, then effect "Wave", then "Breathing".
5. Stop and save as `.pcapng`, then run:
   ```
   python tools/decode_capture.py my_capture.pcapng
   ```
   Every config change shows up as `changes vs previous config: [offset] old->new`, and unknown commands show up as `UNKNOWN COMMAND`.

# Newskill Serike V2 TKL — SignalRGB Plugin & Python RGB Controller

[![tests](https://github.com/alex61194/newskill-serike-v2-rgb/actions/workflows/tests.yml/badge.svg)](https://github.com/alex61194/newskill-serike-v2-rgb/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

Custom **SignalRGB plugin** and standalone **Python CLI controller** for the **Newskill Serike V2 TKL** mechanical keyboard (ISO-ES layout, White/Ivory and Black editions).

![Newskill Serike V2 TKL White](serike_v2_tkl_white.png)

> **Built with vibecoding, tested on real hardware.**
> The protocol was reverse-engineered from USB HID packet captures. The plugin has been tested on a Serike V2 TKL White: all 86 keys follow SignalRGB canvas effects.

---

## Table of Contents
1. [Hardware Specifications](#hardware-specifications)
2. [How the Plugin Works](#how-the-plugin-works)
3. [SignalRGB Plugin Installation](#signalrgb-plugin-installation)
4. [Python CLI Tool](#python-cli-tool-newskill_rgbpy)
5. [Hardware Key Matrix Reference](#hardware-key-matrix-reference)
6. [Development & Tests](#development--tests)
7. [License](#license)

---

## Hardware Specifications

| Property | Value |
| :--- | :--- |
| **Keyboard Model** | Newskill Serike V2 TKL (86 keys + volume knob, ISO-ES layout) |
| **USB Vendor ID (VID)** | `0x05AC` |
| **USB Product ID (PID)** | `0x024F` (shares the identifier of the Apple Aluminium Keyboard) |
| **Target Interface** | Interface `1`, HID collection `6` (`Col06`) |
| **HID Usage Page / Usage**| `0xFF00` / `0x0001` (vendor-defined) |
| **Report ID & Size** | Feature report `0x06`, `520 bytes` |
| **Electrical Matrix** | 17 columns × 6 rows = 102 LED slots (`6 × column + row`) |

---

## How the Plugin Works

```
SignalRGB canvas (18x6 grid, 108 points)
        |
        v
Render(): device.color(x, y) for each of the 86 keys
        |  writes into a pre-allocated 520-byte buffer
        |  at packet[8 + slot * 3]
        v
Feature report 0x06 / command 0x08
  header 06 08 00 00 01 00 7A 01  (0x017A = 378 bytes = 126 slots x RGB)
```

### 1. Endpoint matching
On Windows, interface 1 exposes **three** collections with usage page `0xFF00` / usage `0x0001`: `Col03` (0-byte feature report), `Col05` (6 bytes) and `Col06` (520 bytes). Sending a 520-byte report to `Col03` or `Col05` blocks SignalRGB's HID I/O thread, so the plugin binds **only** to collection 6:

```javascript
export function Validate(endpoint) {
    return endpoint.interface === 1 && endpoint.usage === 0x0001 &&
           endpoint.usage_page === 0xFF00 && endpoint.collection === 0x0006;
}
```

`Initialize()` also calls `device.set_endpoint(1, 0x0001, 0xFF00, 0x0006)` to make sure reports go to that collection.

### 2. Plugin priority (`ZZZ_` prefix)
SignalRGB's generic `SONIX_Keyboard_Controller.js` matches the same VID/PID. SignalRGB loads plugins in alphabetical order, so the file is named `ZZZ_Newskill_Serike_V2_TKL.js` to be processed after the Sonix controller.

### 3. Software-mode handshake (no flash writes)
> Full protocol notes, including what the USB captures show, are in [docs/PROTOCOL.md](docs/PROTOCOL.md).

`Initialize()` sends one **"set profile" (`0x04`)** frame that switches the keyboard MCU into software-controlled RGB.

The factory CONFIG frame captured from the OEM software ends with the bytes **`0x5A 0xA5`**. That pair **commits the profile to flash and reboots the MCU**: the keyboard disconnects from USB, SignalRGB reconnects and re-initializes it, and the result is a disconnect loop plus needless flash wear. Both the plugin and the CLI send the frame **without** `0x5A 0xA5`, so the change stays in RAM.

> Earlier versions of this plugin (and of the CLI) sent the full frame on every start. If keys reverted to the factory **red** profile, the reboot caused by that commit is the most likely explanation.

### 4. Electrical matrix
Keys are not wired in order: the PCB uses a 17 × 6 matrix, so `slot = 6 × column + row`. Three tables in the plugin describe the 86 keys in the same order:
- `vLedNames` — key label (ISO-ES: `Ñ`, `Ç`, `º`, `¡`…)
- `vLedPositions` — `[x, y]` on the 18 × 6 SignalRGB canvas
- `vLeds` — matrix slot

### 5. Canvas layout
`LedNames()` / `LedPositions()` register the full 18 × 6 grid (108 points), so the canvas has no gaps. Grid points that hold a key carry that key's name, and the empty points show as `- x,y`. When rendering, each key samples the canvas at its own position.

### 6. Render loop
The 520-byte color packet is allocated once and rewritten in place on every frame. There is no `new Array()` or `concat` per frame. `device.color()` returns a fresh array, so the loop isn't strictly allocation-free, but the per-frame garbage is small. After each frame it sends, the plugin waits 10 ms (`device.pause(10)`) so the keyboard can keep up.

A frame identical to the last one sent is **not sent again**: the check happens while the packet is filled, at no extra cost. With static effects (or Forced mode) this takes the USB traffic down to one frame every 100 renders, a keepalive in case the keyboard lost a frame. The first frame after `Initialize()` and the shutdown frame are always sent.

### 7. Settings and shutdown
- **Lighting Mode:** `Canvas` (follows the active effect) or `Forced` (solid color).
- **Forced Color:** the color used in Forced mode.
- **Shutdown Color:** applied when SignalRGB closes or the PC shuts down. On **sleep/suspend** the keys are turned **off** instead.
- **On Exit** *(experimental)*: `Shutdown Color` (default) or `Keyboard Effect`. `Keyboard Effect` reads the effect saved in the keyboard and reapplies it **in RAM only** when SignalRGB closes. It never writes to flash. If the read fails, the plugin falls back to the shutdown color.
- **Conflicting processes:** `OemDrv.exe`, `Newskill.exe` and `Serike.exe` (OEM utilities that fight over the device).

---

## SignalRGB Plugin Installation

1. Copy `ZZZ_Newskill_Serike_V2_TKL.js` to the SignalRGB user plugins folder:
   ```
   %USERPROFILE%\Documents\WhirlwindFX\Plugins\Newskill\
   ```
   Create the `Newskill` folder if it doesn't exist, and **delete any older copy** of the plugin there (for example `Newskill_Serike_V2_TKL.js`), so only one version is loaded.
2. Restart SignalRGB (or reload plugins from Settings).
3. The keyboard appears in **Devices** as **Newskill Serike V2 TKL**.

---

## Python CLI Tool (`newskill_rgb.py`)

Controls the keyboard RGB directly, without SignalRGB.

### Requirements
```bash
pip install -r requirements.txt     # installs hidapi
```

### Usage
```bash
python newskill_rgb.py list                    # HID devices (default action)
python newskill_rgb.py keys                    # key names for 'key'

python newskill_rgb.py on | off
python newskill_rgb.py red | green | blue | cyan | magenta | yellow | white
python newskill_rgb.py hex "#FF5500"           # also FF5500 or F50
python newskill_rgb.py rgb 255 128 0

python newskill_rgb.py key Esc 255 0 0         # one key by name, the rest off
python newskill_rgb.py key "Left Shift" 0 255 0
python newskill_rgb.py slot 84 0 0 255         # raw matrix slot 0-101 (probe unmapped LEDs)

python newskill_rgb.py rainbow --seconds 30    # animated rainbow, Ctrl+C to stop
python newskill_rgb.py test                    # cycle through the basic colors

python newskill_rgb.py info                    # read the keyboard's config (writes nothing)
python newskill_rgb.py restore                 # back to the keyboard's own saved effect, RAM only
python newskill_rgb.py factory                 # EXPERIMENTAL: factory built-in effect, RAM only

# Any color command accepts --brightness 0-100
python newskill_rgb.py white --brightness 30
```

Invalid values (for example `rgb 300 0 0` or an unknown key) are rejected with a clear message before anything is sent to the keyboard.

> **Close SignalRGB first.** It keeps the device busy while it runs, so the CLI can't send anything.

### Linux notes
- Without root you need a udev rule, for example `/etc/udev/rules.d/99-newskill.rules`:
  ```
  SUBSYSTEM=="hidraw", ATTRS{idVendor}=="05ac", ATTRS{idProduct}=="024f", MODE="0660", TAG+="uaccess"
  ```
- Because the keyboard reports Apple's VID/PID, the kernel's `hid-apple` driver claims it, and F1–F12 may act as media keys. To make them normal function keys: `echo 2 | sudo tee /sys/module/hid_apple/parameters/fnmode`.

---

## Hardware Key Matrix Reference

| Row | Keys | Matrix slots (`vLeds`) |
| :--- | :--- | :--- |
| **0** | Esc, F1–F12, Knob | `0, 12, 18, 24, 30, 36, 42, 48, 54, 60, 66, 72, 78, 96` |
| **1** | º, 1–0, ', ¡, Backspace, Insert, Home, Page Up | `1, 7, 13, 19, 25, 31, 37, 43, 49, 55, 61, 67, 73, 79, 85, 91, 97` |
| **2** | Tab, Q–P, \`, +, Enter, Del, End, Page Down | `2, 8, 14, 20, 26, 32, 38, 44, 50, 56, 62, 68, 74, 75, 86, 92, 98` |
| **3** | Caps Lock, A–L, Ñ, ´, Ç | `3, 9, 15, 21, 27, 33, 39, 45, 51, 57, 63, 69, 81` |
| **4** | Left Shift, <, Z–M, ",", ".", -, Right Shift, Up | `4, 76, 10, 16, 22, 28, 34, 40, 46, 52, 58, 64, 82, 94` |
| **5** | Left Ctrl, Win, Alt, Space, AltGr, Fn, Menu, Right Ctrl, Left, Down, Right | `5, 11, 17, 35, 53, 59, 65, 83, 89, 95, 101` |

Unused slots: `6, 23, 29, 41, 47, 70, 71, 77, 80, 84, 87, 88, 90, 93, 99, 100`. You can probe them with `python newskill_rgb.py slot N`.

---

## Development & Tests

To analyze a new USB capture (for example to find the brightness or built-in effect commands), see [docs/PROTOCOL.md](docs/PROTOCOL.md#how-to-make-a-new-capture) and run:

```bash
python tools/decode_capture.py capture.pcapng   # needs Wireshark's tshark
```

Run the tests:

```bash
python -m unittest discover -s tests -v
```

The tests need no hardware. They check that:
- the plugin and the CLI use identical key tables (names, slots, positions);
- the software-mode frame never contains `0x5A 0xA5`;
- the color frame layout and the CLI argument validation are correct;
- config blocks are parsed correctly (checked against a real read from the captures), and the CLI never builds a config write with the flash signature;
- with Node.js installed, the plugin runs against a mock `device`, binds only to collection 6, and sends the expected packets in Canvas, Forced, shutdown and suspend.

GitHub Actions runs them on every push.

---

## License

MIT — see [LICENSE](LICENSE).

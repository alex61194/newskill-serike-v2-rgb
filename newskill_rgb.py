#!/usr/bin/env python3
"""
Newskill Serike V2 TKL - RGB CLI controller

Protocol reverse-engineered from USB pcap:
  - HID interface 1, vendor collection 6 (usage page 0xFF00 / usage 0x0001)
  - Feature report ID 0x06, 520 bytes
  - Sequence: INIT (0x84) -> SOFTWARE MODE (0x04, RAM only) -> COLORS (0x08)
  - 0x08 = 24-bit direct RGB, 378 bytes payload (126 slots * 3 channels)

The factory CONFIG frame ends with 0x5A 0xA5, which commits it to flash and
reboots the keyboard. This tool never sends that pair.

Usage:
  python newskill_rgb.py list
  python newskill_rgb.py red
  python newskill_rgb.py hex FF8800 --brightness 50
  python newskill_rgb.py rgb 255 100 0
  python newskill_rgb.py key Esc 255 0 0
  python newskill_rgb.py slot 84 0 255 0
  python newskill_rgb.py rainbow --seconds 10
  python newskill_rgb.py test
"""

import argparse
import colorsys
import sys
import time

REPORT_ID = 0x06
REPORT_SIZE = 520
MATRIX_SLOTS = 102  # 17 columns x 6 rows
DEFAULT_VID = 0x05AC
DEFAULT_PID = 0x024F

# Must stay identical to vLedNames / vLeds / vLedPositions in the SignalRGB plugin
# (tests/test_consistency.py checks it).
KEY_NAMES = [
    "Esc", "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12", "Knob",
    "º", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "'", "¡", "Backspace", "Insert", "Home", "Page Up",
    "Tab", "Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P", "`", "+", "Enter", "Del", "End", "Page Down",
    "Caps Lock", "A", "S", "D", "F", "G", "H", "J", "K", "L", "Ñ", "´", "Ç",
    "Left Shift", "<", "Z", "X", "C", "V", "B", "N", "M", ",", ".", "-", "Right Shift", "Up Arrow",
    "Left Ctrl", "Left Win", "Left Alt", "Space", "AltGr", "Fn", "Menu", "Right Ctrl", "Left Arrow", "Down Arrow", "Right Arrow",
]

V_LEDS = [
    0, 12, 18, 24, 30, 36, 42, 48, 54, 60, 66, 72, 78, 96,
    1, 7, 13, 19, 25, 31, 37, 43, 49, 55, 61, 67, 73, 79, 85, 91, 97,
    2, 8, 14, 20, 26, 32, 38, 44, 50, 56, 62, 68, 74, 75, 86, 92, 98,
    3, 9, 15, 21, 27, 33, 39, 45, 51, 57, 63, 69, 81,
    4, 76, 10, 16, 22, 28, 34, 40, 46, 52, 58, 64, 82, 94,
    5, 11, 17, 35, 53, 59, 65, 83, 89, 95, 101,
]

# Canvas column (0-17) of each key, used by the rainbow effect.
KEY_X = [
    0, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 17,
    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 17,
    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 17,
    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12,
    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 16,
    0, 1, 2, 6, 7, 8, 9, 10, 15, 16, 17,
]

INIT_REPORT = b'\x06\x84\x00\x00\x01\x00\x80\x00' + b'\x00' * (REPORT_SIZE - 8)

# Factory CONFIG frame WITHOUT the trailing 0x5A 0xA5 (flash commit + reboot).
SOFTWARE_MODE_REPORT = (
    b'\x06\x04\x00\x00\x01\x00\x80\x00'
    b'\x00\x03\x03\x01\x00\x00\x04\x04\x07\x01\x15\x20\x01\x00\x00\x00'
    b'\x00\x00\x01\x00\x04\x04\x00\xff\x04\x00\x00\x00\x00\x00\x00\x00'
    + b'\x00' * 24
    + b'\xff\xff'
    + b'\x04\x47' * 20
    + b'\x07\x47\x07\x47\x07\x44\x07\x44\x07\x44\x07\x44\x07\x44\x07\x44\x07\x44'
    + b'\x04\x04\x04\x04\x04\x04\x04\x04\x04\x04'
)
SOFTWARE_MODE_REPORT += b'\x00' * (REPORT_SIZE - len(SOFTWARE_MODE_REPORT))

NAMED_COLORS = {
    'on': (255, 255, 255),
    'off': (0, 0, 0),
    'red': (255, 0, 0),
    'green': (0, 255, 0),
    'blue': (0, 0, 255),
    'white': (255, 255, 255),
    'yellow': (255, 255, 0),
    'cyan': (0, 255, 255),
    'magenta': (255, 0, 255),
}


class CliError(Exception):
    """A user-facing error: printed without a traceback."""


# ---------------------------------------------------------------------------
# Report building (no hardware needed: covered by the tests)
# ---------------------------------------------------------------------------
def empty_color_report():
    report = bytearray(REPORT_SIZE)
    report[0] = REPORT_ID
    report[1] = 0x08
    report[4] = 0x01
    report[6] = 0x7A  # 0x017A = 378 bytes = 126 slots * 3
    report[7] = 0x01
    return report


def set_slot(report, slot, rgb):
    idx = 8 + slot * 3
    report[idx:idx + 3] = bytes(rgb)


def make_color_report(rgb, slot=None):
    """Whole keyboard in one color, or only one matrix slot when `slot` is given."""
    report = empty_color_report()
    for s in ([slot] if slot is not None else V_LEDS):
        set_slot(report, s, rgb)
    return bytes(report)


def scale(rgb, brightness):
    return tuple(round(c * brightness / 100) for c in rgb)


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------
def parse_channel(value):
    try:
        n = int(value)
    except ValueError:
        raise CliError(f"'{value}' is not a number (expected 0-255)")
    if not 0 <= n <= 255:
        raise CliError(f"{n} is out of range (expected 0-255)")
    return n


def parse_rgb(values):
    if len(values) != 3:
        raise CliError("expected 3 values: R G B (0-255 each)")
    return tuple(parse_channel(v) for v in values)


def parse_hex_color(hex_str):
    clean = hex_str.strip().lstrip('#')
    if len(clean) == 3:
        clean = ''.join(c * 2 for c in clean)
    try:
        if len(clean) != 6:
            raise ValueError
        return int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16)
    except ValueError:
        raise CliError(f"'{hex_str}' is not a hex color (e.g. #FF8800, FF8800 or F80)")


def find_key(name):
    """Key name (case-insensitive) or position 0-85 in KEY_NAMES -> matrix slot."""
    for i, key in enumerate(KEY_NAMES):
        if key.lower() == name.lower():
            return V_LEDS[i]
    if name.isdigit() and int(name) < len(KEY_NAMES):
        return V_LEDS[int(name)]
    raise CliError(f"unknown key '{name}'. Run 'keys' to list the names.")


def parse_slot(value):
    try:
        n = int(value)
    except ValueError:
        raise CliError(f"'{value}' is not a matrix slot number")
    if not 0 <= n < MATRIX_SLOTS:
        raise CliError(f"slot {n} is out of range (0-{MATRIX_SLOTS - 1})")
    return n


def parse_brightness(value):
    n = int(value)
    if not 0 <= n <= 100:
        raise argparse.ArgumentTypeError("brightness must be 0-100")
    return n


# ---------------------------------------------------------------------------
# Hardware
# ---------------------------------------------------------------------------
def get_hid_module():
    try:
        import hid
        return hid
    except ImportError:
        raise CliError("'hidapi' is not installed. Install it with: pip install -r requirements.txt")


def find_dev_path(hid_mod, vid, pid):
    devices = [d for d in hid_mod.enumerate() if d['vendor_id'] == vid and d['product_id'] == pid]
    vendor = [d for d in devices
              if d.get('usage_page') == 0xFF00 and d.get('usage') == 0x0001 and d.get('interface_number') == 1]
    # Windows exposes three vendor collections on interface 1 (Col03, Col05, Col06) with the
    # same usage. Only Col06 accepts 520-byte feature reports; the others make sends fail.
    for d in vendor:
        p = d['path']
        ps = p.decode(errors='ignore') if isinstance(p, bytes) else str(p)
        if 'col06' in ps.lower():
            return p
    # Linux/macOS: one node per interface, no collection suffix.
    if len(vendor) == 1:
        return vendor[0]['path']
    return None


def send(dev, data):
    r = dev.send_feature_report(bytes(data))
    if r <= 0:
        print(f"  WARN: send returned {r}")
    return r


def enter_software_mode(dev):
    send(dev, INIT_REPORT)
    time.sleep(0.01)
    send(dev, SOFTWARE_MODE_REPORT)
    time.sleep(0.02)


def open_device(hid_mod, vid, pid):
    path = find_dev_path(hid_mod, vid, pid)
    if not path:
        raise CliError(f"keyboard (0x{vid:04x}:0x{pid:04x}) not found. "
                       "Run 'list' to see the connected devices.")
    dev = hid_mod.device()
    try:
        dev.open_path(path)
    except Exception as e:
        raise CliError(f"could not open the keyboard: {e}. "
                       "Close SignalRGB first: it keeps the device locked while running.")
    return dev


def cmd_list(hid_mod, vid, pid):
    print("Connected HID devices:")
    found = False
    for d in hid_mod.enumerate():
        v, p = d['vendor_id'], d['product_id']
        prod = d.get('product_string') or '(none)'
        info = (f"VID=0x{v:04x} PID=0x{p:04x} | {prod} | interface {d.get('interface_number')} "
                f"| usage 0x{d.get('usage_page', 0):04x}/0x{d.get('usage', 0):04x}")
        if v == vid and p == pid:
            print(f"  --> [MATCH] {info}")
            found = True
        elif 'newskill' in prod.lower() or 'keyboard' in prod.lower():
            print(f"      {info}")
    if not found:
        print(f"  Keyboard VID=0x{vid:04x} PID=0x{pid:04x} not found.")


def cmd_keys():
    print("Key names (use with 'key'):")
    for i, (name, slot) in enumerate(zip(KEY_NAMES, V_LEDS)):
        print(f"  {i:2d}  {name:<12} slot {slot}")


def run_rainbow(dev, seconds, brightness):
    end = time.monotonic() + seconds
    hue = 0.0
    while time.monotonic() < end:
        report = empty_color_report()
        for x, slot in zip(KEY_X, V_LEDS):
            r, g, b = colorsys.hsv_to_rgb((hue + x / 18) % 1.0, 1.0, 1.0)
            set_slot(report, slot, scale((int(r * 255), int(g * 255), int(b * 255)), brightness))
        send(dev, report)
        hue = (hue + 0.01) % 1.0
        time.sleep(1 / 30)


def build_parser():
    parser = argparse.ArgumentParser(
        description='Newskill Serike V2 TKL RGB CLI controller',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Actions:
  list                 List HID devices (default)
  keys                 List key names for 'key'
  on | off | red | green | blue | white | yellow | cyan | magenta
  hex <RRGGBB>         Whole keyboard, hex color
  rgb <R> <G> <B>      Whole keyboard, 0-255 each
  key <NAME> [R G B]   One key by name (e.g. Esc, Ñ, "Left Shift"), rest off
  slot <0-101> [R G B] One raw matrix slot (to probe unmapped LEDs), rest off
  rainbow              Animated rainbow (Ctrl+C to stop)
  test                 Cycle through the basic colors

Examples:
  python newskill_rgb.py hex #FF5500 --brightness 40
  python newskill_rgb.py key "Left Shift" 0 255 0
  python newskill_rgb.py rainbow --seconds 30
"""
    )
    parser.add_argument('action', nargs='?', default='list')
    parser.add_argument('params', nargs='*')
    parser.add_argument('--brightness', type=parse_brightness, default=100, help='0-100 (default: 100)')
    parser.add_argument('--seconds', type=float, default=10, help='rainbow duration (default: 10)')
    parser.add_argument('--vid', type=lambda x: int(x, 16), default=DEFAULT_VID,
                        help=f'USB vendor ID (default: 0x{DEFAULT_VID:04X})')
    parser.add_argument('--pid', type=lambda x: int(x, 16), default=DEFAULT_PID,
                        help=f'USB product ID (default: 0x{DEFAULT_PID:04X})')
    return parser


def plan_action(args):
    """Validate the arguments before touching the hardware. Returns (description, report) or None."""
    a, p = args.action.lower(), args.params
    if a in NAMED_COLORS:
        rgb = NAMED_COLORS[a]
        return f"{a.upper()} {rgb}", make_color_report(scale(rgb, args.brightness))
    if a == 'hex':
        if len(p) != 1:
            raise CliError("usage: hex <RRGGBB>")
        rgb = parse_hex_color(p[0])
        return f"#{p[0].lstrip('#').upper()} -> {rgb}", make_color_report(scale(rgb, args.brightness))
    if a == 'rgb':
        rgb = parse_rgb(p)
        return f"RGB {rgb}", make_color_report(scale(rgb, args.brightness))
    if a in ('key', 'slot'):
        if not p:
            raise CliError(f"usage: {a} <{'NAME' if a == 'key' else '0-101'}> [R G B]")
        slot = find_key(p[0]) if a == 'key' else parse_slot(p[0])
        rgb = parse_rgb(p[1:]) if len(p) > 1 else (255, 255, 255)
        return f"{a} {p[0]} (slot {slot}) -> {rgb}", make_color_report(scale(rgb, args.brightness), slot=slot)
    if a in ('rainbow', 'test'):
        return None
    raise CliError(f"unknown action '{args.action}'. Run with -h for help.")


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    action = args.action.lower()

    if action == 'keys':
        cmd_keys()
        return 0

    hid_mod = get_hid_module()
    if action == 'list':
        cmd_list(hid_mod, args.vid, args.pid)
        return 0

    planned = plan_action(args)  # fails fast on bad arguments
    dev = open_device(hid_mod, args.vid, args.pid)
    try:
        enter_software_mode(dev)
        if planned:
            desc, report = planned
            print(f"Setting {desc}")
            send(dev, report)
        elif action == 'rainbow':
            print(f"Rainbow for {args.seconds:g}s (Ctrl+C to stop)")
            run_rainbow(dev, args.seconds, args.brightness)
        elif action == 'test':
            for name in ('red', 'green', 'blue', 'yellow', 'cyan', 'magenta', 'white', 'off'):
                print(f"Test: {name.upper()}")
                send(dev, make_color_report(scale(NAMED_COLORS[name], args.brightness)))
                time.sleep(1.2)
    except KeyboardInterrupt:
        pass
    finally:
        dev.close()
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except CliError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

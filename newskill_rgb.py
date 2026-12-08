#!/usr/bin/env python3
"""
Newskill Serike V2 TKL - RGB CLI controller

Protocol (full notes in docs/PROTOCOL.md):
  - HID interface 1, vendor collection 6 (usage page 0xFF00 / usage 0x0001)
  - Feature report ID 0x06, 520 bytes
  - 0x84 = read config, 0x04 = write config, 0x06 = zone colors, 0x08 = direct RGB
  - Sequence used here: SOFTWARE MODE (0x04, RAM only) -> COLORS (0x08)

A config block ending in 0x5A 0xA5 is saved to flash (and reboots the keyboard).
This tool never sends that signature.

Usage:
  python newskill_rgb.py list
  python newskill_rgb.py red
  python newskill_rgb.py hex FF8800 --brightness 50
  python newskill_rgb.py rgb 255 100 0
  python newskill_rgb.py key Esc 255 0 0
  python newskill_rgb.py slot 84 0 255 0
  python newskill_rgb.py rainbow --seconds 10
  python newskill_rgb.py test
  python newskill_rgb.py info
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

# 0x84 asks the keyboard to load its current 128-byte config block into the feature
# report buffer; a GET_FEATURE_REPORT then returns `06 84 00 00 01 00 80 00` + block.
# It changes nothing (see docs/PROTOCOL.md).
READ_CONFIG_REPORT = b'\x06\x84\x00\x00\x01\x00\x80\x00' + b'\x00' * (REPORT_SIZE - 8)
INIT_REPORT = READ_CONFIG_REPORT  # old name

CONFIG_HEADER = b'\x06\x04\x00\x00\x01\x00\x80\x00'  # 0x04 = write config, 0x80 = 128 bytes
CONFIG_SIZE = 128
CONFIG_SIGNATURE = b'\x5a\xa5'  # last 2 bytes of a stored block: makes the keyboard save it
CONFIG_MODE_OFFSET = 9          # 0x00 = built-in effect, 0x01 = custom colors (hypothesis)
CONFIG_EFFECT_OFFSET = 10       # effect number: 0x06 factory, 0x0b seen on hw, 0x15 custom
FACTORY_MODE = (0x00, 0x06)     # read from the keyboard before the OEM app changed it
CUSTOM_MODE = (0x01, 0x15)      # what the OEM app writes when setting colors

# Config block exactly as the OEM app writes it (custom mode, with signature).
CONFIG_BLOCK = (
    b'\x00\x03\x03\x01\x00\x00\x04\x04\x07\x01\x15\x20\x01\x00\x00\x00'
    b'\x00\x00\x01\x00\x04\x04\x00\xff\x04\x00\x00\x00\x00\x00\x00\x00'
    + b'\x00' * 24
    + b'\xff\xff'
    + b'\x04\x47' * 20
    + b'\x07\x47\x07\x47\x07\x44\x07\x44\x07\x44\x07\x44\x07\x44\x07\x44\x07\x44'
    + b'\x04\x04\x04\x04\x04\x04\x04\x04\x04\x04'
    + CONFIG_SIGNATURE
)
assert len(CONFIG_BLOCK) == CONFIG_SIZE


def make_config_report(mode, effect):
    """Config write (0x04) WITHOUT the signature: applied in RAM, never saved to flash."""
    block = bytearray(CONFIG_BLOCK)
    block[CONFIG_MODE_OFFSET] = mode
    block[CONFIG_EFFECT_OFFSET] = effect
    block[-2:] = b'\x00\x00'
    report = CONFIG_HEADER + bytes(block)
    return report + b'\x00' * (REPORT_SIZE - len(report))


def make_restore_report(block):
    """Config write (0x04) of a block read from the keyboard, WITHOUT its signature.

    Same thing the SignalRGB plugin's "On Exit -> Keyboard Effect" sends: the keyboard goes
    back to its own saved effect, in RAM only (no flash write, no reboot).
    """
    block = bytes(block)
    if len(block) != CONFIG_SIZE or block[-2:] != CONFIG_SIGNATURE:
        raise CliError("the config read from the keyboard is not a stored block; nothing was written")
    report = CONFIG_HEADER + block[:-2]
    return report + b'\x00' * (REPORT_SIZE - len(report))


# Switches the keyboard to software-controlled colors (same frame as the SignalRGB plugin).
SOFTWARE_MODE_REPORT = make_config_report(*CUSTOM_MODE)


def parse_config(data):
    """Parse a GET_FEATURE_REPORT answer to READ_CONFIG_REPORT."""
    data = bytes(data)
    if len(data) < 8 + CONFIG_SIZE or data[0] != REPORT_ID or data[1] != 0x84:
        raise CliError(f"unexpected answer from the keyboard: {data[:8].hex(' ') or '(empty)'}")
    block = data[8:8 + CONFIG_SIZE]
    mode, effect = block[CONFIG_MODE_OFFSET], block[CONFIG_EFFECT_OFFSET]
    if mode == 0x00:
        meaning = f"built-in effect 0x{effect:02x}" + (" (factory default)" if effect == FACTORY_MODE[1] else "")
    elif (mode, effect) == CUSTOM_MODE:
        meaning = "custom colors (set by the OEM app)"
    else:
        meaning = "unknown - please report it"
    return {
        'block': block,
        'mode': mode,
        'effect': effect,
        'meaning': meaning,
        'signed': block[-2:] == CONFIG_SIGNATURE,
        'diff_from_oem': [(i, CONFIG_BLOCK[i], block[i]) for i in range(CONFIG_SIZE)
                          if block[i] != CONFIG_BLOCK[i] and i not in (CONFIG_MODE_OFFSET, CONFIG_EFFECT_OFFSET)],
    }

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
    send(dev, SOFTWARE_MODE_REPORT)
    time.sleep(0.02)


def read_config(dev, attempts=5):
    """Read-only: ask for the config block (0x84) and fetch it with GET_FEATURE_REPORT.

    The keyboard answers with whatever was written last, so if another program (SignalRGB)
    writes in between, the answer is its frame instead: retry, then give up with a hint.
    """
    answer = b""
    for _ in range(attempts):
        send(dev, READ_CONFIG_REPORT)
        time.sleep(0.005)
        answer = bytes(dev.get_feature_report(REPORT_ID, REPORT_SIZE))
        if answer[:2] == bytes([REPORT_ID, 0x84]):
            return parse_config(answer)
        time.sleep(0.05)
    if answer[:2] == bytes([REPORT_ID, 0x08]):
        raise CliError("SignalRGB (or another program) is streaming colors to the keyboard, "
                       "so its frames come back instead of the config. Close SignalRGB and try again.")
    return parse_config(answer)


def cmd_info(dev):
    cfg = read_config(dev)
    print("Stored keyboard configuration (read-only).")
    print("Note: this is the block saved in the keyboard, not changes made in RAM by SignalRGB.")
    print(f"  mode byte   [{CONFIG_MODE_OFFSET}]  = 0x{cfg['mode']:02x}")
    print(f"  effect byte [{CONFIG_EFFECT_OFFSET}] = 0x{cfg['effect']:02x}")
    print(f"  meaning          : {cfg['meaning']}")
    print(f"  stored signature : {'yes (5a a5)' if cfg['signed'] else 'no'}")
    if cfg['diff_from_oem']:
        print("  other bytes that differ from the known OEM block (offset: known -> read):")
        for off, old, new in cfg['diff_from_oem']:
            print(f"    [{off}] 0x{old:02x} -> 0x{new:02x}")
    print("  raw block:")
    block = cfg['block']
    for i in range(0, CONFIG_SIZE, 16):
        print(f"    {i:3d}: {block[i:i + 16].hex(' ')}")


def cmd_restore(dev):
    cfg = read_config(dev)
    send(dev, make_restore_report(cfg['block']))
    print(f"Restored the keyboard's own effect: {cfg['meaning']} (RAM only, nothing saved)")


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
  info                 Read the keyboard's current config (writes nothing)
  restore              Go back to the keyboard's own saved effect (RAM only),
                       e.g. after SignalRGB crashed or was killed
  factory              EXPERIMENTAL: switch to the factory built-in effect,
                       in RAM only (unplugging the keyboard undoes it)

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
    if a in ('rainbow', 'test', 'info', 'restore', 'factory'):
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
        if action == 'info':
            cmd_info(dev)
            return 0
        if action == 'restore':
            cmd_restore(dev)
            return 0
        if action == 'factory':
            print("EXPERIMENTAL: switching to the factory built-in effect (RAM only, nothing is saved)")
            send(dev, make_config_report(*FACTORY_MODE))
            print("  Look at the keyboard: an animated effect means the hypothesis is right.")
            print("  Reading the config back cannot confirm it (reads return the stored block).")
            return 0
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

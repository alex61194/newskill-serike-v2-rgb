#!/usr/bin/env python3
"""
Decode the Serike V2 TKL HID traffic in a USBPcap/Wireshark capture.

Needs Wireshark's tshark. Lists every feature report sent to / read from the
keyboard, names the command, shows what changed in config blocks and which
keys each color frame lights.

Usage:
  python tools/decode_capture.py capture.pcapng [more.pcapng ...]
  python tools/decode_capture.py capture.pcapng --tshark "C:/Program Files/Wireshark/tshark.exe"

How to capture new commands (brightness, built-in effects...): see docs/PROTOCOL.md.
"""
import argparse
import os
import pathlib
import json
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import newskill_rgb as kb  # noqa: E402

COMMANDS = {
    0x84: "READ CONFIG request",
    0x04: "WRITE CONFIG",
    0x06: "ZONE COLORS",
    0x08: "DIRECT RGB",
}
SLOT_NAMES = dict(zip(kb.V_LEDS, kb.KEY_NAMES))


def find_tshark(explicit):
    for c in (explicit, shutil.which("tshark"),
              r"C:\Program Files\Wireshark\tshark.exe", "/usr/bin/tshark",
              "/Applications/Wireshark.app/Contents/MacOS/tshark"):
        if c and os.path.exists(c):
            return c
    sys.exit("tshark not found: install Wireshark or pass --tshark <path>")


def tshark(exe, capture, *args):
    return subprocess.run([exe, "-r", capture, *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=True).stdout


def find_keyboard_address(exe, capture):
    out = tshark(exe, capture, "-Y", f"usb.idVendor == 0x{kb.DEFAULT_VID:04x} && usb.idProduct == 0x{kb.DEFAULT_PID:04x}",
                 "-T", "fields", "-e", "usb.bus_id", "-e", "usb.device_address")
    for line in out.splitlines():
        bus, addr = line.split("\t")
        return int(bus), int(addr)
    return None


def frames(exe, capture, display_filter):
    """(number, time, direction, bRequest, raw bytes incl. USBPcap header) of each matching frame."""
    out = []
    for pkt in json.loads(tshark(exe, capture, "-Y", display_filter, "-T", "json", "-x") or "[]"):
        layers = pkt["_source"]["layers"]
        usb = layers.get("usb", {})
        direction = usb.get("usb.irp_info_tree", {}).get("usb.irp_info.direction", "")
        req = ""
        for key, value in layers.items():  # bRequest lives in the usbhid setup layer
            if isinstance(value, dict) and "usbhid.setup.bRequest" in value:
                req = value["usbhid.setup.bRequest"]
        if not req:
            req = usb.get("usbhid.setup.bRequest", "")
        raw = layers["frame_raw"][0] if isinstance(layers["frame_raw"], list) else layers["frame_raw"]
        out.append((layers["frame"]["frame.number"], layers["frame"]["frame.time_relative"],
                    direction, req, bytes.fromhex(raw)))
    return out


def describe_mask(mask):
    on = [i for i, v in enumerate(mask) if v]
    if not on:
        return "none"
    if set(on) == set(kb.V_LEDS):
        return "all 86 keys"
    extra = [i for i in on if i not in SLOT_NAMES]
    keys = [SLOT_NAMES[i] for i in on if i in SLOT_NAMES]
    text = f"{len(keys)} keys: " + " ".join(keys)
    return text + (f" | unmapped slots: {extra}" if extra else "")


def describe(report, last_config):
    cmd = report[1]
    lines = []
    if cmd in (0x04, 0x84) and len(report) >= 8 + kb.CONFIG_SIZE and report[6] == 0x80:
        block = report[8:8 + kb.CONFIG_SIZE]
        if any(block):
            mode, effect = block[kb.CONFIG_MODE_OFFSET], block[kb.CONFIG_EFFECT_OFFSET]
            signed = block[-2:] == kb.CONFIG_SIGNATURE
            if cmd == 0x04:
                sig = "yes: saved to flash" if signed else "no: RAM only"
            else:
                sig = "yes" if signed else "no"
            lines.append(f"mode 0x{mode:02x} effect 0x{effect:02x} | {kb.parse_config(bytes([6, 0x84]) + report[2:]).get('meaning')} | signature {sig}")
            if last_config is not None:
                diff = [f"[{i}] {last_config[i]:02x}->{block[i]:02x}" for i in range(kb.CONFIG_SIZE) if block[i] != last_config[i]]
                lines.append("changes vs previous config: " + (", ".join(diff) if diff else "none"))
            return lines, block
    if cmd == 0x06:
        payload = report[8:]
        for zone, name in enumerate(("zone 0 (red?)", "zone 1 (green?)", "zone 2 (blue?)")):
            lines.append(f"{name}: {describe_mask(payload[zone * 126:(zone + 1) * 126])}")
    elif cmd == 0x08:
        colors = {}
        for slot in kb.V_LEDS:
            colors.setdefault(tuple(report[8 + slot * 3:11 + slot * 3]), []).append(SLOT_NAMES[slot])
        for rgb, keys in sorted(colors.items(), key=lambda kv: -len(kv[1]))[:6]:
            lines.append(f"RGB{rgb}: {len(keys)} keys" + ("" if len(keys) > 8 else " (" + " ".join(keys) + ")"))
    elif cmd not in COMMANDS:
        end = len(report.rstrip(b"\x00"))
        lines.append("UNKNOWN COMMAND - payload: " + report[2:max(end, 8)].hex(" "))
    return lines, None


def decode(exe, capture):
    print(f"===== {capture}")
    found = find_keyboard_address(exe, capture)
    if not found:
        print("  keyboard (05AC:024F) not found in this capture")
        return
    bus, addr = found
    flt = f"usb.bus_id == {bus} && usb.device_address == {addr} && usb.transfer_type == 2 && usb.data_len > 0"
    last_config = None
    for num, t, direction, req, raw in frames(exe, capture, flt):
        data = raw[int.from_bytes(raw[0:2], "little"):]  # strip the USBPcap header
        if direction == "0x00" and req == "0x09" and len(data) > 16:  # SET_REPORT: 8-byte setup, then data
            data, label = data[8:], "SET"
        elif direction == "0x01" and len(data) > 8 and data[0] == kb.REPORT_ID:
            label = "GET"                                             # GET_REPORT answer
        else:
            continue
        name = COMMANDS.get(data[1], f"0x{data[1]:02x}")
        if label == "GET" and data[1] == 0x84:
            name = "READ CONFIG answer"
        print(f"  #{num} t={float(t):7.2f}s {label} {name}")
        lines, block = describe(data, last_config)
        if block is not None:
            last_config = block
        for line in lines:
            print(f"      {line}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("captures", nargs="+")
    ap.add_argument("--tshark")
    args = ap.parse_args()
    exe = find_tshark(args.tshark)
    for c in args.captures:
        decode(exe, c)


if __name__ == "__main__":
    main()

"""Checks that the SignalRGB plugin and the Python CLI agree, without hardware.

Run: python -m unittest discover -s tests
"""
import json
import pathlib
import re
import shutil
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import newskill_rgb as cli  # noqa: E402

PLUGIN = ROOT / "ZZZ_Newskill_Serike_V2_TKL.js"
JS = PLUGIN.read_text(encoding="utf-8")


def js_array(name):
    m = re.search(r"var " + name + r" = (\[.*?\]);\n", JS, re.S)
    return json.loads(m.group(1))


class TableTests(unittest.TestCase):
    def test_plugin_and_cli_tables_match(self):
        self.assertEqual(js_array("vLeds"), cli.V_LEDS)
        self.assertEqual(js_array("vLedNames"), cli.KEY_NAMES)
        self.assertEqual([p[0] for p in js_array("vLedPositions")], cli.KEY_X)

    def test_tables_are_well_formed(self):
        self.assertEqual(len(cli.V_LEDS), 86)
        self.assertEqual(len(set(cli.V_LEDS)), 86, "duplicate matrix slot")
        self.assertEqual(len(cli.KEY_NAMES), 86)
        self.assertEqual(len(set(cli.KEY_NAMES)), 86, "duplicate key name")
        self.assertTrue(all(0 <= s < cli.MATRIX_SLOTS for s in cli.V_LEDS))
        positions = [tuple(p) for p in js_array("vLedPositions")]
        self.assertEqual(len(positions), 86)
        self.assertEqual(len(set(positions)), 86, "two keys on the same canvas point")


class ReportTests(unittest.TestCase):
    def test_software_mode_never_commits_to_flash(self):
        r = cli.SOFTWARE_MODE_REPORT
        self.assertEqual(len(r), cli.REPORT_SIZE)
        self.assertEqual(r[:2], b"\x06\x04")
        self.assertNotIn(b"\x5a\xa5", r)

    def test_color_report_layout(self):
        r = cli.make_color_report((1, 2, 3))
        self.assertEqual(len(r), cli.REPORT_SIZE)
        self.assertEqual(r[:8], b"\x06\x08\x00\x00\x01\x00\x7a\x01")
        for slot in range(cli.MATRIX_SLOTS):
            expected = b"\x01\x02\x03" if slot in cli.V_LEDS else b"\x00\x00\x00"
            self.assertEqual(r[8 + slot * 3: 11 + slot * 3], expected, f"slot {slot}")

    def test_single_slot(self):
        r = cli.make_color_report((9, 9, 9), slot=84)
        self.assertEqual(r[8 + 84 * 3: 11 + 84 * 3], b"\x09\x09\x09")
        self.assertEqual(sum(r[8:]), 27)


# First config read in newskill.pcapng (frame 2416), before the OEM app changed anything.
FACTORY_READ = bytes.fromhex(
    "06840000010080000003030100000404070006200100000000000100040400ff04"
    + "00" * 31 + "ffff" + "0447" * 20
    + "074707470744074407440744074407440744" + "04" * 10 + "5aa5"
)


class FakeDevice:
    def __init__(self, answer):
        self.answer, self.sent = answer, []

    def send_feature_report(self, data):
        self.sent.append(bytes(data))
        return len(data)

    def get_feature_report(self, report_id, size):
        return list(self.answer)


class ConfigTests(unittest.TestCase):
    def test_factory_read_from_capture(self):
        self.assertEqual(len(FACTORY_READ), 136)
        cfg = cli.parse_config(FACTORY_READ)
        self.assertEqual((cfg["mode"], cfg["effect"]), cli.FACTORY_MODE)
        self.assertEqual(cfg["meaning"], "built-in effect 0x06 (factory default)")
        self.assertTrue(cfg["signed"])
        self.assertEqual(cfg["diff_from_oem"], [], "only the mode/effect bytes should differ")

    def test_config_writes_never_carry_the_flash_signature(self):
        for mode in (cli.FACTORY_MODE, cli.CUSTOM_MODE):
            r = cli.make_config_report(*mode)
            self.assertEqual(len(r), cli.REPORT_SIZE)
            self.assertEqual(r[:8], cli.CONFIG_HEADER)
            self.assertEqual(r[8 + cli.CONFIG_MODE_OFFSET], mode[0])
            self.assertEqual(r[8 + cli.CONFIG_EFFECT_OFFSET], mode[1])
            self.assertNotIn(cli.CONFIG_SIGNATURE, r)

    def test_read_config_sends_only_the_read_request(self):
        dev = FakeDevice(FACTORY_READ + bytes(cli.REPORT_SIZE - len(FACTORY_READ)))
        cfg = cli.read_config(dev)
        self.assertEqual(dev.sent, [cli.READ_CONFIG_REPORT])
        self.assertEqual(cfg["mode"], 0)

    def test_restore_report_is_the_stored_block_without_signature(self):
        cfg = cli.parse_config(FACTORY_READ)
        r = cli.make_restore_report(cfg["block"])
        self.assertEqual(r, cli.make_config_report(*cli.FACTORY_MODE))
        self.assertNotIn(cli.CONFIG_SIGNATURE, r)
        with self.assertRaises(cli.CliError):
            cli.make_restore_report(bytes(cli.CONFIG_SIZE))  # not a stored block

    def test_restore_command_reads_then_writes(self):
        dev = FakeDevice(FACTORY_READ + bytes(cli.REPORT_SIZE - len(FACTORY_READ)))
        cli.cmd_restore(dev)
        self.assertEqual(dev.sent, [cli.READ_CONFIG_REPORT, cli.make_config_report(*cli.FACTORY_MODE)])

    def test_bad_answer_is_reported(self):
        with self.assertRaises(cli.CliError):
            cli.parse_config(b"")
        with self.assertRaises(cli.CliError):
            cli.parse_config(bytes([6, 0x08]) + bytes(200))


class FakeHid:
    def __init__(self, paths):
        self.paths = paths

    def enumerate(self):
        return [{"vendor_id": 0x05AC, "product_id": 0x024F, "usage_page": 0xFF00, "usage": 1,
                 "interface_number": 1, "path": p} for p in self.paths]


class DevicePathTests(unittest.TestCase):
    def test_prefers_collection_6_on_windows(self):
        paths = [rb"\\?\HID#VID_05AC&PID_024F&MI_01&Col03#x", rb"\\?\HID#VID_05AC&PID_024F&MI_01&Col05#x",
                 rb"\\?\HID#VID_05AC&PID_024F&MI_01&Col06#x"]
        self.assertEqual(cli.find_dev_path(FakeHid(paths), 0x05AC, 0x024F), paths[2])

    def test_single_node_on_linux(self):
        self.assertEqual(cli.find_dev_path(FakeHid([b"/dev/hidraw3"]), 0x05AC, 0x024F), b"/dev/hidraw3")


class ArgumentTests(unittest.TestCase):
    def test_bad_values_are_rejected(self):
        for bad in (["300", "0", "0"], ["-1", "0", "0"], ["a", "b", "c"], ["1", "2"]):
            with self.assertRaises(cli.CliError):
                cli.parse_rgb(bad)
        for bad in ("ZZZZZZ", "12345", ""):
            with self.assertRaises(cli.CliError):
                cli.parse_hex_color(bad)
        for bad in ("102", "-1", "x"):
            with self.assertRaises(cli.CliError):
                cli.parse_slot(bad)
        with self.assertRaises(cli.CliError):
            cli.find_key("NotAKey")

    def test_good_values(self):
        self.assertEqual(cli.parse_hex_color("#ff8800"), (255, 136, 0))
        self.assertEqual(cli.parse_hex_color("F80"), (255, 136, 0))
        self.assertEqual(cli.find_key("esc"), 0)
        self.assertEqual(cli.find_key("Ñ"), 63)
        self.assertEqual(cli.scale((255, 100, 0), 50), (128, 50, 0))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PluginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        out = subprocess.run(
            ["node", str(ROOT / "tests" / "plugin_harness.mjs"), str(PLUGIN),
             (FACTORY_READ + bytes(cli.REPORT_SIZE - len(FACTORY_READ))).hex()],
            capture_output=True, text=True, encoding="utf-8", check=True,
        ).stdout
        cls.r = json.loads(out)

    def test_layout_grid(self):
        self.assertEqual(self.r["size"], [18, 6])
        self.assertEqual(len(self.r["names"]), 108)
        self.assertEqual(len(self.r["positions"]), 108)
        for name in cli.KEY_NAMES:
            self.assertIn(name, self.r["names"])

    def test_validate_only_collection_6(self):
        self.assertEqual(self.r["validate"], {"col6": True, "col5": False, "iface0": False})

    def test_initialize_matches_cli_and_never_commits(self):
        self.assertEqual(len(self.r["init"]), 1)
        sent = bytes(self.r["init"][0]["data"])
        self.assertEqual(sent, cli.SOFTWARE_MODE_REPORT)

    def test_canvas_render_maps_each_key(self):
        data = self.r["canvas"][0]["data"]
        positions = js_array("vLedPositions")
        for (x, y), slot in zip(positions, cli.V_LEDS):
            self.assertEqual(data[8 + slot * 3: 11 + slot * 3], [x, y, 200])

    def test_unchanged_frames_are_skipped_with_keepalive(self):
        forced = cli.make_color_report((0x12, 0x34, 0x56))
        self.assertEqual(self.r["forcedRepeat"], [])
        self.assertEqual([bytes(x["data"]) for x in self.r["keepalive"]], [forced])
        self.assertEqual([bytes(x["data"]) for x in self.r["afterReinit"]], [forced])

    def test_forced_and_shutdown_colors(self):
        self.assertEqual(bytes(self.r["forced"][0]["data"]), cli.make_color_report((0x12, 0x34, 0x56)))
        self.assertEqual(bytes(self.r["shutdown"][0]["data"]), cli.make_color_report((10, 11, 12)))
        self.assertEqual(bytes(self.r["suspend"][0]["data"]), cli.make_color_report((0, 0, 0)))


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PluginExitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = PluginTests.r if hasattr(PluginTests, "r") else None
        if cls.r is None:
            PluginTests.setUpClass()
            cls.r = PluginTests.r

    def test_default_exit_does_not_read(self):
        self.assertFalse(any(x.get("get") for x in self.r["shutdown"]))

    def test_restore_writes_stored_block_in_ram_only(self):
        sent = self.r["restore"]
        writes = [bytes(x["data"]) for x in sent if not x.get("get")]
        self.assertEqual(writes[0], cli.READ_CONFIG_REPORT)
        restored = writes[-1]
        self.assertEqual(restored, cli.make_config_report(*cli.FACTORY_MODE))
        self.assertNotIn(cli.CONFIG_SIGNATURE, restored)

    def test_restore_skipped_on_suspend(self):
        self.assertEqual(bytes(self.r["restoreSuspend"][0]["data"]), cli.make_color_report((0, 0, 0)))

    def test_failed_read_falls_back_to_shutdown_color(self):
        writes = [bytes(x["data"]) for x in self.r["restoreFailed"] if not x.get("get")]
        self.assertEqual(writes.count(cli.READ_CONFIG_REPORT), 3)
        self.assertEqual(writes[-1], cli.make_color_report((10, 11, 12)))

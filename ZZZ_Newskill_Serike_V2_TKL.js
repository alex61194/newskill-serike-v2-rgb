// Newskill Serike V2 TKL (ISO-ES) - SignalRGB plugin
// https://github.com/alex61194/newskill-serike-v2-rgb
//
// The "ZZZ_" file-name prefix makes SignalRGB load this plugin after the generic
// SONIX keyboard plugin, which matches the same VID/PID (05AC:024F).

export function Name() { return "Newskill Serike V2 TKL"; }
export function VendorId() { return 0x05ac; }
export function ProductId() { return 0x024f; }
export function Publisher() { return "alex61194"; }
export function DeviceType() { return "keyboard"; }
export function Type() { return "hid"; }
export function Size() { return [18, 6]; }
export function DefaultPosition() { return [100, 50]; }
export function DefaultScale() { return 8.0; }
export function ConflictingProcesses() { return ["OemDrv.exe", "Newskill.exe", "Serike.exe"]; }
export function ImageUrl() { return "https://raw.githubusercontent.com/alex61194/newskill-serike-v2-rgb/main/serike_v2_tkl_white.png"; }

/* global
shutdownColor:readonly
exitBehavior:readonly
LightingMode:readonly
forcedColor:readonly
*/
export function ControllableParameters() {
    return [
        {
            property: "shutdownColor",
            group: "lighting",
            label: "Shutdown Color",
            description: "Color applied when SignalRGB closes or the PC shuts down (on sleep/suspend the keys are turned off)",
            type: "color",
            default: "#000000"
        },
        {
            property: "exitBehavior",
            group: "lighting",
            label: "On Exit",
            description: "What the keyboard shows when SignalRGB closes. 'Keyboard Effect' restores the keyboard's own saved effect, in RAM only",
            type: "combobox",
            values: ["Shutdown Color", "Keyboard Effect"],
            default: "Shutdown Color"
        },
        {
            property: "LightingMode",
            group: "lighting",
            label: "Lighting Mode",
            description: "Canvas pulls colors from the active effect; Forced uses the solid color below",
            type: "combobox",
            values: ["Canvas", "Forced"],
            default: "Canvas"
        },
        {
            property: "forcedColor",
            group: "lighting",
            label: "Forced Color",
            description: "The color used when Forced lighting mode is enabled",
            type: "color",
            default: "#009bde"
        }
    ];
}

// ---------------------------------------------------------------------------
// Key map (86 physical keys, ISO-ES layout)
// vLedNames[i]     -> label of key i
// vLedPositions[i] -> [x, y] on the 18x6 canvas
// vLeds[i]         -> electrical slot in the 17x6 matrix (6 * column + row)
// ---------------------------------------------------------------------------
var vLedNames = [
    "Esc","F1","F2","F3","F4","F5","F6","F7","F8","F9","F10","F11","F12","Knob",
    "º","1","2","3","4","5","6","7","8","9","0","'","¡","Backspace","Insert","Home","Page Up",
    "Tab","Q","W","E","R","T","Y","U","I","O","P","`","+","Enter","Del","End","Page Down",
    "Caps Lock","A","S","D","F","G","H","J","K","L","Ñ","´","Ç",
    "Left Shift","<","Z","X","C","V","B","N","M",",",".","-","Right Shift","Up Arrow",
    "Left Ctrl","Left Win","Left Alt","Space","AltGr","Fn","Menu","Right Ctrl","Left Arrow","Down Arrow","Right Arrow"
];

var vLeds = [
    0, 12, 18, 24, 30, 36, 42, 48, 54, 60, 66, 72, 78, 96,
    1, 7, 13, 19, 25, 31, 37, 43, 49, 55, 61, 67, 73, 79, 85, 91, 97,
    2, 8, 14, 20, 26, 32, 38, 44, 50, 56, 62, 68, 74, 75, 86, 92, 98,
    3, 9, 15, 21, 27, 33, 39, 45, 51, 57, 63, 69, 81,
    4, 76, 10, 16, 22, 28, 34, 40, 46, 52, 58, 64, 82, 94,
    5, 11, 17, 35, 53, 59, 65, 83, 89, 95, 101
];

var vLedPositions = [
    [0,0],[2,0],[3,0],[4,0],[5,0],[7,0],[8,0],[9,0],[10,0],[11,0],[12,0],[13,0],[14,0],[17,0],
    [0,1],[1,1],[2,1],[3,1],[4,1],[5,1],[6,1],[7,1],[8,1],[9,1],[10,1],[11,1],[12,1],[13,1],[15,1],[16,1],[17,1],
    [0,2],[1,2],[2,2],[3,2],[4,2],[5,2],[6,2],[7,2],[8,2],[9,2],[10,2],[11,2],[12,2],[13,2],[15,2],[16,2],[17,2],
    [0,3],[1,3],[2,3],[3,3],[4,3],[5,3],[6,3],[7,3],[8,3],[9,3],[10,3],[11,3],[12,3],
    [0,4],[1,4],[2,4],[3,4],[4,4],[5,4],[6,4],[7,4],[8,4],[9,4],[10,4],[11,4],[12,4],[16,4],
    [0,5],[1,5],[2,5],[6,5],[7,5],[8,5],[9,5],[10,5],[15,5],[16,5],[17,5]
];

// SignalRGB layout: a full 18x6 grid (108 points) so the canvas has no gaps.
// Grid points that hold a real key carry that key's name; the rest are "-".
function buildGrid() {
    var names = [], positions = [], x, y, i;
    var lookup = {};
    for (i = 0; i < vLedPositions.length; i++) {
        lookup[vLedPositions[i][0] + "," + vLedPositions[i][1]] = vLedNames[i];
    }
    for (y = 0; y < 6; y++) {
        for (x = 0; x < 18; x++) {
            names.push(lookup[x + "," + y] || ("- " + x + "," + y));
            positions.push([x, y]);
        }
    }
    return [names, positions];
}

var gridData = buildGrid();

export function LedNames() { return gridData[0]; }
export function LedPositions() { return gridData[1]; }

// ---------------------------------------------------------------------------
// Protocol
// ---------------------------------------------------------------------------
var REPORT_SIZE = 520;

// Direct-color frame (command 0x08): 8-byte header + 126 slots * 3 bytes (0x017A = 378).
// Pre-allocated once and reused every frame.
var packet = new Array(REPORT_SIZE).fill(0);
packet[0] = 0x06; // Report ID
packet[1] = 0x08; // 24-bit direct RGB
packet[4] = 0x01;
packet[6] = 0x7A; // payload length LSB
packet[7] = 0x01; // payload length MSB

export function Initialize() {
    try {
        // Bind to the vendor collection that accepts 520-byte feature reports.
        device.set_endpoint(1, 0x0001, 0xFF00, 0x0006);
    } catch (e) {
        device.log("Newskill Serike V2: set_endpoint warning: " + e);
    }
    sendSoftwareMode();
    _skipped = KEEPALIVE_FRAMES; // first frame after (re)initialising is always sent
    device.log("Newskill Serike V2: software RGB mode active");
}

var _lastForced = "";
var _cachedForced = [0, 0, 0];

// `packet` always holds the last frame sent, so an unchanged frame is detected while it is
// filled and not sent again (static effects then cost almost no USB traffic). A frame is
// still re-sent every KEEPALIVE_FRAMES skipped renders, in case the keyboard lost it.
var KEEPALIVE_FRAMES = 100;
var _skipped = KEEPALIVE_FRAMES; // send the first frame unconditionally

function setLed(ledIdx, r, g, b) {
    if (packet[ledIdx] === r && packet[ledIdx + 1] === g && packet[ledIdx + 2] === b) {
        return false;
    }
    packet[ledIdx]     = r;
    packet[ledIdx + 1] = g;
    packet[ledIdx + 2] = b;
    return true;
}

export function Render() {
    var i, color, r, g, b;
    var changed = false;

    if (LightingMode === "Forced") {
        if (forcedColor !== _lastForced) {
            _cachedForced = hexToRgb(forcedColor);
            _lastForced = forcedColor;
        }
        r = _cachedForced[0];
        g = _cachedForced[1];
        b = _cachedForced[2];
        for (i = 0; i < vLeds.length; i++) {
            if (setLed(8 + (vLeds[i] * 3), r, g, b)) { changed = true; }
        }
    } else {
        for (i = 0; i < vLeds.length; i++) {
            color = device.color(vLedPositions[i][0], vLedPositions[i][1]) || [0, 0, 0];
            if (setLed(8 + (vLeds[i] * 3), color[0], color[1], color[2])) { changed = true; }
        }
    }

    if (!changed && _skipped < KEEPALIVE_FRAMES) {
        _skipped++;
        return;
    }
    _skipped = 0;
    device.send_report(packet, REPORT_SIZE);
    device.pause(10);
}

export function Shutdown(SystemSuspending) {
    if (!SystemSuspending && exitBehavior === "Keyboard Effect" && restoreStoredConfig()) {
        return;
    }
    var color = SystemSuspending ? [0, 0, 0] : hexToRgb(shutdownColor);
    var i;
    for (i = 0; i < vLeds.length; i++) {
        setLed(8 + (vLeds[i] * 3), color[0], color[1], color[2]);
    }
    _skipped = KEEPALIVE_FRAMES;
    device.send_report(packet, REPORT_SIZE);
    device.pause(10);
}

export function Validate(endpoint) {
    // Bind ONLY to collection 6 (feature length 520). Collection 3 has 0 bytes and
    // collection 5 has 6 bytes: sending a 520-byte report there blocks the HID I/O thread.
    return endpoint.interface === 1 &&
        endpoint.usage === 0x0001 &&
        endpoint.usage_page === 0xFF00 &&
        endpoint.collection === 0x0006;
}

// "Set profile" command (0x04) that switches the MCU to software-controlled RGB.
// It is the factory CONFIG frame WITHOUT its trailing 0x5A 0xA5 bytes: that pair
// commits the profile to flash and reboots the MCU (USB disconnect loop and flash wear).
// Without it the change stays in RAM, so SignalRGB can stream per-key colors.
function sendSoftwareMode() {
    var modePacket = new Array(REPORT_SIZE).fill(0);
    var header = [
        0x06, 0x04, 0x00, 0x00, 0x01, 0x00, 0x80, 0x00,
        0x00, 0x03, 0x03, 0x01, 0x00, 0x00, 0x04, 0x04, 0x07, 0x01, 0x15, 0x20, 0x01, 0x00, 0x00, 0x00,
        0x00, 0x00, 0x01, 0x00, 0x04, 0x04, 0x00, 0xff, 0x04, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    ];
    var i, idx = 64;
    for (i = 0; i < header.length; i++) { modePacket[i] = header[i]; }

    modePacket[idx++] = 0xff;
    modePacket[idx++] = 0xff;
    for (i = 0; i < 20; i++) {
        modePacket[idx++] = 0x04;
        modePacket[idx++] = 0x47;
    }

    var tail = [
        0x07, 0x47, 0x07, 0x47, 0x07, 0x44, 0x07, 0x44, 0x07, 0x44, 0x07, 0x44, 0x07, 0x44, 0x07, 0x44, 0x07, 0x44,
        0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04
    ];
    for (i = 0; i < tail.length; i++) { modePacket[idx++] = tail[i]; }

    device.send_report(modePacket, REPORT_SIZE);
    device.pause(20);
}

// Reads the config block saved in the keyboard (0x84 + GET_FEATURE_REPORT; reads always
// return the stored block, not the RAM state) and writes it back WITHOUT the 0x5A 0xA5
// signature, so the keyboard goes back to its own effect without any flash write.
// Returns false (caller falls back to the shutdown color) if the block can't be read.
function restoreStoredConfig() {
    var readPacket = new Array(REPORT_SIZE).fill(0);
    readPacket[0] = 0x06;
    readPacket[1] = 0x84;
    readPacket[4] = 0x01;
    readPacket[6] = 0x80;

    for (var attempt = 0; attempt < 3; attempt++) {
        device.send_report(readPacket, REPORT_SIZE);
        device.pause(10);
        var answer = device.get_report([0x06], REPORT_SIZE);
        if (answer && answer.length >= 136 && answer[0] === 0x06 && answer[1] === 0x84 &&
            answer[134] === 0x5A && answer[135] === 0xA5) {
            var writePacket = new Array(REPORT_SIZE).fill(0);
            var header = [0x06, 0x04, 0x00, 0x00, 0x01, 0x00, 0x80, 0x00];
            var i;
            for (i = 0; i < 8; i++) { writePacket[i] = header[i]; }
            for (i = 0; i < 126; i++) { writePacket[8 + i] = answer[8 + i]; } // signature left out
            device.send_report(writePacket, REPORT_SIZE);
            device.pause(20);
            device.log("Newskill Serike V2: restored stored effect (mode " + answer[17] + ", effect " + answer[18] + ")");
            return true;
        }
    }
    device.log("Newskill Serike V2: could not read the stored config, using the shutdown color");
    return false;
}

function hexToRgb(hex) {
    if (typeof hex !== "string") { return [0, 0, 0]; }
    var h = hex.trim();
    var short = /^#?([a-f\d])([a-f\d])([a-f\d])$/i.exec(h);
    if (short) {
        return [parseInt(short[1] + short[1], 16), parseInt(short[2] + short[2], 16), parseInt(short[3] + short[3], 16)];
    }
    var result = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(h);
    return result ? [parseInt(result[1], 16), parseInt(result[2], 16), parseInt(result[3], 16)] : [0, 0, 0];
}

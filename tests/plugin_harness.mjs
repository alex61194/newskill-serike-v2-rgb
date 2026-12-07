// Loads the SignalRGB plugin with a fake `device` and prints what it sends as JSON.
// Usage: node tests/plugin_harness.mjs <path-to-plugin.js> [config-read-answer-hex]
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const source = readFileSync(process.argv[2], "utf8");
const dir = mkdtempSync(join(tmpdir(), "serike-"));
const copy = join(dir, "plugin.mjs");
writeFileSync(copy, source);

const sent = [];
const readAnswer = process.argv[3] ? Array.from(Buffer.from(process.argv[3], "hex")) : [];
let getAnswer = readAnswer;
globalThis.device = {
    set_endpoint() {},
    log() {},
    pause() {},
    send_report(data, len) { sent.push({ len, data: Array.from(data) }); },
    get_report(data, len) { sent.push({ get: true, len, data: Array.from(data) }); return getAnswer.slice(); },
    // Distinct color per canvas point so the mapping can be checked.
    color(x, y) { return [x, y, 200]; },
};
globalThis.LightingMode = "Canvas";
globalThis.forcedColor = "#123456";
globalThis.shutdownColor = "#0a0b0c";
globalThis.exitBehavior = "Shutdown Color";

const p = await import(pathToFileURL(copy).href);

const out = {
    names: p.LedNames(),
    positions: p.LedPositions(),
    size: p.Size(),
    validate: {
        col6: p.Validate({ interface: 1, usage: 1, usage_page: 0xff00, collection: 6 }),
        col5: p.Validate({ interface: 1, usage: 1, usage_page: 0xff00, collection: 5 }),
        iface0: p.Validate({ interface: 0, usage: 1, usage_page: 0xff00, collection: 6 }),
    },
};

p.Initialize(); out.init = sent.splice(0);
p.Render(); out.canvas = sent.splice(0);
globalThis.LightingMode = "Forced";
p.Render(); out.forced = sent.splice(0);
p.Render(); out.forcedRepeat = sent.splice(0);          // unchanged frame: skipped
for (let n = 0; n < 100; n++) { p.Render(); }
out.keepalive = sent.splice(0);                           // one re-send per 100 skipped frames
p.Initialize(); sent.splice(0);
p.Render(); out.afterReinit = sent.splice(0);             // first frame after Initialize is sent
p.Shutdown(false); out.shutdown = sent.splice(0);
p.Shutdown(true); out.suspend = sent.splice(0);
globalThis.exitBehavior = "Keyboard Effect";
p.Shutdown(false); out.restore = sent.splice(0);
p.Shutdown(true); out.restoreSuspend = sent.splice(0);
getAnswer = [0x06, 0x08, 0, 0];  // someone else's frame: read fails
p.Shutdown(false); out.restoreFailed = sent.splice(0);

console.log(JSON.stringify(out));

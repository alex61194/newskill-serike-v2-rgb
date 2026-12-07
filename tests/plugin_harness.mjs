// Loads the SignalRGB plugin with a fake `device` and prints what it sends as JSON.
// Usage: node tests/plugin_harness.mjs <path-to-plugin.js>
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const source = readFileSync(process.argv[2], "utf8");
const dir = mkdtempSync(join(tmpdir(), "serike-"));
const copy = join(dir, "plugin.mjs");
writeFileSync(copy, source);

const sent = [];
globalThis.device = {
    set_endpoint() {},
    log() {},
    pause() {},
    send_report(data, len) { sent.push({ len, data: Array.from(data) }); },
    // Distinct color per canvas point so the mapping can be checked.
    color(x, y) { return [x, y, 200]; },
};
globalThis.LightingMode = "Canvas";
globalThis.forcedColor = "#123456";
globalThis.shutdownColor = "#0a0b0c";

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
p.Shutdown(false); out.shutdown = sent.splice(0);
p.Shutdown(true); out.suspend = sent.splice(0);

console.log(JSON.stringify(out));

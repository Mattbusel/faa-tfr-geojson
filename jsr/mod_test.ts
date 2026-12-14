import { parseTfrs, query, activeAt } from "./mod.ts";
import { readFileSync } from "node:fs";

const tfrs = parseTfrs(readFileSync(new URL("./sample.geojson", import.meta.url), "utf8"));
const vip = tfrs.areas.find((a) => a.notamId === "6/2862")!;
const ring = vip.polygons[0][0];
const lat = ring.reduce((s, p) => s + p[1], 0) / ring.length;
const lon = ring.reduce((s, p) => s + p[0], 0) / ring.length;
const ok = (c: boolean, m: string) => { if (!c) { console.error("FAIL", m); process.exit(1); } };
ok(query(tfrs, { lat, lon, time: vip.effective! + 60_000 }).some((a) => a.notamId === "6/2862"), "inside during window");
ok(!query(tfrs, { lat, lon, time: vip.effective! - 60_000 }).some((a) => a.notamId === "6/2862"), "not before window");
ok(query(tfrs, { lat, lon, time: null }).length >= 1, "any time");
ok(query(tfrs, { lat: 30, lon: -50, time: null }).length === 0, "open ocean");
ok(activeAt({ ...vip, effective: undefined, expires: undefined }), "open-ended is active");
console.log("ok", tfrs.areas.length, "areas");

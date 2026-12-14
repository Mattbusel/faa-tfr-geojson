/**
 * Is this point inside an FAA Temporary Flight Restriction (TFR) now, at this altitude?
 *
 * Reads the faa-tfr-geojson feed (https://github.com/Mattbusel/faa-tfr-geojson): every current
 * TFR from tfr.faa.gov, rebuilt hourly, with each area's outline, floor, ceiling and UTC times.
 * Works in browsers (the default URL sends CORS headers), Deno, Node 18+ and Bun. No dependencies.
 *
 * ```ts
 * import { loadTfrs, query } from "jsr:@tensorust/faa-tfr";
 * const tfrs = await loadTfrs();
 * for (const a of query(tfrs, { lat: 38.8977, lon: -77.0365, aglFt: 200 })) {
 *   console.log(a.notamId, a.type, a.faaUrl);
 * }
 * ```
 *
 * Not for navigation. Live checks of whole drone tracks against TFRs and the rest of FAA
 * airspace, with alerts when a TFR is issued over your sites: UAS Pro,
 * https://uas.tensorust.com/?channel=faa-tfr-jsr&utm_source=faa-tfr-jsr
 *
 * @module
 */

/** Browser-safe copy of the latest build (raw.githubusercontent.com sends CORS headers). */
export const FEED_URL = "https://raw.githubusercontent.com/Mattbusel/faa-tfr-geojson/data/tfr.geojson";

/** One TFR area. */
export interface TfrArea {
  /** FAA NOTAM id, e.g. `6/2991`. */
  notamId: string;
  /** `SECURITY`, `VIP`, `HAZARDS`, `SPACE OPERATIONS`, `SPECIAL`... */
  type: string;
  /** Area name, e.g. `Area A`. */
  area: string;
  /** FAA description (place and dates). */
  description?: string;
  /** Floor in feet, with `floorRef`. */
  floorFt?: number;
  /** `AGL`, `MSL` or `FL`. */
  floorRef?: string;
  /** Ceiling in feet, with `ceilingRef`. */
  ceilingFt?: number;
  /** `AGL`, `MSL` or `FL`. */
  ceilingRef?: string;
  /** Start (ms since epoch, UTC); undefined = already in effect. */
  effective?: number;
  /** End (ms since epoch, UTC); undefined = until further notice. */
  expires?: number;
  /** FAA detail page. */
  faaUrl?: string;
  /** Polygons: rings of [lon, lat], outer ring first. */
  polygons: number[][][][];
}

/** A feed build. */
export interface Tfrs {
  /** When the feed was built (ISO 8601 UTC). */
  generatedUtc?: string;
  /** Areas with an outline. */
  areas: TfrArea[];
}

// deno-lint-ignore no-explicit-any
type Json = any;

/** Parses the feed's GeoJSON (text or already-parsed object). */
export function parseTfrs(geojson: string | Json): Tfrs {
  const fc = typeof geojson === "string" ? JSON.parse(geojson) : geojson;
  const t = (s?: string | null) => (s ? Date.parse(s) : undefined);
  const areas: TfrArea[] = [];
  for (const f of fc.features ?? []) {
    const g = f.geometry;
    if (!g) continue;
    const p = f.properties ?? {};
    areas.push({
      notamId: p.notam_id,
      type: p.type ?? "",
      area: p.area ?? "",
      description: p.description ?? undefined,
      floorFt: p.floor_ft ?? undefined,
      floorRef: p.floor_ref ?? undefined,
      ceilingFt: p.ceiling_ft ?? undefined,
      ceilingRef: p.ceiling_ref ?? undefined,
      effective: t(p.effective_utc),
      expires: t(p.expires_utc),
      faaUrl: p.faa_url ?? undefined,
      polygons: g.type === "Polygon" ? [g.coordinates] : g.coordinates,
    });
  }
  return { generatedUtc: fc.generated_utc, areas };
}

/** Fetches and parses the latest feed build. */
export async function loadTfrs(url: string = FEED_URL, init?: RequestInit): Promise<Tfrs> {
  const r = await fetch(url, init);
  if (!r.ok) throw new Error(`faa-tfr: HTTP ${r.status} for ${url}`);
  return parseTfrs(await r.json());
}

function inRing(ring: number[][], x: number, y: number): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** Whether the point is inside the area's outline (holes excluded). */
export function contains(a: TfrArea, lat: number, lon: number): boolean {
  return a.polygons.some((rings) => rings.length > 0 && inRing(rings[0], lon, lat) && !rings.slice(1).some((h) => inRing(h, lon, lat)));
}

/** Whether the area is in effect at `time` (Date or ms since epoch). */
export function activeAt(a: TfrArea, time: Date | number = Date.now()): boolean {
  const t = typeof time === "number" ? time : time.getTime();
  return (a.effective === undefined || a.effective <= t) && (a.expires === undefined || t < a.expires);
}

/** A point query. Altitudes compare only in the area's own reference; otherwise the area counts. */
export interface Query {
  /** Latitude, degrees WGS-84. */
  lat: number;
  /** Longitude, degrees WGS-84. */
  lon: number;
  /** Height above ground, feet. */
  aglFt?: number;
  /** Altitude above mean sea level, feet. */
  mslFt?: number;
  /** Time to test (default now). Pass `null` for any time. */
  time?: Date | number | null;
}

/** Areas containing the point that are in effect and, where comparable, within altitude limits. */
export function query(tfrs: Tfrs, q: Query): TfrArea[] {
  const alt = (ref?: string) => (ref === "AGL" ? q.aglFt : ref === "MSL" || ref === "FL" ? q.mslFt : undefined);
  return tfrs.areas.filter((a) => {
    if (q.time !== null && !activeAt(a, q.time ?? Date.now())) return false;
    const c = alt(a.ceilingRef), f = alt(a.floorRef);
    if (a.ceilingFt !== undefined && c !== undefined && c > a.ceilingFt) return false;
    if (a.floorFt !== undefined && f !== undefined && f < a.floorFt) return false;
    return contains(a, q.lat, q.lon);
  });
}

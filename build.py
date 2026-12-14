#!/usr/bin/env python3
"""Build the FAA TFR feed: every current Temporary Flight Restriction as GeoJSON, JSON and CSV.

Standard library only. Usage:
    python build.py OUT_DIR [--previous PREVIOUS_tfr.json]

Sources (public FAA data):
  - the TFR list            https://tfr.faa.gov/tfrapi/exportTfrList
  - each TFR's XNOTAM XML   https://tfr.faa.gov/download/detail_<n>_<nnnn>.xml
  - the TFR WFS layer       used only for TFRs whose XML has no drawable area
"""
from __future__ import annotations

import concurrent.futures
import csv
import datetime as dt
import hashlib
import json
import math
import re
import sys
import time
import urllib.request
from pathlib import Path

LIST_URL = "https://tfr.faa.gov/tfrapi/exportTfrList"
DETAIL_URL = "https://tfr.faa.gov/download/detail_{}.xml"
PAGE_URL = "https://tfr.faa.gov/tfr3/?page=detail_{}"
WFS_URL = (
    "https://tfr.faa.gov/geoserver/TFR/ows?service=WFS&version=1.1.0&request=GetFeature"
    "&typeName=TFR:V_TFR_LOC&maxFeatures=1000&outputFormat=application/json"
)
UA = {"User-Agent": "faa-tfr-geojson (+https://github.com/Mattbusel/faa-tfr-geojson)"}
REPO = "https://github.com/Mattbusel/faa-tfr-geojson"
PREMIUM = {
    "what": "Live (minutes, not hours) TFR and FAA airspace checks for drone tracks, Remote ID spoofing detection, "
    "webhook alerts when a TFR is issued over your sites, and the full TFR history",
    "url": "https://uas.tensorust.com/?channel=faa-tfr-geojson&utm_source=faa-tfr-geojson",
}
NM_M = 1852.0
FT_M = 0.3048
VREF = {"HEI": "AGL", "ALT": "MSL", "STD": "FL", "W84": "MSL"}


def fetch(url: str, tries: int = 4) -> bytes:
    last: Exception | None = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=45) as r:
                return r.read()
        except Exception as e:  # network or HTTP error: retry with backoff
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"{url}: {last}")


def tags(xml: str, tag: str) -> list[str]:
    return re.findall(rf"<{tag}>([\s\S]*?)</{tag}>", xml)


def first(xml: str, tag: str) -> str | None:
    t = tags(xml, tag)
    return t[0].strip() if t else None


def num(s: str | None) -> float | None:
    try:
        v = float(s) if s is not None else None
    except ValueError:
        return None
    return v if v is not None and math.isfinite(v) else None


def coord(s: str | None) -> float | None:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([NSEW])", (s or "").strip())
    if not m:
        return None
    v = float(m.group(1))
    return -v if m.group(2) in "SW" else v


def circle(lat: float, lon: float, radius_m: float, n: int = 72) -> list[list[float]]:
    """Geodesic circle as a closed lon/lat ring (spherical earth)."""
    r = 6371008.8
    la, lo, d = math.radians(lat), math.radians(lon), radius_m / r
    ring = []
    for i in range(n):
        b = 2 * math.pi * i / n
        la2 = math.asin(math.sin(la) * math.cos(d) + math.cos(la) * math.sin(d) * math.cos(b))
        lo2 = lo + math.atan2(math.sin(b) * math.sin(d) * math.cos(la), math.cos(d) - math.sin(la) * math.sin(la2))
        ring.append([round(math.degrees(lo2), 6), round(math.degrees(la2), 6)])
    ring.append(ring[0])
    return ring


def close(ring: list[list[float]]) -> list[list[float]]:
    return ring if ring[0] == ring[-1] else ring + [ring[0]]


def iso_utc(s: str | None) -> str | None:
    if not s:
        return None
    s = s.strip()
    return s if s.endswith("Z") else s + "Z"


def parse_detail(xml: str) -> tuple[dict, list[dict]]:
    """Returns (notam-level fields, areas). Each area has its own geometry, limits and times."""
    notam = {
        "name": first(xml, "txtLocalName"),
        "city": first(xml, "txtNameCity"),
        "state_name": first(xml, "txtNameUSState"),
        "time_zone": first(xml, "codeTimeZone"),
        "issued_utc": iso_utc(first(xml, "dateIssued")),
        "far_part": first(xml, "codeType"),
        "text": (first(xml, "txtDescrModern") or first(xml, "txtDescrTraditional") or "")[:4000] or None,
    }
    areas = []
    groups = tags(xml, "TFRAreaGroup") or [xml]
    for gi, g in enumerate(groups):
        polys: list[list[list[list[float]]]] = []
        for merged in tags(g, "abdMergedArea"):
            ring = []
            for v in tags(merged, "Avx"):
                x, y = coord(first(v, "geoLong")), coord(first(v, "geoLat"))
                if x is not None and y is not None:
                    ring.append([x, y])
            if len(ring) >= 3:
                polys.append([close(ring)])
        if not polys:
            r = num(first(g, "valRadiusArc"))
            uom = first(g, "uomRadiusArc") or "NM"
            v = (tags(g, "Avx") or [None])[0]
            if r and v:
                lat, lon = coord(first(v, "geoLat")), coord(first(v, "geoLong"))
                m = r * NM_M if uom == "NM" else r * 1000 if uom == "KM" else r * FT_M if uom == "FT" else r
                if lat is not None and lon is not None:
                    polys.append([circle(lat, lon, m)])
        floor_unit, ceil_unit = first(g, "uomDistVerLower"), first(g, "uomDistVerUpper")
        floor, ceil = num(first(g, "valDistVerLower")), num(first(g, "valDistVerUpper"))
        if floor is not None and floor_unit == "FL":
            floor *= 100
        if ceil is not None and ceil_unit == "FL":
            ceil *= 100
        floor = int(floor) if floor is not None and floor == int(floor) else floor
        ceil = int(ceil) if ceil is not None and ceil == int(ceil) else ceil
        areas.append(
            {
                "area": first(g, "txtName") or f"Area {gi + 1}",
                "floor_ft": floor,
                "floor_ref": VREF.get(first(g, "codeDistVerLower") or "", first(g, "codeDistVerLower")),
                "ceiling_ft": ceil,
                "ceiling_ref": VREF.get(first(g, "codeDistVerUpper") or "", first(g, "codeDistVerUpper")),
                "effective_utc": iso_utc(first(g, "dateEffective") or first(xml, "dateEffective")),
                "expires_utc": iso_utc(first(g, "dateExpire") or first(xml, "dateExpire")),
                "polygons": polys,
            }
        )
    return notam, areas


def wfs_geometry() -> dict[str, list]:
    """NOTAM id -> list of polygons from the FAA WFS layer (fallback only)."""
    try:
        d = json.loads(fetch(WFS_URL))
    except Exception:
        return {}
    out: dict[str, list] = {}
    for f in d.get("features", []):
        key = str(f.get("properties", {}).get("NOTAM_KEY", "")).split("-")[0]
        g = f.get("geometry") or {}
        if g.get("type") == "Polygon":
            out.setdefault(key, []).append(g["coordinates"])
        elif g.get("type") == "MultiPolygon":
            out.setdefault(key, []).extend(g["coordinates"])
    return out


KML_STYLE = {"SECURITY": "7f0000ff", "VIP": "7f0000ff", "HAZARDS": "7f00a5ff", "SPACE OPERATIONS": "7fff00ff"}


def kml(features: list[dict], generated: str) -> str:
    """KML for Google Earth and ATAK/WinTAK/iTAK (add it as a network link to the stable URL)."""
    from xml.sax.saxutils import escape

    def ring(r):
        return " ".join(f"{x},{y},0" for x, y in r)

    marks = []
    for f in features:
        p, g = f["properties"], f["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        lims = f"{p.get('floor_ft') if p.get('floor_ft') is not None else '?'} ft {p.get('floor_ref') or ''} to " \
               f"{p.get('ceiling_ft') if p.get('ceiling_ft') is not None else '?'} ft {p.get('ceiling_ref') or ''}"
        desc = f"{p.get('description') or ''}\n{p.get('area')}: {lims}\nEffective {p.get('effective_utc') or 'n/a'}, " \
               f"expires {p.get('expires_utc') or 'n/a'} (UTC)\n{p.get('faa_url')}"
        geo = "".join(
            "<Polygon><outerBoundaryIs><LinearRing><coordinates>" + ring(poly[0]) + "</coordinates></LinearRing></outerBoundaryIs>"
            + "".join("<innerBoundaryIs><LinearRing><coordinates>" + ring(h) + "</coordinates></LinearRing></innerBoundaryIs>" for h in poly[1:])
            + "</Polygon>"
            for poly in polys
        )
        style = "#" + ("active" if p.get("active_now") else "later") + "_" + str(p.get("type") or "OTHER").replace(" ", "_")
        marks.append(
            f"<Placemark><name>{escape('TFR ' + p['notam_id'] + ' ' + str(p.get('type') or ''))}</name>"
            f"<description>{escape(desc)}</description><styleUrl>{style}</styleUrl>"
            f"<MultiGeometry>{geo}</MultiGeometry></Placemark>"
        )
    styles = []
    for t in ["SECURITY", "VIP", "HAZARDS", "SPACE OPERATIONS", "SPECIAL", "OTHER"]:
        c = KML_STYLE.get(t, "7f00ffff")
        for state, fill in (("active", "1"), ("later", "0")):
            styles.append(
                f'<Style id="{state}_{t.replace(" ", "_")}"><LineStyle><color>{"ff" + c[2:]}</color><width>2</width></LineStyle>'
                f'<PolyStyle><color>{c}</color><fill>{fill}</fill></PolyStyle></Style>'
            )
    return (
        '<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        f"<name>FAA TFRs {escape(generated)}</name><description>faa-tfr-geojson, {escape(REPO)}. Not for navigation.</description>"
        + "".join(styles) + "".join(marks) + "</Document></kml>"
    )


def active(now: dt.datetime, eff: str | None, exp: str | None) -> bool:
    def p(s):
        try:
            return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None

    e, x = p(eff) if eff else None, p(exp) if exp else None
    return (e is None or e <= now) and (x is None or now < x)


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    out = Path(argv[0])
    out.mkdir(parents=True, exist_ok=True)
    previous = None
    if "--previous" in argv:
        p = Path(argv[argv.index("--previous") + 1])
        if p.exists():
            try:
                previous = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                previous = None

    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    listing = json.loads(fetch(LIST_URL))
    if not isinstance(listing, list) or not listing:
        print("TFR list empty or malformed; refusing to publish", file=sys.stderr)
        return 1
    wfs = wfs_geometry()

    def one(item: dict) -> dict:
        nid = str(item.get("notam_id", "")).strip()
        rec = {
            "notam_id": nid,
            "type": item.get("type"),
            "facility": item.get("facility"),
            "state": item.get("state"),
            "description": item.get("description"),
            "created": item.get("creation_date"),
            "faa_url": PAGE_URL.format(nid.replace("/", "_")),
        }
        try:
            notam, areas = parse_detail(fetch(DETAIL_URL.format(nid.replace("/", "_"))).decode("utf-8", "replace"))
            rec.update(notam)
            rec["detail_ok"] = True
        except Exception:
            areas, rec["detail_ok"] = [], False
        if not any(a["polygons"] for a in areas) and wfs.get(nid):
            base = areas[0] if areas else {"area": "Area 1", "floor_ft": None, "floor_ref": None, "ceiling_ft": None,
                                           "ceiling_ref": None, "effective_utc": None, "expires_utc": None}
            areas = [dict(base, polygons=wfs[nid], geometry_source="faa-wfs")]
        rec["areas"] = areas
        return rec

    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        records = list(ex.map(one, listing))
    records.sort(key=lambda r: r["notam_id"])

    features, rows = [], []
    for r in records:
        for i, a in enumerate(r["areas"]):
            props = {k: v for k, v in r.items() if k not in ("areas", "text")}
            props.update({k: v for k, v in a.items() if k != "polygons"})
            props["id"] = f"{r['notam_id']}#{i}"
            props["active_now"] = active(now, a.get("effective_utc"), a.get("expires_utc"))
            props["surface_floor"] = (a.get("floor_ft") or 0) == 0
            if a["polygons"]:
                geom = (
                    {"type": "Polygon", "coordinates": a["polygons"][0]}
                    if len(a["polygons"]) == 1
                    else {"type": "MultiPolygon", "coordinates": a["polygons"]}
                )
                features.append({"type": "Feature", "id": props["id"], "properties": props, "geometry": geom})
            rows.append(props)

    gj = {"type": "FeatureCollection", "generated_utc": now.isoformat().replace("+00:00", "Z"), "features": features}
    full = {
        "generated_utc": gj["generated_utc"],
        "count": len(records),
        "tfrs": [dict(r, areas=[{k: v for k, v in a.items()} for a in r["areas"]]) for r in records],
    }
    (out / "tfr.geojson").write_text(json.dumps(gj, separators=(",", ":")), encoding="utf-8")
    (out / "tfr.json").write_text(json.dumps(full, separators=(",", ":")), encoding="utf-8")
    cols = ["id", "notam_id", "type", "facility", "state", "description", "area", "floor_ft", "floor_ref",
            "ceiling_ft", "ceiling_ref", "effective_utc", "expires_utc", "active_now", "surface_floor", "faa_url"]
    with open(out / "tfr.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    (out / "tfr.kml").write_text(kml(features, gj["generated_utc"]), encoding="utf-8")

    # Changes against the previous build.
    prev = {t["notam_id"]: t for t in (previous or {}).get("tfrs", [])}
    cur = {t["notam_id"]: t for t in records}
    strip = lambda t: json.dumps({k: v for k, v in t.items() if k not in ("detail_ok",)}, sort_keys=True)
    changes = {
        "generated_utc": gj["generated_utc"],
        "previous_generated_utc": (previous or {}).get("generated_utc"),
        "added": [{"notam_id": k, "type": cur[k]["type"], "description": cur[k]["description"]} for k in sorted(set(cur) - set(prev))],
        "removed": [{"notam_id": k, "type": prev[k].get("type"), "description": prev[k].get("description")} for k in sorted(set(prev) - set(cur))],
        "modified": [k for k in sorted(set(cur) & set(prev)) if strip(cur[k]) != strip(prev[k])],
    } if previous else {"generated_utc": gj["generated_utc"], "previous_generated_utc": None, "added": [], "removed": [], "modified": []}
    (out / "changes.json").write_text(json.dumps(changes, indent=1), encoding="utf-8")

    no_geom = [r["notam_id"] for r in records if not any(a["polygons"] for a in r["areas"])]
    manifest = {
        "name": "faa-tfr-geojson",
        "generated_utc": gj["generated_utc"],
        # Freshness contract: rebuilt hourly; a watchdog re-runs the build if no run succeeded in 70 minutes.
        # Treat the feed as stale once the clock passes stale_after_utc.
        "refresh_interval_minutes": 60,
        "stale_after_utc": (now + dt.timedelta(minutes=120)).isoformat().replace("+00:00", "Z"),
        "tfrs": len(records),
        "areas_with_geometry": len(features),
        "tfrs_without_geometry": no_geom,
        "active_now": sum(1 for f in features if f["properties"]["active_now"]),
        "by_type": {t: sum(1 for r in records if r["type"] == t) for t in sorted({str(r["type"]) for r in records})},
        "files": {},
        "source": "FAA tfr.faa.gov (public data, 49 U.S.C.; not an official FAA product)",
        "license": "CC BY 4.0 for the compilation; FAA source data is public domain",
        "repository": REPO,
        "latest": REPO + "/releases/latest/download/",
        "premium": PREMIUM,
        "disclaimer": "Not for navigation. Always get an official briefing (1800wxbrief.com) before flight.",
    }
    for name in ("tfr.geojson", "tfr.json", "tfr.csv", "tfr.kml", "changes.json"):
        b = (out / name).read_bytes()
        manifest["files"][name] = {"bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")

    # Sanity gate: a build that lost most geometry is not published.
    if len(features) == 0 or len(no_geom) > max(5, len(records) // 2):
        print(f"geometry missing for {len(no_geom)} of {len(records)} TFRs; refusing to publish", file=sys.stderr)
        return 1
    print(json.dumps({k: manifest[k] for k in ("tfrs", "areas_with_geometry", "active_now", "by_type")}))
    print(f"changes: +{len(changes['added'])} -{len(changes['removed'])} ~{len(changes['modified'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

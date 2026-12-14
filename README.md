# faa-tfr-geojson: every current FAA TFR as GeoJSON, at one stable URL

Every Temporary Flight Restriction on [tfr.faa.gov](https://tfr.faa.gov), rebuilt every hour into GeoJSON, KML, JSON and CSV, with each area's polygon (circles drawn out), floor and ceiling with their reference (AGL, MSL, FL), effective and expiry times in UTC, and what changed since the build before. No API key, no scraper to run yourself.

```
https://github.com/Mattbusel/faa-tfr-geojson/releases/latest/download/tfr.geojson
```

| file | what is in it |
|---|---|
| `tfr.geojson` | One feature per TFR area: `notam_id`, `type` (SECURITY, VIP, HAZARDS, SPACE OPERATIONS, SPECIAL...), `area`, `floor_ft`/`floor_ref`, `ceiling_ft`/`ceiling_ref`, `effective_utc`, `expires_utc`, `active_now`, `surface_floor`, `faa_url` |
| `tfr.json` | Every TFR with all its areas, the FAA part (91.141, 99.7, 91.137...), issue time and the NOTAM text, including text-only TFRs that have no drawable area |
| `tfr.csv` | One row per area, the same fields as the GeoJSON without geometry |
| `tfr.kml` | The same areas for Google Earth and ATAK/WinTAK/iTAK: add the stable URL as a KML network link and it refreshes itself; active TFRs are filled, upcoming ones outlined |
| `changes.json` | TFRs added, removed and modified since the previous build |
| `manifest.json` | Counts by type, TFRs without geometry, sha256 of every file |

Why it exists: the FAA publishes TFRs as one XML document per NOTAM; its map layer has no altitudes or times and leaves out about a quarter of the list (on Dec 14 2026, 15 of 57, mostly TFRs defined only in text, which this feed keeps with their NOTAM text). Dozens of projects (EFBs, TAK plugins, paraglider and drone apps, ADS-B maps) each run their own scraper against it. This is one maintained build anyone can read.

## Use it

curl:

```sh
curl -sL https://github.com/Mattbusel/faa-tfr-geojson/releases/latest/download/tfr.geojson -o tfr.geojson
```

Python (standard library):

```python
import json, urllib.request
url = "https://github.com/Mattbusel/faa-tfr-geojson/releases/latest/download/tfr.geojson"
tfrs = json.load(urllib.request.urlopen(url))
active = [f["properties"] for f in tfrs["features"] if f["properties"]["active_now"]]
print(len(active), "active TFR areas")
```

JavaScript in the browser / MapLibre / Leaflet (release downloads send no CORS headers, so browsers read the copy on the `data` branch, which is replaced on every build):

```js
const url = "https://raw.githubusercontent.com/Mattbusel/faa-tfr-geojson/data/tfr.geojson";
const tfrs = await (await fetch(url)).json();
map.addSource("tfr", { type: "geojson", data: tfrs });
map.addLayer({ id: "tfr", type: "fill", source: "tfr", paint: { "fill-color": "#d33", "fill-opacity": 0.25 } });
```

JavaScript/TypeScript (browser, Deno, Node, Bun): [`@tensorust/faa-tfr`](https://jsr.io/@tensorust/faa-tfr) on JSR. Python: `pip install remoteid`, then `remoteid.faa.active_tfrs(lat, lon)`.

Rust: the [`faa-tfr`](https://crates.io/crates/faa-tfr) crate parses this file and answers "is this point inside an active TFR at this altitude and time?".

GitHub Actions (fail a flight-plan check when a waypoint is inside an active TFR): download the file in a step and test your points against `active_now` features with any point-in-polygon library.

Pin a day: every build is attached to that day's `data-YYYY-MM-DD` release, so `releases/download/data-2026-12-14/tfr.geojson` stays fixed.

## Live, checked against your flights

This feed is an hourly snapshot. [UAS Pro](https://uas.tensorust.com/?channel=faa-tfr-geojson&utm_source=faa-tfr-geojson) checks drone tracks against TFRs and the rest of FAA airspace (controlled airspace, LAANC ceilings, special use, national defense areas, stadiums) as they are now, detects spoofed Remote ID, keeps every TFR's history and pushes a webhook when a TFR is issued over your sites.

## Not for navigation

This is a convenience copy of public FAA data, not an official FAA product. Get an official briefing (1800wxbrief.com) before every flight. Text-only TFRs (for example national defense airspace described in words) are in `tfr.json` with no geometry; `manifest.json` lists them.

## Licence

Code: MIT. Compiled data: CC BY 4.0 (attribute "faa-tfr-geojson"). The FAA source data is public domain.

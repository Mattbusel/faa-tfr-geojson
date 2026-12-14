# @tensorust/faa-tfr

Is this point inside an FAA Temporary Flight Restriction right now, at this altitude? Reads the [faa-tfr-geojson](https://github.com/Mattbusel/faa-tfr-geojson) feed (every current TFR from tfr.faa.gov, rebuilt hourly, with outlines, floors, ceilings and UTC times). Browsers, Deno, Node 18+ and Bun; no dependencies.

```ts
import { loadTfrs, query } from "jsr:@tensorust/faa-tfr"; // npx jsr add @tensorust/faa-tfr
const tfrs = await loadTfrs();
const hits = query(tfrs, { lat: 38.8977, lon: -77.0365, aglFt: 200 }); // now
```

`query` filters by time (default now; `time: null` for any), outline, and altitude where your query and the area use the same reference (AGL or MSL); anything not comparable counts as inside.

Not for navigation. Live checks of whole drone tracks against TFRs and the rest of FAA airspace, with alerts when a TFR is issued over your sites: [UAS Pro](https://uas.tensorust.com/?channel=faa-tfr-jsr&utm_source=faa-tfr-jsr). Rust: the [`faa-tfr`](https://crates.io/crates/faa-tfr) crate.

# Midtown East v2 network import

Rebuild of `scenarios/midtown_east/`, with a wider bounding box specifically so Madison
Avenue and 3rd Avenue have real interior length instead of being the box's own edges —
see `docs/NEEDS_YOUR_INPUT.md` for the full diagnosis of why the original box
(`Madison Ave to 3rd Ave` as the literal west/east boundary) starved those two avenues
of demand regardless of rate tuning. `scenarios/midtown_east_v2/` is a separate scenario
directory, built and validated independently of `scenarios/midtown_east/`, which stays
untouched and in use by existing trained models/recordings until this one is promoted.

## Source: Geofabrik extract + local crop, not a live Overpass query

The original network was fetched directly via `osmGet.py`'s live Overpass API query.
That approach failed repeatedly for this wider box: `osmGet.py`'s default server list
(`hpi,oapi,pcoffee`) starts with a mirror (`osm.hpi.de`) that hung indefinitely on this
query with no client-side timeout anywhere in the script, and a second mirror
(`overpass.private.coffee`) did the same — both confirmed by testing each server
directly with curl. The default `overpass-api.de` at least failed cleanly (clean 504
after ~50s, consistent with the public proxy's own timeout being much shorter than the
240s budget embedded in the query), but even that eventually started refusing
connections outright (SSL handshake failures) after enough repeated attempts, almost
certainly rate-limiting from this IP.

Switched to downloading a complete regional extract from Geofabrik
(`north-america/us-northeast-latest.osm.pbf`, ~1.8GB — Geofabrik doesn't break New York
out as its own state extract, only grouped with the rest of the US Northeast) and
cropping it locally with `osmium extract -s complete_ways` (via `osmium-tool`, installed
with `brew install osmium-tool`). This is a one-time ~1.8GB download; every crop after
that is local and took 8 seconds, with no query reliability, rate-limiting, or timeout
concerns at all. The raw `.pbf` lives in `scenarios/midtown_east_v2/network/geofabrik/`,
gitignored (too large and not needed in version control — only the cropped
`midtown_east_v2_bbox.osm.xml`, ~5MB, is committed, same as the original scenario).

Fetch bbox: `-73.9742,40.7547,-73.9684,40.7638` (west/east widened ~110m past Madison and
3rd Avenue respectively versus the original's `-73.9729,40.7547,-73.9697,40.7638`; north/
south unchanged — 50th-57th Street scope wasn't the problem, so it wasn't widened).

## Result: measured directly, not assumed

Before (old network): Park Avenue 711m / Madison Avenue 133m / Lexington Avenue 396m /
3rd Avenue 128m of total edge length in the extract.
After (this network): Park Avenue 1297m / Madison Avenue 314m (2.4x) / Lexington Avenue
710m (1.8x) / 3rd Avenue 470m (3.7x). Park Avenue is still the longest (it's a genuinely
major through-avenue), but the ratio to the others dropped from ~5.3:1 to ~4.1:1, and
every avenue now has several hundred meters of real length rather than two of them being
barely more than a single block.

Side effects of the wider box, both neutral-to-positive: the network now has 124 edges
and 30 signalized intersections (verified directly via `sumolib`, up from 61 edges and 13
intersections on the old network — this is a meaningfully bigger network, not just a
wider one), and captures 2 more cross streets than intended (East 49th and East 58th,
pulled in at the wider box's diagonal corners) alongside the original 50th-57th.

## netconvert flags

Same flag set as `scenarios/midtown_east/network/build_network.sh` (see
`docs/network_import.md` for the per-flag rationale, unchanged) with one updated
`--keep-edges.in-geo-boundary` crop matching the wider fetch box, same ~small inward pad
for clipping safety.

## Manual join

One manual join applied (`manual_joins.nod.xml`), same methodology as the original: ran
netconvert once without it, got 6 "error"-severity dead-ends from `scenarios.validation`,
checked each one's nearest-other-junction distance directly via sumolib. Five sat
41-81m from their nearest neighbor (consistent with the original's own 77-95m
"real gap, not safe to auto-merge" cases) and were left alone. One sat 19.8m away — within
the same safe-to-join range as the original's one fixed case (28.9m) — so the two
clusters' full raw OSM node membership (recovered via `netconvert
--junctions.join-output`, since a joined cluster's own ID only lists its first few
member nodes) were explicitly joined. Re-running netconvert with that join dropped the
error count from 6 to 5, matching the original network's final accepted error count
almost exactly.

## Known remaining gaps

5 "error"-severity dead-ends remain, each 41-81m from its nearest other junction —
individually checked and judged too far to safely auto-merge (the original's own
blanket-threshold experiment showed that merging anything not confirmed close enough
silently fuses unrelated real structure elsewhere). Consistent with the original
network's own conclusion: most likely real OSM data gaps or legitimate dead-ends in this
extract, not import bugs. Not independently re-investigated street-by-street this time
given the strong resemblance to the original's own accepted result at a comparable
count; worth a closer look only if a specific one turns out to matter for routing later.

## Update: promoted to replace `midtown_east`

Demand generation (edge classification, route files, actuated programs, scenario.yaml)
is done — see `scenarios/comprehensive_demand.py` and `docs/NEEDS_YOUR_INPUT.md` item 18.
This scenario has since been promoted: it now lives at `scenarios/midtown_east/` (this
doc's filename is the only thing still saying "v2"), and the original network this doc
describes building is archived at `scenarios/midtown_east_legacy/`.

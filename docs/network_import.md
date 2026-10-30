# Midtown East network import (legacy — superseded by v2)

**This network has been archived.** It's the one built by the process below, but it now
lives at `scenarios/midtown_east_legacy/`, not `scenarios/midtown_east/` — that name was
promoted to the wider network built in `docs/network_import_v2.md` (fixes the Madison/3rd
Ave demand starvation this network has, documented below). Kept for comparison; not used
by current training or the dashboard.

Source: OpenStreetMap, fetched via `osmGet.py` for the bounding box covering Madison Ave to 3rd Ave, 50th St to 57th St (padded ~0.001° for safe `netconvert` clipping). Built with `scenarios/midtown_east_legacy/network/build_network.sh`.

## Why each netconvert flag is there

- `--type-files osmNetconvert.typ.xml` + `--remove-edges.by-vclass pedestrian,rail,bicycle,ship`: the default typemap imports pedestrian paths and rail (this area has Metro-North tracks near Grand Central) alongside roads. Vehicles-only is explicit scope (PROJECT_SPEC.md section 3), so non-vehicle edges are stripped after import rather than relying on the typemap alone to exclude them.
- `--keep-edges.in-geo-boundary`: crops to the 4 target avenues (Madison, Park, Lexington, 3rd) × target cross streets (50th–57th). The corners were derived from shared OSM nodes between the boundary avenue/street pairs (not geocoded — an initial geocoded estimate was off by ~50-70m).
- `--keep-edges.components 1`: keeps only the largest connected component, dropping any disconnected fragments (e.g. the rail sub-network, before vclass filtering caught it explicitly).
- `--junctions.join` / `--junctions.join-dist 15`: SUMO's standard OSM-import junction consolidation (merges node clusters belonging to the same real intersection that OSM represents with multiple nodes, e.g. for turn lanes).
- `--junctions.join-same 20`: merges junctions with similar coordinates **even without an existing edge between them** — `--junctions.join-dist` alone doesn't catch this. Needed for a few real intersections that OSM represented as two disconnected node clusters ~15-20m apart.
- `manual_joins.nod.xml`: one explicit forced join for a Park Avenue intersection pair (28.9m apart, mutually nearest, same street) that `--junctions.join-same 20` didn't catch at its threshold. Confirmed via nearest-neighbor analysis before merging, since the same technique applied carelessly (tried a blanket `--junctions.join-same 25`) silently over-merged unrelated structure elsewhere and was discarded.

## Known remaining gaps

`scenarios.validation` reports 5 "error"-severity dead-ends on this network (down from 23 found when the import was first run unfiltered). Each sits 77-95m from its nearest other junction — too far to safely auto-merge without risking fusing two genuinely different real intersections. These were individually investigated (nearest-neighbor distance + cross-referenced against the raw OSM way data) and are most likely either real OSM data gaps in this area or legitimate vehicle-access dead-ends, not import bugs:

- East 51st Street (near Madison/Park) — no competing road found within 60m in the raw data; plausibly a real vehicle dead-end.
- East 52nd, 53rd, 56th Streets and Lexington Avenue — each has a real nearby junction 77-95m away, but no evidence of a small unsnapped-node gap the way the fixed cases had.

9 further "warning"-severity dead-ends are expected: they sit at the edge of this deliberately-cropped study area (a street continuing toward 49th/58th/59th, outside scope), which is normal for any bounded sub-network, not an error.

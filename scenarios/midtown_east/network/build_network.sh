#!/usr/bin/env bash
# Rebuilds net.net.xml from midtown_east_v2_bbox.osm.xml. Run from this directory.
# Source OSM data: a Geofabrik regional extract (north-america/us-northeast-latest.osm.pbf),
# downloaded once into ./geofabrik/ (gitignored, ~1.8GB) and cropped locally with:
#   osmium extract -b -73.9742,40.7547,-73.9684,40.7638 \
#     geofabrik/us-northeast-latest.osm.pbf -o midtown_east_v2_bbox.osm.xml -s complete_ways
# See docs/network_import_v2.md for why this replaced a live osmGet.py/Overpass query.
set -euo pipefail

: "${SUMO_BIN:?Set SUMO_BIN (see .env.example)}"
: "${SUMO_HOME:?Set SUMO_HOME (see .env.example)}"

"$SUMO_BIN/netconvert" \
  --osm-files midtown_east_v2_bbox.osm.xml \
  --node-files manual_joins.nod.xml \
  --output-file net.net.xml \
  --type-files "$SUMO_HOME/data/typemap/osmNetconvert.typ.xml" \
  --output.street-names \
  --geometry.remove \
  --roundabouts.guess \
  --junctions.join \
  --junctions.join-dist 15 \
  --junctions.join-same 20 \
  --tls.guess-signals --tls.discard-simple --tls.join \
  --remove-edges.by-vclass pedestrian,rail,bicycle,ship \
  --keep-edges.components 1 \
  --remove-edges.isolated \
  --keep-edges.in-geo-boundary -73.9742,40.7555333,-73.9684,40.7625945

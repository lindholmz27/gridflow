#!/usr/bin/env bash
# Rebuilds net.net.xml from midtown_east_bbox.osm.xml. Run from this directory.
# Source OSM data fetched via: python3 "$SUMO_HOME/tools/osmGet.py" \
#   --bbox=-73.9729,40.7547,-73.9697,40.7638 --prefix=midtown_east --output-dir=.
# See docs/network_import.md for why each flag is here and what's still unresolved.
set -euo pipefail

: "${SUMO_BIN:?Set SUMO_BIN (see .env.example)}"
: "${SUMO_HOME:?Set SUMO_HOME (see .env.example)}"

"$SUMO_BIN/netconvert" \
  --osm-files midtown_east_bbox.osm.xml \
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
  --keep-edges.in-geo-boundary -73.9726653,40.7555333,-73.9704763,40.7625945

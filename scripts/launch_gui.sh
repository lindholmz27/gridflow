#!/usr/bin/env bash
SUMOCFG="/Users/zach/Desktop/Granite State Software/Portfolio/GridFlow/scenarios/midtown_east/am_rush_preview.sumocfg"
open --env DISPLAY=:0 --env FONTCONFIG_FILE=/opt/X11/etc/X11/fontconfig/fonts.conf \
  -a "/Applications/SUMO sumo-gui.app" --args -c "$SUMOCFG"

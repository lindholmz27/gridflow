#!/usr/bin/env bash
NET="/Users/zach/Desktop/Granite State Software/Portfolio/GridFlow/scenarios/midtown_east/network/net.net.xml"
open --env DISPLAY=:0 --env FONTCONFIG_FILE=/opt/X11/etc/X11/fontconfig/fonts.conf \
  -a "/Applications/SUMO netedit.app" --args "$NET"

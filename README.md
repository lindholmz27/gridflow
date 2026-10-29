# GridFlow

ML traffic signal optimization, starting with one real NYC scenario (Midtown East). See `PROJECT_SPEC.md` for the full spec — architecture, controllers, milestones, licensing.

## Setup (macOS, Apple Silicon)

1. Install [uv](https://docs.astral.sh/uv/).
2. Install SUMO from the official macOS installer: https://sumo.dlr.de/docs/Downloads.html (XQuartz first if you want `sumo-gui`/`netedit`: `brew install --cask xquartz` or the official XQuartz `.pkg`). Note: `sumo-gui`/`netedit`'s FOX/X11 GUI toolkit has proven unreliable on at least one dev machine in this project (crashes shortly after opening a display connection) — `scripts/plot_snapshot.py` is a working GUI-free alternative for visual sanity checks.
3. `cp .env.example .env` and fill in `SUMO_HOME` / `SUMO_BIN` to match your installed SUMO version (find it with `pkgutil --pkg-info org.eclipse.sumo.framework`).
4. `uv sync`
5. Verify: `uv run python scripts/check_setup.py` — should print `OK: trivial SUMO simulation ran via TraCI...`

## Building the Midtown East scenario

```
uv run python -m scenarios.midtown_east.classify_edges --network scenarios/midtown_east/network/net.net.xml --out scenarios/midtown_east/edge_groups.yaml
uv run python -m scenarios.midtown_east.build_scenario
```

See `docs/network_import.md` for how the network itself was built from OpenStreetMap (`scenarios/midtown_east/network/build_network.sh`), and `scripts/plot_snapshot.py` for a quick visual check of generated traffic.

## Status

M0 (setup) and M1 (Midtown East scenario: network, demand profiles, scenario config) complete. M2 (fixed-time baseline controller + benchmark harness) built; results/charts output not yet wired up. See `PROJECT_SPEC.md` section 9 for the full milestone list.

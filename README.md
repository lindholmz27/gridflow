# GridFlow

ML traffic signal optimization for one real NYC corridor (Midtown East, Manhattan). A PPO
reinforcement-learning agent, trained in a SUMO traffic simulation, is benchmarked against two
classical signal-control methods. See `PROJECT_SPEC.md` for the full spec.

| Recorded replay | Live training |
|---|---|
| ![Recorded replay of Midtown East traffic](docs/screenshots/dashboard_replay.jpg) | ![Live PPO training session with reward and waiting-time charts](docs/screenshots/live_training_charts.jpg) |

Left: replaying a recorded benchmark run through the 3D dashboard. Right: watching a PPO policy
train live against a real running SUMO simulation, with reward and waiting-time charts updating
in real time — built for consulting demos, not just offline analysis.

## The headline result

**SUMO's built-in actuated controller — a simple, non-ML, decades-old adaptive method — beats
the trained RL agent on every metric, on both demand profiles tried, by a wide margin.**

| Profile | Controller | Avg. travel time | vs. actuated |
|---|---|---|---|
| am_rush | fixed-time | 196.1s | 36.5% worse |
| am_rush | **actuated** | **124.5s** | — |
| am_rush | RL (PPO, masked actions) | 692.7s | 82.0% worse |
| off_peak | fixed-time | 195.3s | 34.7% worse |
| off_peak | **actuated** | **127.6s** | — |
| off_peak | RL (PPO) | 335.0s | 61.9% worse |

That's not the result anyone sets out to get, and it's reported exactly as measured, per this
project's own working agreement: *"report honestly where ML helps and where it doesn't."*
**`docs/results_writeup.md` is the full write-up** — why actuated is a genuinely hard baseline, what
was tried to close the gap (more training, curriculum learning), the honest result of each
attempt, and a real finding that flipped between two versions of the network: curriculum
learning showed no benefit on a smaller network, then clearly helped once the network was
rebuilt bigger and harder. Full numbers behind every claim: `docs/results/`.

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

See `docs/network_import_v2.md` for how the active network itself was built from OpenStreetMap (`scenarios/midtown_east/network/build_network.sh`; `docs/network_import.md` covers the original, narrower network, now archived at `scenarios/midtown_east_legacy/`), and `scripts/plot_snapshot.py` for a quick visual check of generated traffic.

## Architecture

```
scenarios/      # each scenario = config + SUMO network + demand definitions
controllers/    # fixed-time, actuated, and RL controllers share one interface
benchmark/      # runs any controller on any scenario, collects metrics
training/       # RL training scripts and saved models
recordings/     # replay files produced by benchmark runs
dashboard/      # backend + 3D frontend
docs/           # design notes and results write-ups
```

One PPO policy (Stable-Baselines3) is shared across all 30 signalized intersections via a
custom `VecEnv`, every intersection a sub-environment slot stepping one shared SUMO simulation
in lockstep. A `SafetyGate` enforces minimum/maximum green and yellow/all-red clearance on
every controller, RL included — the policy can only propose a phase, never force an unsafe
one. Full design rationale, including the reward, observation/action space, and the
curriculum-learning mechanism: `docs/rl_design.md`.

## Status

M0–M6 complete (setup, scenario, fixed-time + actuated baselines with benchmark harness, RL
training pipeline, replay recording, dashboard backend + frontend). M7 (portfolio polish):
this README and `docs/results_writeup.md`. See `PROJECT_SPEC.md` section 9 for the full
milestone list and `docs/results/` for every real benchmark comparison run.

**Read `docs/NEEDS_YOUR_INPUT.md`** for the complete, chronological decision log — every
judgment call, bug found and fixed, and open question, in the order they happened.

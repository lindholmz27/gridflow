# Project Spec: ML Traffic Signal Optimization (NYC first)

This document is the source of truth for scaffolding and building this project. Read it fully before writing code.

## 1. Purpose

Build a framework that simulates urban traffic and uses machine learning to optimize traffic signal timing. Compare ML controllers against conventional timing, and present the results in a 3D web demo.

- **Short term:** a portfolio piece.
- **Long term:** a tool for consulting with cities on making traffic run smoother. Design decisions should keep that path open: credible metrics, reproducible results, commercial-friendly licensing.

## 2. Working agreement (for Claude Code)

- **The owner wants high-level understanding, not fundamentals.** Use established tools rather than building from scratch. When introducing an important concept (e.g. a reward function, an observation design, an RL algorithm choice), explain *what it is and why it was chosen* in a short note. No basics tutorials.
- **Do not make assumptions.** If something in this spec is ambiguous or a meaningful design choice isn't covered, stop and ask before proceeding.
- **Build in milestones** (section 9). Each milestone should end in something that runs and can be demonstrated.
- **Keep dependencies commercial-friendly** (section 10). Flag any new dependency's license before adding it.

## 3. Scope

### Version 1
- One real NYC scenario: **Midtown East, Madison Ave to 3rd Ave, 50th St to 57th St** (avoids Broadway's diagonal).
- **Vehicles only.** No pedestrians yet.
- Synthetic traffic demand with realistic patterns (e.g. AM rush, off-peak).
- Controllers: fixed-time baseline, one classic adaptive method, and reinforcement learning.
- Benchmark harness producing comparable metrics and charts.
- Web dashboard with a 3D replay view comparing controllers side by side.

### Later phases (design for, don't build yet)
- **More environments:** other intersection shapes (T-junctions, multi-leg), other scales (single intersection up to large grids), other traffic conditions (rush hour, events, incidents, lane closures), other neighborhoods and cities.
- **Pedestrians:** crosswalk demand, leading pedestrian intervals.
- **Calibration:** fit demand to real NYC DOT traffic count data, so results are credible to city clients.
- **Coordination:** multi-agent RL where neighboring intersections cooperate.

## 4. Platform

- macOS on Apple Silicon (M4).
- Python 3.11+, managed with a virtual environment (propose a tool, e.g. `uv`, and confirm with the owner).
- SUMO installed via Homebrew. Follow the current official SUMO macOS install instructions, and document any extra steps (e.g. the GUI's requirements).
- Training is expected to be mostly CPU-bound at this scale. PyTorch's Apple Silicon (MPS) backend is available if useful, but don't assume it's faster for these workloads; measure first.

## 5. Tech stack (proposed)

| Layer | Choice | Notes |
|---|---|---|
| Simulator | SUMO, via TraCI or libsumo | Use unmodified (licensing) |
| Map import | OpenStreetMap + SUMO `netconvert` | Attribution required (ODbL) |
| RL environment | Gymnasium API; evaluate `sumo-rl` as a base | Confirm license and fit before adopting |
| RL algorithms | Stable-Baselines3 (PyTorch) | |
| Data / analysis | pandas, numpy, matplotlib or plotly | |
| Config | YAML scenario and experiment files | |
| Dashboard backend | FastAPI (proposed) | Serves replay files and metrics |
| Dashboard frontend | Three.js (proposed), with Vite | Confirm framework choice with owner |

## 6. Architecture

Three pluggable parts, so new scenarios and controllers can be added without changing core code.

```
scenarios/      # each scenario = config + SUMO network + demand definitions
controllers/    # all controllers implement one shared interface
benchmark/      # runs any controller on any scenario, collects metrics
training/       # RL training scripts and saved models
recordings/     # replay files produced by benchmark runs
dashboard/      # backend + 3D frontend
docs/           # concept notes, results write-ups
```

### Scenario
A scenario is defined by a config file that points to:
- The SUMO network (roads, lanes, one-way rules, signalized intersections).
- One or more **demand profiles** (e.g. `am_rush`, `off_peak`).
- Simulation settings (duration, warm-up period, step length).

Adding a new scenario should mean adding files, not code.

### Controller interface
Every controller (fixed-time, adaptive, RL) exposes the same interface, roughly: given the current state of its intersection(s), return the signal decision. The benchmark harness should not need to know which kind of controller it is running.

### Safety constraints (all controllers)
Enforce realistic signal rules regardless of controller: minimum green time, yellow time, all-red clearance, and maximum green time. An ML agent must never be able to produce unsafe or unrealistic signal sequences.

## 7. Controllers

1. **Fixed-time baseline.** Fixed cycle plans, similar to how many NYC signals operate. Ideally a sensible hand-tuned plan, not a strawman.
2. **Classic adaptive.** A well-known non-ML method (e.g. SUMO's built-in actuated control, or max-pressure). Propose which and why.
3. **Reinforcement learning.** Start with one agent per intersection sharing a policy. Propose and explain:
   - **Observation:** e.g. queue lengths per lane, current phase, time in phase.
   - **Action:** e.g. choose the next phase, or keep/switch.
   - **Reward:** e.g. reduction in waiting time, or pressure.
   - **Algorithm:** e.g. PPO or DQN.

The project should report honestly where ML helps and where it doesn't. If tuned fixed timing matches RL in some scenario, that is a valid and useful result.

## 8. Evaluation

- **Metrics:** average travel time, average waiting time, queue lengths, throughput, number of stops. Emissions from SUMO's built-in models are a nice extra.
- **Rigor:** multiple random seeds per run, with averages and spread reported. Separate training and evaluation demand so RL isn't tested on the exact traffic it trained on.
- **Outputs:** a results table and comparison charts per scenario, saved to disk, plus a short written summary.

## 9. Milestones

- **M0 – Setup:** repo structure, environment, SUMO install verified, a trivial simulation runs from Python.
- **M1 – Scenario:** import the Midtown East area from OSM, clean the network (verify one-way directions, lane counts, signalized intersections), and create synthetic demand profiles. Visually check in SUMO's GUI.
- **M2 – Baseline + harness:** fixed-time controller, benchmark harness, metrics, charts.
- **M3 – Classic adaptive:** add the adaptive controller and compare.
- **M4 – Reinforcement learning:** environment wrapper, training script, trained model, comparison against M2 and M3.
- **M5 – Recording:** benchmark runs save replay files (vehicle positions, vehicle states, signal states per step) in a compact format.
- **M6 – Dashboard:** 3D replay viewer with side-by-side controller comparison and live metrics.
- **M7 – Portfolio polish:** README with results, charts, screenshots or GIFs of the dashboard, and a short write-up of findings.

## 10. Licensing (commercial use)

The long-term goal is consulting, so licensing matters from day one. These notes are a starting point, not legal advice; verify before commercial use.

- **SUMO:** Eclipse Public License 2.0. Commercial use is allowed. Modifications to SUMO's own source must be shared, so use it unmodified.
- **OpenStreetMap data:** ODbL. Requires attribution, with share-alike terms for distributed modified databases.
- **NYC Open Data:** generally free to use, but check each dataset's terms.
- **Python libraries:** prefer MIT, BSD, or Apache 2.0. Flag anything GPL or with unclear terms before adding it.
- Keep a `LICENSES.md` listing every dependency and data source with its license.

## 11. Dashboard and 3D visual style

### Function
- Pick a scenario, demand profile, and controllers to compare.
- Side-by-side (or toggle) playback, e.g. fixed-time vs RL on identical traffic.
- Play, pause, speed control, timeline scrubbing.
- Live metric panel alongside the view (waiting time, queue length, throughput).

### Visual style: "minimal, data-driven 3D"
Game-like and polished, but informative and not cartoonish. Detail goes into the traffic, nowhere else.
- Dark, flat ground plane. Roads as clean lanes.
- City blocks as plain low-height boxes or outlines. No textures, no building detail.
- Cars as small simple shapes, colored by state (moving, slowing, stopped).
- Traffic lights as glowing indicators at each intersection.
- Overlays: queue length as color heat on road segments.
- Orbit and zoom camera, like a city-builder game.

### Approach for version 1
Replay recorded simulations rather than streaming live from SUMO. This keeps the dashboard simple and makes demos reliable. Live streaming can come later.

## 12. Open questions (ask the owner when reached)

- Python environment tool (e.g. `uv` vs others).
- Frontend framework around Three.js (plain, React with react-three-fiber, etc.).
- Which classic adaptive method to use.
- Exact demand profiles and simulation durations.
- Replay file format.
- Where the demo will be hosted, if anywhere.

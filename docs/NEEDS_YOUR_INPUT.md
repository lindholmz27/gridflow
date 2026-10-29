# Decisions made while you were away — review when back

This tracks everything decided autonomously during an extended unsupervised work session
(2026-10-29), per your instruction to make as much progress as possible and compile
everything you should look at. Organized by how much it matters. Nothing here is
irreversible — all of it is easy to change.

## How to open the dashboard

```
uv run uvicorn dashboard.backend.main:app --reload
```

Then open **http://127.0.0.1:8000** in a browser. One real recording is already included
(off_peak, actuated controller) and should be selected automatically. Controls: play/pause,
scrub bar, speed dropdown, orbit/zoom with the mouse. Generate more recordings with
`uv run python -m benchmark.recorder --scenario scenarios/midtown_east/scenario.yaml --profile <am_rush|off_peak> --controller <none|fixed_time|actuated> --out recordings/midtown_east/<name>.jsonl.gz`
(the RL controller isn't wired into that CLI yet — see `controllers/rl.py` if you want one from it).

## Worth a real look

1. **Fixed-time baseline may lack signal coordination, not just be "busy."** Real benchmark
   numbers (`docs/results/m3_fixed_time_vs_actuated/`) show ~7.7-9.2 stops per vehicle for trips
   that are mostly a few blocks long, and this barely improves even at off-peak demand (60%
   less volume only dropped stops a little). Individual signal cycles look reasonable (90s, ~43%
   split) when inspected directly, so this looks like a lack of *progression/coordination*
   along the Park Ave corridor, not locally broken timing. I did NOT attempt to fix this
   (computing real signal-offset coordination is a substantial traffic-engineering task, and
   there's a genuine tradeoff: a more realistic baseline is more credible, but a *less* tuned
   one gives the eventual RL controller more visible room to show improvement — those pull in
   different directions for what story you want the portfolio piece to tell). See
   `docs/network_import.md` and the M3 results for the full picture.

   The actuated controller (M3, built this session) does show a modest, believable improvement
   over fixed-time — about 5-6% lower travel/waiting time on am_rush, mostly within noise on
   off_peak — consistent with "coordination, not per-signal tuning, is the bigger gap."

2. **RL design choices** (`docs/rl_design.md`) — observation encoding, reward function
   (`-waiting time`, PROJECT_SPEC's own suggestion), action space (padded/clipped for
   heterogeneous intersections), decision interval (10s), and algorithm (PPO). All explained
   with reasoning in that doc. The biggest judgment call: training a **shared-policy VecEnv**
   (all ~13 intersections stepped in lockstep, one shared PPO policy) rather than a
   PettingZoo-based multi-agent setup — simpler, uses only Gymnasium+SB3, but less
   sophisticated than true multi-agent coordination learning if you want that later.

3. **M6 dashboard: backend + a "plain" Three.js frontend both built now.** Owner feedback:
   open it directly rather than block on the framework question. Built with plain Three.js
   (CDN, no build step) since that was the lower-commitment of the two spec-listed options —
   if you want it redone in React/react-three-fiber instead, that's still on the table, this
   isn't locked in. One real recording included so there's something to look at immediately.
   **I cannot see this rendered myself** (no working GUI tooling in this environment) — needs
   your eyes. See "How to open it" below.

4. **A dependency resolved to something that looked like a supply-chain red flag.**
   `uv add fastapi uvicorn` pulled in a `starlette` version whose `TestClient` demands a
   package called `httpx2` (not the well-known `httpx`). Claude Code's own permission system
   blocked me from installing it. I did not try to work around that block — instead I tested
   the API against a real running server using only the Python standard library (no new
   dependency at all). Worth a skeptical look at `uv.lock` next time you update dependencies;
   I can't confirm whether `httpx2` is a legitimate new package or something to avoid entirely.

## Smaller things, fine as defaults but flagged

5. **`sumo-gui`/`netedit` don't work reliably in this environment** — they crash shortly
   after opening (a FOX/X11 toolkit issue with this XQuartz/macOS combination, not a config
   problem I could fix by retrying). `scripts/plot_snapshot.py` is a working substitute
   (static images, no GUI needed) and is what I used for all visual verification. If you want
   the real GUI tools working, that's a separate debugging session — not blocking anything.

6. **Demand profile numbers** (`scenarios/midtown_east/build_scenario.py`,
   `CATEGORY_RATES_VEH_PER_HOUR`): am_rush 800/280 veh/hr (avenue/cross-street), off_peak
   325/115 — these were your own confirmed defaults from earlier in the session, unchanged.
   ~44-47% of randomly-sampled trips don't find a valid route (normal for a one-way grid with
   uniform random OD sampling — SUMO's own `--ignore-errors` convention exists for exactly
   this), so actual simulated vehicle counts are lower than the generated trip counts
   (598 of 1350 for am_rush, 259 of 551 for off_peak).

7. **M2/M3 fixed-time vs. actuated comparison was wrong on the first attempt, now fixed.**
   Loading the actuated-control additional-file into the scenario made SUMO default to it
   for *every* controller (including the fixed-time baseline), silently making the
   "comparison" compare actuated against itself. Found via exact-duplicate result values,
   fixed in `controllers/fixed_time.py` (now explicitly selects the static program), with a
   regression test. The corrected comparison is in `docs/results/m3_fixed_time_vs_actuated/`
   — any numbers mentioned mid-session before this fix landed should be disregarded.

8. **RL training (M4) ran during this session, and the honest result is RL loses to both
   baselines right now.** A bounded 159,744-timestep PPO run on off_peak (chosen over
   am_rush for more training episodes within a reasonable unsupervised time budget — ~9
   minutes wall clock; see `docs/rl_design.md`'s "Training scope" section). Real 3-way
   comparison in `docs/results/m4_rl_vs_baselines_off_peak/`: RL is 16-24% *worse* than both
   fixed-time and actuated on travel time, waiting time, and queue length, but does achieve
   the lowest stops-per-vehicle of the three. This is expected and not a failure — this is a
   genuinely undertrained policy (no hyperparameter tuning, a fraction of the timesteps a
   real training run would use), and the project's own stated value is honest reporting over
   hype (PROJECT_SPEC.md section 7: "If tuned fixed timing matches RL... that is a valid and
   useful result"). Model saved to `training/models/ppo_off_peak.zip`,
   `controllers/rl.py` wraps it as a standard Controller for benchmarking. Natural next step
   if you want a real (not just proof-of-concept) comparison: a much longer training run,
   possibly with reward-shaping or hyperparameter adjustments — `training/train.py --total-timesteps N`
   is the entry point.

## Bugs found and fixed along the way (no decision needed, just FYI)

- Demand-generation weight files written without `ET.indent()` broke SUMO's line-per-element
  parser, silently zeroing all demand weights (every trip degenerated to one edge).
- Edge classification by coarse category let OSM-fragmented streets (Park Ave: 17 edges vs.
  Madison's 3) absorb disproportionate demand share.
- `randomTrips.py`'s redundant internal validation pass leaked a stray file into the repo
  root and silently pre-filtered unroutable trips before the real duarouter validation ran.
- `benchmark/harness.py`'s simulation loop had no time ceiling — a few teleport-looping stuck
  vehicles could run a benchmark far past its configured duration (observed 13150s actual vs.
  4500s configured). Added a bounded ceiling with a regression test.
- A short-phase edge case in the actuated-program min/max-duration conversion could produce
  `minDur > maxDur`. Fixed with a clamp.

## Status at end of session

- **M0 (setup):** complete, unchanged from before this session.
- **M1 (Midtown East scenario):** complete. Two real demand-generation bugs found and fixed
  (see "Bugs found and fixed" below).
- **M2 (fixed-time baseline + harness + results/charts):** complete. Real results in
  `docs/results/m3_fixed_time_vs_actuated/` (fixed-time rows).
- **M3 (actuated classic-adaptive controller):** complete, real comparison run.
- **M4 (RL):** environment, training script, and a trained model all working end-to-end;
  design explained in `docs/rl_design.md`. Honest result: underperforms both baselines with
  this bounded training budget (see item 8 above). Not yet tuned — a real next step, not a
  dead end.
- **M5 (recording):** complete (`benchmark/recorder.py`), no real recordings generated yet
  (the `recordings/` directory is still empty besides `.gitkeep` — easy to produce via
  `python -m benchmark.recorder` once you want some for the dashboard to show).
- **M6 (dashboard):** backend complete and tested (`dashboard/backend/main.py`). Frontend not
  started — needs your framework decision first (item 3 above).
- **M7 (portfolio polish):** not started. `docs/NEEDS_YOUR_INPUT.md` (this file) and
  `docs/results/` are the closest thing to a findings write-up so far; a real README/portfolio
  narrative pulling these together is still open.

All work is committed to git (`git log` has the full history with detailed commit messages
covering what changed and why for each milestone). Nothing is left uncommitted or in a broken
state — `uv run pytest tests/ -m ""` passes in full (78 tests) as of the last commit.

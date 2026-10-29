# Decisions made while you were away — review when back

This tracks everything decided autonomously during an extended unsupervised work session
(2026-10-29), per your instruction to make as much progress as possible and compile
everything you should look at. Organized by how much it matters. Nothing here is
irreversible — all of it is easy to change.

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

3. **M6 dashboard: backend done, frontend not started.** `dashboard/backend/main.py` is a
   working, tested FastAPI read-only API (scenarios, recordings list + download, results) —
   solid ground to build on. The frontend needs your input regardless: section 12 of the spec
   explicitly flags "frontend framework around Three.js (plain vs React with
   react-three-fiber)" as an open question, and frontend/3D work is also the most
   visually-judged part of this project — I have no reliable way to see a rendered page
   myself in this environment (see the GUI note below), so anything built there needs your
   eyes before it's trustworthy. I deliberately stopped here rather than guessing a framework
   and building blind.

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

8. **RL training (M4) ran during this session** — a bounded 150,000-timestep PPO run on the
   off_peak profile (not am_rush: chosen for more training episodes within a reasonable
   unsupervised time budget — ~8-10 minutes wall clock, see `docs/rl_design.md`'s "Training
   scope" section). This proves the pipeline works end-to-end; it is NOT a tuned or
   exhaustively-trained policy. Model saved to `training/models/ppo_off_peak.zip`. Final
   comparison numbers (if I got to running them before you're back) are in `docs/results/`
   under an `m4_` prefix — if that directory isn't there, the comparison step didn't finish
   in time and `training/train.py` can be re-run or the saved model loaded directly.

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

(Filled in at the end of the session — see the final summary message for the authoritative
version of this section; this file may be mid-edit if you're reading it while something is
still running.)

# Decisions made while you were away — review when back

This tracks everything decided autonomously during an extended unsupervised work session
(2026-10-29), per your instruction to make as much progress as possible and compile
everything you should look at. Organized by how much it matters. Nothing here is
irreversible — all of it is easy to change.

## How to open the dashboard

```
uv run uvicorn dashboard.backend.main:app --reload
```

Then open **http://127.0.0.1:8000** in a browser. Three real recordings are included:
am_rush/actuated, off_peak/actuated, and off_peak/rl_ppo (the trained RL policy — pick it
from the dropdown to actually see the ML controller driving, not just read about it in
`docs/results/`). Controls: play/pause, scrub bar, speed dropdown (try 30x+, a full
recording is ~1hr of simulated time), orbit/zoom with the mouse. Generate more with
`uv run python -m benchmark.recorder --scenario scenarios/midtown_east/scenario.yaml --profile <am_rush|off_peak> --controller <none|fixed_time|actuated> --out recordings/midtown_east/<name>.jsonl.gz`
(the RL controller isn't wired into that CLI yet — see the inline script in recent commits,
or `controllers/rl.py`, for the pattern).

There's now a second tab, **Live Training**, directly answering "is this a model that
*shows* machine learning, or one that's actually learning?" — this one actually trains.
Pick a demand profile and a timestep budget (20,000 is a reasonable few-minute demo; the
PPO policy used for the dashboard's existing recording was trained on ~160,000), hit
**Start Training**, and watch the same 3D view update live from a real running SUMO
simulation while two charts fill in alongside it: the RL reward curve, and a second,
plainer **efficiency** chart (average seconds a car waits at a red light, lower is
better) with a live stats strip above it (cars on road / current demand level / avg
wait). Traffic also **ramps up as training progresses** by default — starting at 20% of
the profile's normal volume and climbing smoothly to 100% over the session — and you can
now **drag a slider to manually set demand at any point while it's running** (item 17
below), up to 200% for heavier-than-rush-hour conditions, taking over from the
auto-ramp permanently for that session. You can switch to the Replay tab and back
without losing the run — it reconnects to whatever's still training. Stop early any
time; either way, the trained model is saved to `training/models/live_<timestamp>.zip`
when it finishes. Needs the `websockets` package, which got added as a dev dependency for
testing this (see item 12 below) — already in `uv.lock`, nothing extra to install.

Training now **persists and compounds across sessions** too (item 15 below) — by default
each new run picks up where the last one for that profile left off, rather than starting
from a random policy every time, so repeated demo sessions actually build on each other.
The "Continue from last model" checkbox controls this (on by default); the step counter
switches to showing lifetime steps plus how many this particular run has added once
you've resumed at least once.

**There's also a second, rebuilt dashboard page at `/live.html`** (so `http://127.0.0.1
:8000/live.html`), left alongside the original `index.html` rather than replacing it —
a React + react-three-fiber rewrite with a major visual upgrade: real lighting, city
building massing (semi-transparent so they don't block the view of traffic), lane
markings, crosswalks, a proper three-bulb traffic signal design, and bloom glow on lit
signals/vehicles. Functionally identical to the original (same replay/live-training
features, same API), just substantially better-looking — open both and compare, and say
if you want `/live.html` to become the default instead of a second option.

**There's now a third option, a real build of the React/r3f rewrite: `dashboard/
frontend-react/`** (item 20 below) — `live.html` turned out to already be React + r3f,
just running with no build step (in-browser Babel + CDN imports); this is that same
app ported into a proper Vite project with componentized source files. Run it with
`cd dashboard/frontend-react && npm install && npm run dev` alongside the usual
`uv run uvicorn ...` backend command above — its dev server proxies `/api` through to
port 8000. Not wired in as the production-served frontend; see item 20 for why and what
that'd take.

## Worth a real look

1. **RESOLVED — Park Avenue was in permanent gridlock, not just heavily used.** You
   spotted a cluster of vehicles that visibly never moved. Verified with raw data: one
   vehicle was present for 7151s (~2 simulated hours), stopped 98% of the time. Root cause
   investigation (full detail in commit history): confirmed no lane-count bottleneck (Park
   Ave is a consistent 3 lanes throughout), and confirmed — by testing an essentially
   infinite `duarouter` routing-cost penalty on every Park Ave edge — that this isn't a
   routing-*preference* problem at all: even at that extreme, only 1 of 5 Park Ave segments
   in a representative route could be avoided. Park Ave is structurally required for most
   north-south trips (OSM only tags 3 way segments each for Madison/3rd Ave vs. 17 for Park
   Ave in this extract — see item 2 below, still true), so no routing-weight trick could
   redistribute the load. **Fix applied**: lowered demand to a level benchmarked to stay
   below the capacity "knee" (travel time jumps from ~220s to ~570s+ right around
   avenue=300/cross=100 veh/hr) — am_rush 250/85 veh/hr (was 800/280), off_peak 100/35 (was
   325/115). Real effect: longest-lived vehicle now 574s vs. 7151s. All recordings and
   `docs/results/` regenerated at the corrected level. If you want MORE traffic volume than
   this back (it's noticeably lighter now), the real fix would be item 2 below — patching
   the actual network connectivity gaps — not just raising demand again.

2. **The underlying OSM data gap behind item 1 is still there, just no longer triggering
   gridlock.** This extract only tags 3 way segments "Madison Avenue" and 3 "3rd Avenue" vs.
   17 "Park Avenue" — a real upstream OSM completeness gap in this specific bounding box, not
   something in my pipeline. Options if you want the underlying map data itself improved
   (not just the demand symptom treated): (a) leave it, the demand fix above keeps things
   usable; (b) try a different/wider OSM bounding box to see if Madison/3rd have better
   tagging elsewhere; (c) have me patch the network's actual missing lane-connections
   directly (bigger, riskier surgery on data that's already been through several fix rounds);
   (d) contribute the missing tags to OSM itself (out of scope for this project, but a real,
   fixable gap if this area matters beyond this one portfolio piece).

3. **RL model is now evaluated on a different demand level than it was trained on.** The
   trained policy (`training/models/ppo_off_peak.zip`) was trained before this session's
   demand-rate fix, at the old (much heavier) off_peak rate. The `docs/results/m4_*`
   comparison and the `rl_ppo` dashboard recording now run it against the NEW, lighter
   demand — a real distribution-shift mismatch, not a new bug. Current real result: RL is
   worse than both fixed-time and actuated at this new demand level (53.7% worse travel time
   than actuated). If you want a fair RL comparison, it needs retraining at the current
   demand: `uv run python training/train.py --total-timesteps 150000` (~9 min).

4. **Fixed-time baseline may lack signal coordination, not just be "busy."** Real benchmark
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

5. **RL design choices** (`docs/rl_design.md`) — observation encoding, reward function
   (`-waiting time`, PROJECT_SPEC's own suggestion), action space (padded/clipped for
   heterogeneous intersections), decision interval (10s), and algorithm (PPO). All explained
   with reasoning in that doc. The biggest judgment call: training a **shared-policy VecEnv**
   (all ~13 intersections stepped in lockstep, one shared PPO policy) rather than a
   PettingZoo-based multi-agent setup — simpler, uses only Gymnasium+SB3, but less
   sophisticated than true multi-agent coordination learning if you want that later.

6. **M6 dashboard: backend + a "plain" Three.js frontend both built, and already iterated on
   your feedback once.** Built with plain Three.js (CDN, no build step) since that was the
   lower-commitment of the two spec-listed options — if you want it redone in
   React/react-three-fiber instead, that's still on the table, this isn't locked in. After
   your first look, improved road rendering (real lane-count-based width instead of thin
   invisible lines), added street name labels, and made traffic lights more visible (pole +
   bulb + halo). **I still cannot see this rendered myself** (no working GUI tooling in this
   environment) — every visual judgment here is yours, not verified by me beyond "the API
   returns correct data and the JS has no syntax errors."

7. **A dependency resolved to something that looked like a supply-chain red flag.**
   `uv add fastapi uvicorn` pulled in a `starlette` version whose `TestClient` demands a
   package called `httpx2` (not the well-known `httpx`). Claude Code's own permission system
   blocked me from installing it. I did not try to work around that block — instead I tested
   the API against a real running server using only the Python standard library (no new
   dependency at all). Worth a skeptical look at `uv.lock` next time you update dependencies;
   I can't confirm whether `httpx2` is a legitimate new package or something to avoid entirely.

12. **Live training feature (just built, per your request) — a second `websockets`
    dependency got added, worth the same skeptical look as item 7.** `uv add --dev
    websockets` — this is the well-known, very widely used package (not the `httpx2`
    situation from item 7; I checked it's a legitimate, long-standing project before
    adding it), needed because `uvicorn` doesn't bundle a WebSocket implementation of its
    own. Codex built the feature (`dashboard/backend/training_stream.py`), but its sandbox
    can't bind TCP sockets at all, so it could only get 2 of 6 of its own tests passing —
    I independently re-ran everything with real sockets (all 6 pass) and manually drove
    the live running server end-to-end myself (start → real WebSocket frames with real
    vehicle/signal data → stop → model saved) before committing. I did find and fix one
    real bug in its code during review: all 13 intersections share a single simulation and
    end an episode at the same simulated moment, so the training-progress "episode count"
    shown live would have been inflated 13x per actual episode (counting each intersection
    separately) — fixed to count once per real episode, since this number is client-facing
    and needs to be trustworthy.

13. **PPO hyperparameters for live training are deliberately different from
    `training/train.py`'s offline training** (`n_steps=8` vs. the default 2048) — chosen
    so policy updates happen roughly every 100 simulation steps instead of every 2048,
    since a live consulting demo needs to show *visible* progress within a few minutes,
    not just be the most sample-efficient configuration. This means the live-trained model
    is not directly comparable in quality to `training/models/ppo_off_peak.zip` (the one
    used in the `rl_ppo` recording) — if you want a model trained live to replace that
    recording, it'd need a much longer `total_timesteps` budget during the live run, not
    just more episodes at the current fast-update pace.

14. **How the traffic curriculum actually ramps demand, and a judgment call worth
    knowing about.** Rather than re-running the demand generator (randomTrips +
    duarouter) at each stage — slow, and would need the Midtown-East-specific
    edge-classification machinery — each lower stage is the SAME real route file with a
    deterministic fraction of its vehicles kept (a rate accumulator, not just "the first
    20%", so the kept vehicles are spread across the whole time window). Stage switches
    happen at episode boundaries (determined by training progress at that moment), so
    with a short timestep budget the run may never advance past the first stage or two —
    a 30,000-timestep off_peak run reached 100% demand around timestep 28,000 in my test,
    so for a demo where you want to show the *full* ramp, lean toward 20,000–40,000+
    timesteps rather than a very quick one. One side effect worth knowing: because
    traffic volume is deliberately changing under the policy's feet, the efficiency chart
    (item above) can show real upward jumps right at a stage boundary even while the
    policy is genuinely improving — that's the curriculum working as intended, not
    regression, but it's a nuance worth explaining out loud in a live demo so a client
    doesn't read a jump as the model getting worse.

15. **Continual learning across sessions (just added, per your request to make training
    data persist "to allow exponential system growth and efficiency").** Each profile
    (am_rush, off_peak) now has one stable checkpoint,
    `training/models/live_latest_<profile>.zip`, that every session for that profile
    loads from and overwrites at the end — separate from the timestamped
    `live_<timestamp>.zip` history, which is never overwritten. A few judgment calls
    worth knowing about:
    - **Per-profile, not global.** An off_peak session only continues from the off_peak
      checkpoint, not am_rush's. They're architecturally interchangeable (same
      observation/action space regardless of demand level), but I kept them separate
      since the demand characteristics genuinely differ — open to merging them into one
      checkpoint if you'd rather the two profiles train one shared policy.
    - **The curriculum ramp still resets each session** — "lifetime timesteps" compounds,
      but each run still starts its OWN demand ramp at 20% and climbs to 100% over ITS
      OWN requested budget, regardless of how much lifetime training has already
      happened. This seemed like the right call for a demo (every session should still
      visibly show the ramp), but means the curriculum isn't itself tracking lifetime
      progress — only the policy's weights are.
    - **A stale or incompatible checkpoint falls back to a fresh policy automatically**
      (try/except around the load, verified with a test that writes garbage bytes to the
      checkpoint and confirms training still completes normally) rather than failing a
      demo session outright.
    - **Verified for real**, not just in pytest: ran two sequential sessions against the
      live running server and confirmed the second one's `resumed_from_timesteps`
      exactly matched the first one's final step count. (First attempt at this showed a
      false negative because I had a background `pytest` run concurrently touching the
      same real `training/models/` directory as my manual test — worth knowing if you
      ever see odd resume behavior while tests are running against a live server at the
      same time; it's a shared-file race in how I was testing, not a bug in the feature.)

16. **M5: real 1,000,000-timestep curriculum vs. no-curriculum ablation, off_peak — honest
    result, and a genuinely interesting finding about why it's inconclusive here.**
    Trained two new models (`training/models/ppo_{off_peak,am_rush}_{curriculum,
    no_curriculum}.zip`), same seed and timestep budget, curriculum on vs. off, to
    isolate its effect cleanly (unlike comparing against the old 159,744-step
    `ppo_off_peak.zip`, which differs in both timesteps AND curriculum, so that
    comparison alone can't attribute a difference to either one). Full report:
    `docs/results/m5_rl_curriculum_vs_baselines_off_peak/`.
    - **More training clearly helped**: both new off_peak models cut travel time from
      167.6s (old, 159k steps) to 122.1s, and waiting time from 114.6s to 66.6s — a real,
      substantial improvement from the extra training alone.
    - **Both new models still lose to `actuated`** (77.6s travel time) and are roughly
      tied with `fixed_time` on travel time (122.1 vs 119.9s) while beating it on waiting
      time (66.6 vs 69.9s) and losing on stops-per-vehicle (2.71 vs 2.07). RL is better
      than it was, not yet competitive with the simple adaptive baseline, at off_peak.
    - **Curriculum vs. no-curriculum came back bit-for-bit identical across every metric
      and seed** at off_peak. I did not take that as "curriculum doesn't matter" without
      checking — verified the two model files are genuinely different (different MD5
      hashes, real weight differences, only 48.6% action agreement on random
      observations) and then traced why: on the REAL off_peak observation stream the two
      models agree 93% of the time (vs 48.6% random) because 93% of decision points have
      zero vehicles present to discriminate on, and even where they genuinely disagreed
      with a vehicle present, the **realized traffic-light state sequence came out
      identical for all 900 simulated steps** — `SafetyGate`'s minimum-green timing (plus
      action-value collapse at the several intersections with only 1 real green phase,
      where every action maps to the same phase via modulo) absorbs nearly every
      differing request into the same actual behavior. **This is real evidence, not a
      guess, that off_peak is too light to give the RL agent meaningful control authority
      to express a different strategy** — directly consistent with your "there really is
      no off-peak in Midtown" instinct. A real curriculum ablation needs am_rush (or the
      post-bbox-rebuild higher-demand network) specifically because it has enough traffic
      for SafetyGate to not be the dominant constraint on outcomes.
    - **Update: the am_rush rerun landed — real, distinguishable numbers this time**
      (`docs/results/m6_rl_curriculum_vs_baselines_am_rush/`). Unlike off_peak, am_rush
      has enough traffic for SafetyGate to not dominate the outcome, so this one actually
      tests something:
      - **Both new am_rush models substantially beat fixed_time** (170.9s/179.2s travel
        time vs. fixed_time's 225.0s — roughly 20-24% better), real confirmation that
        training works at this demand level. Both still lose to `actuated` (114.0s) —
        RL hasn't caught the simple adaptive baseline at either demand level tested so far.
      - **Curriculum came out numerically *worse* than no-curriculum this time**
        (179.2s vs. 170.9s travel time, ~5% gap) — the opposite of the hypothesis. Flagging
        the honest limit of this result rather than overstating it either way: that 5% gap
        is smaller than curriculum's own spread across the 3 *evaluation* seeds (±8.8s vs.
        no-curriculum's tight ±0.9s) — meaning the curriculum-trained policy was also
        noticeably less consistent across different traffic realizations, not just
        numerically behind. Both models were trained with a single fixed training seed
        each (not multiple independent training runs), so this is a real, honest data
        point but not strong enough to conclude curriculum actively hurts — only that it
        didn't show the hoped-for benefit in this one run, and came out less stable.
        A confident answer either way would need several independent training seeds per
        configuration, not just several evaluation seeds of the same trained policy.

17. **Live Training now has a manual, mid-session demand dial** (per your request to
    adjust traffic for "different times of day" rather than just the two fixed presets) —
    a slider in the Live Training panel you can drag WHILE a session is running, and
    traffic visibly gets heavier/lighter within the same decision interval, not at the
    next reset. By default it auto-ramps smoothly from 20% to 100% of whichever
    profile's native rate over the session (replacing the old discrete 5-stage jumps with
    something smoother); the moment you touch the slider, auto-ramping stops permanently
    for that session and it's yours to drive. "100%" always means that profile's own
    measured real rate — switching between off_peak and am_rush changes what 100% means,
    by design, so the dial stays meaningful regardless of which one you picked.
    - This is a genuinely different mechanism from route-file-based demand (which can't
      change mid-episode at all): vehicles are now injected live via TraCI at a rate
      the dial controls, using routes drawn from that profile's own existing `.rou.xml`
      as a template pool (no live routing computation, just reuse of already-validated
      trips) — the empty-route-file + live-injection approach is specific to Live
      Training; offline training (`training/train.py`, the mastery-gated curriculum from
      item 15) is completely separate and untouched.
    - Go above 100% (up to 200%) to simulate genuinely heavier-than-rush-hour conditions,
      or down toward 0% for a late-night lull — this is the first place in the project
      you can actually push demand past am_rush's rate and watch what happens live,
      rather than through an offline benchmark run.
    - Verified end-to-end against the real running server (a mid-episode fraction change
      took effect on the very next frame, vehicle count climbed from 1 to 18 over the
      following frames at a 1.5x rate change) and through the actual browser slider.

18. **Promoted `midtown_east_v2` to replace `midtown_east` outright, per your "move forward
    with v2 and replace whatever needs upgrading."** This is a much bigger network than
    before: 30 signalized intersections and 124 edges, up from 13 and 61. The old scenario
    is archived, not deleted, at `scenarios/midtown_east_legacy/` (its internal
    `scenario.yaml` name was changed to `midtown_east_legacy` too, so it doesn't collide
    with the promoted one in the dashboard's scenario picker) in case you want a direct
    before/after comparison later.
    - Found and fixed two gaps in codex's v2 build that had no test coverage pointing at
      them: the scenario package was missing `__init__.py` (import worked anyway since
      `scenarios/` itself isn't a namespace package requiring it at every level, but added
      for consistency with every other scenario) and `network/build_network.sh` (the
      original network's own rebuild script, documenting the exact `netconvert` invocation,
      had no v2 equivalent — added one from `docs/network_import_v2.md`'s documented flags).
    - Every place that hardcoded the old network's shape needed updating, and I verified
      each new number directly against the network rather than guessing: `tests/test_env.py`
      (TLS count 13→30, `MAX_GREEN_PHASES` 3→4, `MAX_LINKS` 28→33), `tests/test_dashboard_
      backend.py` (edges 61→124, tls 13→30), `tests/test_classify_edges.py` (the
      `CROSS_STREET_NAMES` fixture now includes East 49th/58th). Full suite green after:
      117 passed + 4 slow passed (1 still skipped — see below).
    - All previously-trained models and recordings are now structurally incompatible, not
      just stale — a different TLS count means a different observation/action space shape,
      so the old `.zip` policies can't even load against this network. Archived (not
      deleted) to `training/models_legacy_13tls/` and `recordings_legacy_13tls/midtown_east/`.
      Retraining a baseline model and regenerating the dashboard's recordings against the
      new network was in progress as this was written; see the top of this file or ask me
      for current status if picking this up mid-session.
    - **Scope call, not yet run:** I did not redo the M5/M6 curriculum-vs-no-curriculum
      ablation studies (items 15/16 above) at full scale (150k-1M timesteps each) against
      the bigger network — those were a specific investigative deep-dive already answered
      once, and redoing them full-scale on a 30-TLS network is a much larger compute ask
      than just getting a working baseline model. Say so if you want them rerun.
    - **Retraining finished; honest result, consistent with item 11's finding but a bigger
      gap this time.** Trained fresh `ppo_off_peak.zip`/`ppo_am_rush.zip` (245,760 timesteps
      each, ~19 min, default mastery-gated curriculum) and reran a real 3-seed comparison
      against fixed_time/actuated — results in `docs/results/m8_v2_network_off_peak/` and
      `docs/results/m8_v2_network_am_rush/`. RL still loses to both baselines, now by more:
      67-92% worse than actuated on avg waiting/travel time/queue length, versus ~54-74%
      worse on the old, smaller network. Not a regression in the code — a harder learning
      problem (30 intersections sharing one policy instead of 13, `MAX_LINKS` 28→33,
      `MAX_GREEN_PHASES` 3→4) given the same training budget as before is relatively more
      undertrained, not less. Regenerated the dashboard's `off_peak_rl_ppo_seed0.jsonl.gz`
      recording with the new model so the "Recorded Replay" tab shows real (if still
      undertrained) RL behavior rather than stale data from the old network.
    - **"Keep training" follow-up: mixed, honest result — more budget helped one profile
      and hurt the other.** Added `--resume` to `training/train.py` (loads a checkpoint via
      `PPO.load()` and continues it with `reset_num_timesteps=False` instead of always
      starting fresh) and resumed both models with another 983,040 timesteps each
      (~5x the original budget, ~1.23M cumulative), run with `--no-curriculum` since each
      model had already climbed the curriculum ramp to full demand in its first run and
      re-ramping from low demand would've just wasted steps. You asked to also kick off
      `am_rush` as a second, parallel run on top of the sequential one and "take the best
      result at the end" — both ended up training from the identical checkpoint with the
      same seed and same deterministic setup, so they produced byte-identical benchmark
      results; kept one, deleted the duplicate `.zip`. Fresh 3-seed comparisons, results in
      `docs/results/m8_v2_network_retrain_off_peak/` and
      `docs/results/m8_v2_network_retrain_am_rush/`:
      - **off_peak improved:** mean travel time 389s → 335s (61.9% behind actuated, down
        from 67.2%). More training helped here.
      - **am_rush got worse:** mean travel time 711s → 781s (84.1% behind actuated, up from
        82.5%). More training hurt here.
      I don't have a confirmed root cause for the am_rush regression — my best guess,
      not verified, is that resuming straight at full demand (`--no-curriculum`) on an
      already-converged policy is more destabilizing for am_rush's much higher traffic
      volume than for off_peak's lighter load, combined with PPO's fixed learning rate
      not annealing down over the extra steps. Didn't chase this further since it's a
      speculative explanation, not a fix. Regenerated
      `recordings/midtown_east/off_peak_rl_ppo_seed0.jsonl.gz` with the improved off_peak
      model (am_rush has no committed RL recording, only `actuated`, so nothing to update
      there). Net effect: RL is still well behind both baselines on both profiles — "keep
      training" alone didn't close the gap, and on one profile it opened it wider.

19. **Full-scale curriculum ablation, rerun on the new 30-intersection network (per your
    "start full scale ablation") — and this time the answer flips.** Trained 4 fresh models
    from scratch, same seed (0) and same budget (1,044,480 timesteps each, same methodology
    as item 16's original M5/M6 ablation): `ppo_{off_peak,am_rush}_{curriculum,
    no_curriculum}.zip`. Ran all 4 in parallel (plus the 2 benchmark comparisons after) since
    this machine has 10 cores and each run is mostly single-core-bound — training throughput
    dropped from ~300 steps/sec solo to ~220 steps/sec with all 4 running, so parallelizing
    still finished in ~85 minutes versus an estimated ~4.7 hours sequential. Full reports:
    `docs/results/m9_v2_network_curriculum_ablation_off_peak/` and
    `docs/results/m9_v2_network_curriculum_ablation_am_rush/`.
    - **Both RL variants still lose decisively to both baselines on both profiles** — 64-65%
      worse than `actuated` on off_peak, 83-85% worse on am_rush. This full-scale ablation
      does not change the headline finding: RL hasn't caught the simple adaptive baseline at
      this demand/network size with this training budget.
    - **off_peak: curriculum vs. no-curriculum is a wash, same as item 16's original
      finding.** 354.8s vs. 359.1s mean travel time — a 1.2% gap, smaller than either
      model's own seed-to-seed spread (±3.9s / ±4.4s). Consistent with the earlier
      explanation (item 16): off_peak doesn't have enough traffic for `SafetyGate`'s
      minimum-green timing to let a different policy express a meaningfully different
      outcome, so curriculum has little room to matter either way.
    - **am_rush: curriculum now clearly wins, reversing the original M6 result.** 722.3s
      (curriculum) vs. 806.2s (no-curriculum) mean travel time — curriculum is ~10.4%
      faster. Unlike M6's original am_rush ablation (where the ~5% curriculum-worse gap
      was *smaller* than the spread, so inconclusive), this gap is meaningfully bigger
      than the noise: 83.8s versus curriculum's own ±38.8s spread (gap is ~2.2x that) and
      no-curriculum's tight ±5.0s spread (gap is ~17x that). That's real evidence curriculum
      helps at this demand level on this network, not a coin flip.
    - **Honest caveat, same one item 16 made and it still applies:** each configuration was
      trained with a single fixed training seed, not multiple independent training runs.
      The "spread" reported above is *evaluation*-seed spread of one trained policy per
      arm, not training-seed variance — a genuinely confident claim that curriculum helps
      on am_rush would need several independent training runs per configuration, not just
      this one comparison. What changed between M6 (old 13-intersection network, curriculum
      lost) and this run (new 30-intersection network, curriculum won) could be the bigger,
      more demanding network itself, random training-seed luck, or both — I can't
      distinguish those from a single seed each. Worth another pass with 2-3 training
      seeds per arm if you want a real answer rather than a suggestive one.
    - **Update: promoted the am_rush curriculum model to production, per your "proceed
      with next step."** `training/models/ppo_am_rush.zip` is now
      `ppo_am_rush_curriculum.zip` (722.3s mean travel time) instead of item 18's 5x-resumed
      model (806.2s under the equivalent no-curriculum numbers above, or 780.7s under its
      own non-ablation benchmark in `docs/results/m8_v2_network_retrain_am_rush/` — not
      directly comparable since that run used a different, resumed starting point, but
      either way the ablation's fresh curriculum model is the best am_rush result found so
      far). The superseded model is archived, not deleted, at
      `training/models/ppo_am_rush_m8_resumed_backup.zip`. No code references the model
      filename directly — `benchmark/report.py`/`recorder.py` take the path as a CLI arg —
      so this is a pure file swap with no other changes needed. Did not touch
      `ppo_off_peak.zip`: the ablation found curriculum and no-curriculum tied on off_peak,
      so there's no better candidate to promote there, and item 18's existing off_peak model
      (which also used curriculum, just with fewer total timesteps at the time) stands.
      There's no committed am_rush RL recording (only `am_rush_actuated_seed0.jsonl.gz` is
      committed for that profile), so nothing to regenerate on the recordings side.
    - **Update: ran the 2 more training seeds this caveat asked for — the seed0 curriculum
      win does NOT replicate.** Trained `ppo_am_rush_{curriculum,no_curriculum}_seed{1,2}.zip`
      (same 1,044,480-timestep budget, seeds 1 and 2) and benchmarked each pair the same way
      as seed0. Results in `docs/results/m9_v2_network_curriculum_ablation_am_rush_seed1/`
      and `.../seed2/`:
      - **seed0** (already reported above): curriculum 722.3s vs. no-curriculum 806.2s —
        curriculum ~10.4% better.
      - **seed1**: curriculum 729.6s (±7.4) vs. no-curriculum 734.5s (±10.4) — a 0.7% gap,
        well inside both models' own spread. Essentially a tie.
      - **seed2**: curriculum 807.7s (±26.1) vs. no-curriculum 807.9s (±17.3) — a 0.03% gap.
        A dead tie.
      **Honest verdict: curriculum does not reliably beat no-curriculum on am_rush.** Only
      1 of 3 training seeds (seed0) showed a real gap; the other two show no meaningful
      difference at all. The most likely explanation is that seed0's ~10% win was a lucky
      training-seed draw, not a repeatable effect of curriculum learning itself — exactly
      the risk this caveat flagged before running the extra seeds, and it's what happened.
      This also means the am_rush/off_peak split noted above (curriculum helps on the
      harder profile, ties on the easier one) isn't well-supported either — it was built
      on that same single am_rush data point. The more defensible summary of this whole
      ablation, updated: curriculum learning showed no reliable, repeatable advantage over
      no-curriculum on either profile on this network, across everything tried so far.
      **Did not swap the production model.** `training/models/ppo_am_rush.zip` stays as
      seed0's curriculum model (722.3s) — not because curriculum "won," but because it's
      simply the best single result among all 6 runs now on record (seed0/1/2 ×
      curriculum/no-curriculum), on its own empirical merits, independent of any claim
      about why it got there.

20. **React + react-three-fiber rewrite of the dashboard frontend, per item 6/18's
    standing offer — done as a real Vite build, at `dashboard/frontend-react/`.** Worth
    reading carefully before you decide whether this replaces anything, because of what
    I found going in: `dashboard/frontend/live.html` (item 18's "second, rebuilt
    dashboard page") was **already** a React + r3f rewrite, not plain Three.js — it just
    ran with zero build step, compiling JSX in the browser via Babel Standalone and
    pulling React/r3f/three/postprocessing off esm.sh/unpkg at page-load time. That's
    fine for a one-off demo page but wrong for "maintainability": no type-checking, no
    bundler, a 300+ line single `<script type="text/babel">` blob, and a hard runtime
    dependency on three CDNs staying up and version-compatible forever. So the actual
    work here was less "port Three.js to React" (already done) and more "turn the
    already-React prototype into a real, buildable, componentized project" — which is
    what I understood "preserving existing functionality and visual behavior" to mean
    once I'd read `live.html` rather than trusting the "plain Three.js" description in
    my brief. The old `index.html` (the original plain-Three.js dashboard) and
    `live.html` itself are both **untouched** — nothing was deleted or overwritten.
    - **What's there:** a standard Vite + React 19 project at `dashboard/frontend-react/`
      (`npm install` already run, `package-lock.json` committed). `src/App.jsx` holds
      all the state management (recordings/replay playback, the live-training
      WebSocket + status-polling + demand-dial logic) — this is the part with the most
      subtle behavior (reconnect-on-tab-switch, stale-closure avoidance via refs,
      playback-speed math) so I kept it as one file rather than fragmenting the state
      machine across components and risking a wiring bug. The 3D scene is properly
      componentized under `src/scene/` (`Network`, `Vehicle`, `Signal`, `CameraRig`,
      `SceneContent`, `CityInstances`, `StreetLabel`, `Scene3D`, `SceneBoundary`,
      `geometry.js` for the shared ribbon/seeded-noise helpers), and the sidebar/charts
      are split into `src/components/` (`Charts`, `ReplayPanel`, `LivePanel`).
      `src/api.js`, `src/history.js`, `src/charts.js` hold the small stateless helpers.
    - **Backend untouched, same API/WS contract.** Verified against `main.py` and
      `training_stream.py` directly — every endpoint the frontend calls
      (`/api/recordings`, `/api/scenarios/{name}/network`, `/api/recordings/{path}`,
      `/api/training/{start,stop,status,demand}`, the `/api/training/stream`
      WebSocket) is used exactly as before, same request/response shapes. No reason
      found to touch `dashboard/backend/`, so I didn't.
    - **Known bugs from earlier dashboard iterations, deliberately NOT reintroduced:**
      the triangle-winding bug (item 6/M6 history) is avoided the same way `live.html`
      already avoided it — `THREE.DoubleSide` on every road material instead of
      depending on a specific vertex winding (see the comment in
      `src/scene/geometry.js`). The playback-speed bug (steps-per-frame instead of
      steps-per-elapsed-real-time) — the fix is preserved verbatim in `App.jsx`'s replay
      clock effect, with the original's own explanatory comment carried over.
    - **Dev setup:** `vite.config.js` proxies `/api` (including the WebSocket, `ws:
      true`) to `http://127.0.0.1:8000`, so `uv run uvicorn dashboard.backend.main:app
      --reload` plus `cd dashboard/frontend-react && npm install && npm run dev` is the
      whole dev loop — no backend changes, no CORS config needed. `npm run build`
      produces a `dist/` (not committed, matches the existing `.gitignore`).
    - **Judgment call — did NOT make this the production-served frontend.** `main.py`
      still mounts `dashboard/frontend/` (the old `index.html`/`live.html`) as the
      StaticFiles root; I left that alone rather than pointing `FRONTEND_DIR` at a
      `dist/` build or copying built files over the old pages. Item 18's own dashboard
      note ended with "say if you want `/live.html` to become the default instead of a
      second option" and, as far as I can tell, that was never answered — so unilaterally
      replacing the production frontend on top of an already-unresolved question felt
      like the wrong call to make for you. Wiring it in for real is a few-line change
      (`FRONTEND_DIR` to a built `dist/`, or a build step in the dev workflow) once you
      pick: keep the plain Three.js original as the default, keep `live.html`'s
      CDN/Babel version, or make `frontend-react/` the one true frontend and delete the
      other two.
    - **Actually verified in a browser, both tabs, against the real running backend**
      (not just "the JS has no syntax errors" — item 6's caveat didn't apply here
      because I do have working Chrome tooling this session). Replay tab: loaded the
      `am_rush/actuated` recording, confirmed the 3D city/roads/signals/vehicles
      rendered, pressed Play and watched simulation time/vehicle count/scrubber advance
      correctly at 30x. Live Training tab: started a real 300-timestep PPO smoke-training
      run end-to-end — WebSocket frames streamed in, the 3D view updated live, demand
      ramped to 100%, both charts (reward, waiting-time) drew real data, and the session
      finished and reported the saved model path, matching `training_stream.py`'s
      `done` message exactly. Zero console errors in either tab. This smoke run left
      `training/models/live_latest_off_peak.zip` and one timestamped `live_*.zip`
      behind — both gitignored, harmless, same kind of artifact item 12 left after its
      own manual end-to-end verification.
    - **Backend test suite: unaffected, as expected since `dashboard/backend/` wasn't
      touched.** `uv run pytest -q -m "not slow"` — 117 passed, 5 deselected, same as
      before this work started.
    - **Smaller judgment calls / known gaps:**
      - Bumped package majors versus the CDN prototype (React 18→19, `@react-three/fiber`
        8→9, `@react-three/drei` 9→10, `@react-three/postprocessing` 2→3) to track what
        npm currently resolves as latest-stable rather than pinning to older versions to
        match the prototype exactly. Verified by it actually working end-to-end above,
        not just installing cleanly.
      - No `<React.StrictMode>` — deliberately, since this app opens a WebSocket and
        polling timers imperatively in effects, and StrictMode's dev-only double-invoke
        of effects would open the training socket twice and double-fire the initial
        fetches. Commented in `src/main.jsx`.
      - `vite build` warns about a >500kB chunk (three.js + r3f + postprocessing, ~1.2MB
        minified / 346kB gzipped). Didn't code-split — this is a single-page demo
        dashboard, not a multi-route app, so the usual lazy-route-splitting advice
        doesn't really apply; flagging in case you disagree.
      - `oxlint` flags one intentional `react-hooks/exhaustive-deps` gap in
        `src/scene/Vehicle.jsx` (the trail-update effect depends on `vehicle`, not the
        `x`/`y` destructured from it — same array, new identity every frame, so this is
        equivalent, not a bug, but oxlint doesn't trace through destructuring).
      - No automated frontend tests (none existed for the old dashboards either, so this
        isn't a regression — just noting there's nothing like a Vitest/Playwright suite
        here yet if you want one).

21. **Investigated why RL underperforms, per your "pursue the deeper elements of
    learning" — found and fixed a real bug (action aliasing), ran a careful matched-budget
    sweep to isolate its effect, then scaled the winner to full training budget. Honest
    result: the fix helps at small budgets but the advantage washes out at scale, and RL
    still loses decisively to `actuated`.**
    - **The bug:** every intersection with fewer than the network-wide max (4) real green
      phases decoded its policy's action via `action_index % own_phase_count`
      (`training/env.py`). This silently aliases distinct policy actions onto the same
      real phase at those intersections — the policy can "intend" 4 different things and
      get 2 real outcomes, degrading the learning signal in a way nothing in
      `docs/rl_design.md` had previously flagged.
    - **The fix:** added proper action masking. `sb3-contrib`'s `MaskablePPO` plus a new
      `action_masks()` method on the env (`training/env.py`) and a new `algo` param
      threaded through `training/train.py`, `controllers/rl.py`, and
      `benchmark/report.py`'s controller spec (`rl:<path>:<name>:maskable_ppo`) so the
      benchmark harness can actually run masked checkpoints correctly. New tests in
      `tests/test_env.py` and `tests/test_rl_controller.py`, all passing against real
      SUMO runs.
      - **A self-caught bug along the way, worth knowing about:** the first pass at this
        fix (codex-authored) changed the *unmasked* action decode from modulo to
        clip-based, unconditionally — which would have silently changed training dynamics
        for every future plain `--algo ppo` run, making them inconsistent with every
        already-trained production model. Caught before any sweep result was trusted on
        it; reverted modulo as the permanent unmasked default. Two in-flight sweep runs
        that had already started under the buggy code were killed and retrained clean.
    - **Matched-budget sweep (245,760 steps, seed 0, off_peak; `docs/results/m10_sweep_off_peak/`)
      isolating masking, reward shape, and hyperparameters as separate variables:**
      masking alone: 389.0s → 363.7s mean travel time (6.5% better) and a large drop in
      cross-seed variance (std 29.6s → 4.2s) — the clearest finding of the sweep. Pressure
      reward (max-pressure formulation) actively hurt. Tuned hyperparameters helped
      modestly (389.0 → 380.8s), less than masking.
    - **Scaled the winning masked config to ~1.1M timesteps (`off_peak_maskable_waiting_scaled.zip`,
      matching the budget used for the project's other full ablations) to see whether the
      masking advantage holds or grows at scale. It doesn't hold — it closes:**
      `docs/results/m11_sweep_off_peak_scaled/` (3 seeds, off_peak).

      | Controller | Mean travel time (s) | SD |
      |---|---|---|
      | actuated | 127.6 | 8.2 |
      | fixed_time | 195.3 | 1.2 |
      | rl_masked, 245,760 steps | 363.7 | 4.2 |
      | rl_masked, ~1.1M steps | 334.3 | 1.4 |
      | rl_production (unmasked, existing `ppo_off_peak.zip`) | 335.0 | 0.2 |

      At full training budget, the masked and unmasked policies land at essentially the
      same performance (334.3 vs 335.0s — within noise) — both still ~2.6x worse than
      `actuated`. **Honest reading: masking's real, reproducible benefit is sample
      efficiency and consistency early in training (same 245,760-step budget: 6.5% better,
      7x lower cross-seed variance), not a higher ceiling.** Fixing the aliasing bug was
      worth doing — it's a genuine correctness issue in the environment — but it is *not*
      the explanation for why RL loses to `actuated` here. That gap looks structural
      (`actuated`'s detector-driven responsiveness vs. a 10s-decision-interval policy
      trained with a bounded budget on a 30-intersection shared policy), not a masking
      artifact.
    - **Not promoted to production (off_peak).** `training/models/ppo_off_peak.zip` and the
      README/`docs/results_writeup.md` headline numbers are untouched — the scaled masked
      model ties, not beats, the existing production model, so there's no clear case for
      swapping it in. Kept as a documented experiment, per your "keep current production
      model" decision.
    - **Update — `am_rush` retested with masking, per your "complete these tasks in
      order" go-ahead, and the result is different from off_peak: masking gives a real,
      not just tied, improvement here.** Trained `training/models/sweep/am_rush_maskable_waiting.zip`
      at the exact same budget as the production model (1,044,480 timesteps, seed 0,
      curriculum on, matching `ppo_am_rush.zip`'s own training config) and benchmarked it
      against baselines and production (3 seeds, `docs/results/m12_sweep_am_rush_masked/`):

      | Controller | Mean travel time (s) | SD |
      |---|---|---|
      | actuated | 124.5 | 7.2 |
      | fixed_time | 196.1 | 0.8 |
      | RL masked, 1.04M steps | 692.7 | 11.2 |
      | RL production (unmasked, current `ppo_am_rush.zip`) | 722.3 | 38.8 |

      Masked beats production by 4.1% on mean travel time (692.7s vs 722.3s) with about
      3.5x lower cross-seed variance (SD 11.2 vs 38.8) — unlike off_peak, where the two
      tied. Still 82.0% behind `actuated`, same structural gap as everywhere else in this
      project.
      - **Update: promoted, per your decision.** `training/models/ppo_am_rush.zip` is now
        the masked model; the superseded unmasked model is archived at
        `training/models/ppo_am_rush_unmasked_backup.zip`, not deleted. README and
        `docs/results_writeup.md` headline numbers updated (722.3s → 692.7s, 82.8% →
        82.0% worse than actuated). **Important for future use:** this production model
        must now be loaded with `algo="maskable_ppo"` (via `controllers/rl.py` /
        `benchmark/report.py`'s `rl:<path>:<name>:maskable_ppo` spec) — loading it with
        the `"ppo"` default will fail or mispredict. off_peak's `ppo_off_peak.zip` is
        unaffected and stays unmasked/`algo="ppo"` as before.
    - Nothing from this item is committed — `controllers/rl.py`, `training/env.py`,
      `training/train.py`, `training/curriculum.py`, `benchmark/report.py`, the test
      files, `pyproject.toml`/`uv.lock` (added `sb3-contrib`), and the new
      `docs/results/m10_sweep_off_peak/` and `docs/results/m11_sweep_off_peak_scaled/`
      all remain uncommitted per the standing rule not to commit without being asked.

## Smaller things, fine as defaults but flagged

8. **`sumo-gui`/`netedit` don't work reliably in this environment** — they crash shortly
   after opening (a FOX/X11 toolkit issue with this XQuartz/macOS combination, not a config
   problem I could fix by retrying). `scripts/plot_snapshot.py` is a working substitute
   (static images, no GUI needed) and is what I used for all visual verification. If you want
   the real GUI tools working, that's a separate debugging session — not blocking anything.

9. **Demand profile numbers** (`scenarios/midtown_east/build_scenario.py`,
   `CATEGORY_RATES_VEH_PER_HOUR`): am_rush 250/85 veh/hr, off_peak 100/35 — lowered from the
   original 800/280 and 325/115 to fix the gridlock in item 1 above; this superseded your
   earlier-confirmed defaults. ~44-47% of randomly-sampled trips still don't find a valid
   route (normal for a one-way grid with uniform random OD sampling — SUMO's own
   `--ignore-errors` convention exists for exactly this), so actual simulated vehicle counts
   are lower than the generated trip counts (196 of ~350 for am_rush, 85 of ~150 for
   off_peak, roughly).

10. **M2/M3 fixed-time vs. actuated comparison was wrong on the first attempt, now fixed.**
   Loading the actuated-control additional-file into the scenario made SUMO default to it
   for *every* controller (including the fixed-time baseline), silently making the
   "comparison" compare actuated against itself. Found via exact-duplicate result values,
   fixed in `controllers/fixed_time.py` (now explicitly selects the static program), with a
   regression test. The corrected comparison is in `docs/results/m3_fixed_time_vs_actuated/`
   — any numbers mentioned mid-session before this fix landed should be disregarded.

11. **RL training (M4) ran during this session — honest result, RL currently loses to both
   baselines (see item 3 above for why: it's now evaluated on a different, lighter demand
   level than it trained on).** A bounded 159,744-timestep PPO run (~9 minutes wall clock;
   see `docs/rl_design.md`'s "Training scope" section) — not a failure, a genuinely
   undertrained proof-of-concept, consistent with the project's stated preference for honest
   reporting over hype (PROJECT_SPEC.md section 7). Current numbers (post demand-fix) are in
   `docs/results/m4_rl_vs_baselines_off_peak/`. Model at `training/models/ppo_off_peak.zip`,
   `controllers/rl.py` wraps it as a standard Controller. Natural next step for a real (not
   proof-of-concept) comparison: retrain at the current demand level and for longer —
   `training/train.py --total-timesteps N` is the entry point.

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

## Potential bugs to watch for, and how to avoid them

Written while two real 1,000,000-timestep training runs were going in the background
(off_peak, curriculum vs. a matched no-curriculum ablation -- results not in yet, this
section will get a results write-up once they finish). These aren't things that broke,
they're risks specific to the system as it now stands (continual learning, curriculum,
and now multiple concurrent SUMO processes for the first time this session) that are
worth knowing before they bite.

- **Benchmarking against `live_latest_<profile>.zip` while a live session might still be
  writing to it.** `LiveTrainingSession._run()` calls `model.save(latest_path)` directly
  (not an atomic write-then-rename), so a process reading that exact path at the wrong
  instant could see a truncated file. The REST API's 409-on-conflict guard prevents two
  live sessions overlapping, but nothing stops an external reader (a benchmark run, a
  script) from opening that path mid-write. **Avoid it**: check
  `GET /api/training/status` for `"running": false` first, or just prefer the timestamped
  `live_<timestamp>.zip` history files (never overwritten in place) when you need a
  stable, reproducible checkpoint to benchmark or hand to someone else.

- **Reading a training/offline-training output file before the process that's writing it
  has actually exited.** Same root issue as above, for `training/train.py --out`:
  `model.save()` isn't atomic. **Avoid it**: always wait for the process to fully exit
  (confirmed via `ps -p <pid>`, not just "the log looks done") before touching its output
  file — a backgrounded wait-for-exit command is more reliable than grepping the log for
  a "finished" line, since a crash or a kill wouldn't print one.

- **Mistaking a stalled/crashed background process for "still progressing."** A stale log
  file can look identical to a slow-but-healthy one at a glance. **Avoid it**: check
  process liveness (`ps -p <pid>`) *and* log recency together, not either alone — this
  project already got bitten once earlier this session by trusting a cached `tail` of a
  process that had actually already finished.

- **Confounding a comparison by changing more than one variable between checkpoints.**
  The three off_peak RL checkpoints that currently exist (`ppo_off_peak.zip`: 159,744
  steps, no curriculum; `ppo_off_peak_curriculum.zip` and `ppo_off_peak_no_curriculum.zip`:
  1,000,000 steps each, same seed, curriculum on/off respectively) are NOT all mutually
  clean comparisons — the old one differs in both timestep budget and curriculum, so a
  difference against it proves nothing about curriculum specifically. **Avoid it**: only
  the matched pair (same seed, same budget, curriculum on vs. off) isolates curriculum's
  effect; label every result with its exact training config so this isn't lost later, and
  don't let the three-way "new vs. old" framing imply something the data doesn't support.

- **Multiple concurrent SUMO/TraCI processes are new territory for this project** — until
  this session, only one ever ran at a time. TraCI auto-assigns each process's
  `--remote-port`, so collisions should be self-avoiding, but this combination (two
  offline trainings plus an on-demand live session plus benchmark runs, all potentially
  overlapping) hasn't been stress-tested. **Avoid it**: if a run ever fails with a
  TraCI connection error that doesn't reproduce on retry, suspect port contention under
  heavy concurrent load before assuming a logic bug.

- **Unbounded growth of `training/models/*.zip`.** Every live session (even a short demo
  click) and every offline run adds a new timestamped file that's never cleaned up; real
  usage will accumulate these indefinitely. Not a bug today (files are small, ~75-200KB),
  but **worth a retention policy** (e.g. keep the N most recent, or prune anything older
  than X days) before this becomes a tool used regularly, rather than after disk usage
  becomes a visible problem.

- **A future `stable-baselines3` upgrade could silently break loading old checkpoints.**
  `PPO.load()` isn't guaranteed forward-compatible across major SB3 versions. **Avoid
  it**: after any dependency upgrade, explicitly reload every checkpoint you still care
  about (as I did manually for `ppo_off_peak.zip` before trusting it in today's
  comparison) before assuming old results are still reproducible, rather than discovering
  a break only when a demo fails live.

## Status at end of session

- **M0 (setup):** complete, unchanged from before this session.
- **M1 (Midtown East scenario):** complete. Two real demand-generation bugs found and fixed
  (see "Bugs found and fixed" below).
- **M2 (fixed-time baseline + harness + results/charts):** complete. Real results in
  `docs/results/m3_fixed_time_vs_actuated/` (fixed-time rows).
- **M3 (actuated classic-adaptive controller):** complete, real comparison run.
- **M4 (RL):** environment, training script, and a trained model all working end-to-end;
  design explained in `docs/rl_design.md`. Honest result: underperforms both baselines with
  this bounded training budget, now at a demand level it wasn't trained on (items 1, 3, 11
  above). Not yet tuned — a real next step, not a dead end.
- **M5 (recording):** complete (`benchmark/recorder.py`). Three real recordings included
  (am_rush/actuated, off_peak/actuated, off_peak/rl_ppo) so the dashboard has real baseline
  AND real ML-controller traffic to show immediately.
- **M6 (dashboard):** backend and frontend both built and running — you've looked at it
  several times already and given feedback through multiple fix rounds: invisible roads (a
  real triangle-winding bug), too-slow playback (a real speed-calculation issue), per-lane
  detail/vehicle trails/signal-connector lines, and the gridlock root-cause investigation
  that led to the demand fix (item 1). Extended beyond the original spec with a **Live
  Training** tab (items 12-14 above) — watch a PPO policy actually train in real time
  against a live SUMO simulation, for consulting demos specifically. Still open: whether
  you want a React/r3f rewrite of the whole frontend.
- **M7 (portfolio polish):** not started. `docs/NEEDS_YOUR_INPUT.md` (this file) and
  `docs/results/` are the closest thing to a findings write-up so far; a real README/portfolio
  narrative pulling these together is still open.

All work is committed to git (`git log` has the full history with detailed commit messages
covering what changed and why for each milestone). Nothing is left uncommitted or in a broken
state — `uv run pytest tests/ -m ""` passes in full (89 tests) as of the last commit.

# Project results write-up

This is the honest results write-up PROJECT_SPEC.md's M7 milestone calls for. The raw,
chronological decision log (every judgment call, bug, and experiment as it happened) lives in
`docs/NEEDS_YOUR_INPUT.md`; the full numbers behind every claim below live in `docs/results/`.
This page just pulls the thread through all of it.

## The headline result

**On this network and with the training budgets tried so far, SUMO's built-in actuated
("classic adaptive") controller beats the trained RL agent on every metric, on both demand
profiles, and by a wide margin.**

| Profile | Controller | Avg. travel time | vs. actuated |
|---|---|---|---|
| am_rush | fixed-time | 196.1s | 36.5% worse |
| am_rush | **actuated** | **124.5s** | — |
| am_rush | RL (PPO, current model) | 722.3s | 82.8% worse |
| off_peak | fixed-time | 195.3s | 34.7% worse |
| off_peak | **actuated** | **127.6s** | — |
| off_peak | RL (PPO, current model) | 335.0s | 61.9% worse |

(3 seeds per controller; full tables, waiting time, queue length, throughput, and stops-per-
vehicle in `docs/results/m9_v2_network_curriculum_ablation_am_rush/` and
`docs/results/m8_v2_network_retrain_off_peak/`.)

That is not the result anyone sets out to get, and it's reported here exactly as measured,
because PROJECT_SPEC.md says to: *"report honestly where ML helps and where it doesn't... if
tuned fixed timing matches RL in some scenario, that is a valid and useful result."* Fixed-time
doesn't just match RL here — actuated, the simpler non-ML baseline, beats both. That's the
real finding, and the rest of this page is about why, and what was actually learned chasing it.

## Why actuated is a hard baseline, not a strawman

"Actuated" isn't a dumb placeholder — it's SUMO's gap-out/extension control, a decades-old,
well-understood method real cities actually run. It already reacts to live traffic per-lane.
Beating it requires a policy that's not just reactive but has learned something an actuated
controller can't express — anticipation across the full 30-intersection corridor, not just
one intersection's own queue. That's a much higher bar than beating fixed-time (which actuated
also clears by ~35% on both profiles, confirming the baseline comparison itself is sound — see
`docs/results/m3_fixed_time_vs_actuated/`), and it's the bar RL hasn't cleared yet.

## The RL approach

One PPO policy (Stable-Baselines3), shared across all 30 signalized intersections via a custom
`VecEnv` where every intersection is a sub-environment slot stepping one shared SUMO simulation
in lockstep — the standard parameter-sharing approach to multi-intersection control without
needing a full MARL framework. Observations and actions are padded to the network-wide max
(largest phase count, largest link count) since intersections differ in shape. Reward is
negative accumulated waiting time on each intersection's own incoming lanes. A `SafetyGate`
enforces minimum/maximum green and yellow/all-red clearance on every controller, RL included —
the policy can only *propose* a phase, never force an unsafe one. Full design rationale in
`docs/rl_design.md`.

## What actually moved the number, and what didn't

Four real attempts were made to close the gap, each with an honest result:

**1. More training alone — mixed, not a reliable fix.** Resuming training 5x past the original
budget (1.23M cumulative timesteps) helped the off_peak model (389s to 335s travel time) but
made the am_rush model *worse* (711s to 781s). More steps is not a dependable lever on its own —
see `docs/results/m8_v2_network_retrain_off_peak/` and `docs/results/m8_v2_network_retrain_am_rush/`.

**2. Curriculum learning (hold demand low until the policy masters it, then ramp up) — the
answer depends on how hard the task is, and that itself took real investigation to show.**
First ablation, on an earlier, smaller 13-intersection version of the network
(`docs/results/m5_rl_curriculum_vs_baselines_off_peak/`,
`docs/results/m6_rl_curriculum_vs_baselines_am_rush/`): curriculum vs. no-curriculum came out
*bit-for-bit identical* on off_peak. Rather than wave that off as "curriculum doesn't matter,"
it was checked directly — the two trained models have genuinely different weights (different
MD5s, 48.6% action agreement on random inputs) — and traced to the cause: on real off_peak
traffic the two models agree 93% of the time simply because 93% of decision points have zero
vehicles present to discriminate on, and `SafetyGate`'s minimum-green timing absorbs almost
every remaining disagreement into the same realized outcome anyway. Off_peak is too light to
give any policy room to express a different strategy, a genuine finding about the *task*, not
a null result about curriculum. On am_rush (enough real traffic for control to matter),
curriculum came out numerically *worse* than no-curriculum (179.2s vs. 170.9s) — but that 5%
gap was smaller than curriculum's own seed-to-seed spread, so the honest conclusion was "no
demonstrated benefit here," not "curriculum hurts."

**3. The network got rebuilt, bigger and harder, and the curriculum answer flipped.** The
network was rebuilt from 13 to 30 signalized intersections (fixing a real gridlock bug along
the way: Madison/3rd Ave was starving for green time because of an OSM data gap, not just
heavy demand). Rerunning the *exact same* curriculum ablation at full scale
(1,044,480 timesteps, same seed, same methodology) against this bigger network
(`docs/results/m9_v2_network_curriculum_ablation_off_peak/` and
`docs/results/m9_v2_network_curriculum_ablation_am_rush/`): off_peak is still a wash, same
explanation as before. But am_rush now shows curriculum **clearly winning**, 722.3s vs. 806.2s,
about 10.4% better, and this time the gap is more than double the model's own seed spread, not
smaller than it. The honest read: curriculum learning's benefit seems to scale with how hard
the control problem actually is, which lines up with what curriculum learning is for in the
RL literature generally. Caveat still standing: each arm used one training seed, so this is
real evidence, not proof. A confident answer needs 2-3 independent training seeds per
configuration, which is flagged as open follow-up work.

**4. The best RL result found so far is now what's actually running.** The am_rush curriculum
model from that ablation (722.3s) replaced the earlier retrained model (781s) as the production
`ppo_am_rush.zip`; the superseded model is archived, not deleted. It's still 82.8% behind
actuated. "Best result found so far" and "competitive with the baseline" are different claims;
this project only makes the first one.

## What's still open

- **Multi-seed confirmation of the am_rush curriculum finding.** One training seed per arm
  isn't enough to call it settled.
- **RL still isn't competitive with actuated on either profile.** The gap narrowed on
  off_peak with more training, widened on am_rush before the curriculum fix, and nothing tried
  so far closes it outright. Likely next levers, untried: reward shaping (the literature's
  "pressure" reward, used by max-pressure control, was considered and deliberately deferred,
  see `docs/rl_design.md`), per-intersection action masking instead of the current modulo
  simplification, or simply a training budget an order of magnitude larger than anything run
  so far.
- **A React/react-three-fiber rewrite of the dashboard frontend** (currently plain Three.js),
  tracked separately in `docs/NEEDS_YOUR_INPUT.md`.

See `docs/NEEDS_YOUR_INPUT.md` for the complete, unfiltered chronological log this page was
distilled from: every judgment call, every bug, every number, in the order they happened.

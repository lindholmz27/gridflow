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
| am_rush | RL (PPO, masked actions) | 692.7s | 82.0% worse |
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

Six real attempts were made to close the gap, each with an honest result:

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
this project only makes the first one. (This has since been superseded again -- see item 6 below.)

**5. Action masking fixed a real bug — it helps at smaller budgets, but the advantage closes
at full scale.** Intersections with fewer than the network-wide max green phases decoded the
policy's action via `action_index % own_phase_count` in `training/env.py`, silently aliasing
distinct policy actions onto the same real phase at those intersections. Proper action masking
(`sb3-contrib`'s `MaskablePPO`, with a new `action_masks()` method on the env) fixes this — a
genuine correctness fix, not a hyperparameter tweak.

A matched-budget sweep (245,760 timesteps, seed 0, off_peak;
`docs/results/m10_sweep_off_peak/`) isolated masking, reward shape, and hyperparameters as
separate variables. Masking alone: 389.0s to 363.7s mean travel time (6.5% better), and
cross-seed variance dropped sharply (standard deviation 29.6s to 4.2s) — the clearest finding
of the sweep. A "pressure" reward (the max-pressure formulation previously deferred as future
work on this page) was tried in the same sweep and made results worse, not better. Tuned
hyperparameters helped modestly (389.0s to 380.8s), less than masking.

The winning masked configuration was then scaled to the full production training budget
(~1.1M timesteps, matching the budget used for this project's other full-scale ablations) to
see whether the masking advantage holds or grows at scale. It does neither — it closes.
`docs/results/m11_sweep_off_peak_scaled/` (3 seeds, off_peak):

| Controller | Mean travel time (s) | SD |
|---|---|---|
| actuated | 127.6 | 8.2 |
| fixed_time | 195.3 | 1.2 |
| RL masked, 245,760 steps | 363.7 | 4.2 |
| RL masked, ~1.1M steps | 334.3 | 1.4 |
| RL production (unmasked, current ppo_off_peak.zip) | 335.0 | 0.2 |

At full training budget the masked and unmasked policies land at essentially the same
performance (334.3s vs 335.0s — within noise), both still about 2.6x worse than actuated.
Honest reading: masking's real, reproducible benefit is sample efficiency and training
consistency at smaller budgets, not a higher ceiling. The aliasing bug was real and worth
fixing, but it is not the explanation for why RL loses to actuated here.

The masked model was deliberately **not promoted** to replace the production `ppo_off_peak.zip`
— it ties, not beats, the existing model on the metric that matters (mean travel time), so
there was no clear case to swap it in. It's documented here as a completed experiment, not
adopted. (off_peak only -- see item 6 for the am_rush result, which came out differently.)

**6. The am_rush masking retest came out differently from off_peak -- a real improvement, not
a tie, and it was promoted.** The same matched-budget methodology was repeated on am_rush: a
masked model trained for 1,044,480 timesteps (seed 0, curriculum on), the exact same budget and
config as the production `ppo_am_rush.zip`. Compared against baselines and the production model
(3 seeds, `docs/results/m12_sweep_am_rush_masked/`):

| Controller | Mean travel time (s) | SD |
|---|---|---|
| actuated | 124.5 | 7.2 |
| fixed_time | 196.1 | 0.8 |
| RL masked, 1.04M steps | 692.7 | 11.2 |
| RL production (unmasked, former `ppo_am_rush.zip`) | 722.3 | 38.8 |

Masked beat production by 4.1% on mean travel time, with about 3.5x lower cross-seed variance
(standard deviation 11.2 vs 38.8). Unlike off_peak, this was a real enough improvement that the
masked model WAS promoted to production -- `training/models/ppo_am_rush.zip` is now this masked
model; the superseded unmasked model is archived at
`training/models/ppo_am_rush_unmasked_backup.zip`, not deleted. Note for anyone running this
model through the benchmark harness or controllers/rl.py: it must be loaded with
`algo="maskable_ppo"`, not the "ppo" default, or it will fail to load/predict correctly. Still
82.0% behind actuated -- the structural gap to actuated remains, same as everywhere else in this
project.

## What's still open

- **Multi-seed confirmation of the am_rush curriculum finding.** One training seed per arm
  isn't enough to call it settled.
- **RL still isn't competitive with actuated on either profile.** The gap narrowed on
  off_peak with more training, widened on am_rush before the curriculum fix, and nothing tried
  so far closes it outright. A remaining untried lever is simply a training budget an order
  of magnitude larger than anything run so far.
- **A React/react-three-fiber rewrite of the dashboard frontend** (currently plain Three.js),
  tracked separately in `docs/NEEDS_YOUR_INPUT.md`.

See `docs/NEEDS_YOUR_INPUT.md` for the complete, unfiltered chronological log this page was
distilled from: every judgment call, every bug, every number, in the order they happened.

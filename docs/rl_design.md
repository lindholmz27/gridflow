# M4 RL design

This document explains the RL design choices for the traffic-signal agent, per the project's
working agreement (important concepts get a short "what and why," not a tutorial). **These are
decisions made autonomously while the owner was away — flagged for review, not final.**

## Architecture: shared-policy VecEnv, not PettingZoo

PROJECT_SPEC.md section 7 asks for "one agent per intersection sharing a policy." The
established-tool way to train that with Stable-Baselines3 is a custom `VecEnv`
(`stable_baselines3.common.vec_env.VecEnv`): each of the ~17 signalized intersections is one
"sub-environment" slot, but all slots step the **same underlying SUMO simulation** in lockstep —
one `traci.simulationStep()` sequence serves every intersection's decision interval at once. SB3's
PPO trains a single shared policy across all `num_envs` slots natively; this *is* parameter
sharing across intersections, using only Gymnasium/SB3 primitives (no PettingZoo/SuperSuit
dependency needed for this scope).

Alternative considered and rejected: round-robin, one intersection decided per `step()` call. This
would mean a given intersection only gets to act once every ~17 decision intervals (with 17
intersections), far slower than real responsive control — SafetyGate's max-green forces eventual
rotation regardless, but that's a fallback, not adaptive behavior. Rejected in favor of lockstep
VecEnv, which lets every intersection decide every interval.

## Observation and action space (padded for heterogeneous intersections)

Intersections have different numbers of phases and controlled lanes. A shared policy needs a
fixed-size space, so observations/actions are padded to the network-wide maximum (a standard
parameter-sharing MARL technique):

- `MAX_GREEN_PHASES`: the largest number of *green* phases any intersection has (measured: 3,
  across the 13 signalized intersections in the real Midtown East network — one has 3, the rest
  have 1-2). Transition phases (yellow/all-red) are excluded: `SafetyGate.request_phase_change`
  only ever accepts a green target, so the action space only needs to represent green choices.
- `MAX_LINKS`: the largest number of controlled links (positions in a signal's state string,
  e.g. `"GrGr"` has 4) any intersection has (measured: 28).
- **Observation** (`Box`, shape `(MAX_LINKS + MAX_GREEN_PHASES + 1,)`): halting-vehicle count per
  controlled link's lane (zero-padded past that intersection's own link count — several links can
  share one lane; use whatever `traci.trafficlight.getControlledLanes` returns per state-string
  position, consistent with how `SafetyGate` already indexes state strings), one-hot *current
  green phase, by its position among that intersection's own green phases* (zero-padded past its
  own green-phase count), normalized time-in-current-phase (`elapsed / max_green_s`, in `[0, 1]`).
- **Action** (`Discrete(MAX_GREEN_PHASES)`): an index into that intersection's own green phases
  specifically (0 = its first green phase, 1 = its second, etc.), clipped via
  `index % own_green_phase_count` if the intersection has fewer than `MAX_GREEN_PHASES` — a
  pragmatic simplification (action masking would be more correct but adds real complexity for a
  v1 scope; noted here for a future revision). The environment maps this green-phase-local index
  to the real phase index in the program's full phase list (which also contains yellow/all-red
  phases) before calling `SafetyGate.request_phase_change`, since that's what it expects.

## Reward

`reward = -(sum of waiting time accumulated on this intersection's incoming lanes during the
decision interval)`. Directly matches PROJECT_SPEC.md's suggested "reduction in waiting time,"
and is simple to reason about. Alternative considered: a "pressure" reward (queue imbalance
between incoming/outgoing), which is more theoretically grounded (and is what max-pressure, the
NOT-chosen classic-adaptive method, is built around) — reasonable future experiment, not the v1
default since the owner picked actuated control (not max-pressure) specifically for simplicity.

## Decision interval

Agents decide every **10 simulated seconds** (not every simulation step). Matches typical
traffic-signal RL practice (sub-second control isn't physically meaningful for actuating real
signals) and keeps the episode length (and therefore training time) manageable. `SafetyGate.step()`
still runs every single simulation step within that interval, so min/max-green and yellow/all-red
clearance are enforced continuously, not just at decision points.

## Algorithm

PPO (Stable-Baselines3), per PROJECT_SPEC.md's own suggestion. PPO handles discrete action spaces
natively, is comparatively forgiving of reward-scale/hyperparameter choices relative to DQN, and
is SB3's best-supported algorithm for custom VecEnvs.

## Safety

Every phase change request goes through the same `controllers.base.SafetyGate` the fixed-time and
actuated controllers conceptually sit alongside (fixed-time and actuated don't call it, since they
delegate to SUMO's native programs — but the RL environment, which actively overrides phases, does
call it for every action). This is a hard requirement (PROJECT_SPEC.md section 6: "An ML agent must
never be able to produce unsafe or unrealistic signal sequences") — the RL action space only ever
*proposes* a phase; `SafetyGate.request_phase_change` decides whether and when it's actually safe
to apply, inserting yellow/all-red clearance automatically. A rejected request (e.g. minimum green
not yet elapsed) is simply a no-op for that interval, not an error.

## Training scope (v1)

Given this is being built unsupervised, the initial training run is intentionally bounded (a
modest number of timesteps — see `training/train.py`'s default) to prove the full pipeline works
end-to-end and produce a real, comparable result, not to find a maximally-tuned policy. Scaling up
training length/hyperparameters is a natural follow-up once the owner confirms the design choices
above are the ones they want.

## Curriculum (v2): mastery-gated, not time-gated

The v1 run trained at the profile's full demand level from step one and lost to both baselines
(`docs/results/m4_rl_vs_baselines_off_peak/`). The owner's own suggestion for improving this: hold
demand at a constant, easier level until the policy has actually learned to control it well, then
raise demand — rather than a fixed training-length schedule.

This is implemented in `training/curriculum.py`'s `MasteryTracker` + `MasteryCurriculumVecEnv`,
used by `training/train.py` (on by default, `--no-curriculum` to disable). Demand starts at 20% of
the profile's full rate (five stages: 20/40/60/80/100%, same thinned-route-file mechanism as the
dashboard's live training feature) and advances once `--curriculum-min-episodes` episodes have run
at the current stage *and* `--curriculum-patience` episodes have passed without a new best episode
reward — i.e. the reward has plateaued at this demand level, not "a fixed amount of time has
passed."

This is a genuinely different mechanism from the live-training dashboard's curriculum
(`dashboard/backend/training_stream.py`'s `_CurriculumVecEnv`), which advances on a *time* schedule
instead — deliberately, since a live consulting demo needs a predictable runtime ("you'll see full
demand within N minutes"), which a plateau-detection rule can't promise. Offline training has no
such constraint, so performance-gating is the more principled choice here. The two share the
route-file-thinning and stage-building code (`training/curriculum.py`) but have independent,
differently-triggered VecEnv subclasses rather than one general-purpose abstraction — each
advancement rule is simple on its own; a shared base class to unify two three-line `reset()`
overrides wasn't worth the indirection.

A real bug worth recording: the first implementation never wrapped the training env in SB3's
`VecMonitor`, which is what actually tags each step's `info` dict with `"episode"` when one
finishes. Without it, the curriculum callback never saw a completed episode and silently never
advanced past the first (20%) stage, no matter how long training ran — caught by a manual smoke
test (`--curriculum-min-episodes 1 --curriculum-patience 1`, which should advance almost
immediately) logging zero stage advances over 150s of training, rather than by code review alone.

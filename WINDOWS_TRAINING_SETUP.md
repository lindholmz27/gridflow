# Running the GridFlow RL training on Windows

This package has everything needed to run the 4 retraining jobs on a Windows PC: source
code, the already-built Midtown East network/demand files (at the new, realistic demand
level), and dependency manifests. It does NOT include `.venv`, the dashboard frontend,
old archived models, or the raw OSM extract used to build the network originally -- none
of that is needed to run training, and they're too large to email.

## 1. Install SUMO

Download and run the official Windows installer: https://sumo.dlr.de/docs/Downloads.html

Note the install path (the default is usually `C:\Program Files (x86)\Eclipse\Sumo`).
You'll need it in step 3.

## 2. Install uv

Follow the Windows instructions here: https://docs.astral.sh/uv/getting-started/installation/

`uv` will handle getting the right Python version itself -- no separate Python install
needed.

## 3. Extract this zip and set up `.env`

Extract the zip anywhere, e.g. `C:\GridFlow`. Inside that folder:

1. Copy `.env.example` to a new file named `.env`.
2. Edit `.env` and set both paths to match your actual SUMO install from step 1, e.g.:

   ```
   SUMO_HOME=C:\Program Files (x86)\Eclipse\Sumo
   SUMO_BIN=C:\Program Files (x86)\Eclipse\Sumo\bin
   ```

## 4. Install dependencies

Open a terminal (PowerShell or Command Prompt) in the extracted folder and run:

```
uv sync
```

## 5. Verify the setup works

```
uv run python scripts/check_setup.py
```

This should print `OK: trivial SUMO simulation ran via TraCI...`. If it errors, the
`.env` paths are almost certainly wrong -- double check them against where SUMO actually
installed.

## 6. Run the 4 training jobs

These are the exact 4 runs that were in progress on the Mac before being interrupted by a
power issue -- starting fresh from 0 steps, matched budget, same seeds. Each takes
roughly 1-2 hours depending on your CPU; running all 4 at once in parallel is fine (that's
what was being done before) if your machine can handle it, or run them one at a time if
you'd rather not max out the CPU the whole time.

Open 4 separate terminal windows (or run them one after another) in the extracted folder:

```
uv run python training/train.py --profile off_peak --algo ppo --reward waiting --seed 0 --total-timesteps 1044480 --out training/models/sweep/v2demand_off_peak_ppo.zip
```

```
uv run python training/train.py --profile off_peak --algo maskable_ppo --reward waiting --seed 0 --total-timesteps 1044480 --out training/models/sweep/v2demand_off_peak_maskable.zip
```

```
uv run python training/train.py --profile am_rush --algo ppo --reward waiting --seed 0 --total-timesteps 1044480 --out training/models/sweep/v2demand_am_rush_ppo.zip
```

```
uv run python training/train.py --profile am_rush --algo maskable_ppo --reward waiting --seed 0 --total-timesteps 1044480 --out training/models/sweep/v2demand_am_rush_maskable.zip
```

Each prints progress periodically (timesteps and elapsed time) and saves its model to the
`--out` path only once, at the very end -- there's no partial save, so same rule as
before: don't let the PC sleep or lose power mid-run, or that run's progress is lost.

## 7. Send the results back

Once all 4 finish, you'll have 4 `.zip` files in `training/models/sweep/`. Zip up just
that `training/models/sweep/` folder (it'll be small, a few hundred KB total -- these are
just trained policy weights, not big files) and send it back the same way you got this
package. That's all that's needed to continue -- benchmarking them, picking winners,
regenerating the dashboard recordings, and rewriting the results docs all happens on the
other end once those 4 files are back.

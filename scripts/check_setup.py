"""M0 verification: confirm SUMO + TraCI are wired up by stepping a trivial simulation.

Run with: uv run python scripts/check_setup.py
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from scenarios.config import sumo_executable_name

load_dotenv()

sumo_home = os.environ.get("SUMO_HOME")
if not sumo_home:
    sys.exit("SUMO_HOME not set. Copy .env.example to .env and fill in your SUMO install path.")

sys.path.append(str(Path(sumo_home) / "tools"))
import traci  # noqa: E402

SUMO_BIN = Path(os.environ["SUMO_BIN"]) / sumo_executable_name("sumo")
SCENARIO = Path(__file__).parent.parent / "scenarios" / "_m0_smoketest" / "sumo.sumocfg"

traci.start([str(SUMO_BIN), "-c", str(SCENARIO)])

seen_vehicle = False
step = 0
while traci.simulation.getMinExpectedNumber() > 0 and step < 200:
    traci.simulationStep()
    if traci.simulation.getDepartedIDList():
        seen_vehicle = True
    step += 1

traci.close()

if seen_vehicle:
    print(f"OK: trivial SUMO simulation ran via TraCI, vehicle departed, {step} steps.")
else:
    sys.exit("FAIL: simulation ran but no vehicle ever departed.")

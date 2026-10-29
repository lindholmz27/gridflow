import os
import sys
from pathlib import Path
from types import ModuleType

from dotenv import load_dotenv


STATIC_PROGRAM_ID = "0"


def _traci() -> ModuleType:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    sumo_home = os.environ.get("SUMO_HOME")
    if not sumo_home:
        raise RuntimeError(
            "SUMO_HOME not set. Copy .env.example to .env and fill in your SUMO install path."
        )
    tools = str(Path(sumo_home) / "tools")
    if tools not in sys.path:
        sys.path.append(tools)
    import traci

    return traci


class FixedTimeController:
    """Run the imported SUMO static programs, explicitly selected rather than assumed.

    A scenario may load other programs for the same traffic lights as additional-files
    (e.g. an "actuated" program alongside the base static one) — SUMO activates
    whichever program was loaded last by default, not necessarily the static one, so
    this must select STATIC_PROGRAM_ID explicitly on reset() rather than leaving
    whatever happens to already be active in place.
    """

    def reset(self, tls_ids: list[str]) -> None:
        light = _traci().trafficlight
        for tls_id in tls_ids:
            programs = {logic.programID for logic in light.getAllProgramLogics(tls_id)}
            if STATIC_PROGRAM_ID not in programs:
                raise RuntimeError(
                    f"Traffic light '{tls_id}' has no program '{STATIC_PROGRAM_ID}' "
                    f"(found: {sorted(programs)})."
                )
            light.setProgram(tls_id, STATIC_PROGRAM_ID)

    def step(self, sim_time: float) -> None:
        pass

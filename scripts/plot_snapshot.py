"""Static visual sanity check: plots the network and vehicle positions at a few
simulated moments, without needing sumo-gui/netedit (useful since their X11/FOX
GUI toolkit has proven unreliable in this environment).

Run with: uv run python scripts/plot_snapshot.py
"""

import os
import sys
from pathlib import Path

import matplotlib.pyplot as plt
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

sumo_home = os.environ.get("SUMO_HOME")
if not sumo_home:
    sys.exit("SUMO_HOME not set. Copy .env.example to .env and fill in your SUMO install path.")
sys.path.append(str(Path(sumo_home) / "tools"))
import sumolib  # noqa: E402
import traci  # noqa: E402

STATE_COLORS = {"moving": "#4ade80", "slowing": "#fbbf24", "stopped": "#f87171"}
SNAPSHOT_TIMES = [900, 1500, 2400, 3600]  # warmup end, then 3 points through am_rush

SCENARIO_YAML = ROOT / "scenarios" / "midtown_east" / "scenario.yaml"
NET_PATH = ROOT / "scenarios" / "midtown_east" / "network" / "net.net.xml"
SUMOCFG = ROOT / "scenarios" / "midtown_east" / "_snapshot_preview.sumocfg"
OUT_PATH = ROOT / "docs" / "am_rush_snapshot.png"


def vehicle_state(speed: float, max_speed: float) -> str:
    if speed < 0.1:
        return "stopped"
    if speed < 0.5 * max_speed:
        return "slowing"
    return "moving"


def main() -> None:
    sys.path.append(str(ROOT))
    from scenarios.config import load_scenario, write_sumocfg, sumo_executable_name

    scenario = load_scenario(SCENARIO_YAML)
    write_sumocfg(scenario, "am_rush", SUMOCFG)

    net = sumolib.net.readNet(str(NET_PATH))
    sumo_bin = Path(os.environ["SUMO_BIN"]) / sumo_executable_name("sumo")

    fig, axes = plt.subplots(1, len(SNAPSHOT_TIMES), figsize=(22, 6), facecolor="#0b0f14")

    traci.start([str(sumo_bin), "-c", str(SUMOCFG)])
    snapshots = {}
    try:
        next_targets = list(SNAPSHOT_TIMES)
        while next_targets and traci.simulation.getMinExpectedNumber() >= 0:
            t = traci.simulation.getTime()
            if t >= next_targets[0]:
                target = next_targets.pop(0)
                points = []
                for veh_id in traci.vehicle.getIDList():
                    x, y = traci.vehicle.getPosition(veh_id)
                    speed = traci.vehicle.getSpeed(veh_id)
                    max_speed = traci.vehicle.getAllowedSpeed(veh_id) or 1.0
                    points.append((x, y, vehicle_state(speed, max_speed)))
                snapshots[target] = points
            if t > SNAPSHOT_TIMES[-1]:
                break
            traci.simulationStep()
    finally:
        traci.close()

    for ax, t in zip(axes, SNAPSHOT_TIMES):
        ax.set_facecolor("#0b0f14")
        for edge in net.getEdges():
            for lane in edge.getLanes():
                xs, ys = zip(*lane.getShape())
                ax.plot(xs, ys, color="#2a3542", linewidth=1.2, zorder=1)
        points = snapshots.get(t, [])
        for color_name in ("moving", "slowing", "stopped"):
            xs = [p[0] for p in points if p[2] == color_name]
            ys = [p[1] for p in points if p[2] == color_name]
            ax.scatter(xs, ys, s=10, color=STATE_COLORS[color_name], zorder=2, label=color_name)
        ax.set_title(f"t={t}s ({len(points)} vehicles)", color="white", fontsize=10)
        ax.set_aspect("equal")
        ax.axis("off")

    axes[0].legend(loc="upper left", fontsize=8, facecolor="#0b0f14", labelcolor="white")
    fig.suptitle("Midtown East — am_rush — vehicle positions at 4 snapshots", color="white")
    fig.tight_layout()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_PATH, dpi=150, facecolor=fig.get_facecolor())
    print(f"Saved: {OUT_PATH}")


if __name__ == "__main__":
    main()

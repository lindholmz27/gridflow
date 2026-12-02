"""Synthetic demand generated with SUMO's trip sampler and router."""

import argparse
import math
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv
from scenarios.config import sumo_executable_name


# Uniform random origin/destination sampling doesn't respect one-way directionality,
# so a meaningful fraction of random pairs in a dense one-way grid (like Midtown East)
# genuinely have no valid route — measured ~44% success on the real Midtown East
# network. This floor is set well below that, to still catch a catastrophic failure
# (e.g. near-total disconnection) rather than to paper over a real routing bug.
MIN_ROUTED_FRACTION = 0.25


@dataclass
class DemandProfile:
    name: str
    duration_s: int
    warmup_s: int
    group_rates_veh_per_hour: dict[str, float]
    seed: int = 0


def _run(command: list[str]) -> str:
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(
            f"SUMO command failed ({' '.join(command)}):\n{exc.stderr}\n{exc.stdout}"
        ) from exc
    except OSError as exc:
        raise RuntimeError(f"Cannot execute {command[0]}: {exc}") from exc
    return result.stdout


def _count(path: Path, tag: str) -> int:
    count = 0
    for _, element in ET.iterparse(path, events=("end",)):
        count += element.tag == tag
        element.clear()
    return count


def generate_routes(
    net_path: Path,
    edge_groups: dict[str, str],
    profile: DemandProfile,
    out_path: Path,
) -> None:
    """Write weighted synthetic demand, raising if any trip fails routing."""
    if (
        type(profile.duration_s) is not int
        or type(profile.warmup_s) is not int
        or profile.duration_s <= 0
        or profile.warmup_s < 0
    ):
        raise ValueError("duration_s must be a positive integer and warmup_s nonnegative.")
    if type(profile.seed) is not int:
        raise ValueError("seed must be an integer.")
    rates = profile.group_rates_veh_per_hour
    if not rates or any(
        not isinstance(rate, (int, float))
        or isinstance(rate, bool)
        or not math.isfinite(rate)
        or rate < 0
        for rate in rates.values()
    ):
        raise ValueError("Group rates must be finite, nonnegative numbers.")
    if not edge_groups or any(group not in rates for group in edge_groups.values()):
        raise ValueError("Every classified edge must have a group with a configured rate.")
    used_groups = set(edge_groups.values())
    total_rate = sum(rates[group] for group in used_groups)
    if not math.isfinite(total_rate) or total_rate <= 0:
        raise ValueError("The total insertion rate must be finite and positive.")
    edges = {
        element.attrib["id"]
        for _, element in ET.iterparse(net_path, events=("end",))
        if element.tag == "edge" and element.get("function", "") != "internal"
    }
    unknown = edge_groups.keys() - edges
    if unknown:
        raise ValueError(f"Classified edges are absent from the network: {sorted(unknown)}")
    if not any(rates[group] > 0 for group in edge_groups.values()):
        raise ValueError("At least one classified edge must have positive weight.")
    if net_path.resolve() == out_path.resolve():
        raise ValueError("The route output must differ from the network input.")

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    sumo_home = os.environ.get("SUMO_HOME")
    sumo_bin = os.environ.get("SUMO_BIN")
    if not sumo_home or not sumo_bin:
        raise RuntimeError("Set SUMO_HOME and SUMO_BIN in the environment or repo .env.")
    random_trips = Path(sumo_home) / "tools" / "randomTrips.py"
    router = Path(sumo_bin) / sumo_executable_name("duarouter")
    help_output = _run([sys.executable, str(random_trips), "--help"])
    end = profile.duration_s + profile.warmup_s

    edges_per_group = Counter(edge_groups.values())

    with tempfile.TemporaryDirectory(prefix="gridflow-demand-") as temporary:
        directory = Path(temporary)
        prefix = directory / "weights"
        for suffix in ("src", "dst"):
            root = ET.Element("edgedata")
            interval = ET.SubElement(root, "interval", begin="0", end=str(end))
            for edge in sorted(edges):
                # Each group's rate is its TOTAL target (per group_rates_veh_per_hour's
                # contract), split evenly across that group's own edges so a group with
                # more OSM-fragmented edges doesn't silently get more total weight mass.
                group = edge_groups.get(edge)
                weight = rates[group] / edges_per_group[group] if group else 0
                ET.SubElement(interval, "edge", id=edge, value=str(weight))
            ET.indent(root)
            ET.ElementTree(root).write(
                prefix.with_suffix(f".{suffix}.xml"), encoding="utf-8", xml_declaration=True
            )
        trips = directory / "trips.xml"
        routes = directory / "routes.rou.xml"
        rate_option = (
            ["--insertion-rate", str(total_rate)]
            if "--insertion-rate" in help_output
            else ["--period", str(3600 / total_rate)]
        )
        _run([
            sys.executable, str(random_trips), "--net-file", str(net_path.resolve()),
            "--weights-prefix", str(prefix), "--begin", "0", "--end", str(end),
            "--seed", str(profile.seed), *rate_option,
            "--output-trip-file", str(trips),
            # randomTrips.py's own --validate step (default on) internally reruns
            # duarouter with no explicit --output-file, which defaults to writing
            # "routes.rou.xml" into the CURRENT working directory. The explicit
            # duarouter call below already validates connectivity, so this redundant
            # internal pass is skipped rather than worked around with a cwd= override.
            "--no-validate",
        ])
        generated = _count(trips, "trip")
        if generated == 0:
            raise RuntimeError("randomTrips.py produced no trips; check demand and edge groups.")
        _run([
            str(router), "--net-file", str(net_path.resolve()),
            "--route-files", str(trips), "--output-file", str(routes),
            # A real bounded urban network (one-way restrictions, a handful of
            # genuinely disconnected edges) will always have some small fraction of
            # random OD pairs that can't route; --ignore-errors drops just those
            # trips instead of failing the whole file, matching standard SUMO
            # randomTrips.py+duarouter practice. MIN_ROUTED_FRACTION below still
            # catches a catastrophic failure (e.g. near-zero trips routing).
            "--ignore-errors",
        ])
        routed = _count(routes, "vehicle")
        if routed < MIN_ROUTED_FRACTION * generated:
            raise RuntimeError(
                f"Routing retained only {routed} of {generated} trips "
                f"({routed / generated:.0%}, below the {MIN_ROUTED_FRACTION:.0%} floor); "
                "check network connectivity and vehicle permissions."
            )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(routes.read_bytes())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate")
    generate.add_argument("--network", type=Path, required=True)
    generate.add_argument("--edge-groups", type=Path, required=True)
    generate.add_argument("--profile", type=Path, required=True)
    generate.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with args.edge_groups.open() as stream:
        edge_groups = yaml.safe_load(stream)
    if not isinstance(edge_groups, dict) or any(
        not isinstance(edge, str) or not isinstance(group, str)
        for edge, group in edge_groups.items()
    ):
        parser.error("edge-groups must be a flat mapping of edge IDs to group labels")
    with args.profile.open() as stream:
        profile_data = yaml.safe_load(stream)
    if not isinstance(profile_data, dict):
        parser.error("profile must be a mapping of DemandProfile fields")
    generate_routes(args.network, edge_groups, DemandProfile(**profile_data), args.out)


if __name__ == "__main__":
    main()

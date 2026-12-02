"""Seeded street-to-street coverage demand routed with SUMO."""

import os
import random
import tempfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv

from scenarios.config import sumo_executable_name
from scenarios.demand import MIN_ROUTED_FRACTION, _count, _run


def generate_comprehensive_trips(
    net_path: Path, edge_groups: dict[str, str], duration_s: int, warmup_s: int,
    seed: int, out_path: Path,
) -> None:
    """Attempt one random-edge trip for every ordered pair of distinct streets."""
    if (
        type(duration_s) is not int or type(warmup_s) is not int
        or duration_s <= 0 or warmup_s < 0
    ):
        raise ValueError("duration_s must be a positive integer and warmup_s nonnegative.")
    if type(seed) is not int:
        raise ValueError("seed must be an integer.")
    if not edge_groups or any(
        not isinstance(edge, str) or not edge or not isinstance(street, str) or not street
        for edge, street in edge_groups.items()
    ):
        raise ValueError("edge_groups must map edge IDs to non-empty street names.")
    if len(set(edge_groups.values())) < 2:
        raise ValueError("At least two distinct streets are required.")
    edges = {
        element.attrib["id"]
        for _, element in ET.iterparse(net_path, events=("end",))
        if element.tag == "edge" and element.get("function", "") != "internal"
    }
    unknown = edge_groups.keys() - edges
    if unknown:
        raise ValueError(f"Classified edges are absent from the network: {sorted(unknown)}")
    if net_path.resolve() == out_path.resolve():
        raise ValueError("The route output must differ from the network input.")

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    sumo_home = os.environ.get("SUMO_HOME")
    sumo_bin = os.environ.get("SUMO_BIN")
    if not sumo_home or not sumo_bin:
        raise RuntimeError("Set SUMO_HOME and SUMO_BIN in the environment or repo .env.")
    router = Path(sumo_bin) / sumo_executable_name("duarouter")
    by_street: dict[str, list[str]] = defaultdict(list)
    for edge, street in sorted(edge_groups.items()):
        by_street[street].append(edge)
    rng = random.Random(seed)
    end = warmup_s + duration_s
    root = ET.Element("routes")
    for origin in sorted(by_street):
        for destination in sorted(by_street):
            if origin == destination:
                continue
            ET.SubElement(root, "trip", {
                "id": str(len(root)),
                "depart": str(rng.randrange(end)),
                "from": rng.choice(by_street[origin]),
                "to": rng.choice(by_street[destination]),
            })
    root[:] = sorted(root, key=lambda trip: int(trip.attrib["depart"]))
    generated = len(root)
    with tempfile.TemporaryDirectory(prefix="gridflow-comprehensive-demand-") as temporary:
        trips = Path(temporary) / "trips.xml"
        routes = Path(temporary) / "routes.rou.xml"
        # SUMO line-per-element parsers require indented XML.
        ET.indent(root)
        ET.ElementTree(root).write(trips, encoding="utf-8", xml_declaration=True)
        _run([
            str(router), "--net-file", str(net_path.resolve()),
            "--route-files", str(trips), "--output-file", str(routes),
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

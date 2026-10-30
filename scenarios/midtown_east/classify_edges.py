import argparse
import os
import sys
from pathlib import Path
from types import ModuleType

import yaml
from dotenv import load_dotenv


AVENUE_NAMES = {"Madison Avenue", "Park Avenue", "Lexington Avenue", "3rd Avenue"}
CROSS_STREET_NAMES = {
    "East 49th Street",
    "East 50th Street",
    "East 51st Street",
    "East 52nd Street",
    "East 53rd Street",
    "East 54th Street",
    "East 55th Street",
    "East 56th Street",
    "East 57th Street",
    "East 58th Street",
}


def _sumolib() -> ModuleType:
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    sumo_home = os.environ.get("SUMO_HOME")
    if not sumo_home:
        raise RuntimeError(
            "SUMO_HOME not set. Copy .env.example to .env and fill in your SUMO install path."
        )
    tools = str(Path(sumo_home) / "tools")
    if tools not in sys.path:
        sys.path.append(tools)
    import sumolib

    return sumolib


def classify_edges(net_path: Path) -> dict[str, str]:
    """Classify named target streets, omitting edges with nonempty functions.

    The group label is the exact street name (e.g. "Park Avenue"), not a coarse
    "avenue"/"cross_street" bucket. OSM splits streets into very uneven numbers of
    edge fragments (Park Avenue alone has ~3-6x as many edges as Madison, Lexington,
    or 3rd here, from its median/multi-carriageway geometry); a demand generator that
    weights uniformly per edge within a coarse bucket would silently route most
    traffic onto whichever street happens to be the most fragmented. Grouping by
    actual street name lets the caller split demand evenly per real street instead.
    """
    net = _sumolib().net.readNet(str(net_path))
    groups: dict[str, str] = {}
    for edge in net.getEdges():
        if edge.getFunction() != "":
            continue
        name = edge.getName()
        if name in AVENUE_NAMES or name in CROSS_STREET_NAMES:
            groups[edge.getID()] = name
    return groups


def main() -> None:
    parser = argparse.ArgumentParser(description="Classify Midtown East street edges.")
    parser.add_argument("--network", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    groups = classify_edges(args.network)
    if args.network.resolve() == args.out.resolve():
        parser.error("the output must differ from the network input")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as stream:
        yaml.safe_dump(groups, stream, sort_keys=True)
    avenue_edges = sum(name in AVENUE_NAMES for name in groups.values())
    cross_edges = sum(name in CROSS_STREET_NAMES for name in groups.values())
    print(f"avenue: {avenue_edges} edges, cross_street: {cross_edges} edges")
    for name in sorted(AVENUE_NAMES | CROSS_STREET_NAMES):
        count = sum(n == name for n in groups.values())
        if count:
            print(f"  {name}: {count} edges")


if __name__ == "__main__":
    main()

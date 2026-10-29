import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def _sumolib():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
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


@dataclass
class ValidationIssue:
    severity: str
    message: str
    edge_id: str | None = None


@dataclass
class ValidationReport:
    issues: list[ValidationIssue]
    signalized_intersections: list[str]
    edge_count: int
    lane_count: int


_BOUNDARY_TOLERANCE_M = 60.0


def _analyze_network(net_path: Path) -> tuple[ValidationReport, list[str]]:
    sumolib = _sumolib()
    net = sumolib.net.readNet(str(net_path))
    edges = sorted(net.getEdges(), key=lambda edge: edge.getID())
    xmin, ymin, xmax, ymax = net.getBoundary()

    def near_boundary(node) -> bool:
        x, y = node.getCoord()
        return (
            x - xmin < _BOUNDARY_TOLERANCE_M
            or xmax - x < _BOUNDARY_TOLERANCE_M
            or y - ymin < _BOUNDARY_TOLERANCE_M
            or ymax - y < _BOUNDARY_TOLERANCE_M
        )
    by_endpoints: dict[tuple[str, str], list[sumolib.net.edge.Edge]] = {}
    for edge in edges:
        endpoints = (edge.getFromNode().getID(), edge.getToNode().getID())
        by_endpoints.setdefault(endpoints, []).append(edge)

    issues: list[ValidationIssue] = []
    directions: list[str] = []
    for edge in edges:
        edge_id = edge.getID()
        lanes = edge.getLaneNumber()
        if lanes == 0:
            issues.append(ValidationIssue("error", "Edge has no lanes.", edge_id))
        elif lanes > 4:
            issues.append(ValidationIssue(
                "warning", f"Unusually high lane count ({lanes}); check for an import artifact.", edge_id
            ))

        source, target = edge.getFromNode(), edge.getToNode()
        reverse_edges = by_endpoints.get((target.getID(), source.getID()), [])
        reverse_ids = ", ".join(reverse.getID() for reverse in reverse_edges) or "none (one-way)"
        directions.append(
            f"{edge_id} ({source.getID()} -> {target.getID()}): reverse edges: {reverse_ids}"
        )
        for reverse in reverse_edges:
            reverse_lanes = reverse.getLaneNumber()
            if edge_id < reverse.getID() and min(lanes, reverse_lanes) == 1 and max(lanes, reverse_lanes) >= 4:
                issues.append(ValidationIssue(
                    "warning",
                    f"Reverse edge {reverse.getID()} has a very different lane count "
                    f"({lanes} versus {reverse_lanes}); check for an import artifact.",
                    edge_id,
                ))

        for node in {source, target}:
            connected = set(node.getIncoming()) | set(node.getOutgoing())
            if not connected.difference({edge}):
                if near_boundary(node):
                    issues.append(ValidationIssue(
                        "warning",
                        f"Junction {node.getID()} has no other connected edges "
                        "(near the network boundary; expected for a cropped study area).",
                        edge_id,
                    ))
                else:
                    issues.append(ValidationIssue(
                        "error",
                        f"Junction {node.getID()} has no other connected edges "
                        "and is not near the network boundary; likely a real import gap.",
                        edge_id,
                    ))

    signals = sorted(node.getID() for node in net.getNodes() if node.getType() == "traffic_light")
    if not signals:
        issues.append(ValidationIssue("warning", "No signalized intersections found."))
    return ValidationReport(
        issues=issues,
        signalized_intersections=signals,
        edge_count=len(edges),
        lane_count=sum(edge.getLaneNumber() for edge in edges),
    ), directions


def validate_network(net_path: Path) -> ValidationReport:
    report, _ = _analyze_network(net_path)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a SUMO network.")
    parser.add_argument("net_path", type=Path)
    args = parser.parse_args()
    try:
        report, directions = _analyze_network(args.net_path)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Unable to read network: {exc}\n")

    print(f"Network: {args.net_path}")
    print(f"Edges: {report.edge_count}")
    print(f"Lanes: {report.lane_count}")
    print(f"Signalized intersections: {len(report.signalized_intersections)}")
    for node_id in report.signalized_intersections:
        print(f"  {node_id}")
    print("Directionality:")
    for direction in directions:
        print(f"  {direction}")
    for severity in ("error", "warning"):
        matching = [issue for issue in report.issues if issue.severity == severity]
        print(f"{severity.capitalize()}s: {len(matching)}")
        for issue in matching:
            prefix = f"[{issue.edge_id}] " if issue.edge_id is not None else ""
            print(f"  {prefix}{issue.message}")
    return int(any(issue.severity == "error" for issue in report.issues))


if __name__ == "__main__":
    sys.exit(main())

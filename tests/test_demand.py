import xml.etree.ElementTree as ET
from pathlib import Path

from scenarios.demand import DemandProfile, generate_routes


def test_generate_routes(tmp_path: Path) -> None:
    network = Path(__file__).resolve().parents[1] / "scenarios/_m0_smoketest/net.net.xml"
    edge_groups = {
        "A0A1": "fast",
        "A1B1": "fast",
        "B1B0": "slow",
        "B0A0": "slow",
    }
    profile = DemandProfile(
        name="test", duration_s=600, warmup_s=0,
        group_rates_veh_per_hour={"fast": 600, "slow": 200}, seed=42,
    )
    output = tmp_path / "demand.rou.xml"

    generate_routes(network, edge_groups, profile, output)

    assert output.is_file()
    root = ET.parse(output).getroot()
    vehicles = root.findall("vehicle")
    assert vehicles or root.findall("trip")
    route_edge_lists = []
    for vehicle in vehicles:
        route = vehicle.find("route")
        assert route is not None
        edges = route.attrib["edges"].split()
        assert edges[0] in edge_groups
        assert edges[-1] in edge_groups
        route_edge_lists.append(tuple(edges))

    # Regression guard: a bug in weight-file writing (missing ET.indent before
    # write, which broke sumolib's parse_fast line-per-element assumption) made
    # randomTrips.py silently ignore all weights and always pick the same single
    # edge for both source and destination. Real weighted sampling over several
    # vehicles should not collapse to one identical single-edge route every time.
    assert len(set(route_edge_lists)) > 1
    assert any(len(edges) > 1 for edges in route_edge_lists)

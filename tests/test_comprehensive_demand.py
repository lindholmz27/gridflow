import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from scenarios import comprehensive_demand
from scenarios.comprehensive_demand import generate_comprehensive_trips


@pytest.fixture
def network(tmp_path: Path) -> Path:
    source = Path(__file__).resolve().parents[1] / "scenarios/_m0_smoketest/net.net.xml"
    network = tmp_path / "net.net.xml"
    network.write_bytes(source.read_bytes())
    return network


@pytest.fixture
def edge_groups() -> dict[str, str]:
    return {
        "A0A1": "North Street", "A1B1": "East Street",
        "B1B0": "South Street", "B0A0": "West Street",
    }


def test_complete_pairs_and_departures(network: Path, edge_groups: dict[str, str], tmp_path: Path) -> None:
    output = tmp_path / "demand.rou.xml"
    generate_comprehensive_trips(network, edge_groups, 600, 100, 42, output)
    vehicles = ET.parse(output).getroot().findall("vehicle")
    streets = set(edge_groups.values())
    pairs = []
    for vehicle in vehicles:
        route = vehicle.find("route")
        assert route is not None
        edges = route.attrib["edges"].split()
        pairs.append((edge_groups[edges[0]], edge_groups[edges[-1]]))
    assert len(vehicles) == len(streets) * (len(streets) - 1)
    assert set(pairs) == {(a, b) for a in streets for b in streets if a != b}
    assert {a for a, _ in pairs} == streets
    assert {b for _, b in pairs} == streets
    departures = [float(vehicle.attrib["depart"]) for vehicle in vehicles]
    assert departures == sorted(departures)
    assert all(0 <= depart < 700 for depart in departures)
    assert min(departures) < 175
    assert max(departures) > 525
    assert len(set(departures)) > 1


def test_seeded_edge_sampling_and_indentation(
    network: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    edge_groups = {
        "A0A1": "First", "A1B1": "First",
        "B1B0": "Second", "B0A0": "Second",
    }
    original_run = comprehensive_demand._run
    captured = []

    def capture(command: list[str]) -> str:
        trip_path = Path(command[command.index("--route-files") + 1])
        content = trip_path.read_text()
        assert '\n  <trip ' in content
        assert len([line for line in content.splitlines() if '<trip ' in line]) == 2
        trips = ET.parse(trip_path).getroot().findall("trip")
        captured.append(sorted(tuple(sorted(trip.attrib.items())) for trip in trips))
        return original_run(command)

    monkeypatch.setattr(comprehensive_demand, "_run", capture)
    for seed in (42, 42, 43):
        generate_comprehensive_trips(network, edge_groups, 600, 0, seed, tmp_path / "out.xml")
    assert captured[0] == captured[1]
    assert captured[0] != captured[2]
    endpoints = [
        [(dict(trip)["from"], dict(trip)["to"]) for trip in run]
        for run in captured
    ]
    assert endpoints[0] != endpoints[2]


@pytest.mark.parametrize("retained", [3, 2])
def test_routing_retention_floor(
    network: Path, edge_groups: dict[str, str], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, retained: int,
) -> None:
    original_run = comprehensive_demand._run

    def drop_routes(command: list[str]) -> str:
        result = original_run(command)
        route_path = Path(command[command.index("--output-file") + 1])
        root = ET.parse(route_path).getroot()
        vehicles = root.findall("vehicle")
        assert len(vehicles) == 12
        for vehicle in vehicles[retained:]:
            root.remove(vehicle)
        ET.indent(root)
        ET.ElementTree(root).write(route_path, encoding="utf-8", xml_declaration=True)
        return result

    monkeypatch.setattr(comprehensive_demand, "_run", drop_routes)
    output = tmp_path / "out.xml"
    if retained == 3:
        generate_comprehensive_trips(network, edge_groups, 600, 0, 42, output)
        assert len(ET.parse(output).getroot().findall("vehicle")) == 3
    else:
        with pytest.raises(RuntimeError, match="Routing retained only 2 of 12 trips"):
            generate_comprehensive_trips(network, edge_groups, 600, 0, 42, output)
        assert not output.exists()

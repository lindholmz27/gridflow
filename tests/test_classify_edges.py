from pathlib import Path

from scenarios.midtown_east.classify_edges import (
    AVENUE_NAMES,
    CROSS_STREET_NAMES,
    _sumolib,
    classify_edges,
)


def test_classify_real_network() -> None:
    net_path = (
        Path(__file__).resolve().parents[1]
        / "scenarios" / "midtown_east" / "network" / "net.net.xml"
    )
    groups = classify_edges(net_path)
    net = _sumolib().net.readNet(str(net_path), withInternal=True)
    target_names = AVENUE_NAMES | CROSS_STREET_NAMES

    assert set(groups.values()) <= target_names
    assert set(groups.values()) & AVENUE_NAMES, "at least one avenue should be classified"
    assert set(groups.values()) & CROSS_STREET_NAMES, "at least one cross street should be classified"
    for edge_id, group in groups.items():
        edge = net.getEdge(edge_id)
        assert edge.getName() == group
        assert edge.getFunction() == ""

    for edge in net.getEdges(withInternal=True):
        name = edge.getName()
        if edge.getFunction() != "" or name not in target_names:
            assert edge.getID() not in groups
        else:
            assert groups[edge.getID()] == name


def test_cross_street_names() -> None:
    assert CROSS_STREET_NAMES == {
        "East 49th Street", "East 50th Street", "East 51st Street", "East 52nd Street",
        "East 53rd Street", "East 54th Street", "East 55th Street", "East 56th Street",
        "East 57th Street", "East 58th Street",
    }

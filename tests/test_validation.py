from pathlib import Path

from scenarios.validation import ValidationReport, validate_network


def test_smoketest_network() -> None:
    net_path = Path(__file__).resolve().parents[1] / "scenarios" / "_m0_smoketest" / "net.net.xml"

    report = validate_network(net_path)

    assert isinstance(report, ValidationReport)
    assert not [issue for issue in report.issues if issue.severity == "error"]
    assert report.edge_count == 8
    assert report.lane_count == 8
    assert report.signalized_intersections == []
    assert any(
        issue.severity == "warning" and "No signalized intersections" in issue.message
        for issue in report.issues
    )

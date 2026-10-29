import xml.etree.ElementTree as ET

import pytest

from scenarios.config import ScenarioConfig, load_scenario
from scenarios.midtown_east.build_scenario import (
    DEMAND_DIR,
    EDGE_GROUPS_PATH,
    SCENARIO_YAML_PATH,
    build,
)


@pytest.mark.slow
def test_build_midtown_east_scenario() -> None:
    if not EDGE_GROUPS_PATH.is_file():
        pytest.skip(
            f"Missing {EDGE_GROUPS_PATH}; run classify_edges first to create edge_groups.yaml."
        )

    build()

    for name in ("am_rush", "off_peak"):
        route_path = DEMAND_DIR / f"{name}.rou.xml"
        assert route_path.is_file()
        assert route_path.stat().st_size > 0
        root = ET.parse(route_path).getroot()
        assert next(root.iter("vehicle"), None) is not None

    assert SCENARIO_YAML_PATH.is_file()
    scenario = load_scenario(SCENARIO_YAML_PATH)
    assert isinstance(scenario, ScenarioConfig)
    assert set(scenario.demand_profiles) == {"am_rush", "off_peak"}

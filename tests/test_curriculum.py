import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

from training.curriculum import (
    CURRICULUM_DEMAND_FRACTIONS,
    MasteryCurriculumVecEnv,
    MasteryTracker,
    build_curriculum_stages,
    thin_route_file,
)

ROOT = Path(__file__).resolve().parent.parent
SCENARIO_PATH = ROOT / "scenarios/midtown_east/scenario.yaml"


def test_thin_route_file(tmp_path: Path) -> None:
    source = tmp_path / "source.rou.xml"
    source.write_text(
        "<routes>" + "".join(f'<vehicle id="{i}" depart="{i}"/>' for i in range(10)) + "</routes>"
    )
    out = tmp_path / "thinned.rou.xml"
    thin_route_file(source, 0.5, out)
    kept = ET.parse(out).getroot()
    assert [child.get("id") for child in kept if child.tag == "vehicle"] == [
        "1", "3", "5", "7", "9",
    ]


def test_build_curriculum_stages_increase_monotonically() -> None:
    from scenarios.config import load_scenario

    scenario = load_scenario(SCENARIO_PATH)
    base_count = sum(
        1 for _, element in ET.iterparse(scenario.demand_profiles["off_peak"].route_file, events=("end",))
        if element.tag == "vehicle"
    )
    with TemporaryDirectory() as tmp:
        stages = build_curriculum_stages(scenario, "off_peak", Path(tmp))
        assert [fraction for fraction, _ in stages] == list(CURRICULUM_DEMAND_FRACTIONS)
        assert stages[-1] == (1.0, "off_peak")
        counts = [
            sum(
                1 for _, element in ET.iterparse(scenario.demand_profiles[name].route_file, events=("end",))
                if element.tag == "vehicle"
            )
            for _, name in stages
        ]
        assert counts == sorted(counts)
        assert counts[-1] == base_count


def test_mastery_tracker_requires_min_episodes_before_advancing() -> None:
    tracker = MasteryTracker(num_stages=3, min_episodes=5, patience=2)
    # No improvement at all, but fewer than min_episodes recorded -- must not advance yet.
    for _ in range(4):
        assert tracker.record_episode(1.0) is False
    assert tracker.stage_index == 0


def test_mastery_tracker_advances_after_patience_exhausted() -> None:
    tracker = MasteryTracker(num_stages=3, min_episodes=2, patience=3)
    assert tracker.record_episode(1.0) is False  # episode 1: new best
    assert tracker.record_episode(2.0) is False  # episode 2: new best, min_episodes met
    assert tracker.record_episode(2.0) is False  # no improvement, 1/3 patience
    assert tracker.record_episode(2.0) is False  # 2/3 patience
    assert tracker.record_episode(2.0) is True   # 3/3 patience -- advances
    assert tracker.stage_index == 1


def test_mastery_tracker_resets_window_on_advance() -> None:
    tracker = MasteryTracker(num_stages=2, min_episodes=1, patience=1)
    assert tracker.record_episode(1.0) is False
    assert tracker.record_episode(1.0) is True
    assert tracker.stage_index == 1
    assert tracker.episodes_at_stage == 0


def test_mastery_tracker_does_not_advance_past_last_stage() -> None:
    tracker = MasteryTracker(num_stages=2, min_episodes=1, patience=1)
    tracker.record_episode(1.0)
    assert tracker.record_episode(1.0) is True
    assert tracker.stage_index == 1
    for _ in range(10):
        assert tracker.record_episode(1.0) is False
    assert tracker.stage_index == 1


def test_mastery_curriculum_vec_env_follows_tracker_stage() -> None:
    from scenarios.config import load_scenario

    scenario = load_scenario(SCENARIO_PATH)
    tracker = MasteryTracker(num_stages=len(CURRICULUM_DEMAND_FRACTIONS), min_episodes=1, patience=1)
    with TemporaryDirectory() as tmp:
        stages = build_curriculum_stages(scenario, "off_peak", Path(tmp))
        env = MasteryCurriculumVecEnv(scenario, stages, tracker, seed=0, decision_interval_s=10.0)
        try:
            assert env.demand_fraction == stages[0][0]
            tracker.stage_index = 2
            env.reset()
            assert env.demand_fraction == stages[2][0]
            assert env.profile_name == stages[2][1]
        finally:
            env.close()

import argparse
import csv
from collections.abc import Callable
from dataclasses import dataclass, fields
from pathlib import Path
from statistics import fmean, pstdev

from benchmark import harness
from benchmark.metrics import RunMetrics
from scenarios.config import ScenarioConfig, load_scenario


METRIC_FIELDS = tuple(field.name for field in fields(RunMetrics) if field.name != "seed")
METRIC_LABELS = {
    "avg_travel_time_s": "Average travel time (s)",
    "avg_waiting_time_s": "Average waiting time (s)",
    "avg_queue_length": "Average queue length (vehicles per edge)",
    "throughput_vehicles": "Throughput (vehicles)",
    "avg_stops_per_vehicle": "Average stops per vehicle",
}


@dataclass
class AggregatedMetrics:
    controller_name: str
    profile_name: str
    n_seeds: int
    mean: dict[str, float]
    std: dict[str, float]


def run_multi_seed(
    scenario: ScenarioConfig,
    profile_name: str,
    seeds: list[int],
    controller_factory: Callable[[], harness.Controller | None],
    controller_name: str,
) -> AggregatedMetrics:
    """Aggregate independent runs using population standard deviation."""
    if not seeds:
        raise ValueError("At least one seed is required")
    runs = [
        harness.run_benchmark(scenario, profile_name, seed, controller_factory())
        for seed in seeds
    ]
    values = {name: [float(getattr(run, name)) for run in runs] for name in METRIC_FIELDS}
    return AggregatedMetrics(
        controller_name,
        profile_name,
        len(runs),
        {name: fmean(samples) for name, samples in values.items()},
        {name: pstdev(samples) for name, samples in values.items()},
    )


def write_results_table(results: list[AggregatedMetrics], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    columns = ["controller_name", "profile_name", "n_seeds"] + [
        f"{stat}_{name}" for name in METRIC_FIELDS for stat in ("mean", "std")
    ]
    with out_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for result in results:
            writer.writerow({
                "controller_name": result.controller_name,
                "profile_name": result.profile_name,
                "n_seeds": result.n_seeds,
                **{f"mean_{name}": result.mean[name] for name in METRIC_FIELDS},
                **{f"std_{name}": result.std[name] for name in METRIC_FIELDS},
            })


def write_comparison_charts(results: list[AggregatedMetrics], out_dir: Path) -> list[Path]:
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    out_dir.mkdir(parents=True, exist_ok=True)
    if not results:
        return []
    controllers = list(dict.fromkeys(result.controller_name for result in results))
    profiles = list(dict.fromkeys(result.profile_name for result in results))
    lookup: dict[tuple[str, str], AggregatedMetrics] = {}
    for result in results:
        key = (result.controller_name, result.profile_name)
        if key in lookup:
            raise ValueError(f"Duplicate controller/profile result: {key}")
        lookup[key] = result
    colors = ("#4ade80", "#fbbf24", "#f87171")
    paths: list[Path] = []
    for name in METRIC_FIELDS:
        figure = Figure(figsize=(8, 5), facecolor="#0b0f14", layout="constrained")
        FigureCanvasAgg(figure)
        axes = figure.subplots()
        axes.set_facecolor("#0b0f14")
        width = 0.8 / len(profiles)
        for index, profile in enumerate(profiles):
            positions: list[float] = []
            means: list[float] = []
            errors: list[float] = []
            for controller_index, controller in enumerate(controllers):
                result = lookup.get((controller, profile))
                if result is None:
                    continue
                positions.append(controller_index + (index - (len(profiles) - 1) / 2) * width)
                means.append(result.mean[name])
                errors.append(result.std[name])
            axes.bar(
                positions, means, width=width, yerr=errors, capsize=5,
                color=colors[index % len(colors)], ecolor="white", label=profile,
            )
        axes.set_xticks(range(len(controllers)), controllers)
        axes.tick_params(colors="white")
        axes.set_xlabel("Controller", color="white")
        axes.set_ylabel(METRIC_LABELS[name], color="white")
        axes.set_title(f"{METRIC_LABELS[name]} — mean ± population SD", color="white")
        axes.set_ylim(bottom=0)
        axes.grid(axis="y", color="#2a3542", alpha=0.6)
        axes.set_axisbelow(True)
        for spine in axes.spines.values():
            spine.set_color("#2a3542")
        axes.legend(facecolor="#0b0f14", labelcolor="white", edgecolor="#2a3542")
        path = out_dir / f"{name}.png"
        figure.savefig(path, dpi=150, facecolor=figure.get_facecolor())
        paths.append(path)
    return paths


def write_summary(results: list[AggregatedMetrics], out_path: Path) -> None:
    paragraphs: list[str] = []
    for profile in dict.fromkeys(result.profile_name for result in results):
        group = [result for result in results if result.profile_name == profile]
        sentences = [
            f"Profile {profile}: means across "
            + ", ".join(f"{result.n_seeds} seeds for {result.controller_name}" for result in group)
            + "; spread is population standard deviation."
        ]
        if len(group) == 1:
            result = group[0]
            sentences.append(
                f"{result.controller_name} recorded "
                + "; ".join(
                    f"{METRIC_LABELS[name].lower()} {result.mean[name]:.3g} ± {result.std[name]:.3g}"
                    for name in METRIC_FIELDS
                ) + "."
            )
        else:
            for name in METRIC_FIELDS:
                higher_is_better = name == "throughput_vehicles"
                best_value = (max if higher_is_better else min)(r.mean[name] for r in group)
                winners = [r for r in group if r.mean[name] == best_value]
                others = [r for r in group if r.mean[name] != best_value]
                winner_names = ", ".join(r.controller_name for r in winners)
                if not others:
                    sentences.append(
                        f"{METRIC_LABELS[name]} tied at {best_value:.3g} across all controllers; "
                        "no observed difference."
                    )
                    continue
                comparisons: list[str] = []
                for other in others:
                    difference = abs(best_value - other.mean[name])
                    baseline = abs(other.mean[name])
                    change = (
                        f"{100 * difference / baseline:.1f}% {'higher' if higher_is_better else 'lower'}"
                        if baseline else f"{difference:.3g} higher (percentage undefined against zero)"
                    )
                    close = baseline > 0 and difference / baseline <= 0.05
                    overlap = any(
                        difference <= winner.std[name] + other.std[name] for winner in winners
                    )
                    caution = ""
                    if close or overlap:
                        caution = "; the difference might not be meaningful (within 5% or overlapping SD ranges)"
                    comparisons.append(f"{change} than {other.controller_name}{caution}")
                sentences.append(
                    f"{winner_names} had the best mean {METRIC_LABELS[name].lower()} "
                    f"({best_value:.3g}): " + "; ".join(comparisons) + "."
                )
            sentences.append(
                "These are descriptive comparisons, not significance tests; "
                "seed spread alone does not establish a reliable advantage."
            )
        if any(result.n_seeds < 2 for result in group):
            sentences.append("A single seed cannot estimate variability across seeds.")
        paragraphs.append(" ".join(sentences))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n\n".join(paragraphs) + "\n", encoding="utf-8")


def _parse_seeds(value: str) -> list[int]:
    try:
        seeds = [int(part.strip()) for part in value.split(",")]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Seeds must be comma-separated integers") from exc
    if any(seed < 0 for seed in seeds) or len(set(seeds)) != len(seeds):
        raise argparse.ArgumentTypeError("Seeds must be distinct non-negative integers")
    return seeds


def _parse_controller_spec(spec: str) -> tuple[str, Callable[[], harness.Controller | None]]:
    if spec == "none":
        return spec, lambda: None
    if spec == "fixed_time":
        from controllers.fixed_time import FixedTimeController

        return spec, FixedTimeController
    if spec == "actuated":
        from controllers.actuated import ActuatedController

        return spec, ActuatedController
    parts = spec.split(":")
    if parts[0] != "rl":
        raise ValueError(f"Unknown controller type: {parts[0]!r}")
    if len(parts) not in (2, 3, 4) or not all(parts[1:]):
        raise ValueError(
            "RL controller spec must be rl:<model_path>[:<display_name>[:<algo>]]"
        )
    model_path = Path(parts[1])
    name = parts[2] if len(parts) >= 3 else model_path.stem
    algo = parts[3] if len(parts) == 4 else "ppo"
    if not name:
        raise ValueError("RL controller display name must not be empty")
    if algo not in {"ppo", "maskable_ppo"}:
        raise ValueError("RL controller algo must be ppo or maskable_ppo")

    def factory() -> harness.Controller:
        from controllers.rl import RLController

        return RLController(str(model_path), algo=algo)

    return name, factory


def main() -> int:
    parser = argparse.ArgumentParser(description="Run and report multi-seed SUMO benchmarks")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--scenario", type=Path, required=True)
    run.add_argument("--profile", required=True)
    run.add_argument("--seeds", type=_parse_seeds, required=True)
    run.add_argument("--controller", choices=("none", "fixed_time", "actuated", "rl"), required=True)
    run.add_argument("--model-path", type=Path)
    run.add_argument("--out-dir", type=Path, required=True)
    compare = commands.add_parser("compare")
    compare.add_argument("--scenario", type=Path, required=True)
    compare.add_argument("--profile", required=True)
    compare.add_argument("--seeds", type=_parse_seeds, required=True)
    compare.add_argument("--controller", action="append", required=True, metavar="SPEC")
    compare.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    controllers: list[tuple[str, Callable[[], harness.Controller | None]]]
    if args.command == "compare":
        try:
            controllers = [_parse_controller_spec(spec) for spec in args.controller]
        except ValueError as exc:
            parser.error(str(exc))
        names: set[str] = set()
        for name, _ in controllers:
            if name in names:
                parser.error(f"Duplicate controller display name: {name!r}")
            names.add(name)
    else:
        if args.controller == "rl":
            if args.model_path is None:
                parser.error("--model-path is required with --controller rl")
            from controllers.rl import RLController

            factory = lambda: RLController(str(args.model_path))
            controllers = [(args.controller, factory)]
        else:
            if args.model_path is not None:
                parser.error("--model-path requires --controller rl")
            controllers = [_parse_controller_spec(args.controller)]
    scenario = load_scenario(args.scenario)
    results = [
        run_multi_seed(scenario, args.profile, args.seeds, factory, name)
        for name, factory in controllers
    ]
    table = args.out_dir / "results.csv"
    summary = args.out_dir / "summary.txt"
    write_results_table(results, table)
    charts = write_comparison_charts(results, args.out_dir)
    write_summary(results, summary)
    print(f"Wrote {table}, {len(charts)} comparison PNGs in {args.out_dir}, and {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

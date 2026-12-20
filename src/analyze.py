"""Generate domain confidence intervals and paired scenario results from runs.csv."""

import argparse
import csv
import random
from collections import defaultdict
from pathlib import Path

from containment import METRICS, SEED, mean, write_csv


PRIMARY = (
    "global_suspension", "fixed_local_isolation", "directed_reachability",
    "full_policy", "scope_dt_without_gate",
)
FIGURE_METHODS = ("directed_reachability", "full_policy", "scope_dt_without_gate")
PAIRED = "scope_dt_minus_directed_reachability"


def percentile(values, proportion):
    ordered = sorted(values)
    position = (len(ordered) - 1) * proportion
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def means(sample):
    result = {method: [mean([row[method][j] for row in sample]) for j in range(len(METRICS))]
              for method in PRIMARY}
    result[PAIRED] = [left - right for left, right in zip(
        result["scope_dt_without_gate"], result["directed_reachability"]
    )]
    return result


def read_pairs(path):
    cells = defaultdict(lambda: defaultdict(dict))
    with path.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            method = row["method"]
            if method in PRIMARY:
                trial = cells[row["domain"], row["scenario"]][int(row["replicate"])]
                if method in trial:
                    raise ValueError(f"Duplicate {method} record for {row['domain']}, "
                                     f"{row['scenario']}, run {row['replicate']}")
                trial[method] = [float(row[m]) for m in METRICS]
    if len(cells) != 24 or any(
        len(cell) != 12 or any(set(pair) != set(PRIMARY) for pair in cell.values())
        for cell in cells.values()
    ):
        raise ValueError("Expected 24 domain–scenario cells with 12 complete paired runs each.")
    domains = list(dict.fromkeys(domain for domain, _ in cells))
    scenarios = list(dict.fromkeys(scenario for _, scenario in cells))
    if len(domains) != 3 or len(scenarios) != 8:
        raise ValueError("Expected three domains and eight scenarios.")
    return cells, domains, scenarios


def main(results):
    cells, domains, scenarios = read_pairs(results / "runs.csv")
    strata = {d: [list(cell.values()) for (domain, _), cell in cells.items() if domain == d]
              for d in domains}
    strata["overall"] = [cell for domain in domains for cell in strata[domain]]
    rng = random.Random(SEED + 1)
    domain_rows, paired_rows = [], []
    for domain, groups in strata.items():
        paired_runs = [run for cell in groups for run in cell]
        point = means(paired_runs)
        bootstrap = [means([r for cell in groups for r in rng.choices(cell, k=len(cell))])
                     for _ in range(900)]
        selected = (PAIRED,) if domain == "overall" else (*PRIMARY, PAIRED)
        for method in selected:
            for j, metric in enumerate(METRICS):
                samples = [b[method][j] for b in bootstrap]
                row = dict(domain=domain, method=method, runs=len(paired_runs), metric=metric,
                           unit="percentage_points" if method == PAIRED else "percent",
                           mean=point[method][j], ci95_low=percentile(samples, .025),
                           ci95_high=percentile(samples, .975))
                (paired_rows if method == PAIRED else domain_rows).append(row)

    figure_rows = []
    for scenario in scenarios:
        scenario_runs = [pair for (domain, name), cell in cells.items() if name == scenario
                         for pair in cell.values()]
        estimates = means(scenario_runs)
        for method in FIGURE_METHODS:
            figure_rows.append(dict(scenario=scenario, method=method, runs=len(scenario_runs),
                                    unsafe_execution_pct=estimates[method][0],
                                    unaffected_completion_pct=estimates[method][2]))
    pooled = means([pair for cell in strata["overall"] for pair in cell])
    write_csv(results / "table5_supportive.csv", [
        dict(method=method, **dict(zip(METRICS, pooled[method]))) for method in PRIMARY
    ])
    write_csv(results / "table5_domain_ci.csv", domain_rows)
    write_csv(results / "paired_directed_reachability.csv", paired_rows)
    write_csv(results / "figure2_gate_off.csv", figure_rows)
    print(f"Wrote {len(domain_rows)} Table 5 cells, {len(paired_rows)} paired comparisons, "
          f"and {len(figure_rows)} Figure 2 rows.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, default=Path(__file__).resolve().parent / "results")
    main(parser.parse_args().results_dir)

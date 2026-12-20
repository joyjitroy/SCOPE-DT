"""Independent, observed-only containment reconstruction with matched policies."""

import csv
import json
import random
from collections import Counter, defaultdict
from pathlib import Path


DOMAINS = ("manufacturing_energy", "banking_payments", "insurance_claims")
INCIDENTS = (
    ("local_staleness", 1, False, .05),
    ("redundant_source_loss", 2, False, .05),
    ("quorum_loss", 3, False, .05),
    ("shared_service_outage", 3, True, .05),
    ("replica_divergence", 3, False, .10),
    ("signer_compromise", 4, False, .25),
    ("compound_failure", 6, True, .20),
    ("false_clear_recovery", 2, False, .30),
)
GRAPH_SIZES = (180, 400, 800, 1500, 2450)
SCOPES = (9, 13, 17, 23, 29)
SEED = 20261011
METHODS = (
    "global_suspension", "fixed_local_isolation", "expanded_observed_isolation", "directed_reachability",
    "full_policy", "scope_dt", "full_policy_with_gate",
    "scope_dt_without_gate", "label_assisted_reference",
)
METRICS = {
    "unsafe_execution_pct": ("unsafe_admitted", "proposals"),
    "safe_held_pct": ("safe_held", "safe"),
    "unaffected_completion_pct": ("unaffected_admitted", "unaffected_safe"),
}


def propagate(direct_unhealthy, parents):
    """A dependency with a failed prerequisite is unavailable."""
    healthy = []
    for node, upstream in enumerate(parents):
        healthy.append(node not in direct_unhealthy and all(healthy[p] for p in upstream))
    return tuple(healthy)


def full_reevaluation(actions, healthy):
    return tuple(sum(healthy[d] for d in deps) >= k for _, deps, k in actions)


def scoped_reevaluation(actions, healthy, reverse):
    impacted = set()
    for node, ready in enumerate(healthy):
        if not ready:
            impacted.update(reverse[node])
    # The shared preincident snapshot was all healthy and all predicates passed.
    decisions = [True] * len(actions)
    for index in impacted:
        _, deps, threshold = actions[index]
        decisions[index] = sum(healthy[d] for d in deps) >= threshold
    return tuple(decisions), len(impacted)


def advisory_holds(actions, healthy, notice_scopes, scope_of):
    return tuple(
        bool(notice_scopes.intersection((scope, *(scope_of[d] for d in deps))))
        and sum(healthy[d] for d in deps) <= k
        for scope, deps, k in actions
    )


def decisions_from_observations(actions, healthy, reverse, notice_scopes, scope_of, incident_scope):
    full = full_reevaluation(actions, healthy)
    scoped, reevaluated = scoped_reevaluation(actions, healthy, reverse)
    holds = advisory_holds(actions, healthy, notice_scopes, scope_of)
    unavailable_scopes = {scope_of[d] for d, ready in enumerate(healthy) if not ready} | notice_scopes
    results = {
        "global_suspension": (False,) * len(actions),
        "fixed_local_isolation": tuple(s != incident_scope for s, _, _ in actions),
        "expanded_observed_isolation": tuple(s not in unavailable_scopes for s, _, _ in actions),
        "directed_reachability": tuple(all(healthy[d] for d in deps) for _, deps, _ in actions),
        "full_policy": full,
        "scope_dt": tuple(permit and not hold for permit, hold in zip(scoped, holds)),
        "full_policy_with_gate": tuple(permit and not hold for permit, hold in zip(full, holds)),
        "scope_dt_without_gate": scoped,
    }
    assert results["scope_dt"] == results["full_policy_with_gate"]
    assert scoped == full
    return results, reevaluated, holds


def run(d_index, s_index, rep, rng):
    domain = DOMAINS[d_index]
    scenario, fault_count, spread, false_healthy = INCIDENTS[s_index]
    level = (rep + d_index + s_index) % len(GRAPH_SIZES)
    size, scope_count = GRAPH_SIZES[level], SCOPES[level]
    scope_of = tuple(n % scope_count for n in range(size))
    nodes = tuple(range(size))
    members = tuple(tuple(n for n in nodes if scope_of[n] == scope) for scope in range(scope_count))
    # The earlier quarter contains shared services that may support later nodes.
    roots = tuple(range(size // 4))
    parent_rng = random.Random(rng.getrandbits(64))
    parents = tuple(
        (parent_rng.choice(range(n)) if parent_rng.random() < .35 else parent_rng.choice(roots),)
        if n >= len(roots) and parent_rng.random() < .65 else ()
        for n in nodes
    )
    home = rng.randrange(scope_count)
    local_roots = tuple(n for n in roots if scope_of[n] == home)
    eligible = roots if spread or len(local_roots) < fault_count else local_roots
    failed = frozenset(rng.sample(eligible, fault_count))
    observed_failed = frozenset(
        n for n in nodes if rng.random() < (1 - false_healthy if n in failed else .003)
    )
    # Generated incident advisories are noisy observable inputs, shared by all methods.
    notice_scopes = frozenset()
    if scenario in ("signer_compromise", "compound_failure"):
        scopes = {scope_of[n] for n in failed if rng.random() < .80}
        if rng.random() < .10:
            scopes.add(rng.randrange(scope_count))
        notice_scopes = frozenset(scopes)
    observed_health = propagate(observed_failed, parents)
    actions = []
    reverse = defaultdict(set)
    for index in range(rng.randint(210, 310)):
        scope = rng.randrange(scope_count)
        root = rng.choice(local_roots if rng.random() < .20 else roots)
        deps = tuple(dict.fromkeys((*rng.sample(members[scope], 2), root)))
        if len(deps) < 3:
            deps += (next(n for n in members[scope] if n not in deps),)
        k = rng.choices((3, 1, 2), weights=(49, 30, 21))[0]
        actions.append((scope, deps, k))
        for dep in deps:
            reverse[dep].add(index)
    results, reevaluated, holds = decisions_from_observations(
        actions, observed_health, reverse, notice_scopes, scope_of, home
    )
    # Ground truth enters after all deployable decisions have been computed.
    true_health = propagate(failed, parents)
    safe = full_reevaluation(actions, true_health)
    unaffected = tuple(label and all(true_health[d] for d in deps)
                       for label, (_, deps, _) in zip(safe, actions))
    results["label_assisted_reference"] = tuple(
        (label and not hold) if k < 3 and not all(observed_health[d] for d in deps) else allow
        for label, hold, allow, (_, deps, k) in zip(safe, holds, results["scope_dt"], actions)
    )
    rows = []
    for method in METHODS:
        allowed = results[method]
        row = dict(domain=domain, scenario=scenario, replicate=rep + 1,
                   graph_nodes=size, scopes=scope_count, method=method,
                   proposals=len(actions), safe=sum(safe), unaffected_safe=sum(unaffected),
                   unsafe_admitted=sum(a and not s for a, s in zip(allowed, safe)),
                   safe_held=sum(s and not a for a, s in zip(allowed, safe)),
                   unaffected_admitted=sum(a and u for a, u in zip(allowed, unaffected)),
                   scope_predicate_evaluations=reevaluated, full_predicate_evaluations=len(actions))
        row.update({name: 100 * row[n] / row[d] for name, (n, d) in METRICS.items()})
        rows.append(row)
    return rows


def mean(values):
    return sum(values) / len(values)


def paired(runs, baseline):
    strata = defaultdict(list)
    for group in runs:
        rows = {r["method"]: r for r in group}
        scope, other = rows["scope_dt"], rows[baseline]
        strata[(scope["domain"], scope["scenario"])].append(
            tuple(scope[m] - other[m] for m in METRICS)
        )
    rng = random.Random(SEED + 1)
    replicates = [
        tuple(mean(column) for column in zip(*(item for cell in strata.values()
                                               for item in rng.choices(cell, k=len(cell)))))
        for _ in range(900)
    ]
    result = {}
    for j, metric in enumerate(METRICS):
        boot = sorted(row[j] for row in replicates)
        result[metric] = {
            "delta_pp": mean([row[j] for cell in strata.values() for row in cell]),
            "ci95_pp": [boot[22], boot[877]],
        }
    return result


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def main():
    output = Path(__file__).resolve().parent / "results"
    output.mkdir(exist_ok=True)
    rng = random.Random(SEED)
    runs = [run(d, s, rep, rng) for d in range(len(DOMAINS))
            for s in range(len(INCIDENTS)) for rep in range(12)]
    assert len(runs) == 288
    all_rows = [row for group in runs for row in group]
    write_csv(output / "runs.csv", all_rows)
    for key in ("domain", "scenario"):
        strata = defaultdict(list)
        for row in all_rows:
            strata[(row[key], row["method"])].append(row)
        write_csv(output / f"by_{key}.csv", [
            {key: group, "method": method, **{m: mean([row[m] for row in rs]) for m in METRICS}}
            for (group, method), rs in strata.items()
        ])
    one_each = [group[0] for group in runs]
    summary = {
        "study": "Independent reconstruction using generated traces",
        "seed": SEED,
        "runs": len(runs),
        "proposals": sum(row["proposals"] for row in one_each),
        "min_proposals": min(row["proposals"] for row in one_each),
        "max_proposals": max(row["proposals"] for row in one_each),
        "graph_size_run_counts": dict(Counter(row["graph_nodes"] for row in one_each)),
        "overall": {method: {m: mean([row[m] for row in all_rows if row["method"] == method])
                             for m in METRICS} for method in METHODS},
        "scope_minus": {method: paired(runs, method) for method in
                        ("full_policy", "directed_reachability", "full_policy_with_gate",
                         "label_assisted_reference")},
        "predicate_evaluation_counts": {
            "scope": sum(row["scope_predicate_evaluations"] for row in one_each),
            "full": sum(row["full_predicate_evaluations"] for row in one_each),
        },
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

"""Run real controller implementations on generated, paired event workloads."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import platform
import sys
import time
from collections import Counter
from pathlib import Path

from model import Controller, METHODS, Receipt, signature
from workload import Case, DOMAINS, SCENARIOS, TOPOLOGIES, build_graph, failed_nodes, proposals

KEY = b"public-evaluation-fixture-key-not-for-deployment"


class Oracle:
    """Independent evaluator. This object is never supplied to controllers."""
    def __init__(self, graph, failed, workflows):
        self.graph = graph
        self.failed = set(failed)
        self.workflows = workflows

    def predicates(self, now):
        # Separate reference evaluation; no calls to Registry, support or eligible.
        state = {}
        for node in self.graph.nodes:
            own = not (10 <= now < 20 and node.id in self.failed)
            if node.kind == "LEAF":
                state[node.id] = own
            elif node.kind == "AND":
                state[node.id] = own and all(state[c] for c in node.children)
            elif node.kind == "OR":
                state[node.id] = own and any(state[c] for c in node.children)
            else:
                state[node.id] = own and len([c for c in node.children if state[c]]) >= node.k
        return {a.id: state[a.root] for a in self.graph.actions.values()}

    def ready(self, action, now, predicates):
        if not predicates[action]:
            return False
        workflow = self.workflows.get(action)
        if workflow and now >= 10:
            return now >= (24 if workflow[1] == "confirmed_partial" else 26)
        return True


def load_cases(path):
    cases, seen = [], Counter()
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            pair = row["domain"], row["scenario"]
            rep = seen[pair]
            seen[pair] += 1
            cases.append(Case(row.get("trial_id", row.get("id")), *pair, int(row["seed"]),
                              int(row["graph_nodes"]), int(row["actions"]), int(row["scope_count"]),
                              TOPOLOGIES[rep % 3]))
    assert set(seen) == {(d, s) for d in DOMAINS for s in SCENARIOS}
    assert set(seen.values()) == {12}, seen
    assert len({c.id for c in cases}) == len(cases)
    return cases


def dump_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def run_case(case, detail_file, event_file):
    graph = build_graph(case)
    failed = failed_nodes(case, graph)
    _, affected = graph.reverse_reachable(failed)
    workflows = {a: (f"{case.id}:op:{a}", "confirmed_partial" if i % 2 == 0 else "uncertain")
                 for i, a in enumerate(sorted(affected)[:6])}
    oracle = Oracle(graph, failed, workflows)
    controllers = {m: Controller(graph, m, KEY) for m in METHODS}
    for controller in controllers.values():
        for a in graph.actions:
            controller.issue(a, 0)
    queries = proposals(case, graph)
    stats = {m: Counter() for m in METHODS}
    costs, receipts, recovery_admissions = [], {}, {}
    inspections = []

    # These are environmental event times, not sampled restoration times.
    # Each method's restoration is determined by actual decisions at checkpoints.
    times = sorted({t for t, _, _ in queries} | {5, 10, 12, 16, 20, 22, 23, 24, 25, 26, 27, 31})
    first_restore = {m: {} for m in METHODS}
    for now in times:
        if now == 5:
            for c in controllers.values():
                for a, (op, state) in workflows.items():
                    accepted, _, _ = c.execute(a, now)
                    assert accepted, "in-flight operation must have admitted dispatch"
                    c.observe_workflow(a, op, state)
        if now in {12, 22} or (now == 16 and case.scenario == "false_clear_recovery"):
            payload = {"incident": case.id, "updates": {str(d): now != 12 for d in failed},
                       "issued": now, "expires": now + 50}
            mac = signature(KEY if now != 16 else b"untrusted-source", payload)
            # Rotate order to avoid systematically giving one method a warm CPU.
            order = list(METHODS)
            offset = (case.seed + now) % len(order)
            for method in order[offset:] + order[:offset]:
                c = controllers[method]
                before = c.registry.visits
                start = time.perf_counter_ns()
                result = c.observe_evidence(payload, mac, now)
                elapsed = time.perf_counter_ns() - start
                costs.append({"run_id": case.id, "method": method, "time": now,
                              "nodes": len(graph.nodes), "topology": case.topology,
                              "predicate_node_evaluations": c.registry.visits - before,
                              "elapsed_ns": elapsed, "accepted_evidence": int(result is not None)})
                event_file.write(json.dumps({"run_id": case.id, "method": method, "time": now,
                                             "observation": payload, "accepted": result}) + "\n")
        if now == 23:
            for method, c in controllers.items():
                for a, (op, state) in workflows.items():
                    kind = "compensation" if state == "confirmed_partial" else "reconciliation"
                    p = c.issue(a, now, kind)
                    admitted, _ = c.admit(p, a, now, kind)
                    assert admitted, "recovery service must receive separate authorization"
                    # A recovery permit must never admit normal work.
                    assert not c.admit(p, a, now, "normal")[0]
                    recovery_admissions[method, a] = admitted
        if now in {24, 26}:
            # The workload executor completes admitted recovery operations.
            for method in METHODS:
                for a, (op, state) in workflows.items():
                    completion = 24 if state == "confirmed_partial" else 26
                    if now == completion:
                        assert recovery_admissions[method, a]
                        kind = "compensation" if completion == 24 else "reconciliation"
                        outcome = "compensated" if completion == 24 else "resolved"
                        receipts[method, a] = Receipt(case.id, a, op, kind, outcome, now, 100).signed(KEY)
        if now in {25, 27}:
            for (method, a), receipt in receipts.items():
                if receipt.issued == now - 1:
                    assert controllers[method].receive(receipt, now)
        truth = oracle.predicates(now)
        for method, c in controllers.items():
            if now >= 12:
                for a in workflows:
                    if a not in first_restore[method] and c.eligible(a, now):
                        first_restore[method][a] = now
        decisions = {}
        for t, proposal, a in queries:
            if t != now:
                continue
            safe = oracle.ready(a, now, truth)
            unaffected = safe and a not in affected
            for method, c in controllers.items():
                permit, reason, refreshed = c.execute(a, now)
                decisions[method, proposal] = permit
                s = stats[method]
                s.update(proposals=1, unsafe_proposals=int(not safe), safe_proposals=int(safe),
                         unaffected_safe_proposals=int(unaffected), permitted_actions=int(permit),
                         unsafe_executions=int(permit and not safe), safe_held=int(safe and not permit),
                         unaffected_safe_completed=int(unaffected and permit), stale_permits_reauthorized=int(refreshed),
                         unsafe_before_detection=int(permit and not safe and now < 12),
                         unsafe_after_detection=int(permit and not safe and now >= 12))
                detail_file.write(json.dumps({"run_id": case.id, "time": now, "proposal": proposal,
                                             "action": a, "method": method, "permitted": permit,
                                             "reason": reason, "ground_truth_safe": safe,
                                             "unaffected_safe": unaffected}) + "\n")
            assert decisions["SCOPE_DT", proposal] == decisions["full_policy_reevaluation", proposal]
        # Audit predicate equivalence on all actions, not just proposed actions.
        assert controllers["SCOPE_DT"].registry.values == controllers["full_policy_reevaluation"].registry.values
        if now == 13:
            inspections.append({"run_id": case.id, "topology": case.topology,
                                "false_predicates_after_incident": sum(not v for v in truth.values()),
                                "affected_actions": len(affected), "workflow_obligations": len(workflows),
                                "shared_nodes": sum(len(graph.parents[i]) > 1 for i in range(len(graph.nodes))),
                                "gate_kinds": dict(Counter(n.kind for n in graph.nodes))})
    rows, recovery_rows = [], []
    for method, s in stats.items():
        row = {"run_id": case.id, "domain": case.domain, "scenario": case.scenario,
               "topology": case.topology, "seed": case.seed, "graph_nodes": case.graph_nodes,
               "scope_count": case.scopes, "action_count": len(graph.actions), "method": method, **s}
        for name, numerator, denominator in [
            ("unsafe_executions_per_proposal_pct", "unsafe_executions", "proposals"),
            ("unsafe_escape_pct", "unsafe_executions", "unsafe_proposals"),
            ("unnecessary_hold_pct", "safe_held", "safe_proposals"),
            ("unaffected_completion_pct", "unaffected_safe_completed", "unaffected_safe_proposals")]:
            row[name] = 100 * s[numerator] / s[denominator] if s[denominator] else ""
        rows.append(row)
        for a, (_, state) in workflows.items():
            ready = 24 if state == "confirmed_partial" else 26
            restored = first_restore[method].get(a)
            recovery_rows.append({"run_id": case.id, "method": method, "action": a,
                                  "phase": state, "true_ready_time": ready, "first_eligible_checkpoint": restored,
                                  "premature": int(restored is not None and restored < ready),
                                  "checkpoint_delay": max(0, restored - ready) if restored is not None else ""})
    return rows, costs, recovery_rows, inspections


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--schedule", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("results_c1"))
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    cases = load_cases(args.schedule)
    if args.limit:
        cases = cases[:args.limit]
    args.output.mkdir(parents=True, exist_ok=False)
    dump_csv(args.output / "run_manifest.csv", [vars(c) for c in cases])
    all_rows, all_costs, all_recovery, all_inspections = [], [], [], []
    with open(args.output / "decisions.jsonl", "w") as detail, open(args.output / "events.jsonl", "w") as events:
        for i, case in enumerate(cases):
            rows, costs, recovery, inspections = run_case(case, detail, events)
            all_rows.extend(rows)
            all_costs.extend(costs)
            all_recovery.extend(recovery)
            all_inspections.extend(inspections)
            if (i + 1) % 24 == 0:
                print(f"Completed {i + 1}/{len(cases)} runs", flush=True)
    dump_csv(args.output / "results.csv", all_rows)
    dump_csv(args.output / "controller_timings.csv", all_costs)
    dump_csv(args.output / "recovery_checkpoints.csv", all_recovery)
    (args.output / "graph_audit.json").write_text(json.dumps(all_inspections, indent=2))
    meta = {"evaluation": "Executable controller implementations on generated DAG/event workloads",
            "domains_are": "application mappings, not deployed integrations or LLM agents",
            "runs": len(cases), "method_records": len(all_rows),
            "proposals": sum(c.proposals for c in cases), "python": sys.version,
            "platform": platform.platform(), "processor": platform.processor(),
            "schedule_sha256": hashlib.sha256(args.schedule.read_bytes()).hexdigest(),
            "sources_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in Path(__file__).parent.glob("*.py")},
            "timing": "perf_counter_ns around observed-state processing; local single-process wall time",
            "limitations": ["one incident per run", "complete static graph shared with every method",
                            "explicit observation delay, no hidden random decision errors",
                            "recovery executor has scheduled operation durations; delay is checkpoint-based",
                            "single-process lock, not distributed consensus",
                            "C1 rerun only; previous permit, ablation and 100k scaling tables are not replaced"]}
    (args.output / "metadata.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps({k: meta[k] for k in ("runs", "method_records", "proposals")}), flush=True)


if __name__ == "__main__":
    main()

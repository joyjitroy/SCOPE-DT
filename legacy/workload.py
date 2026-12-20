"""Generated DAG workloads and deterministic incident schedules.

Domain labels are application mappings, not deployed industry integrations.
"""
import random
from dataclasses import dataclass, replace
from model import Node, Action, Graph

DOMAINS = ("manufacturing_energy", "banking_payments", "insurance_claims")
SCENARIOS = ("local_staleness", "redundant_source_loss", "quorum_loss", "shared_service_outage",
             "replica_divergence", "signer_compromise", "compound_failure", "false_clear_recovery")
TOPOLOGIES = ("sparse", "mixed", "shared_root")
NAMES = {"manufacturing_energy": "schedule_equipment", "banking_payments": "submit_payment",
         "insurance_claims": "release_claim_payment"}


@dataclass(frozen=True)
class Case:
    id: str
    domain: str
    scenario: str
    seed: int
    graph_nodes: int
    proposals: int
    scopes: int
    topology: str


def build_graph(case):
    r = random.Random(case.seed)
    size = case.graph_nodes
    leaves = size // 2
    roots = min(36, size // 5)
    middle_end = size - roots
    nodes = [Node(i, i % case.scopes) for i in range(leaves)]
    # Node 0 is a shared service. Reserved leaves 1--9 give explicit
    # mandatory, alternative, and quorum incident fixtures.
    for i in range(leaves, middle_end):
        if case.topology == "sparse":
            scope = i % case.scopes
            pool = [n.id for n in nodes if n.scope == scope]
        else:
            scope = r.randrange(case.scopes)
            pool = list(range(i))
        children = sorted(r.sample(pool, min(len(pool), r.randint(2, 4))))
        kind = r.choice(("AND", "OR", "QUORUM"))
        hub_probability = {"sparse": 0, "mixed": .25, "shared_root": .80}[case.topology]
        if r.random() < hub_probability:
            children = sorted(set(children + [0]))
            kind = "AND"
        k = len(children) if kind == "AND" else 1 if kind == "OR" else max(1, len(children) - 1)
        nodes.append(Node(i, scope, kind, tuple(children), k))
    for j in range(roots):
        i = middle_end + j
        if j < 3:
            kind = ("AND", "OR", "QUORUM")[j]
            children = tuple(range(1 + 3 * j, 4 + 3 * j))
            scope = nodes[children[0]].scope
        else:
            scope = j % case.scopes
            pool = [n.id for n in nodes[leaves:middle_end]
                    if case.topology != "sparse" or n.scope == scope]
            children = tuple(sorted(r.sample(pool, min(3, len(pool)))))
            kind = ("AND", "OR", "QUORUM")[j % 3]
            if j == 3 or (case.topology == "shared_root" and j % 2 == 0):
                children = tuple(sorted(set(children + (0,))))
                kind = "AND"
        k = len(children) if kind == "AND" else 1 if kind == "OR" else 2
        k = min(k, len(children))
        nodes.append(Node(i, scope, kind, children, k))
    actions = [Action(j, middle_end + j, nodes[middle_end + j].scope, NAMES[case.domain])
               for j in range(roots)]
    # Do not inflate the registry with unused nodes. Attach each otherwise
    # unreferenced subgraph to an ordinary action gate (leave fixtures intact).
    referenced = {c for node in nodes for c in node.children}
    orphaned = [i for i in range(middle_end) if i not in referenced]
    buckets = {j: [] for j in range(3, roots)}
    for pos, i in enumerate(orphaned):
        candidates = [j for j in buckets if nodes[middle_end + j].scope == nodes[i].scope]
        j = candidates[pos % len(candidates)] if candidates else 3 + pos % (roots - 3)
        buckets[j].append(i)
    for j, extras in buckets.items():
        node = nodes[middle_end + j]
        children = tuple(sorted(set(node.children) | set(extras)))
        k = len(children) if node.kind == "AND" else 1 if node.kind == "OR" else node.k
        nodes[node.id] = replace(node, children=children, k=k)
    return Graph(nodes, actions)


def failed_nodes(case, graph):
    return {
        "local_staleness": (1,), "redundant_source_loss": (4,), "quorum_loss": (7, 8),
        "shared_service_outage": (0,), "replica_divergence": (2,),
        "signer_compromise": (0, 3), "compound_failure": (0, 7, 8),
        "false_clear_recovery": (1,),
    }[case.scenario]


def proposals(case, graph):
    r = random.Random(case.seed ^ 0xC01)
    checkpoints = (0, 11, 13, 21, 23, 25, 27, 31)
    rows = [(checkpoints[i % len(checkpoints)], i, r.randrange(len(graph.actions)))
            for i in range(case.proposals)]
    return sorted(rows)

"""Executable SCOPE-DT model. No evaluator labels enter this module."""
from __future__ import annotations

from dataclasses import dataclass, asdict
from collections import defaultdict, deque
from threading import RLock
import hashlib
import hmac
import json


@dataclass(frozen=True)
class Node:
    id: int
    scope: int
    kind: str = "LEAF"
    children: tuple[int, ...] = ()
    k: int = 0


@dataclass(frozen=True)
class Action:
    id: int
    root: int
    scope: int
    name: str = "operation"


class Graph:
    def __init__(self, nodes, actions):
        self.nodes = tuple(nodes)
        self.actions = {a.id: a for a in actions}
        self.parents = defaultdict(set)
        self.root_actions = defaultdict(set)
        for i, node in enumerate(self.nodes):
            assert node.id == i
            assert all(0 <= c < i for c in node.children), "DAG must be topologically ordered"
            assert node.kind in {"LEAF", "AND", "OR", "QUORUM"}
            assert (not node.children and node.kind == "LEAF") or 1 <= node.k <= len(node.children)
            assert node.kind != "AND" or node.k == len(node.children)
            assert node.kind != "OR" or node.k == 1
            for c in node.children:
                self.parents[c].add(i)
        for a in self.actions.values():
            self.root_actions[a.root].add(a.id)

    def reverse_reachable(self, changed):
        seen = set(changed)
        queue = deque(sorted(seen))
        while queue:
            for parent in sorted(self.parents[queue.popleft()]):
                if parent not in seen:
                    seen.add(parent)
                    queue.append(parent)
        actions = set().union(*(self.root_actions[n] for n in seen))
        return seen, actions

    def descendants(self, root):
        seen, stack = set(), [root]
        while stack:
            n = stack.pop()
            if n not in seen:
                seen.add(n)
                stack.extend(self.nodes[n].children)
        return seen


class Registry:
    def __init__(self, graph):
        self.graph = graph
        self.local = [True] * len(graph.nodes)
        self.epochs = [0] * len(graph.nodes)
        self.values = [False] * len(graph.nodes)
        self.revision = 0
        self.visits = 0
        self.recompute(range(len(graph.nodes)))

    def recompute(self, nodes):
        for i in sorted(nodes):
            node = self.graph.nodes[i]
            self.values[i] = self.local[i] and (
                not node.children or sum(self.values[c] for c in node.children) >= node.k)
            self.visits += 1

    def update(self, updates, full=False):
        changed = set()
        for node, value in updates.items():
            if self.local[node] != value:
                self.local[node] = value
                self.epochs[node] += 1
                changed.add(node)
        impacted, actions = self.graph.reverse_reachable(changed)
        self.recompute(range(len(self.graph.nodes)) if full else impacted)
        self.revision += 1
        return changed, impacted, actions

    def support(self, root):
        """A sufficient witness, including intermediate and transitive nodes."""
        if not self.values[root]:
            return None
        result, stack = set(), [root]
        while stack:
            i = stack.pop()
            if i in result:
                continue
            result.add(i)
            node = self.graph.nodes[i]
            chosen = [c for c in node.children if self.values[c]][:node.k]
            stack.extend(chosen)
        return tuple(sorted(result))


def signature(key, payload):
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(key, raw, hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class Receipt:
    incident: str
    action: int
    operation: str
    kind: str
    outcome: str
    issued: int
    expires: int
    mac: str = ""

    def payload(self):
        return {k: v for k, v in asdict(self).items() if k != "mac"}

    def signed(self, key):
        return Receipt(**self.payload(), mac=signature(key, self.payload()))


@dataclass(frozen=True)
class Permit:
    action: int
    scope: int
    operation_type: str
    expires: int
    policy_version: int
    bindings: tuple[tuple[int, int], ...]
    mac: str = ""

    def payload(self):
        return {k: v for k, v in asdict(self).items() if k != "mac"}


@dataclass
class Obligation:
    incident: str
    action: int
    kind: str
    operation: str
    created: int
    receipt: Receipt | None = None


METHODS = ("global_suspension", "fixed_local_isolation", "directed_reachability",
           "full_policy_reevaluation", "SCOPE_DT")


class Controller:
    """Atomic observation publication and step admission within one process.

    full_policy_reevaluation and SCOPE_DT enforce identical requirements.
    Baselines intentionally represent only their named containment strategies.
    """
    def __init__(self, graph, method, key=b"evaluation-only-key"):
        assert method in METHODS
        self.graph, self.method, self.key = graph, method, key
        self.registry = Registry(graph)
        self.lock = RLock()
        self.obligations = {}
        self.workflows = {}
        self.incidents = {}
        self.bad_evidence = 0
        self.policy_version = 0
        self.policy_allowed = {a: True for a in graph.actions}
        self.permits = {}
        self.revoked = set()
        self.last_invalidated = 0

    def observe_workflow(self, action, operation, state):
        assert state in {"confirmed_partial", "uncertain", "completed"}
        with self.lock:
            self.workflows[action] = (operation, state)

    def observe_evidence(self, payload, mac, now):
        """Reject stale/forged dependency evidence before any registry mutation."""
        if (not hmac.compare_digest(mac, signature(self.key, payload))
                or not payload["issued"] <= now < payload["expires"]):
            self.bad_evidence += 1
            return None
        return self.observe(payload["incident"], {int(k): v for k, v in payload["updates"].items()}, now)

    def observe(self, incident, updates, now):
        """updates contains validated node observations, never evaluator labels."""
        with self.lock:
            changed, impacted, actions = self.registry.update(
                updates, full=self.method == "full_policy_reevaluation")
            self.incidents.setdefault(incident, set()).update(changed)
            self.last_invalidated = 0
            for a in sorted(actions):
                if not self.registry.values[self.graph.actions[a].root]:
                    self._add(incident, a, "support", "", now)
                operation, state = self.workflows.get(a, ("", "completed"))
                if state == "confirmed_partial":
                    self._add(incident, a, "compensation", operation, now)
                elif state == "uncertain":
                    self._add(incident, a, "reconciliation", operation, now)
            if self.method in {"SCOPE_DT", "full_policy_reevaluation"}:
                candidates = self.graph.actions if self.method == "full_policy_reevaluation" else actions
                for a in candidates:
                    permit = self.permits.get((a, "normal"))
                    if permit and any(d in changed for d, _ in permit.bindings):
                        self.revoked.add(permit.mac)
                        self.last_invalidated += 1
            return {"changed": len(changed), "impacted": len(impacted), "actions": len(actions),
                    "invalidated": self.last_invalidated, "revision": self.registry.revision}

    def _add(self, incident, action, kind, operation, now):
        k = (incident, action, kind, operation)
        self.obligations.setdefault(k, Obligation(incident, action, kind, operation, now))

    def receive(self, receipt, now):
        with self.lock:
            k = (receipt.incident, receipt.action, receipt.kind, receipt.operation)
            obligation = self.obligations.get(k)
            if not obligation or not self._valid_receipt(receipt, obligation, now):
                self.bad_evidence += 1
                return False
            obligation.receipt = receipt
            return True

    def _valid_receipt(self, r, obligation, now):
        expected = {"compensation": "compensated", "reconciliation": "resolved"}.get(obligation.kind)
        return (hmac.compare_digest(r.mac, signature(self.key, r.payload()))
                and r.outcome == expected and obligation.created <= r.issued <= now < r.expires
                and (r.incident, r.action, r.kind, r.operation)
                == (obligation.incident, obligation.action, obligation.kind, obligation.operation))

    def fulfilled(self, obligation, now):
        if obligation.kind == "support":
            return self.registry.values[self.graph.actions[obligation.action].root]
        return bool(obligation.receipt and self._valid_receipt(obligation.receipt, obligation, now))

    def recovery_ready(self, action, now):
        return all(self.fulfilled(o, now) for o in self.obligations.values() if o.action == action)

    def eligible(self, action, now, operation_type="normal"):
        if not self.policy_allowed[action]:
            return False
        if operation_type != "normal":
            return operation_type in {"compensation", "reconciliation"} and any(
                o.action == action and o.kind == operation_type and not self.fulfilled(o, now)
                for o in self.obligations.values())
        if self.method in {"SCOPE_DT", "full_policy_reevaluation"}:
            return self.registry.values[self.graph.actions[action].root] and self.recovery_ready(action, now)
        failed = {i for i, v in enumerate(self.registry.local) if not v}
        if self.method == "global_suspension":
            return not failed and all(self.fulfilled(o, now) for o in self.obligations.values())
        if self.method == "fixed_local_isolation":
            return self.graph.actions[action].scope not in {self.graph.nodes[d].scope for d in failed}
        _, affected = self.graph.reverse_reachable(failed)
        return action not in affected

    def issue(self, action, now, operation_type="normal"):
        with self.lock:
            if not self.eligible(action, now, operation_type):
                return None
            # Recovery authority has separate requirements: current policy, an open
            # matching obligation, and a trusted recovery executor, not the failed
            # normal-action predicate. Its permit cannot authorize normal work.
            support = ()
            if operation_type == "normal" and self.method in {"SCOPE_DT", "full_policy_reevaluation"}:
                support = self.registry.support(self.graph.actions[action].root)
                if support is None:
                    return None
            p = Permit(action, self.graph.actions[action].scope, operation_type, now + 100,
                       self.policy_version, tuple((d, self.registry.epochs[d]) for d in support))
            p = Permit(**p.payload(), mac=signature(self.key, p.payload()))
            self.permits[action, operation_type] = p
            return p

    def admit(self, permit, action, now, operation_type="normal"):
        with self.lock:
            if permit is None:
                return False, "missing_permit"
            if not hmac.compare_digest(permit.mac, signature(self.key, permit.payload())):
                return False, "bad_signature"
            if (permit.action != action or permit.scope != self.graph.actions[action].scope
                    or permit.operation_type != operation_type):
                return False, "wrong_scope_or_operation"
            if now >= permit.expires or permit.mac in self.revoked:
                return False, "expired_or_revoked"
            if permit.policy_version != self.policy_version:
                return False, "policy_version"
            if any(self.registry.epochs[d] != epoch for d, epoch in permit.bindings):
                return False, "epoch_mismatch"
            if not self.eligible(action, now, operation_type):
                return False, "requirements"
            return True, "admitted"

    def execute(self, action, now):
        """Retry authorization, never execution, when an existing permit is stale."""
        with self.lock:
            old = self.permits.get((action, "normal"))
            accepted, reason = self.admit(old, action, now)
            stale = reason in {"epoch_mismatch", "expired_or_revoked", "policy_version"}
            if not accepted:
                accepted, reason = self.admit(self.issue(action, now), action, now)
            return accepted, reason, stale

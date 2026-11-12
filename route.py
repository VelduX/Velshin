"""Orders pins into a walking route, teleporting when walking would cost more."""
import time

import numpy as np

TELEPORT_COST = 250  # map units a teleport is worth; loading screens are not free
IMPROVE_SECONDS = 1.5  # the local search stops here even if it could still shave a little
REGION_SECONDS = 5  # all sub-areas of a whole region together; Liyue settles in about this
GROUP_SIZE = 400  # pins; larger requests are planned per sub-area
LIST_LIMIT = 500  # pins; below this plain lists make the local search faster than numpy lookups


class Costs:
    """Walking is straight-line distance; arriving by teleport costs the same from anywhere."""

    def __init__(self, places, waypoints, start):
        """Tables are float32 numpy arrays: a whole region has 1600 pins, 2.5 million pairs."""
        spots = np.asarray(places, dtype=np.float32)
        gates = np.asarray(waypoints, dtype=np.float32).reshape(-1, 2)
        if len(gates):
            gate_gap = np.hypot(spots[:, None, 0] - gates[None, :, 0], spots[:, None, 1] - gates[None, :, 1])
            nearest = gate_gap.argmin(axis=1)
            self.entry = [gates[i].tolist() for i in nearest]
            self.teleport = TELEPORT_COST + gate_gap[np.arange(len(spots)), nearest]
        else:
            self.entry = [None] * len(spots)
            self.teleport = np.full(len(spots), np.inf, dtype=np.float32)
        self.walk = np.hypot(spots[:, None, 0] - spots[None, :, 0], spots[:, None, 1] - spots[None, :, 1])
        self.first_walk = (np.hypot(spots[:, 0] - start[0], spots[:, 1] - start[1]) if start
                           else np.full(len(spots), np.inf, dtype=np.float32))
        self.table = np.minimum(self.walk, self.teleport[None, :]).tolist() if len(spots) <= LIST_LIMIT else np.minimum(self.walk, self.teleport[None, :])
        self.first = np.minimum(self.first_walk, self.teleport).tolist()

    def step(self, a, b):
        """a is None for the start of the route."""
        return self.first[b] if a is None else self.table[a][b]

    def teleports(self, a, b):
        walk = self.first_walk[b] if a is None else self.walk[a][b]
        return self.teleport[b] < walk

    def total(self, order):
        return sum(self.step(a, b) for a, b in zip([None, *order[:-1]], order))


def greedy(costs, count):
    """Always the cheapest next pin; the passes below then repair what this gets wrong."""
    taken = np.zeros(count, dtype=bool)
    order, row = [], np.asarray(costs.first, dtype=np.float64)
    for _ in range(count):
        best = int(np.where(taken, np.inf, row).argmin())
        taken[best] = True
        order.append(best)
        row = np.asarray(costs.table[best], dtype=np.float64)
    return order


def reverse_pass(costs, order):
    """2-opt: turning a stretch around removes crossings. Teleports make costs one-way, so both directions are summed."""
    n = len(order)
    forward = [0.0]
    backward = [0.0]
    for a, b in zip(order, order[1:]):
        forward.append(forward[-1] + costs.step(a, b))
        backward.append(backward[-1] + costs.step(b, a))
    for i in range(n - 1):
        before = order[i - 1] if i else None
        for k in range(i + 1, n):
            after = order[k + 1] if k + 1 < n else None
            old = costs.step(before, order[i]) + forward[k] - forward[i] + (costs.step(order[k], after) if after is not None else 0)
            new = costs.step(before, order[k]) + backward[k] - backward[i] + (costs.step(order[i], after) if after is not None else 0)
            if new < old - 1e-6:
                order[i:k + 1] = order[i:k + 1][::-1]
                return True
    return False


def move_pass(costs, order):
    """Or-opt: a pin left behind on the way is moved to where the route passes it anyway."""
    n = len(order)
    for i in range(n):
        node = order[i]
        before = order[i - 1] if i else None
        after = order[i + 1] if i + 1 < n else None
        removed = costs.step(before, node) + (costs.step(node, after) - costs.step(before, after) if after is not None else 0)
        rest = order[:i] + order[i + 1:]
        for j in range(len(rest) + 1):
            if j == i:
                continue
            left = rest[j - 1] if j else None
            right = rest[j] if j < len(rest) else None
            added = costs.step(left, node) + (costs.step(node, right) - costs.step(left, right) if right is not None else 0)
            if added < removed - 1e-6:
                order[:] = rest[:j] + [node] + rest[j:]
                return True
    return False


def plan_group(points, waypoints, start, seconds):
    places = [(p["x"], p["y"]) for p in points]
    costs = Costs(places, waypoints, start)
    order = greedy(costs, len(points))
    deadline = time.time() + seconds
    while time.time() < deadline and (reverse_pass(costs, order) or move_pass(costs, order)):
        pass
    stops = []
    for a, b in zip([None, *order[:-1]], order):
        teleport = costs.teleports(a, b) and costs.entry[b]
        stop = {key: value for key, value in points[b].items() if key != "group"}
        stops.append({**stop, "teleport": list(costs.entry[b]) if teleport else None})
    return stops


def plan(points, waypoints, start=None):
    """points: [{id, x, y, group?}]. Returns stops: [{id, x, y, teleport}], teleport being a waypoint or None.

    A whole region is too big to polish in one go, so it is done sub-area by sub-area ("group"),
    each started where the last one ended, and the sub-areas are visited nearest first.
    """
    if not points:
        return []
    groups = {}
    for point in points:
        groups.setdefault(point.get("group"), []).append(point)
    if len(points) <= GROUP_SIZE or len(groups) == 1:
        return plan_group(points, waypoints, start, IMPROVE_SECONDS)
    stops, here = [], start
    while groups:
        def gap(key):
            members = groups[key]
            middle = (sum(p["x"] for p in members) / len(members), sum(p["y"] for p in members) / len(members))
            return ((middle[0] - here[0]) ** 2 + (middle[1] - here[1]) ** 2) if here else -len(members)
        members = groups.pop(min(groups, key=gap))
        share = REGION_SECONDS * len(members) / len(points)
        part = plan_group(members, waypoints, here, share)
        stops.extend(part)
        here = (part[-1]["x"], part[-1]["y"])
    return stops

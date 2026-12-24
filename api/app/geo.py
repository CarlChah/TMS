"""Road network: a bundled US highway graph with shortest-path routing.

This is the routing provider for version 1. It needs no outside service. A Google
Maps provider can replace it later by implementing the same three functions:
``route``, ``miles`` and ``snap``.
"""
from __future__ import annotations

import heapq
import json
from array import array
import math
import os
from functools import lru_cache
from pathlib import Path

from . import tenant

DATA = Path(__file__).parent / "data" / "roads.json"
CONNECTOR_FACTOR = 1.25  # local streets between a dock and the highway are not straight
EARTH_MI = 3958.8


def haversine(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Great-circle distance in miles."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return EARTH_MI * 2 * math.asin(min(1.0, math.sqrt(h)))


# Shortest-path trees kept in memory, across every company (about 95 kB each).
TREE_LIMIT = int(os.environ.get("TMS_ROUTE_CACHE", "700"))

class RoadGraph:
    def __init__(self, path: Path = DATA):
        raw = json.loads(path.read_text())
        self.nodes: list[tuple[float, float]] = [tuple(n) for n in raw["nodes"]]
        self.edges = raw["edges"]
        self.adj: list[list[tuple[int, int]]] = [[] for _ in self.nodes]  # node -> [(neighbor, edge id)]
        for i, e in enumerate(self.edges):
            self.adj[e["a"]].append((e["b"], i))
            self.adj[e["b"]].append((e["a"], i))
        # spatial buckets for snapping
        self._grid: dict[tuple[int, int], list[int]] = {}
        for i, (lon, lat) in enumerate(self.nodes):
            self._grid.setdefault((int(lon), int(lat)), []).append(i)
        # Roads closed by a signal, kept per company: one carrier's storm must not reroute another's trucks.
        self._closed_by: dict[int | None, frozenset[int]] = {}
        # Shortest-path trees, kept per distinct set of closed roads. Companies with nothing closed share one.
        self._sp_caches: dict[frozenset[int], dict[int, tuple[array, array]]] = {frozenset(): {}}

    # -- snapping ---------------------------------------------------------
    def snap(self, lon: float, lat: float) -> int:
        """Nearest graph node to a point."""
        return self._snap(round(lon, 3), round(lat, 3))

    @lru_cache(maxsize=20000)
    def _snap(self, lon: float, lat: float) -> int:
        best, bi = 1e18, 0
        cx, cy = int(lon), int(lat)
        for r in range(0, 6):
            for dx in range(-r, r + 1):
                for dy in range(-r, r + 1):
                    if max(abs(dx), abs(dy)) != r:
                        continue
                    for i in self._grid.get((cx + dx, cy + dy), ()):
                        d = haversine(lon, lat, *self.nodes[i])
                        if d < best:
                            best, bi = d, i
            if best < 1e17 and r >= 1 and best < (r) * 50:
                break
        return bi

    # -- shortest paths ---------------------------------------------------
    @property
    def closed(self) -> frozenset[int]:
        """Edge ids closed for the company the code is working for."""
        return self._closed_by.get(tenant.company_id(), frozenset())

    def set_closed(self, edge_ids: set[int]) -> None:
        key = tenant.company_id()
        new = frozenset(edge_ids)
        if new:
            self._closed_by[key] = new
        else:
            self._closed_by.pop(key, None)
        in_use = set(self._closed_by.values()) | {frozenset()}
        for k in [k for k in self._sp_caches if k not in in_use]:
            del self._sp_caches[k]

    def forget_company(self, company_id: int | None) -> None:
        self._closed_by.pop(company_id, None)

    def _tree(self, src: int) -> tuple[array, array]:
        """Shortest-path tree from a node: (miles to every node, edge used to reach it).

        Paths are chosen by weighted miles (a mile on a secondary highway counts for
        more than a mile of interstate) and reported in real miles.
        """
        closed = self.closed
        cache = self._sp_caches.setdefault(closed, {})
        hit = cache.get(src)
        if hit:
            return hit
        n = len(self.nodes)
        cost = [math.inf] * n
        miles = array("d", [math.inf]) * n
        prev = array("i", [-1]) * n  # edge id used to reach node
        cost[src] = 0.0
        miles[src] = 0.0
        pq = [(0.0, src)]
        adj, edges = self.adj, self.edges
        while pq:
            d, u = heapq.heappop(pq)
            if d > cost[u]:
                continue
            for v, eid in adj[u]:
                if eid in closed:
                    continue
                e = edges[eid]
                nd = d + e["mi"] * e.get("w", 1.0)
                if nd < cost[v]:
                    cost[v] = nd
                    miles[v] = miles[u] + e["mi"]
                    prev[v] = eid
                    heapq.heappush(pq, (nd, v))
        cache[src] = (miles, prev)
        # A tree is about 95 kB, and every company with its own road closures has its own set of them. Keep the total
        # bounded across all companies, so many carriers with different storms fit in a small server's memory.
        if sum(len(c) for c in self._sp_caches.values()) > TREE_LIMIT:
            big = max(self._sp_caches.values(), key=len)
            for k in list(big)[: max(1, len(big) // 3)]:  # drop the oldest third of the largest set
                if k != src or big is not cache:
                    big.pop(k, None)
        return miles, prev

    def miles(self, lon1: float, lat1: float, lon2: float, lat2: float) -> float:
        """Driving miles between two points."""
        direct = haversine(lon1, lat1, lon2, lat2)
        if direct < 1e-6:
            return 0.0
        a, b = self.snap(lon1, lat1), self.snap(lon2, lat2)
        ca = haversine(lon1, lat1, *self.nodes[a]) * CONNECTOR_FACTOR
        cb = haversine(lon2, lat2, *self.nodes[b]) * CONNECTOR_FACTOR
        local = direct * CONNECTOR_FACTOR
        if a == b:
            return round(min(local, ca + cb) if local < 25 else ca + cb, 2)
        d = self._tree(a)[0][b]
        if math.isinf(d):
            return round(local * 1.3, 2)
        # Short hops are quicker on local roads than detouring to a highway.
        return round(min(ca + d + cb, local) if direct < 40 else ca + d + cb, 2)

    def route(self, lon1: float, lat1: float, lon2: float, lat2: float) -> dict:
        """Path between two points.

        Returns ``{"miles", "points": [[lon, lat], ...], "cum": [miles at each point],
        "edges": [edge id or -1 per segment between points]}``.
        """
        pts: list[tuple[float, float]] = [(lon1, lat1)]
        seg_edges: list[int] = []
        a, b = self.snap(lon1, lat1), self.snap(lon2, lat2)
        direct = haversine(lon1, lat1, lon2, lat2)
        ca = haversine(lon1, lat1, *self.nodes[a]) * CONNECTOR_FACTOR
        cb = haversine(lon2, lat2, *self.nodes[b]) * CONNECTOR_FACTOR
        dist, prev = self._tree(a)
        use_graph = a != b and not math.isinf(dist[b]) and not (direct < 40 and direct * CONNECTOR_FACTOR <= ca + dist[b] + cb)
        if use_graph:
            chain = []
            n = b
            while n != a:
                eid = prev[n]
                e = self.edges[eid]
                chain.append((eid, n))
                n = e["a"] if e["b"] == n else e["b"]
            chain.reverse()
            cur = a
            pts.append(self.nodes[a])
            seg_edges.append(-1)
            for eid, n in chain:
                e = self.edges[eid]
                g = e["g"] if e["a"] == cur else list(reversed(e["g"]))
                for p in g[1:]:
                    pts.append((p[0], p[1]))
                    seg_edges.append(eid)
                cur = n
            pts.append((lon2, lat2))
            seg_edges.append(-1)
        else:
            pts.append((lon2, lat2))
            seg_edges.append(-1)
        # cumulative miles; scale each segment so totals match edge mileage
        cum = [0.0]
        for i in range(1, len(pts)):
            d = haversine(*pts[i - 1], *pts[i])
            cum.append(cum[-1] + d * (CONNECTOR_FACTOR if seg_edges[i - 1] == -1 else 1.0))
        total = self.miles(lon1, lat1, lon2, lat2)
        if cum[-1] > 0:
            k = total / cum[-1]
            cum = [c * k for c in cum]
        return {"miles": total, "points": [[p[0], p[1]] for p in pts], "cum": cum, "edges": seg_edges}

    def edges_near(self, lon: float, lat: float, radius_mi: float) -> set[int]:
        out = set()
        for i, e in enumerate(self.edges):
            for p in (e["g"][0], e["g"][len(e["g"]) // 2], e["g"][-1]):
                if haversine(lon, lat, p[0], p[1]) <= radius_mi:
                    out.add(i)
                    break
        return out

    def edges_named(self, name: str, lon: float, lat: float, radius_mi: float) -> set[int]:
        return {i for i in self.edges_near(lon, lat, radius_mi) if self.edges[i]["name"] == name}


_graph: RoadGraph | None = None


def graph() -> RoadGraph:
    global _graph
    if _graph is None:
        _graph = RoadGraph()
    return _graph


def point_at(route: dict, miles: float) -> tuple[float, float, int, float]:
    """Position ``miles`` along a route: (lon, lat, edge id, heading degrees)."""
    cum, pts = route["cum"], route["points"]
    if miles <= 0:
        i = 1
        t = 0.0
    elif miles >= cum[-1]:
        i = len(pts) - 1
        t = 1.0
    else:
        lo, hi = 0, len(cum) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if cum[mid] <= miles:
                lo = mid
            else:
                hi = mid
        i = hi
        span = cum[hi] - cum[lo]
        t = (miles - cum[lo]) / span if span > 0 else 0.0
    (x1, y1), (x2, y2) = pts[i - 1], pts[i]
    heading = math.degrees(math.atan2((x2 - x1) * math.cos(math.radians(y1)), y2 - y1)) % 360
    return x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, route["edges"][i - 1], heading

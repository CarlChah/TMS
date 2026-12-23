"""Build the bundled US highway graph and map layers from Natural Earth (public domain).

Usage:
    python api/scripts/build_roadgraph.py ne_10m_roads.geojson ne_50m_admin_1_states_provinces.geojson

Inputs come from https://github.com/nvkelso/natural-earth-vector (geojson folder).
Outputs:
    api/app/data/roads.json        routable graph (nodes, edges with geometry)
    web/public/geo/roads.json      GeoJSON lines for the map
    web/public/geo/states.json     GeoJSON polygons of the lower 48 states
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BBOX = (-125.5, 24.0, -66.5, 49.6)  # lower 48


def hav(a, b):
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


def inside(pt):
    return BBOX[0] <= pt[0] <= BBOX[2] and BBOX[1] <= pt[1] <= BBOX[3]


def simplify(pts, tol_mi=0.6):
    """Douglas-Peucker in a local flat projection."""
    if len(pts) < 3:
        return pts
    lat0 = math.radians(pts[0][1])
    xy = [(p[0] * 69.17 * math.cos(lat0), p[1] * 69.05) for p in pts]
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        (x1, y1), (x2, y2) = xy[i], xy[j]
        dx, dy = x2 - x1, y2 - y1
        n = math.hypot(dx, dy) or 1e-9
        best, bi = 0.0, None
        for k in range(i + 1, j):
            d = abs((xy[k][0] - x1) * dy - (xy[k][1] - y1) * dx) / n
            if d > best:
                best, bi = d, k
        if bi is not None and best > tol_mi:
            keep[bi] = True
            stack += [(i, bi), (bi, j)]
    return [p for p, k in zip(pts, keep) if k]


# Road classes kept, with a routing weight: trucks prefer interstates, so a mile
# on a secondary highway counts as more than a mile when choosing a path.
def road_class(level, typ):
    if typ in ("Ferry Route", "Road") or level in ("Ferry", "U/C"):
        return None
    if level == "Interstate":
        return (2, 1.0)
    if typ in ("Major Highway", "Beltway", "Bypass"):
        return (1, 1.12)
    if level in ("Federal", "State") and typ == "Secondary Highway":
        return (0, 1.3)
    return None


CELL = 0.25
MAX_EDGE_MI = 25.0


def main(roads_path: str, states_path: str) -> None:
    feats = json.load(open(roads_path))["features"]
    lines = []  # (points, label, class, weight)
    for f in feats:
        p = f["properties"]
        if p.get("sov_a3") != "USA":
            continue
        rc = road_class(p.get("level"), p.get("type"))
        if rc is None:
            continue
        g = f["geometry"]
        parts = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
        name = p.get("name")
        label = (f"I-{name}" if p.get("level") == "Interstate" else f"US-{name}" if p.get("level") == "Federal" else f"SR-{name}") if name else ""
        for part in parts:
            run = []
            for x, y in part:
                q = (round(x, 4), round(y, 4))
                if inside(q):
                    if not run or run[-1] != q:
                        run.append(q)
                else:
                    if len(run) >= 2:
                        lines.append((run, label, rc[0], rc[1]))
                    run = []
            if len(run) >= 2:
                lines.append((run, label, rc[0], rc[1]))

    # ---- planar noding: split lines wherever they cross or touch -------------
    grid = defaultdict(list)
    for li, (pts, _, _, _) in enumerate(lines):
        for si in range(len(pts) - 1):
            (x1, y1), (x2, y2) = pts[si], pts[si + 1]
            for cx in range(int(math.floor(min(x1, x2) / CELL)), int(math.floor(max(x1, x2) / CELL)) + 1):
                for cy in range(int(math.floor(min(y1, y2) / CELL)), int(math.floor(max(y1, y2) / CELL)) + 1):
                    grid[(cx, cy)].append((li, si))
    splits = defaultdict(list)  # (line, segment) -> [(t, point)]
    seen = set()
    for cell in grid.values():
        for i in range(len(cell)):
            la, sa = cell[i]
            p1, p2 = lines[la][0][sa], lines[la][0][sa + 1]
            for j in range(i + 1, len(cell)):
                lb, sb = cell[j]
                if la == lb:
                    continue
                k = (la, sa, lb, sb)
                if k in seen:
                    continue
                seen.add(k)
                p3, p4 = lines[lb][0][sb], lines[lb][0][sb + 1]
                d = (p2[0] - p1[0]) * (p4[1] - p3[1]) - (p2[1] - p1[1]) * (p4[0] - p3[0])
                if abs(d) < 1e-14:
                    continue
                t = ((p3[0] - p1[0]) * (p4[1] - p3[1]) - (p3[1] - p1[1]) * (p4[0] - p3[0])) / d
                u = ((p3[0] - p1[0]) * (p2[1] - p1[1]) - (p3[1] - p1[1]) * (p2[0] - p1[0])) / d
                if -1e-9 <= t <= 1 + 1e-9 and -1e-9 <= u <= 1 + 1e-9:
                    pt = (round(p1[0] + t * (p2[0] - p1[0]), 4), round(p1[1] + t * (p2[1] - p1[1]), 4))
                    splits[(la, sa)].append((min(1.0, max(0.0, t)), pt))
                    splits[(lb, sb)].append((min(1.0, max(0.0, u)), pt))
    # T-junctions: a line that ends just short of (or on) another line joins it there
    for li, (pts, _, _, _) in enumerate(lines):
        for end in (pts[0], pts[-1]):
            cx, cy = int(math.floor(end[0] / CELL)), int(math.floor(end[1] / CELL))
            best = None
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for lb, sb in grid.get((cx + dx, cy + dy), ()):
                        if lb == li:
                            continue
                        p3, p4 = lines[lb][0][sb], lines[lb][0][sb + 1]
                        kx = math.cos(math.radians(end[1]))
                        vx, vy = (p4[0] - p3[0]) * kx, p4[1] - p3[1]
                        wx, wy = (end[0] - p3[0]) * kx, end[1] - p3[1]
                        L = vx * vx + vy * vy
                        t = 0.0 if L == 0 else max(0.0, min(1.0, (wx * vx + wy * vy) / L))
                        q = (p3[0] + t * (p4[0] - p3[0]), p3[1] + t * (p4[1] - p3[1]))
                        dd = hav(end, q)
                        if dd < 0.6 and (best is None or dd < best[0]):
                            best = (dd, lb, sb, t, q)
            if best:
                _, lb, sb, t, q = best
                splits[(lb, sb)].append((t, (round(q[0], 4), round(q[1], 4))))

    def key(pt):
        return (round(pt[0] / 0.012), round(pt[1] / 0.009))

    node_of, nodes = {}, []

    def node(pt):
        k = key(pt)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                n = node_of.get((k[0] + dx, k[1] + dy))
                if n is not None and hav(nodes[n], pt) < 0.7:
                    return n
        node_of[k] = len(nodes)
        nodes.append(pt)
        return node_of[k]

    endpoints = set()
    for pts, _, _, _ in lines:
        endpoints.add(pts[0])
        endpoints.add(pts[-1])
    raw = []  # (points, label, class, weight)
    for li, (pts, label, cls, w) in enumerate(lines):
        seg = [pts[0]]
        for si in range(len(pts) - 1):
            for t, q in sorted(splits.get((li, si), ())):
                if q != seg[-1]:
                    seg.append(q)
                if len(seg) >= 2:
                    raw.append((seg, label, cls, w))
                seg = [q]
            nxt = pts[si + 1]
            if nxt != seg[-1]:
                seg.append(nxt)
            if nxt in endpoints and len(seg) >= 2:
                raw.append((seg, label, cls, w))
                seg = [nxt]
        if len(seg) >= 2:
            raw.append((seg, label, cls, w))

    E = []  # dict edges on snapped nodes
    seen_pair = {}
    for seg, label, cls, w in raw:
        a, b = node(seg[0]), node(seg[-1])
        if a == b:
            continue
        miles = sum(hav(seg[i], seg[i + 1]) for i in range(len(seg) - 1))
        k = (min(a, b), max(a, b))
        if k in seen_pair:  # the same stretch drawn twice: keep the better road
            o = E[seen_pair[k]]
            if (cls, -miles) > (o["cls"], -o["mi"]):
                o.update({"a": a, "b": b, "mi": miles, "name": label, "cls": cls, "w": w, "geom": seg})
            continue
        seen_pair[k] = len(E)
        E.append({"a": a, "b": b, "mi": miles, "name": label, "cls": cls, "w": w, "geom": seg})

    # ---- merge chains through plain bends so the graph stays small -----------
    def build_adj(edges):
        adj = defaultdict(list)
        for i, e in enumerate(edges):
            if e is None:
                continue
            adj[e["a"]].append(i)
            adj[e["b"]].append(i)
        return adj

    changed = True
    while changed:
        changed = False
        adj = build_adj(E)
        for n, inc in list(adj.items()):
            if len(inc) != 2:
                continue
            e1, e2 = E[inc[0]], E[inc[1]]
            if e1 is None or e2 is None or e1 is e2 or e1["cls"] != e2["cls"] or e1["mi"] + e2["mi"] > MAX_EDGE_MI:
                continue
            g1 = e1["geom"] if e1["b"] == n else list(reversed(e1["geom"]))
            g2 = e2["geom"] if e2["a"] == n else list(reversed(e2["geom"]))
            a = e1["a"] if e1["b"] == n else e1["b"]
            b = e2["b"] if e2["a"] == n else e2["a"]
            if a == b:
                continue
            E[inc[0]] = {"a": a, "b": b, "mi": e1["mi"] + e2["mi"], "name": e1["name"] if e1["mi"] >= e2["mi"] else e2["name"],
                         "cls": e1["cls"], "w": e1["w"], "geom": g1 + g2[1:]}
            E[inc[1]] = None
            changed = True
            # adjacency is now stale around these nodes; the outer loop rebuilds it and runs another pass
        E = [e for e in E if e is not None]

    out_edges = [{"a": e["a"], "b": e["b"], "mi": round(e["mi"], 2), "name": e["name"], "interstate": e["cls"] == 2, "cls": e["cls"], "w": e["w"],
                  "geom": simplify(e["geom"])} for e in E]
    adj = defaultdict(list)
    for e in out_edges:
        adj[e["a"]].append(e["b"])
        adj[e["b"]].append(e["a"])

    # Components; bridge small gaps so the graph is one piece.
    def components():
        comp, cid = {}, 0
        for s in list(adj):
            if s in comp:
                continue
            stack = [s]
            comp[s] = cid
            while stack:
                u = stack.pop()
                for v in adj[u]:
                    if v not in comp:
                        comp[v] = cid
                        stack.append(v)
            cid += 1
        return comp, cid

    for _ in range(2000):
        comp, ncomp = components()
        if ncomp <= 1:
            break
        sizes = defaultdict(int)
        for c in comp.values():
            sizes[c] += 1
        main_c = max(sizes, key=sizes.get)
        small = min((c for c in sizes if c != main_c), key=lambda c: sizes[c])
        best = None
        for u in (n for n, c in comp.items() if c == small):
            for v, c in comp.items():
                if c != small and abs(nodes[u][0] - nodes[v][0]) < 0.6 and abs(nodes[u][1] - nodes[v][1]) < 0.45:
                    d = hav(nodes[u], nodes[v])
                    if best is None or d < best[0]:
                        best = (d, u, v)
        if best is None or best[0] > 25:
            drop = {n for n, c in comp.items() if c == small}  # an isolated fragment
            out_edges[:] = [e for e in out_edges if e["a"] not in drop and e["b"] not in drop]
            for n in drop:
                adj.pop(n, None)
            continue
        d, u, v = best
        out_edges.append({"a": u, "b": v, "mi": round(d * 1.15, 2), "name": "", "interstate": False, "cls": 0, "w": 1.4, "geom": [nodes[u], nodes[v]]})
        adj[u].append(v)
        adj[v].append(u)

    used = sorted({e["a"] for e in out_edges} | {e["b"] for e in out_edges})
    remap = {n: i for i, n in enumerate(used)}
    graph = {
        "source": "Natural Earth 10m roads (public domain): interstates, US and state highways",
        "nodes": [[nodes[n][0], nodes[n][1]] for n in used],
        "edges": [
            {"a": remap[e["a"]], "b": remap[e["b"]], "mi": e["mi"], "name": e["name"], "i": int(e["interstate"]), "c": e["cls"], "w": e["w"], "g": e["geom"]}
            for e in out_edges
        ],
    }
    (ROOT / "api/app/data").mkdir(parents=True, exist_ok=True)
    (ROOT / "api/app/data/roads.json").write_text(json.dumps(graph, separators=(",", ":")))

    web = ROOT / "web/public/geo"
    web.mkdir(parents=True, exist_ok=True)
    fc = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"id": i, "name": e["name"], "i": e["i"], "c": e["c"]},
             "geometry": {"type": "LineString", "coordinates": [[round(x, 3), round(y, 3)] for x, y in e["g"]]}}
            for i, e in enumerate(graph["edges"])
        ],
    }
    (web / "roads.json").write_text(json.dumps(fc, separators=(",", ":")))

    st = json.load(open(states_path))["features"]
    keep = []
    for f in st:
        p = f["properties"]
        if p.get("iso_a2") != "US" or p.get("postal") in ("AK", "HI"):
            continue

        def rnd(c):
            return [rnd(x) for x in c] if isinstance(c[0], list) else [round(c[0], 3), round(c[1], 3)]

        keep.append({"type": "Feature", "properties": {"name": p.get("name"), "postal": p.get("postal")},
                     "geometry": {"type": f["geometry"]["type"], "coordinates": rnd(f["geometry"]["coordinates"])}})
    (web / "states.json").write_text(json.dumps({"type": "FeatureCollection", "features": keep}, separators=(",", ":")))
    print(f"nodes={len(graph['nodes'])} edges={len(graph['edges'])} states={len(keep)}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])

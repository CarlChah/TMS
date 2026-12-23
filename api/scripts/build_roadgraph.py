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


def main(roads_path: str, states_path: str) -> None:
    feats = json.load(open(roads_path))["features"]
    lines = []
    for f in feats:
        p = f["properties"]
        if p.get("sov_a3") != "USA":
            continue
        level, typ = p.get("level"), p.get("type")
        if level == "Interstate" or (level == "Federal" and typ in ("Major Highway", "Beltway", "Bypass")):
            g = f["geometry"]
            parts = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
            for part in parts:
                part = [(round(x, 4), round(y, 4)) for x, y in part]
                if len(part) >= 2 and all(inside(q) for q in part):
                    name = p.get("name")
                    label = (f"I-{name}" if level == "Interstate" else f"US-{name}") if name else ""
                    lines.append((part, label, level == "Interstate"))

    # Node the network: every line endpoint is a node; snap endpoints within ~0.6 mi.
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

    # Split lines at interior vertices that coincide with another line's endpoint.
    endpoints = set()
    for part, _, _ in lines:
        endpoints.add(part[0])
        endpoints.add(part[-1])
    edges = []
    for part, label, inter in lines:
        seg = [part[0]]
        for pt in part[1:]:
            seg.append(pt)
            if pt in endpoints and len(seg) >= 2:
                edges.append((seg, label, inter))
                seg = [pt]
        if len(seg) >= 2:
            edges.append((seg, label, inter))

    out_edges = []
    adj = defaultdict(list)
    for seg, label, inter in edges:
        a, b = node(seg[0]), node(seg[-1])
        if a == b:
            continue
        miles = sum(hav(seg[i], seg[i + 1]) for i in range(len(seg) - 1))
        geom = simplify(seg)
        eid = len(out_edges)
        out_edges.append({"a": a, "b": b, "mi": round(miles, 2), "name": label, "interstate": inter, "geom": geom})
        adj[a].append(b)
        adj[b].append(a)

    # Components; bridge small gaps so the graph is one piece.
    def components():
        comp, cid = {}, 0
        for s in range(len(nodes)):
            if s in comp or s not in adj:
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

    for _ in range(400):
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
                if c != small:
                    d = hav(nodes[u], nodes[v])
                    if best is None or d < best[0]:
                        best = (d, u, v)
        d, u, v = best
        if d > 60:
            # Drop isolated far fragments.
            drop = {n for n, c in comp.items() if c == small}
            out_edges[:] = [e for e in out_edges if e["a"] not in drop and e["b"] not in drop]
            for n in drop:
                for m in adj.pop(n, []):
                    if m in adj:
                        adj[m] = [x for x in adj[m] if x != n]
            continue
        out_edges.append({"a": u, "b": v, "mi": round(d * 1.1, 2), "name": "", "interstate": False, "geom": [nodes[u], nodes[v]]})
        adj[u].append(v)
        adj[v].append(u)

    used = sorted({e["a"] for e in out_edges} | {e["b"] for e in out_edges})
    remap = {n: i for i, n in enumerate(used)}
    graph = {
        "source": "Natural Earth 10m roads (public domain), interstates and major US highways",
        "nodes": [[nodes[n][0], nodes[n][1]] for n in used],
        "edges": [
            {"a": remap[e["a"]], "b": remap[e["b"]], "mi": e["mi"], "name": e["name"], "i": int(e["interstate"]), "g": e["geom"]}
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
            {"type": "Feature", "properties": {"id": i, "name": e["name"], "i": e["i"]},
             "geometry": {"type": "LineString", "coordinates": e["g"]}}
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

"""Exports: graph JSON (detailed + semantic), GraphML, and nodes/edges CSV."""
from __future__ import annotations

import csv
import json

import networkx as nx
import numpy as np


def plain(v):
    """Convert numpy and tuple values into JSON-safe Python values."""
    if isinstance(v, dict):
        return {str(k): plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.floating):
        return float(v)
    if isinstance(v, np.bool_):
        return bool(v)
    return v


def graph_to_dict(G, S, extra):
    nodes = [dict(id=str(n), **plain(d)) for n, d in G.nodes(data=True)]
    edges = [dict(source=str(u), target=str(v), key=str(k), **plain(d))
             for u, v, k, d in G.edges(keys=True, data=True)]
    semantic = [dict(source=str(u), target=str(v), network=d["network"],
                     path=[str(x) for x in d["path"]]) for u, v, d in S.edges(data=True)]
    out = dict(format="takween-graph-v1", nodes=nodes, edges=edges, semantic_edges=semantic)
    out.update(plain(extra))
    return out


def _graphml_attrs(d):
    out = {}
    for k, v in d.items():
        if v is None:
            continue
        if isinstance(v, (list, dict, tuple)):
            out[k] = json.dumps(plain(v))
        else:
            out[k] = plain(v)
    return out


def write_graphml(G, path):
    H = nx.MultiGraph()
    for n, d in G.nodes(data=True):
        H.add_node(str(n), **_graphml_attrs(d))
    for u, v, k, d in G.edges(keys=True, data=True):
        H.add_edge(str(u), str(v), key=str(k), **_graphml_attrs(d))
    nx.write_graphml(H, path)


def _write_rows(path, rows):
    fields = []
    for r in rows:
        for k in r:
            if k not in fields:
                fields.append(k)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in r.items()})


def write_csv(graph_dict, nodes_path, edges_path):
    _write_rows(nodes_path, graph_dict["nodes"])
    _write_rows(edges_path, graph_dict["edges"])


def write_json(obj, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(plain(obj), f, indent=2)

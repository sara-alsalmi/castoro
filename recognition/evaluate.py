"""Score a predicted graph.json against the PID2Graph reference of the same sheet.

Both sides go through the SAME converter (graphml_to_graph.convert_graph), so the comparison is
graph.json against graph.json: no node-kind mapping, no special rule for arrows (both sides treat an
arrow as a point on the pipe), connectors and crossings mean the same on both sides.

Metrics (precision / recall / F1):
  symbols      equipment nodes (pump, valve, tank, equipment, instrument, inlet_outlet) matched one-to-one by
               box overlap (IoU >= 0.3); `typed` also needs the same type
  links        pairs of matched equipment joined by ONE pipe run (pipe or signal), i.e. direct neighbours
  reach        pairs of matched equipment in the same pipe network when only junctions and open ends are
               walked through (a tee joins branches; equipment stops the walk)
The reference is built WITHOUT the hand-read sheet-7 tags and fixes, so it is the dataset's own labels.

  tags         only for sheets with a hand-read tag file (simulation/data/sheet<N>_tags.json; today sheet 7):
               a reference tag counts when the matched predicted symbol carries the same text (spaces and dashes
               ignored). PID2Graph itself has no text labels.
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "simulation" / "convert"))
from graphml_to_graph import convert  # noqa: E402

EQUIP = {"pump", "valve", "tank", "vessel", "equipment", "instrument", "inlet_outlet", "heat_exchanger"}
IOU_MIN = 0.3


def reference(sheet: str) -> dict:
    from recognition.to_graph import load_assumptions
    gml = ROOT / "data/PID2Graph/Complete/PID2Graph OPEN100" / f"{sheet}.graphml"
    g, _ = convert(gml, load_assumptions(), None, None, f"OPEN100/{sheet}", ROOT)
    return g


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def prf(tp: int, n_pred: int, n_ref: int) -> dict:
    p = tp / n_pred if n_pred else 0.0
    r = tp / n_ref if n_ref else 0.0
    return {"tp": tp, "pred": n_pred, "ref": n_ref, "precision": round(p, 3), "recall": round(r, 3),
            "f1": round(2 * p * r / (p + r), 3) if p + r else 0.0}


def match(pred: dict, ref: dict) -> dict[str, str]:
    """pred equipment id -> ref equipment id (one-to-one, by box IoU)."""
    P = [n for n in pred["nodes"] if n["type"] in EQUIP]
    R = [n for n in ref["nodes"] if n["type"] in EQUIP]
    if not P or not R:
        return {}
    cost = np.array([[-_iou(p["bbox_px"], r["bbox_px"]) for r in R] for p in P])
    rows, cols = linear_sum_assignment(cost)
    return {P[i]["id"]: R[j]["id"] for i, j in zip(rows, cols) if -cost[i, j] >= IOU_MIN}


def direct_links(g: dict) -> set[frozenset]:
    eq = {n["id"] for n in g["nodes"] if n["type"] in EQUIP}
    return {frozenset((e["from"], e["to"])) for e in g["edges"] if e["from"] in eq and e["to"] in eq and e["from"] != e["to"]}


def reach(g: dict) -> set[frozenset]:
    eq = {n["id"] for n in g["nodes"] if n["type"] in EQUIP}
    adj: dict[str, set[str]] = {}
    for e in g["edges"]:
        adj.setdefault(e["from"], set()).add(e["to"])
        adj.setdefault(e["to"], set()).add(e["from"])
    pairs = set()
    for s in eq:
        seen, stack = {s}, [s]
        while stack:
            u = stack.pop()
            for v in adj.get(u, ()):
                if v in seen:
                    continue
                seen.add(v)
                if v in eq:
                    if v != s:
                        pairs.add(frozenset((s, v)))
                else:
                    stack.append(v)
    return pairs


def score(pred: dict, ref: dict) -> dict:
    m = match(pred, ref)
    types_p = {n["id"]: n["type"] for n in pred["nodes"]}
    types_r = {n["id"]: n["type"] for n in ref["nodes"]}
    n_pred = sum(1 for n in pred["nodes"] if n["type"] in EQUIP)
    n_ref = sum(1 for n in ref["nodes"] if n["type"] in EQUIP)
    out = {"symbols": prf(len(m), n_pred, n_ref),
           "symbols_typed": prf(sum(1 for p, r in m.items() if types_p[p] == types_r[r]), n_pred, n_ref)}
    for name, fn in (("links", direct_links), ("reach", reach)):
        P, R = fn(pred), fn(ref)
        mapped = {frozenset(m[x] for x in pair) for pair in P if all(x in m for x in pair)}
        out[name] = prf(len(mapped & R), len(P), len(R))
    per_type = {}
    for t in sorted({types_r[r] for r in types_r if types_r[r] in EQUIP}):
        nr = sum(1 for n in ref["nodes"] if n["type"] == t)
        np_ = sum(1 for n in pred["nodes"] if n["type"] == t)
        tp = sum(1 for p, r in m.items() if types_r[r] == t and types_p[p] == t)
        per_type[t] = prf(tp, np_, nr)
    out["per_type"] = per_type
    return out


def _norm(t) -> str:
    return "".join(ch for ch in str(t).upper() if ch.isalnum())


def tag_score(pred: dict, ref: dict, sheet: str) -> dict | None:
    f = ROOT / "simulation" / "data" / f"sheet{sheet}_tags.json"
    if not f.exists():
        return None
    truth = {nid: info["tag"] for nid, info in json.loads(f.read_text(encoding="utf-8"))["nodes"].items()
             if info.get("tag")}
    inv = {r: p for p, r in match(pred, ref).items()}
    tags_p = {n["id"]: n["tag"].get("value") for n in pred["nodes"]}
    n_pred = sum(1 for v in tags_p.values() if v)
    tp = sum(1 for r, t in truth.items() if r in inv and tags_p.get(inv[r]) and _norm(tags_p[inv[r]]) == _norm(t))
    return prf(tp, n_pred, len(truth))


def pooled(rows: list[dict], key: str) -> dict:
    tp = sum(r[key]["tp"] for r in rows)
    return prf(tp, sum(r[key]["pred"] for r in rows), sum(r[key]["ref"] for r in rows))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pred_dir", type=Path, help="folder with <sheet>.graph.json")
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args()
    rows = []
    for p in sorted(a.pred_dir.glob("*.graph.json"), key=lambda p: int(p.name.split(".")[0])):
        sheet = p.name.split(".")[0]
        s = score(json.loads(p.read_text()), reference(sheet))
        s["sheet"] = sheet
        t = tag_score(json.loads(p.read_text()), reference(sheet), sheet)
        if t:
            s["tags"] = t
        rows.append(s)
        print(f"{sheet:>3}  symbols {s['symbols']['f1']:.3f}  typed {s['symbols_typed']['f1']:.3f}  "
              f"links {s['links']['f1']:.3f} (P {s['links']['precision']:.2f} R {s['links']['recall']:.2f})  "
              f"reach {s['reach']['f1']:.3f}" + (f"  tags {s['tags']['f1']:.3f} (P {s['tags']['precision']:.2f} "
                                                f"R {s['tags']['recall']:.2f})" if "tags" in s else ""))
    summary = {k: pooled(rows, k) for k in ("symbols", "symbols_typed", "links", "reach")}
    print("pooled", json.dumps(summary))
    if a.out:
        a.out.write_text(json.dumps({"pooled": summary, "sheets": rows}, indent=1))


if __name__ == "__main__":
    main()

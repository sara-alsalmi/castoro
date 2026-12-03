"""PID2Graph GraphML / image I/O helpers (no networkx dependency, fast ElementTree parse)."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

NS = "{http://graphml.graphdrawing.org/xmlns}"


@dataclass(frozen=True)
class Node:
    id: str
    label: str
    box: tuple[float, float, float, float]  # xmin, ymin, xmax, ymax

    @property
    def center(self) -> tuple[float, float]:
        x1, y1, x2, y2 = self.box
        return (x1 + x2) / 2, (y1 + y2) / 2


@dataclass(frozen=True)
class Edge:
    u: str
    v: str
    label: str  # "solid" | "non-solid"


def parse_graphml(data: bytes | str | Path) -> tuple[dict[str, Node], list[Edge]]:
    """Parse a PID2Graph GraphML file (path or raw bytes) into nodes and edges."""
    if isinstance(data, (str, Path)):
        data = Path(data).read_bytes()
    root = ET.fromstring(data)
    keys = {k.get("id"): k.get("attr.name") for k in root.iter(f"{NS}key")}
    nodes: dict[str, Node] = {}
    for n in root.iter(f"{NS}node"):
        d = {keys[x.get("key")]: x.text for x in n.iter(f"{NS}data")}
        box = tuple(float(d[k]) for k in ("xmin", "ymin", "xmax", "ymax"))
        nodes[n.get("id")] = Node(n.get("id"), d.get("label", ""), box)  # type: ignore[arg-type]
    edges = []
    for e in root.iter(f"{NS}edge"):
        d = {keys[x.get("key")]: x.text for x in e.iter(f"{NS}data")}
        edges.append(Edge(e.get("source"), e.get("target"), d.get("edge_label", "solid")))
    return nodes, edges


def read_image(path: Path, flags: int = cv2.IMREAD_COLOR) -> np.ndarray:
    """cv2.imread that tolerates any path (decodes from bytes)."""
    img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), flags)
    if img is None:
        raise IOError(f"cannot read image: {path}")
    return img


def write_png(path: Path, img: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise IOError(f"cannot encode: {path}")
    buf.tofile(str(path))


def stroke_thickness(gray: np.ndarray, nodes: dict[str, Node], edges: list[Edge],
                     max_samples: int = 20) -> list[int]:
    """Dark-pixel run length perpendicular to long axis-aligned edges, at their midpoints."""
    out: list[int] = []
    dark = gray < 128
    h, w = dark.shape
    for e in edges:
        (x1, y1), (x2, y2) = nodes[e.u].center, nodes[e.v].center
        horiz = abs(y1 - y2) < 2 and abs(x1 - x2) > 40
        vert = abs(x1 - x2) < 2 and abs(y1 - y2) > 40
        if not (horiz or vert):
            continue
        mx, my = int(round((x1 + x2) / 2)), int(round((y1 + y2) / 2))
        if not (10 <= mx < w - 10 and 10 <= my < h - 10):
            continue
        prof = dark[my - 10:my + 11, mx] if horiz else dark[my, mx - 10:mx + 11]
        cands = [i for i in range(7, 14) if prof[i]]  # GT centres are not pixel-exact
        if not cands:
            continue
        a = b = min(cands, key=lambda i: abs(i - 10))
        while a > 0 and prof[a - 1]:
            a -= 1
        while b < len(prof) - 1 and prof[b + 1]:
            b += 1
        out.append(b - a + 1)
        if len(out) >= max_samples:
            break
    return out

"""Ready-made shape-counting figures for the tutor (the `shape_figure` tool): simple, primary-school
figures with every crossing point named and the triangles and quadrilaterals counted exactly
(app.sci.shapes), so the tutor never draws or counts one itself. A figure already shown in the chat is
not given again.
"""

import json
import random
import re
from collections.abc import Callable

from app.sci.shapes import count_shapes

Figure = dict


def _triangle_cevians(rng: random.Random, level: int) -> Figure:
    """Triangle ABC with lines from A to points on BC."""
    cuts = rng.randint(1, 2) if level == 1 else rng.randint(2, 3)
    pts = {"A": [2.5, 3.5], "B": [0, 0], "C": [5, 0]}
    xs = sorted(rng.sample([1, 1.5, 2, 2.5, 3, 3.5, 4], cuts))
    names = "DEG"[:cuts]
    for n, x in zip(names, xs, strict=True):
        pts[n] = [x, 0]
    return {"points": pts, "polygons": [["A", "B", "C"]], "segments": [["A", n] for n in names]}


def _rectangle_cuts(rng: random.Random, level: int) -> Figure:
    """Rectangle ABCD with vertical lines."""
    cuts = rng.randint(1, 2) if level == 1 else rng.randint(2, 3)
    pts = {"A": [0, 0], "B": [6, 0], "C": [6, 3], "D": [0, 3]}
    xs = sorted(rng.sample([1, 2, 3, 4, 5], cuts))
    segs = []
    for i, x in enumerate(xs):
        bottom, top = "EGH"[i], "MNP"[i]
        pts[bottom], pts[top] = [x, 0], [x, 3]
        segs.append([bottom, top])
    return {"points": pts, "polygons": [["A", "B", "C", "D"]], "segments": segs}


def _square_diagonals(rng: random.Random, level: int) -> Figure:
    pts = {"A": [0, 0], "B": [4, 0], "C": [4, 4], "D": [0, 4]}
    if level == 1 or rng.random() < 0.4:
        return {
            "points": pts,
            "polygons": [["A", "B", "C", "D"]],
            "segments": [rng.choice([["A", "C"], ["B", "D"]])],
        }
    pts["O"] = [2, 2]
    return {"points": pts, "polygons": [["A", "B", "C", "D"]], "segments": [["A", "C"], ["B", "D"]]}


def _house(rng: random.Random, level: int) -> Figure:
    """A square with a triangle roof; harder: a line down the middle of the square."""
    w = rng.choice([4, 5])
    pts = {"A": [0, 0], "B": [w, 0], "C": [w, 3], "D": [0, 3], "E": [w / 2, 5]}
    fig = {"points": pts, "polygons": [["A", "B", "C", "D"], ["D", "C", "E"]], "segments": []}
    if level == 2:
        pts["G"], pts["H"] = [w / 2, 0], [w / 2, 3]
        fig["segments"] = [["G", "H"]] if rng.random() < 0.5 else [["G", "E"]]
    return fig


def _triangle_band(rng: random.Random, level: int) -> Figure:
    """Triangle ABC cut by a line parallel to BC (a small triangle on top, a quadrilateral below)."""
    pts = {"A": [3, 4], "B": [0, 0], "C": [6, 0], "D": [1.5, 2], "E": [4.5, 2]}
    fig = {"points": pts, "polygons": [["A", "B", "C"]], "segments": [["D", "E"]]}
    if level == 2:
        pts["G"] = [3, 0]
        pts["H"] = [3, 2]
        fig["segments"].append(["A", "G"] if rng.random() < 0.5 else ["H", "G"])
    return fig


def _trapezoid(rng: random.Random, level: int) -> Figure:
    """Trapezoid ABCD with one or two lines straight down from the top corners."""
    pts = {"A": [0, 0], "B": [6, 0], "C": [4.5, 3], "D": [1.5, 3], "E": [1.5, 0], "G": [4.5, 0]}
    segs = [["D", "E"]] if level == 1 and rng.random() < 0.5 else [["D", "E"], ["C", "G"]]
    return {"points": pts, "polygons": [["A", "B", "C", "D"]], "segments": segs}


def _on(p: list[float], q: list[float], t: float) -> list[float]:
    """The point a fraction t of the way from p to q (exactly on the segment)."""
    return [round(p[0] + (q[0] - p[0]) * t, 4), round(p[1] + (q[1] - p[1]) * t, 4)]


def _triangle_inner_point(rng: random.Random, level: int) -> Figure:
    """Triangle ABC (A on top) with a point O inside joined to B and C, and the line from A through O
    down to D on BC: four parts, as in a textbook exercise. Easier: O joined to the three corners."""
    a = [rng.choice([2.6, 3, 3.4]), rng.choice([4, 4.5])]
    b, c = [0, 0], [rng.choice([6, 6.5, 7]), 0]
    d = _on(b, c, rng.choice([0.5, 0.55, 0.6]))
    o = _on(a, d, rng.choice([0.6, 0.65, 0.7]))
    pts = {"A": a, "B": b, "C": c, "O": o}
    if level == 1:
        return {
            "points": pts,
            "polygons": [["A", "B", "C"]],
            "segments": [["A", "O"], ["B", "O"], ["C", "O"]],
        }
    pts["D"] = d
    return {"points": pts, "polygons": [["A", "B", "C"]], "segments": [["A", "D"], ["B", "O"], ["C", "O"]]}


def _quad_fan(rng: random.Random, level: int) -> Figure:
    """A slanted quadrilateral ABCD with a point E on the bottom side joined to the top corners D and C
    (three triangles side by side); harder: also a line from E to a point G on side BC."""
    a, b = [0, 0], [rng.choice([6.5, 7]), rng.choice([-0.3, -0.5])]
    c, d = [rng.choice([4.5, 5]), rng.choice([3.3, 3.6])], [rng.choice([0.8, 1.2]), 3]
    e = _on(a, b, rng.choice([0.55, 0.6, 0.65]))
    pts = {"A": a, "B": b, "C": c, "D": d, "E": e}
    fig = {"points": pts, "polygons": [["A", "B", "C", "D"]], "segments": [["E", "D"], ["E", "C"]]}
    if level == 1 and rng.random() < 0.5:
        fig["segments"] = [["E", "D"]]  # a triangle and a quadrilateral
    elif level == 2:
        pts["G"] = _on(c, b, rng.choice([0.45, 0.5, 0.55]))
        fig["segments"].append(["E", "G"])
    return fig


FAMILIES: list[Callable[[random.Random, int], Figure]] = [
    _triangle_inner_point,
    _quad_fan,
    _triangle_cevians,
    _rectangle_cuts,
    _square_diagonals,
    _house,
    _triangle_band,
    _trapezoid,
]


def signature(fig: dict) -> str:
    """The same figure gives the same text, however the JSON was written."""
    pts = {
        str(k): [round(float(v[0]), 4), round(float(v[1]), 4)] for k, v in (fig.get("points") or {}).items()
    }
    return json.dumps(
        {
            "points": pts,
            "polygons": sorted(list(map(str, p)) for p in fig.get("polygons") or []),
            "segments": sorted(sorted(map(str, s)) for s in fig.get("segments") or []),
        },
        sort_keys=True,
    )


def _convex(fig: Figure, names: str) -> bool:
    """A quadrilateral (its corners in order round it) with no corner bent inwards."""
    pts = [fig["points"][n] for n in names]
    signs = set()
    for i in range(4):
        (ax, ay), (bx, by), (cx, cy) = pts[i], pts[(i + 1) % 4], pts[(i + 2) % 4]
        signs.add((bx - ax) * (cy - by) - (by - ay) * (cx - bx) > 0)
    return len(signs) == 1


def make_figure(level: int = 1, used: set[str] | frozenset[str] = frozenset(), rng=None) -> dict | None:
    """{"figure": visual JSON (dict), "triangles": [...], "quadrilaterals": [...]} or None when every
    figure we can make was shown already."""
    rng = rng or random.Random()
    level = 2 if level >= 2 else 1
    for _ in range(80):
        fig = rng.choice(FAMILIES)(rng, level)
        if signature(fig) in used:
            continue
        counts = count_shapes(fig)
        if counts["unnamed"] or not (counts["triangles"] or counts["quadrilaterals"]):
            continue
        if level == 1 and len(counts["triangles"]) + len(counts["quadrilaterals"]) > 8:
            continue  # level 1 stays small enough to count on one's fingers
        # A dart-shaped (concave) quadrilateral is not what a young learner calls a tứ giác: with
        # one in the figure, only the triangles are asked.
        quads = counts["quadrilaterals"]
        darts = [q for q in quads if not _convex(fig, q)]
        return {
            "figure": {"type": "geometry", **fig},
            "triangles": counts["triangles"],
            "quadrilaterals": None if darts else quads,
        }
    return None


def describe_new(level: int, used: set[str] | frozenset[str]) -> str:
    made = make_figure(level, used)
    if made is None:
        return "no new figure left at this level: try the other level, or move on to another exercise."
    t, q = made["triangles"], made["quadrilaterals"]
    out = (
        "Put this JSON, unchanged, in the reply's ```visual block:\n"
        + json.dumps(made["figure"], ensure_ascii=False)
        + f"\ntriangles: {len(t)}"
        + (f" ({', '.join(t)})" if t else "")
    )
    if q is None:
        out += "\nAsk only how many TRIANGLES this figure has (its quadrilaterals include dart shapes)."
    else:
        out += f"\nquadrilaterals: {len(q)}" + (f" ({', '.join(q)})" if q else "")
    return out + "\nKeep these counts to check the learner's answer (no need to call count_shapes)."


_VISUAL = re.compile(r"```visual\s*\n(.*?)```", re.S)


def figures_in(texts: list[str]) -> frozenset[str]:
    """Signatures of the geometry figures in earlier tutor replies."""
    found = set()
    for text in texts:
        for block in _VISUAL.findall(text or ""):
            try:
                spec = json.loads(block)
            except ValueError:
                continue
            if isinstance(spec, dict) and spec.get("type") == "geometry":
                try:
                    found.add(signature(spec))
                except (TypeError, ValueError, IndexError):
                    continue
    return frozenset(found)

"""Counting the triangles and quadrilaterals in a drawn figure, exactly (the tutor's `count_shapes`).

Kids' "how many triangles are in this picture?" questions are easy to get wrong by eye, and a
language model gets them wrong too (a reported answer, 20/12/2026: it said 3 triangles where the
figure had 5). This enumerates them with exact rational arithmetic:

1. every drawn segment (and every polygon side) is a line piece between two points;
2. where two pieces cross or touch, that is a corner too, named or not;
3. two corners are joined when one drawn piece contains both;
4. a triangle is 3 corners, pairwise joined, not in a line; a quadrilateral is 4 corners joined
   round in a cycle, no three in a row, sides not crossing each other.
"""

from fractions import Fraction
from itertools import combinations

Point = tuple[Fraction, Fraction]


def _frac(v) -> Fraction:
    return Fraction(str(v))


def _cross(o: Point, a: Point, b: Point) -> Fraction:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _on_segment(p: Point, a: Point, b: Point) -> bool:
    return (
        _cross(a, b, p) == 0
        and min(a[0], b[0]) <= p[0] <= max(a[0], b[0])
        and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])
    )


def _intersection(a: Point, b: Point, c: Point, d: Point) -> Point | None:
    """The single point shared by segments ab and cd, or None (parallel, apart or overlapping)."""
    den = (b[0] - a[0]) * (d[1] - c[1]) - (b[1] - a[1]) * (d[0] - c[0])
    if den == 0:
        return None
    t = ((c[0] - a[0]) * (d[1] - c[1]) - (c[1] - a[1]) * (d[0] - c[0])) / den
    u = ((c[0] - a[0]) * (b[1] - a[1]) - (c[1] - a[1]) * (b[0] - a[0])) / den
    if 0 <= t <= 1 and 0 <= u <= 1:
        return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
    return None


def _segments_cross(a: Point, b: Point, c: Point, d: Point) -> bool:
    """Whether ab and cd cross at a point inside both (not just sharing an end)."""
    p = _intersection(a, b, c, d)
    return p is not None and p not in (a, b) and p not in (c, d)


def count_shapes(figure: dict) -> dict:
    """{"triangles": [names], "quadrilaterals": [names], "unnamed": [(x, y), ...]} for a geometry spec."""
    raw = figure.get("points") or {}
    named: dict[Point, str] = {}
    for name, xy in raw.items():
        if isinstance(xy, list | tuple) and len(xy) == 2:
            named.setdefault((_frac(xy[0]), _frac(xy[1])), str(name))
    by_name = {n: p for p, n in named.items()}
    by_name.update({str(n): (_frac(xy[0]), _frac(xy[1])) for n, xy in raw.items() if len(xy) == 2})

    pieces: list[tuple[Point, Point]] = []
    for a, b in figure.get("segments") or []:
        if a in by_name and b in by_name and by_name[a] != by_name[b]:
            pieces.append((by_name[a], by_name[b]))
    for poly in figure.get("polygons") or []:
        ps = [by_name[n] for n in poly if n in by_name]
        for i in range(len(ps)):
            if ps[i] != ps[(i + 1) % len(ps)]:
                pieces.append((ps[i], ps[(i + 1) % len(ps)]))

    corners: set[Point] = set()
    for a, b in pieces:
        corners.update((a, b))
    for (a, b), (c, d) in combinations(pieces, 2):
        p = _intersection(a, b, c, d)
        if p is not None:
            corners.add(p)
    # A named point lying on a piece (not at its ends) is a corner of that piece too.
    corners.update(p for p in named if any(_on_segment(p, a, b) for a, b in pieces))

    unnamed = sorted(p for p in corners if p not in named)
    label = dict(named)
    for i, p in enumerate(unnamed):
        label[p] = f"•{i + 1}"

    on_piece = [frozenset(p for p in corners if _on_segment(p, a, b)) for a, b in pieces]

    def joined(p: Point, q: Point) -> bool:
        return any(p in s and q in s for s in on_piece)

    pts = sorted(corners)
    triangles = [
        (a, b, c)
        for a, b, c in combinations(pts, 3)
        if _cross(a, b, c) != 0 and joined(a, b) and joined(b, c) and joined(a, c)
    ]

    quads = []
    for four in combinations(pts, 4):
        a = four[0]
        for b, c, d in (
            (four[1], four[2], four[3]),
            (four[1], four[3], four[2]),
            (four[2], four[1], four[3]),
        ):
            cycle = (a, b, c, d)
            if not all(joined(cycle[i], cycle[(i + 1) % 4]) for i in range(4)):
                continue
            if any(_cross(cycle[i - 1], cycle[i], cycle[(i + 1) % 4]) == 0 for i in range(4)):
                continue
            if _segments_cross(a, b, c, d) or _segments_cross(b, c, d, a):
                continue
            quads.append(cycle)

    def name(shape) -> str:
        """Letters going round the shape, from its earliest letter, the friendlier way round
        (ABCD, not ADCB); a triangle's letters in order."""
        names = [label[p] for p in shape]
        if len(names) == 3:
            return "".join(sorted(names))
        i = names.index(min(names))
        forward = names[i:] + names[:i]
        backward = [forward[0], *reversed(forward[1:])]
        return "".join(min(forward, backward))

    return {
        "triangles": sorted(name(t) for t in triangles),
        "quadrilaterals": sorted(name(q) for q in quads),
        "unnamed": [(float(x), float(y)) for x, y in unnamed],
    }


def describe(figure: dict) -> str:
    """The tool's answer to the tutor."""
    r = count_shapes(figure)
    out = [
        f"triangles: {len(r['triangles'])}" + (f" ({', '.join(r['triangles'])})" if r["triangles"] else ""),
        f"quadrilaterals: {len(r['quadrilaterals'])}"
        + (f" ({', '.join(r['quadrilaterals'])})" if r["quadrilaterals"] else ""),
    ]
    if r["unnamed"]:
        spots = ", ".join(f"•{i + 1} at ({x:g}, {y:g})" for i, (x, y) in enumerate(r["unnamed"]))
        out.append(
            f"WARNING: lines cross at points without a name: {spots}. Add each as a named point in "
            "the figure (so the learner can name the shapes) and call count_shapes again."
        )
    return "\n".join(out)

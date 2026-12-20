"""count_shapes: exact counts of triangles and quadrilaterals, from figures kids are asked about."""

from app.orchestrator.tools import call_tool
from app.sci.shapes import count_shapes


def test_the_reported_trapezoid_has_five_triangles():
    # The figure from the reported answer of 20/12/2026: the tutor said 3 triangles, the learner 5.
    fig = {
        "points": {"A": [0, 0], "B": [5, 0], "C": [4, 3], "D": [1, 3], "E": [2, 0], "F": [3, 3]},
        "polygons": [["A", "B", "C", "D"]],
        "segments": [["A", "F"], ["D", "E"]],
    }
    r = count_shapes(fig)
    assert len(r["triangles"]) == 5
    assert r["quadrilaterals"] == ["ABCD", "ABCF", "BCDE"]
    assert r["unnamed"] == [(1.5, 1.5)]  # AF and DE cross at a point the figure did not name


def test_square_with_both_diagonals():
    fig = {
        "points": {"A": [0, 0], "B": [4, 0], "C": [4, 4], "D": [0, 4], "O": [2, 2]},
        "polygons": [["A", "B", "C", "D"]],
        "segments": [["A", "C"], ["B", "D"]],
    }
    r = count_shapes(fig)
    assert len(r["triangles"]) == 8
    assert r["quadrilaterals"] == ["ABCD"] and r["unnamed"] == []


def test_two_by_two_grid_has_nine_rectangles_and_no_triangles():
    pts = {f"{x}{y}": [x, y] for x in range(3) for y in range(3)}
    fig = {
        "points": pts,
        "polygons": [["00", "20", "22", "02"]],
        "segments": [["10", "12"], ["01", "21"]],
    }
    r = count_shapes(fig)
    assert len(r["quadrilaterals"]) == 9 and r["triangles"] == []


def test_triangle_split_by_a_line_from_the_top():
    fig = {
        "points": {"A": [2, 3], "B": [0, 0], "C": [4, 0], "M": [1, 0]},
        "polygons": [["A", "B", "C"]],
        "segments": [["A", "M"]],
    }
    r = count_shapes(fig)
    assert r["triangles"] == ["ABC", "ABM", "ACM"]
    assert r["quadrilaterals"] == []


async def test_tool_answers_with_counts_and_warns_about_unnamed_crossings():
    import json

    fig = {
        "points": {"A": [0, 0], "B": [4, 0], "C": [4, 4], "D": [0, 4]},
        "polygons": [["A", "B", "C", "D"]],
        "segments": [["A", "C"], ["B", "D"]],
    }
    out = await call_tool("count_shapes", json.dumps({"figure": json.dumps(fig)}))
    assert "triangles: 8" in out and "quadrilaterals: 1" in out and "WARNING" in out
    assert (await call_tool("count_shapes", json.dumps({"figure": "not json"}))).startswith("tool error")

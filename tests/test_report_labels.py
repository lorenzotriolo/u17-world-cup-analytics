"""Label placement for the report's hidden-gems map (report/make_data.py)."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("make_data", Path(__file__).parents[1] / "report" / "make_data.py")
md = importlib.util.module_from_spec(spec)
spec.loader.exec_module(md)

# the six labelled gems after the semi-finals: Joseph, Muhoozi and Magala sit almost on one line
POINTS = [("Chole", 0.817, 1.506), ("Diawara", 0.614, 1.312), ("Joseph", 0.677, 1.017),
          ("Muhoozi", 0.751, 0.988), ("Magala", 0.789, 0.958), ("Erkinov", 0.631, 0.934)]


def _boxes(placed):
    return [md.label_box(d["anchor"], d["radar"], d["score"] + d["dy"], d["label"]) for d in placed]


def test_crowded_labels_do_not_overlap():
    boxes = _boxes(md.place_labels(POINTS))
    assert not any(md.overlap(a, b) for i, a in enumerate(boxes) for b in boxes[i + 1:])


def test_label_stays_next_to_its_point_when_there_is_room():
    placed = md.place_labels([("Chole", 0.817, 1.506), ("Diawara", 0.614, 1.312)])
    assert all(d["dy"] == 0 for d in placed)


def test_moved_label_gets_a_leader_line():
    placed = md.place_labels(POINTS)
    moved = [d for d in placed if d["dy"]]
    assert moved
    tikz = md.radar_nodes(placed)
    assert tikz.count("\\draw") == len(moved)

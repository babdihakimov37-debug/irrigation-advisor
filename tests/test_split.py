"""T7: chronological, embargoed split; no leakage between partitions."""
from datetime import date

import pytest

from irrigation.study import StudyConfig, load_study

S = load_study()


def test_split_assignment_and_embargo():
    assert S.split_of(date(2026, 11, 16)) == "train" and S.split_of(date(2026, 11, 30)) == "train"
    assert S.split_of(date(2026, 12, 1)) == "embargo" and S.split_of(date(2026, 12, 6)) == "embargo"
    assert S.split_of(date(2026, 12, 3)) == "validation" and S.split_of(date(2026, 12, 9)) == "test"
    assert S.split_of(date(2026, 12, 13)) == "outside"


def test_partitions_are_disjoint_and_ordered():
    labels = {d: S.split_of(d) for d in S.target_dates}
    train = [d for d, l in labels.items() if l == "train"]; val = [d for d, l in labels.items() if l == "validation"]
    test = [d for d, l in labels.items() if l == "test"]
    assert max(train) < min(val) and max(val) < min(test)
    assert (min(val) - max(train)).days >= 2 and (min(test) - max(val)).days >= 2


def test_overlap_and_missing_embargo_are_rejected():
    raw = {"start": "2026-11-16", "end": "2026-12-12", "train": ["2026-11-16", "2026-12-02"], "embargo": [],
           "validation": ["2026-12-02", "2026-12-05"], "test": ["2026-12-07", "2026-12-12"]}
    with pytest.raises(ValueError):
        StudyConfig.from_dict(raw)
    raw["train"] = ["2026-11-16", "2026-12-01"]
    with pytest.raises(ValueError, match="embargo"):
        StudyConfig.from_dict(raw)


def test_test_partition_is_not_loaded_unless_requested(study_db):
    from irrigation.dataset import load_dataset
    conn, _, study = study_db
    assert "test" not in set(load_dataset(conn, study, "H1")["split"])

from pathlib import Path

import pytest


def test_quality_gate_and_difference_regions(monkeypatch):
    np = pytest.importorskip("numpy")
    pytest.importorskip("skimage")
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from qa.tools.quality import comparison, regions

    assert comparison(0.98, 0.982) == {"below_threshold": False, "ssim_drop": 0.002, "regression": True}
    assert not comparison(0.98, 0.9819)["regression"]
    assert comparison(0.9799, None)["below_threshold"]
    assert not comparison(0.9799, None)["regression"]
    frame = np.zeros((15, 15), dtype=bool)
    frame[2:5, 7:9] = True
    frame[12, 13] = True
    assert regions(frame) == [[7, 2, 2, 3], [13, 12, 1, 1]]

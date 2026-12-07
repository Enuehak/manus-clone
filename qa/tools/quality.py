"""Measure shipped Manus reference captures against the local mock app."""

import argparse
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
from PIL import Image
from scipy.ndimage import find_objects, label

from .compare import compare

QA = Path(__file__).resolve().parents[1]
SCREENS = {
    "home": ("home.png", "clone-home"),
    "task-chat": ("share1_top.png", "clone-task-closed"),
    "task-computer": ("share1_computer.png", "clone-task"),
}
THRESHOLD = Decimal("0.98")
DROP = Decimal("0.002")


def regions(diff):
    ids, _ = label(diff, structure=np.ones((3, 3)))
    counts = np.bincount(ids.ravel())
    boxes = []
    for i, (ys, xs) in enumerate(find_objects(ids), 1):
        boxes.append((int(counts[i]), [xs.start, ys.start, xs.stop - xs.start, ys.stop - ys.start]))
    return [box for _, box in sorted(boxes, key=lambda row: -row[0])[:8]]


def comparison(current, previous):
    score = Decimal(str(current))
    decrease = Decimal(str(previous)) - score if previous is not None else None
    return {"below_threshold": score < THRESHOLD,
            "ssim_drop": float(decrease) if decrease is not None else None,
            "regression": decrease is not None and decrease >= DROP}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    previous = json.loads(args.previous.read_text())["screens"] if args.previous and args.previous.is_file() else {}
    subprocess.run([sys.executable, str(QA / "tools/capture.py"), "--clone-base", args.base,
                    "--out", str(out / "captures"), "--targets", ",".join(target for _, target in SCREENS.values())],
                   check=True)
    shots = out / "captures/1440x900/run1"
    capture_log = json.loads((shots / "log.json").read_text())
    rows = {}
    table = ["| Screen | Pixel match | SSIM | SSIM drop | Largest difference regions (x, y, w, h) |",
             "|---|---:|---:|---:|---|"]
    for name, (reference, target) in SCREENS.items():
        if "error" in capture_log[target]:
            raise RuntimeError(f"{target}: {capture_log[target]['error']}")
        with Image.open(QA / "live" / reference) as ref, Image.open(shots / f"{target}.png") as clone:
            if ref.size != clone.size:
                raise ValueError(f"{name}: reference and clone dimensions differ")
            scores = compare(ref.convert("RGB"), {}, clone.convert("RGB"), {}, name,
                             SimpleNamespace(no_mask=True, out=out))["whole"]
        with Image.open(out / f"{name}-diff.png") as diff:
            boxes = regions(np.asarray(diff)[..., 0] > 0)
        old = previous.get(name, {}).get("ssim")
        row = {"pixel_match_percent": scores["pm"], "ssim": scores["ssim"], "previous_ssim": old,
               "difference_regions_xywh": boxes, **comparison(scores["ssim"], old)}
        rows[name] = row
        drop = "—" if old is None else f"{row['ssim_drop']:+.4f}"
        coordinates = "; ".join(map(str, boxes)) or "—"
        table.append(f"| {name} | {scores['pm']:.2f}% | {scores['ssim']:.4f} | {drop} | {coordinates} |")
    body = "\n".join(table) + "\n"
    (out / "quality.md").write_text(body, encoding="utf-8")
    (out / "quality.json").write_text(json.dumps({"screens": rows}, indent=2), encoding="utf-8")
    print(body)
    return int(any(row["regression"] for row in rows.values()))


if __name__ == "__main__":
    sys.exit(main())

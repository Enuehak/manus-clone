"""Capture clone public pages and compare unmasked viewports against qa/live references."""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright
from skimage.metrics import structural_similarity

QA = Path(__file__).resolve().parents[1]
VIEWS = ((1440, 900, 1), (393, 695, 3))
PAGES = {"landing": ("/", None), "pricing": ("/pricing", None),
         "login": ("/", "로그인"), "signup": ("/", "가입")}


def capture(base, out):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for width, height, dpr in VIEWS:
            for scheme in ("light", "dark"):
                context = browser.new_context(locale="ko-KR", color_scheme=scheme,
                                              viewport={"width": width, "height": height},
                                              device_scale_factor=dpr, is_mobile=dpr == 3, has_touch=dpr == 3)
                for name, (path, label) in PAGES.items():
                    page = context.new_page()
                    page.goto(base + path)
                    page.locator("[data-test=public-pricing]" if name == "pricing" else "[data-test=public-landing]").wait_for()
                    page.evaluate("document.fonts.ready")
                    if label:
                        page.get_by_role("button", name=label, exact=True).click()
                        page.get_by_role("dialog").wait_for()
                        page.wait_for_timeout(1880)
                    elif name == "landing":
                        page.locator(".public-prompts").evaluate("(el) => Promise.all(el.getAnimations({ subtree: true }).map(a => a.finished))")
                    page.screenshot(path=out / f"public-{name}-{scheme}-{width}x{height}.png")
                    page.close()
                context.close()


def linear_rgb(image):
    rgb = np.asarray(image, dtype=np.float32) / 255
    return np.where(rgb <= 0.03928, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4) * 255


def compare(live, clone, diff):
    a, b = [Image.open(path).convert("RGB") for path in (live, clone)]
    if a.size != b.size:
        raise ValueError(f"{live.name}: dimensions differ: {a.size} vs {b.size}")
    # Same 0.1 threshold, linear RGB -> YIQ conversion, and Gaussian SSIM as qa/tools/compare.py.
    r, g, bl = np.moveaxis(linear_rgb(a) - linear_rgb(b), 2, 0)
    y = 0.29889531 * r + 0.58662247 * g + 0.11448223 * bl
    i = 0.59597799 * r - 0.27417610 * g - 0.32180189 * bl
    q = 0.21147017 * r - 0.52261711 * g + 0.31114694 * bl
    mismatch = 0.5053 * y**2 + 0.299 * i**2 + 0.1957 * q**2 > 352.15
    mask = np.zeros((*mismatch.shape, 3), dtype=np.uint8)
    mask[mismatch] = [255, 0, 0]
    Image.fromarray(mask).save(diff)
    _, ssim = structural_similarity(np.asarray(a.convert("L")), np.asarray(b.convert("L")),
                                    data_range=255, gaussian_weights=True, sigma=1.5,
                                    use_sample_covariance=False, full=True)
    return 1 - mismatch.mean(), ssim.mean()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://127.0.0.1:5173")
    parser.add_argument("--refs", type=Path, default=QA / "live")
    parser.add_argument("--out", type=Path, default=QA / "public-captures")
    parser.add_argument("--compare-only", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if not args.compare_only:
        capture(args.base, args.out)
    print("| 화면 | 테마 설정 | CSS 뷰포트 / DPR | Pixel match | SSIM |")
    print("| --- | --- | --- | ---: | ---: |")
    for page in PAGES:
        for scheme in ("light", "dark"):
            for width, height, dpr in VIEWS:
                stem = f"public-{page}-{scheme}-{width}x{height}"
                name = stem + ".png"
                pm, ssim = compare(args.refs / name, args.out / name, args.out / (stem + "-diff.png"))
                print(f"| {page} | {scheme} | {width}×{height} / {dpr} | {pm:.4f} | {ssim:.4f} |")


if __name__ == "__main__":
    main()

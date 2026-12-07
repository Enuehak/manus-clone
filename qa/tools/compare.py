#!/usr/bin/env python3
"""Compare live manus.im captures with clone captures (see capture.py for the raw shots).

For each pair the union of the brand-mask rects is painted magenta on BOTH images and excluded
from every metric. Reported per pair:
  * pm      : per-pixel match with pixelmatch's colour-delta (threshold 0.1, anti-aliasing pixels
              counted — the stricter variant; pixelmatch v5 itself is not installed here)
  * ssim    : Gaussian SSIM (sigma 1.5, scikit-image)
  * per-region pm/ssim on the union of the live and clone element boxes
Also writes <tag>-diff.png and <tag>-sbs.png (live | clone | diff) into the output directory.

  python3 qa/tools/compare.py [--shots /tmp/qa-capture] [--out qa/diff] [--views 1440x900]
"""
import argparse, json, os
import numpy as np
from PIL import Image, ImageDraw
from skimage.metrics import structural_similarity

ap = argparse.ArgumentParser()
ap.add_argument('--shots', default='/workspace/tmp/qa-capture')
ap.add_argument('--out', default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'diff'))
ap.add_argument('--views', default='1440x900')
ap.add_argument('--runs', default='1,2')
ap.add_argument('--no-mask', action='store_true', help='Include the branding pixels in all comparisons')
MAGENTA = (255, 0, 255)
BG = np.array([248, 248, 247])

PAIRS = [('home', 'real-home', 'clone-home'),
         ('task-computer', 'real-share-computer', 'clone-task'),
         ('task-chat', 'real-share', 'clone-task-closed')]
REGIONS = ['sidebar', 'header', 'composer', 'chat', 'computer']


def keep_mask(m):
    x, y, w, h, label = m
    if label == 'logo:header-link' and h < 24:
        return False
    if label.startswith('logo:') and label not in ('logo:header-link', 'logo:clone') and (w < 16 or h < 16):
        return False
    return True


def load(sdir, run, name):
    img = Image.open(f'{sdir}/run{run}/{name}.png').convert('RGB')
    log = json.load(open(f'{sdir}/run{run}/log.json'))[name]
    return img, log


def clip(r, W, H):
    x, y, w, h = r
    x0, y0, x1, y1 = max(0, int(x)), max(0, int(y)), min(W, int(x + w)), min(H, int(y + h))
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def union(a, b):
    if not a: return b
    if not b: return a
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def pixel_delta(a, b):
    """pixelmatch v5 colour delta (YIQ weighting, threshold 0.1 -> max delta 352.15)."""
    x = np.asarray(a, float) / 255.0
    y = np.asarray(b, float) / 255.0
    x = np.where(x <= 0.03928, x / 12.92, ((x + 0.055) / 1.055) ** 2.4) * 255
    y = np.where(y <= 0.03928, y / 12.92, ((y + 0.055) / 1.055) ** 2.4) * 255
    dr, dg, db = x[..., 0] - y[..., 0], x[..., 1] - y[..., 1], x[..., 2] - y[..., 2]
    dy = 0.29889531 * dr + 0.58662247 * dg + 0.11448223 * db
    di = 0.59597799 * dr - 0.27417610 * dg - 0.32180189 * db
    dq = 0.21147017 * dr - 0.52261711 * dg + 0.31114694 * db
    return 0.5053 * dy * dy + 0.299 * di * di + 0.1957 * dq * dq


def compare(imA, logA, imB, logB, tag, A):
    W, H = imA.size
    masks = [] if A.no_mask else [m for m in (logA.get('masks', []) + logB.get('masks', [])) if keep_mask(m)]
    A_img, B_img = imA.copy(), imB.copy()
    mk = np.zeros((H, W), bool)
    for x, y, w, h, _ in masks:
        c = clip((x, y, w, h), W, H)
        if not c: continue
        for im in (A_img, B_img):
            ImageDraw.Draw(im).rectangle([c[0], c[1], c[2] - 1, c[3] - 1], fill=MAGENTA)
        mk[c[1]:c[3], c[0]:c[2]] = True
    na, nb = np.array(A_img, int), np.array(B_img, int)
    delta = pixel_delta(A_img, B_img)
    diff = delta > 35215 * 0.01
    ga, gb = np.array(Image.fromarray(np.array(A_img, np.uint8)).convert('L'), float), np.array(Image.fromarray(np.array(B_img, np.uint8)).convert('L'), float)
    _, smap = structural_similarity(ga, gb, data_range=255, gaussian_weights=True, sigma=1.5, use_sample_covariance=False, full=True)
    valid = ~mk
    ink = (np.abs(na - BG).max(2) > 6) | (np.abs(nb - BG).max(2) > 6)

    def score(sel):
        sel = sel & valid
        n = int(sel.sum())
        if n == 0: return None
        si = sel & ink; ni = int(si.sum())
        return {'pixels': n, 'ink_px': ni,
                'pm_ink': round(100 * (1 - (diff & si).sum() / ni), 2) if ni else None,
                'pm': round(100 * (1 - (diff & sel).sum() / n), 2),
                'ssim': round(float(smap[sel].mean()), 4)}

    res = {'whole': score(np.ones((H, W), bool)), 'masked_px': int(mk.sum()),
           'masks': [[int(v) for v in m[:4]] + [m[4]] for m in masks], 'regions': {}}
    ra, rb = logA.get('regions', {}), logB.get('regions', {})
    for r in REGIONS:
        a = clip(ra[r], W, H) if ra.get(r) else None
        b = clip(rb[r], W, H) if rb.get(r) else None
        u = union(a, b)
        if not u:
            res['regions'][r] = None
            continue
        sel = np.zeros((H, W), bool); sel[u[1]:u[3], u[0]:u[2]] = True
        s = score(sel)
        if s:
            s.update({'rect_xywh': [u[0], u[1], u[2] - u[0], u[3] - u[1]],
                      'real_box': list(ra[r]) if ra.get(r) else None, 'clone_box': list(rb[r]) if rb.get(r) else None})
        res['regions'][r] = s
    # diff + side-by-side
    dimg = np.zeros((H, W, 3), np.uint8)
    dimg[..., 0] = np.where(diff & valid, 255, 0)
    dimg[diff & valid] = [255, 0, 0]
    dimg[mk] = [255, 0, 255]
    Image.fromarray(dimg).save(f'{A.out}/{tag}-diff.png')
    sbs = Image.new('RGB', (W * 3, H), 'white')
    sbs.paste(A_img, (0, 0)); sbs.paste(B_img, (W, 0)); sbs.paste(Image.open(f'{A.out}/{tag}-diff.png'), (2 * W, 0))
    dr = ImageDraw.Draw(sbs)
    for k, v in res['regions'].items():
        if v:
            x, y, w, h = v['rect_xywh']
            for off in (0, W, 2 * W):
                dr.rectangle([x + off, y, x + off + w - 1, y + h - 1], outline=(0, 160, 255), width=2)
                dr.text((x + off + 4, y + 4), k, fill=(0, 120, 255))
    sbs.save(f'{A.out}/{tag}-sbs.png')
    return res


def main():
    A = ap.parse_args()
    os.makedirs(A.out, exist_ok=True)
    out = {'pairs': {}, 'stability': {}}
    for v in A.views.split(','):
        sdir = f'{A.shots}/{v}'
        for run in [int(x) for x in A.runs.split(',')]:
            for pname, real, clone in PAIRS:
                try:
                    ia, la = load(sdir, run, real); ib, lb = load(sdir, run, clone)
                except Exception as e:
                    out['pairs'][f'{v}/run{run}/{pname}'] = {'error': str(e)}
                    print(f'{v} run{run} {pname} ERROR {e}', flush=True)
                    continue
                tag = f'{v}-run{run}-{pname}'
                r = out['pairs'][f'{v}/run{run}/{pname}'] = compare(ia, la, ib, lb, tag, A)
                print(f'{v} run{run} {pname}: pm {r["whole"]["pm"]}% ssim {r["whole"]["ssim"]} ink-pm {r["whole"]["pm_ink"]}% masks {len(r["masks"])} ({r["masked_px"]}px)', flush=True)
        for name in ['real-home', 'real-share', 'real-share-computer', 'clone-home', 'clone-task', 'clone-task-closed', 'real-share-n', 'clone-task-n']:
            try:
                i1, l1 = load(sdir, 1, name); i2, l2 = load(sdir, 2, name)
                out['stability'][f'{v}/{name}'] = compare(i1, l1, i2, l2, f'stab-{v}-{name}', A)['whole']
            except Exception as e:
                out['stability'][f'{v}/{name}'] = {'error': str(e)}
    json.dump(out, open(f'{A.out}/results.json', 'w'), indent=1)
    print('->', f'{A.out}/results.json')


if __name__ == '__main__':
    main()

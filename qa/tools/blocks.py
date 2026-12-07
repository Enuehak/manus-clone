"""Block-aligned comparison: same-size UI blocks from the reference and the clone at any viewport.
Usage: python3 qa/tools/blocks.py ref.png clone.png out.json  (block pairs read from BLOCKS below, 1440x900)"""
import json, os, sys
import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity as ssim
import subprocess

NODE = '/workspace/.tools/node/bin/node'
PM = os.path.join(os.path.dirname(__file__), 'pm.js')
env = dict(os.environ, NODE_PATH='/workspace/.tools/qa/node_modules')


def pmatch(a, b, out, aa=False):
    Image.fromarray(a).save(out + '_a.png'); Image.fromarray(b).save(out + '_b.png')
    cmd = [NODE, PM, out + '_a.png', out + '_b.png'] + (['--include-aa'] if aa else []) + ['--out', out + ('_aa.png' if aa else '.png')]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    return json.loads(r.stdout)['pct']


def lab(a):
    a = a.astype(np.float64) / 255.0
    m = a.reshape(-1, 3)
    m = np.where(m > 0.04045, ((m + 0.055) / 1.055) ** 2.4, m / 12.92)
    M = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]])
    xyz = (m @ M.T) / np.array([0.95047, 1.0, 1.08883])
    e = 216 / 24389; k = 24389 / 27
    f = np.where(xyz > e, np.cbrt(xyz), (k * xyz + 16) / 116)
    return np.stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])], 1).reshape(a.shape)


def dE76(a, b):
    d = np.sqrt(((lab(a) - lab(b)) ** 2).sum(-1))
    return float(d.mean()), float(np.percentile(d, 95))


def ink_box(img, rect, thr=170):
    x, y, w, h = rect
    s = img[y:y + h, x:x + w].astype(int); m = s.mean(axis=2) < thr
    ys, xs = np.nonzero(m)
    return (x + int(xs.min()), y + int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)) if len(xs) else None


def cmp(name, ref, shot, rr, sr, out):
    a = ref[rr[1]:rr[1] + rr[3], rr[0]:rr[0] + rr[2]]
    b = shot[sr[1]:sr[1] + sr[3], sr[0]:sr[0] + sr[2]]
    H = max(a.shape[0], b.shape[0]); W = max(a.shape[1], b.shape[1])
    A = np.full((H, W, 3), 248, np.uint8); B = np.full((H, W, 3), 248, np.uint8)
    A[:a.shape[0], :a.shape[1]] = a; B[:b.shape[0], :b.shape[1]] = b
    base = os.path.join(out, 'blk-' + name.replace(' ', '_'))
    s = ssim(A.mean(axis=2), B.mean(axis=2), data_range=255, gaussian_weights=True, sigma=1.5, use_sample_covariance=False)
    p, pa = pmatch(A, B, base), pmatch(A, B, base, aa=True)
    de, de95 = dE76(A, B)
    return {'name': name, 'ref_rect': rr, 'clone_rect': sr, 'size': [a.shape[1], a.shape[0]], 'ssim': round(float(s), 4),
            'pm': round(p, 2), 'pm_aa': round(pa, 2), 'dE76_mean': round(de, 3), 'dE76_p95': round(de95, 3)}


def main():
    refp, shotp, outp = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(outp, exist_ok=True)
    ref = np.asarray(Image.open(refp).convert('RGB'))
    shot = np.asarray(Image.open(shotp).convert('RGB'))
    domp = shotp.replace('.png', '.json')
    dom = json.load(open(domp))
    def bx(k): return [int(round(v)) for v in dom[k]['box']]
    # reference blocks are the same pixel size at every viewport (fixed CSS sizes), so crop each side at its own origin
    pairs = [
        ('cards row', ref, shot, (602, 607, 768, 112), dom['cards']['box']),
        ('composer', ref, shot, (602, 1244, 768, 164), dom['composer']['box']),
    ]
    rows = []
    ri = ink_box(ref, (700, 500, 620, 100))
    ci = [int(round(v)) for v in dom['_ink']['h1']]
    # ink of the clone h1 from pixels (DOM range box includes leading)
    ci = ink_box(shot, (ci[0] - 20, ci[1] - 20, ci[2] + 40, ci[3] + 40))
    if ri and ci:
        rows.append(cmp('h1 greeting (ink-aligned)', ref, shot, ri, ci, outp))
    for name, R, S, rr, sb in pairs:
        sr = [int(round(v)) for v in sb[:2]] + [rr[2], rr[3]]
        rows.append(cmp(name, R, S, rr, sr, outp))
    json.dump(rows, open(os.path.join(outp, 'blocks.json'), 'w'), indent=1)
    for r in rows:
        print(f"{r['name']:26s} ssim={r['ssim']:.4f} pm={r['pm']:.2f}% pmAA={r['pm_aa']:.2f}% dE76={r['dE76_mean']:.3f} (p95 {r['dE76_p95']:.3f}) ref{r['ref_rect']} clone{r['clone_rect']}")


main()

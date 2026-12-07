"""Academic visual-QA metrics for the logged-in home clone vs the live reference.

Metrics: SSIM (Gaussian sigma=1.5), MS-SSIM (5 scales), worst-case 64px patch SSIM, CIE76 + CIEDE2000
colour difference (mean/p95), Sobel/Laplacian edge similarity, text-region pixelmatch (AA on/off) + SSIM,
layout geometry error + IoU, and full mask disclosure.

Usage: python3 qa/tools/vqa.py --ref R.png --shot C.png --dom C.json --out qa/visual-qa/<vp> [--mask pills]
"""
import argparse, json, os, subprocess
import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity as sk_ssim
from scipy import ndimage

PM = os.path.join(os.path.dirname(__file__), 'pm.js')
NODE = '/workspace/.tools/node/bin/node'


def pixelmatch(fa, fb, crop=None, mask=None, include_aa=False, out=None):
    cmd = [NODE, PM, fa, fb, '--threshold', '0.1']
    if include_aa: cmd.append('--include-aa')
    if crop: cmd += ['--crop', ','.join(str(v) for v in crop)]
    if mask: cmd += ['--mask', ';'.join(','.join(str(v) for v in m) for m in mask)]
    if out: cmd += ['--out', out]
    env = dict(os.environ, NODE_PATH='/workspace/.tools/qa/node_modules')
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if r.returncode: raise RuntimeError(r.stderr)
    return json.loads(r.stdout)


def rgb2lab(a):
    a = a.astype(np.float64) / 255.0
    m = a.reshape(-1, 3)
    m = np.where(m > 0.04045, ((m + 0.055) / 1.055) ** 2.4, m / 12.92)
    M = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = m @ M.T
    xyz /= np.array([0.95047, 1.0, 1.08883])
    e = 216 / 24389; k = 24389 / 27
    f = np.where(xyz > e, np.cbrt(xyz), (k * xyz + 16) / 116)
    L = 116 * f[:, 1] - 16; a_ = 500 * (f[:, 0] - f[:, 1]); b_ = 200 * (f[:, 1] - f[:, 2])
    return np.stack([L, a_, b_], 1).reshape(a.shape)


def ciede2000(lab1, lab2):
    L1, a1, b1 = lab1[..., 0], lab1[..., 1], lab1[..., 2]
    L2, a2, b2 = lab2[..., 0], lab2[..., 1], lab2[..., 2]
    C1 = np.hypot(a1, b1); C2 = np.hypot(a2, b2); Cb = (C1 + C2) / 2
    G = 0.5 * (1 - np.sqrt(Cb ** 7 / (Cb ** 7 + 25 ** 7)))
    a1p = (1 + G) * a1; a2p = (1 + G) * a2
    C1p = np.hypot(a1p, b1); C2p = np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360; h2p = np.degrees(np.arctan2(b2, a2p)) % 360
    dLp = L2 - L1; dCp = C2p - C1p
    dhp = h2p - h1p
    dhp = np.where(dhp > 180, dhp - 360, np.where(dhp < -180, dhp + 360, dhp))
    dhp = np.where(C1p * C2p == 0, 0, dhp)
    dHp = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dhp / 2))
    Lbp = (L1 + L2) / 2; Cbp = (C1p + C2p) / 2
    hbp = h1p + h2p
    hbp = np.where(np.abs(h1p - h2p) > 180, np.where(hbp < 360, (hbp + 360) / 2, (hbp - 360) / 2), hbp / 2)
    hbp = np.where(C1p * C2p == 0, h1p + h2p, hbp)
    T = (1 - 0.17 * np.cos(np.radians(hbp - 30)) + 0.24 * np.cos(np.radians(2 * hbp))
         + 0.32 * np.cos(np.radians(3 * hbp + 6)) - 0.20 * np.cos(np.radians(4 * hbp - 63)))
    dth = 30 * np.exp(-(((hbp - 275) / 25) ** 2))
    Rc = 2 * np.sqrt(Cbp ** 7 / (Cbp ** 7 + 25 ** 7))
    Sl = 1 + 0.015 * (Lbp - 50) ** 2 / np.sqrt(20 + (Lbp - 50) ** 2)
    Sc = 1 + 0.045 * Cbp; Sh = 1 + 0.015 * Cbp * T
    Rt = -np.sin(np.radians(2 * dth)) * Rc
    return np.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2 + Rt * (dCp / Sc) * (dHp / Sh))


def ms_ssim(g1, g2, scales=5):
    weights = np.array([0.0448, 0.2856, 0.3001, 0.2363, 0.1333])
    vals = []
    for i in range(scales):
        s = sk_ssim(g1, g2, data_range=255, gaussian_weights=True, sigma=1.5, use_sample_covariance=False)
        cs = sk_ssim(g1, g2, data_range=255, gaussian_weights=True, sigma=1.5, use_sample_covariance=False, full=True)[1].mean()
        vals.append((s, cs))
        if i < scales - 1:
            g1 = ndimage.uniform_filter(g1, 2)[::2, ::2]
            g2 = ndimage.uniform_filter(g2, 2)[::2, ::2]
    v = np.array(vals)
    return float(np.prod(np.maximum(v[:-1, 1], 1e-6) ** weights[:-1]) * np.maximum(v[-1, 0], 1e-6) ** weights[-1]), [float(v[i, 0]) for i in range(scales)]


def ink_bbox(img, rect, thr=170):
    x, y, w, h = rect
    sub = img[y:y + h, x:x + w].astype(int)
    m = sub.mean(axis=2) < thr
    ys, xs = np.nonzero(m)
    if len(xs) == 0: return None
    return (x + int(xs.min()), y + int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1))


def crop_pad(img, box, pad=6, bg=(248, 248, 247)):
    x, y, w, h = box
    return img[y - pad:y + h + pad, x - pad:x + w + pad]


def text_compare(ref, shot, ref_rect, shot_rect, name, workdir):
    ri = ink_bbox(ref, ref_rect); si = ink_bbox(shot, shot_rect)
    if not ri or not si:
        return {'name': name, 'error': 'no ink', 'ref_ink': ri, 'clone_ink': si}
    P = 6
    rc = crop_pad(ref, ri, P); sc = crop_pad(shot, si, P)
    H = max(rc.shape[0], sc.shape[0]); W = max(rc.shape[1], sc.shape[1])
    A = np.full((H, W, 3), 248.0); B = np.full((H, W, 3), 248.0)
    A[:rc.shape[0], :rc.shape[1]] = rc; B[:sc.shape[0], :sc.shape[1]] = sc
    pa = os.path.join(workdir, f'text-{name}.png'); pb = os.path.join(workdir, f'text-{name}-clone.png')
    Image.fromarray(A.astype(np.uint8)).save(pa); Image.fromarray(B.astype(np.uint8)).save(pb)
    pm = pixelmatch(pa, pb); pmaa = pixelmatch(pa, pb, include_aa=True)
    s = sk_ssim(A.mean(axis=2), B.mean(axis=2), data_range=255, gaussian_weights=True, sigma=1.5, use_sample_covariance=False)
    return {'name': name, 'ref_ink': [int(v) for v in ri], 'clone_ink': [int(v) for v in si],
            'd_xy': [int(si[0] - ri[0]), int(si[1] - ri[1])], 'd_wh': [int(si[2] - ri[2]), int(si[3] - ri[3])],
            'pm': round(pm['pct'], 2), 'pm_aa': round(pmaa['pct'], 2), 'ssim': round(float(s), 4),
            'canvas': [W, H]}


def iou(a, b):
    ax, ay, aw, ah = a; bx, by, bw, bh = b
    x0 = max(ax, bx); y0 = max(ay, by); x1 = min(ax + aw, bx + bw); y1 = min(ay + ah, by + bh)
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    return inter / (aw * ah + bw * bh - inter)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ref', required=True); ap.add_argument('--shot', required=True)
    ap.add_argument('--dom'); ap.add_argument('--out', required=True)
    ap.add_argument('--pills', action='store_true', help='also mask the top-right account-pill strip')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    ref = np.asarray(Image.open(a.ref).convert('RGB')).astype(np.uint8)
    shot = np.asarray(Image.open(a.shot).convert('RGB')).astype(np.uint8)
    assert ref.shape == shot.shape, (ref.shape, shot.shape)
    dom = json.load(open(a.dom)) if a.dom else {}

    # ---- masks (brand: logo, model wordmark, avatar initials) ----
    masks = [
        {'name': 'ref logo mark', 'rect': [12, 6, 28, 34]},
        {'name': 'clone logo mark', 'rect': [6, 5, 38, 38]},
        {'name': 'ref model wordmark', 'rect': [70, 10, 116, 26]},
        {'name': 'clone model wordmark', 'rect': [66, 10, 90, 26]},
        {'name': 'ref avatar initials', 'rect': [9, 1399, 34, 34]},
        {'name': 'clone avatar initials', 'rect': [9, 1399, 34, 34]},
    ]
    if a.pills:
        masks.append({'name': 'top-right account/billing pills (ref only; intentional difference)', 'rect': [1468, 4, 432, 40]})
    R = [m['rect'] for m in masks]
    masked = np.zeros(ref.shape[:2], bool)
    for x, y, w, h in R: masked[y:y + h, x:x + w] = True
    npx = ref.shape[0] * ref.shape[1]
    pm = pixelmatch(a.ref, a.shot, mask=R)
    pmaa = pixelmatch(a.ref, a.shot, mask=R, include_aa=True)
    # masked SSIM input (masked px set to page bg on both)
    refm = ref.copy(); shotm = shot.copy()
    refm[masked] = (248, 248, 247); shotm[masked] = (248, 248, 247)
    g1 = refm.mean(axis=2); g2 = shotm.mean(axis=2)
    ssim = float(sk_ssim(g1, g2, data_range=255, gaussian_weights=True, sigma=1.5, use_sample_covariance=False))
    msssim, scales = ms_ssim(g1, g2)
    _, S = sk_ssim(g1, g2, data_range=255, gaussian_weights=True, sigma=1.5, use_sample_covariance=False, full=True)
    patches = []
    H, W = S.shape
    for y in range(0, H - 63, 48):
        for x in range(0, W - 63, 48):
            if masked[y:y + 64, x:x + 64].mean() > 0.5: continue
            patches.append((float(S[y:y + 64, x:x + 64].mean()), x, y))
    patches.sort()
    # colour
    lab1 = rgb2lab(ref); lab2 = rgb2lab(shot)
    valid = ~masked
    c76 = np.sqrt(((lab1 - lab2) ** 2).sum(-1))[valid]
    c2k = ciede2000(lab1, lab2)[valid]
    # edges
    def sob(g):
        return np.hypot(ndimage.sobel(g, 0), ndimage.sobel(g, 1))
    e1 = sob(g1); e2 = sob(g2)
    v = valid
    e_sim = 1 - np.abs(e1[v] - e2[v]).mean() / (np.abs(e1[v]).mean() + 1e-9)
    thr = np.percentile(np.concatenate([e1[v], e2[v]]), 97)
    b1 = (e1 > thr) & v; b2 = (e2 > thr) & v
    edge_iou = float((b1 & b2).sum() / max(1, (b1 | b2).sum()))
    lap1 = np.abs(ndimage.laplace(g1)); lap2 = np.abs(ndimage.laplace(g2))
    lap_corr = float(np.corrcoef(lap1[v], lap2[v])[0, 1])

    # ---- text regions (ref rect, clone rect) ----
    texts = [
        ('h1 greeting', [700, 500, 620, 100], [700, 490, 620, 110]),
        ('card1 label', [600, 675, 140, 40], [600, 675, 140, 40]),
        ('card2 label', [756, 675, 140, 40], [756, 675, 140, 40]),
        ('card3 label', [912, 675, 140, 40], [912, 675, 140, 40]),
        ('card4 label', [1068, 675, 140, 40], [1068, 675, 140, 40]),
        ('card5 label', [1224, 675, 140, 40], [1224, 675, 140, 40]),
        ('model pill', [60, 8, 160, 32], [60, 8, 160, 32]),
        ('composer placeholder', [610, 1295, 360, 36], [610, 1295, 360, 36]),
        ('cloud label', [636, 1255, 50, 26], [636, 1255, 50, 26]),
        ('choose project label', [716, 1255, 110, 26], [716, 1255, 110, 26]),
    ]
    tstats = [text_compare(ref, shot, r, c, n, a.out) for n, r, c in texts]

    # ---- geometry ----
    geo = []
    if dom:
        def bx(k):
            v = dom.get(k)
            return [round(x, 1) for x in v['box']] if v else None
        pairs = [
            ('rail', [0, 0, 52, 1440], bx('rail')),
            ('logo (32px button)', [10, 8, 32, 32], bx('logo')),
            ('icon:new (32px button)', [10, 57, 32, 32], bx('first_icon')),
            ('icon:video', [10, 316, 32, 32], bx('video_icon')),
            ('divider', [12, 361, 28, 2], bx('divider')),
            ('icon:projects', [10, 374, 32, 32], bx('projects_icon')),
            ('icon:tasks', [10, 411, 32, 32], bx('tasks_icon')),
            ('cast', [10, 1327, 32, 32], bx('cast')),
            ('bell', [10, 1358, 32, 32], bx('bell')),
            ('avatar', [12, 1402, 28, 28], bx('avatar')),
            ('composer', [602, 1244, 768, 164], bx('composer')),
            ('composer head', [602, 1244, 768, 44], bx('chead')),
            ('composer card', [602, 1288, 768, 119], bx('ccard')),
            ('card 1', [602, 607, 144, 112], bx('card0')),
            ('card 2', [758, 607, 144, 112], bx('card1')),
            ('card 3', [914, 607, 144, 112], bx('card2')),
            ('card 4', [1070, 607, 144, 112], bx('card3')),
            ('card 5', [1226, 607, 144, 112], bx('card4')),
            ('plus button', [614, 1363, 32, 32], bx('plus')),
            ('connector chip', [655, 1363, 32, 32], bx('conn')),
            ('voice button', [1253, 1363, 32, 32], bx('voice')),
            ('mic button', [1285, 1363, 32, 32], bx('mic')),
            ('send button', [1325, 1363, 32, 32], bx('send')),
        ]
        for name, r, c in pairs:
            if not c: geo.append({'name': name, 'ref': r, 'clone': None}); continue
            geo.append({'name': name, 'ref': r, 'clone': c,
                        'd': [round(c[i] - r[i], 1) for i in range(4)], 'iou': round(iou(r, c), 4)})

    # ---- diff images ----
    maskline = ';'.join(','.join(map(str, m)) for m in R)
    pixelmatch(a.ref, a.shot, mask=R, out=os.path.join(a.out, 'diff.png'))
    pixelmatch(a.ref, a.shot, mask=R, include_aa=True, out=os.path.join(a.out, 'diff-aa.png'))
    sbs = Image.new('RGB', (ref.shape[1] * 3, ref.shape[0]))
    sbs.paste(Image.fromarray(ref), (0, 0)); sbs.paste(Image.fromarray(shot), (ref.shape[1], 0))
    d = Image.open(os.path.join(a.out, 'diff.png')).convert('RGB'); sbs.paste(d, (ref.shape[1] * 2, 0))
    sbs.resize((ref.shape[1] * 3 // 2, ref.shape[0] // 2)).save(os.path.join(a.out, 'sbs.png'))

    res = {
        'ref': a.ref, 'shot': a.shot, 'size': [int(ref.shape[1]), int(ref.shape[0])],
        'masks': masks, 'masked_px': int(masked.sum()), 'masked_pct': round(100 * masked.sum() / npx, 3),
        'global': {'pm': round(pm['pct'], 2), 'pm_aa': round(pmaa['pct'], 2), 'diff_px': pm['diff'],
                   'ssim': round(ssim, 4), 'ms_ssim': round(msssim, 4), 'ms_ssim_scales': [round(x, 4) for x in scales],
                   'worst_patch_ssim': round(patches[0][0], 4) if patches else None,
                   'worst_patch_at': [patches[0][1], patches[0][2]] if patches else None,
                   'p5_patch_ssim': round(float(np.percentile([p[0] for p in patches], 5)), 4) if patches else None,
                   'patches': len(patches),
                   'dE76_mean': round(float(c76.mean()), 3), 'dE76_p95': round(float(np.percentile(c76, 95)), 3),
                   'dE2000_mean': round(float(c2k.mean()), 3), 'dE2000_p95': round(float(np.percentile(c2k, 95)), 3),
                   'dE2000_p99': round(float(np.percentile(c2k, 99)), 3),
                   'edge_rel_sim': round(float(e_sim), 4), 'edge_iou_p97': round(edge_iou, 4),
                   'laplacian_corr': round(lap_corr, 4)},
        'texts': tstats, 'geometry': geo,
        'worst_patches': [{'ssim': round(p[0], 4), 'x': p[1], 'y': p[2]} for p in patches[:8]],
    }
    json.dump(res, open(os.path.join(a.out, 'metrics.json'), 'w'), indent=1)
    print(json.dumps(res['global'], indent=1))
    for t in tstats:
        print(t)
    print('\nGEOMETRY (ref -> clone, delta x,y,w,h, IoU)')
    for g in geo:
        print(f"{g['name']:24s} {str(g['ref']):24s} {str(g.get('clone')):24s} d={g.get('d')} IoU={g.get('iou')}")


main()

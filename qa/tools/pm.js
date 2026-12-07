// pixelmatch CLI: node pm.js a.png b.png [--include-aa] [--mask x,y,w,h;x,y,w,h] [--crop x,y,w,h] [--out diff.png]
const fs = require('fs');
const { PNG } = require('pngjs');
const pixelmatch = require('pixelmatch');
const args = process.argv.slice(2);
const [fa, fb] = args;
let includeAA = args.includes('--include-aa');
const get = (k) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : null; };
const maskStr = get('--mask'), cropStr = get('--crop'), out = get('--out'), thr = parseFloat(get('--threshold') || '0.1');

const A = PNG.sync.read(fs.readFileSync(fa));
const B = PNG.sync.read(fs.readFileSync(fb));
if (A.width !== B.width || A.height !== B.height) { console.error('size mismatch', A.width, A.height, B.width, B.height); process.exit(2); }
let W = A.width, H = A.height, ax = 0, ay = 0;
if (cropStr) { const [x, y, w, h] = cropStr.split(',').map(Number); ax = x; ay = y; W = w; H = h; }
const crop = (img) => {
  const o = new PNG({ width: W, height: H });
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const si = ((y + ay) * img.width + (x + ax)) * 4, di = (y * W + x) * 4;
    for (let c = 0; c < 4; c++) o.data[di + c] = img.data[si + c];
  }
  return o;
};
const a = crop(A), b = crop(B);
const masks = (maskStr || '').split(';').filter(Boolean).map(s => s.split(',').map(Number));
// paint masked px to opaque black on both sides so they always match; count them out of the denominator
let masked = 0;
for (const [x, y, w, h] of masks) {
  for (let yy = Math.max(0, y - ay); yy < Math.min(H, y + h - ay); yy++)
    for (let xx = Math.max(0, x - ax); xx < Math.min(W, x + w - ax); xx++) {
      const i = (yy * W + xx) * 4;
      a.data[i] = b.data[i] = 0; a.data[i + 1] = b.data[i + 1] = 0; a.data[i + 2] = b.data[i + 2] = 0;
      a.data[i + 3] = b.data[i + 3] = 255; masked++;
    }
}
const diff = new PNG({ width: W, height: H });
const n = pixelmatch(a.data, b.data, diff.data, W, H, { threshold: thr, includeAA, alpha: 1, aaColor: [255, 255, 0], diffColor: [255, 0, 0] });
if (out) fs.writeFileSync(out, PNG.sync.write(diff));
const total = W * H - masked;
console.log(JSON.stringify({ diff: n, total, pct: (1 - n / total) * 100, masked, w: W, h: H }));

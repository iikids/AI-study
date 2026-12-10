import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ASSETS_DIR = path.resolve(__dirname, '../assets');

// CRC32 table for valid PNG chunks
const CRC_TABLE = new Uint32Array(256);
for (let i = 0; i < 256; i++) {
  let c = i;
  for (let k = 0; k < 8; k++) {
    c = (c & 1) !== 0 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  }
  CRC_TABLE[i] = c >>> 0;
}

function crc32(buf) {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i++) {
    c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  }
  return (c ^ 0xffffffff) >>> 0;
}

function pngChunk(type, data) {
  const typeBuf = Buffer.from(type, 'ascii');
  const lenBuf = Buffer.alloc(4);
  lenBuf.writeUInt32BE(data.length, 0);
  const crcInput = Buffer.concat([typeBuf, data]);
  const crcBuf = Buffer.alloc(4);
  crcBuf.writeUInt32BE(crc32(crcInput), 0);
  return Buffer.concat([lenBuf, typeBuf, data, crcBuf]);
}

function encodePng(width, height, rgba) {
  const sig = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8; // bit depth
  ihdr[9] = 6; // RGBA
  ihdr[10] = 0;
  ihdr[11] = 0;
  ihdr[12] = 0;

  const stride = width * 4;
  const raw = Buffer.alloc((stride + 1) * height);
  for (let y = 0; y < height; y++) {
    raw[y * (stride + 1)] = 0; // filter: None
    rgba.copy(raw, y * (stride + 1) + 1, y * stride, (y + 1) * stride);
  }

  const compressed = zlib.deflateSync(raw, { level: 9 });
  return Buffer.concat([
    sig,
    pngChunk('IHDR', ihdr),
    pngChunk('IDAT', compressed),
    pngChunk('IEND', Buffer.alloc(0)),
  ]);
}

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

function lerp(a, b, t) {
  return a + (b - a) * t;
}

function smoothstep(edge0, edge1, x) {
  const t = clamp((x - edge0) / (edge1 - edge0), 0, 1);
  return t * t * (3 - 2 * t);
}

// Signed distance to rounded rectangle centered at (0, 0)
function sdRoundedBox(x, y, bx, by, r) {
  const qx = Math.abs(x) - bx + r;
  const qy = Math.abs(y) - by + r;
  const outside = Math.hypot(Math.max(qx, 0), Math.max(qy, 0));
  const inside = Math.min(Math.max(qx, qy), 0);
  return outside + inside - r;
}

// Signed distance to a line segment AB with rounded caps
function sdSegment(px, py, ax, ay, bx, by) {
  const pax = px - ax;
  const pay = py - ay;
  const bax = bx - ax;
  const bay = by - ay;
  const denom = bax * bax + bay * bay;
  const h = denom > 0 ? clamp((pax * bax + pay * bay) / denom, 0, 1) : 0;
  return Math.hypot(pax - bax * h, pay - bay * h);
}

// Signed distance to a 4-point star/spark diamond at (cx, cy)
function sdSpark(px, py, cx, cy, size) {
  const dx = Math.abs(px - cx);
  const dy = Math.abs(py - cy);
  const k = Math.pow(dx, 0.72) + Math.pow(dy, 0.72);
  return (Math.pow(k, 1 / 0.72) - size) * 0.75;
}

function blendPixel(dst, sr, sg, sb, sa) {
  const a = clamp(sa, 0, 1);
  if (a <= 0) return dst;
  const outA = a + dst[3] * (1 - a);
  if (outA <= 0) return [0, 0, 0, 0];
  return [
    (sr * a + dst[0] * dst[3] * (1 - a)) / outA,
    (sg * a + dst[1] * dst[3] * (1 - a)) / outA,
    (sb * a + dst[2] * dst[3] * (1 - a)) / outA,
    outA,
  ];
}

function sampleIcon(nx, ny, pixelScale) {
  // Coordinates in [-1, 1]
  const aa = Math.max(0.008, pixelScale * 1.1);
  let col = [0, 0, 0, 0];

  // 1. Clean academic deep-blue rounded squircle badge
  const dBox = sdRoundedBox(nx, ny, 0.88, 0.88, 0.28);
  const boxAlpha = 1 - smoothstep(-aa, aa, dBox);
  if (boxAlpha > 0) {
    const gradT = clamp((nx * 0.45 + ny * 0.55 + 1) * 0.5, 0, 1);
    const r = lerp(24, 37, gradT); // #183282 -> #2563eb -> #0284c7 accent
    const g = lerp(52, 118, gradT);
    const b = lerp(136, 232, gradT);

    // Subtle top-left radial glow for depth
    const glowDist = Math.hypot(nx + 0.32, ny + 0.38);
    const glow = Math.max(0, 1 - glowDist / 1.15) * 0.24;
    const gr = clamp(r + glow * 85, 0, 255);
    const gg = clamp(g + glow * 130, 0, 255);
    const gb = clamp(b + glow * 150, 0, 255);

    col = blendPixel(col, gr, gg, gb, boxAlpha);

    // Crisp inner hairline rim
    const rimDist = Math.abs(dBox + 0.032) - 0.012;
    const rimAlpha = (1 - smoothstep(-aa, aa, rimDist)) * boxAlpha * 0.22;
    col = blendPixel(col, 255, 255, 255, rimAlpha);
  }

  // 2. Minimalist OI code chevrons: "<" and ">"
  const stroke = 0.072;
  const dLeftTop = sdSegment(nx, ny, -0.22, -0.30, -0.52, 0.0) - stroke;
  const dLeftBot = sdSegment(nx, ny, -0.52, 0.0, -0.22, 0.30) - stroke;
  const dRightTop = sdSegment(nx, ny, 0.22, -0.30, 0.52, 0.0) - stroke;
  const dRightBot = sdSegment(nx, ny, 0.52, 0.0, 0.22, 0.30) - stroke;

  const dChevrons = Math.min(dLeftTop, dLeftBot, dRightTop, dRightBot);
  const chevronAlpha = 1 - smoothstep(-aa, aa, dChevrons);
  if (chevronAlpha > 0) {
    col = blendPixel(col, 248, 250, 252, chevronAlpha);
  }

  // 3. Center LLM intelligence spark node (clean cyan-white 4-point star)
  const dCenterSpark = sdSpark(nx, ny, 0.0, 0.0, 0.24);
  const sparkAlpha = 1 - smoothstep(-aa, aa, dCenterSpark);
  if (sparkAlpha > 0) {
    const coreDist = Math.hypot(nx, ny);
    const t = clamp(coreDist / 0.25, 0, 1);
    const sr = lerp(255, 125, t);
    const sg = lerp(255, 211, t);
    const sb = lerp(255, 252, t);
    col = blendPixel(col, sr, sg, sb, sparkAlpha);
  }

  return col;
}

function renderIconRgba(size) {
  const rgba = Buffer.alloc(size * size * 4);
  const ss = size <= 64 ? 4 : 2; // 4x4 SSAA for crisp small tray/ICO icons, 2x2 for large icons
  const pixelScale = 2 / size;
  const invSamples = 1 / (ss * ss);

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      let r = 0;
      let g = 0;
      let b = 0;
      let a = 0;

      for (let sy = 0; sy < ss; sy++) {
        for (let sx = 0; sx < ss; sx++) {
          const px = x + (sx + 0.5) / ss;
          const py = y + (sy + 0.5) / ss;
          const nx = (px / size) * 2 - 1;
          const ny = (py / size) * 2 - 1;
          const c = sampleIcon(nx, ny, pixelScale);
          // Premultiplied accumulation for clean anti-aliased edges
          r += c[0] * c[3];
          g += c[1] * c[3];
          b += c[2] * c[3];
          a += c[3];
        }
      }

      const outA = a * invSamples;
      const offset = (y * size + x) * 4;
      if (outA > 1e-6) {
        rgba[offset] = Math.round(clamp((r * invSamples) / outA, 0, 255));
        rgba[offset + 1] = Math.round(clamp((g * invSamples) / outA, 0, 255));
        rgba[offset + 2] = Math.round(clamp((b * invSamples) / outA, 0, 255));
        rgba[offset + 3] = Math.round(clamp(outA * 255, 0, 255));
      }
    }
  }
  return rgba;
}

/**
 * Encodes multiple PNG frames into a standard Windows multi-resolution .ico file.
 */
function encodeIco(frames) {
  const header = Buffer.alloc(6);
  header.writeUInt16LE(0, 0); // reserved
  header.writeUInt16LE(1, 2); // type: ICO
  header.writeUInt16LE(frames.length, 4);

  const dirEntries = [];
  let offset = 6 + frames.length * 16;

  for (const frame of frames) {
    const entry = Buffer.alloc(16);
    entry[0] = frame.size >= 256 ? 0 : frame.size;
    entry[1] = frame.size >= 256 ? 0 : frame.size;
    entry[2] = 0; // palette colors
    entry[3] = 0; // reserved
    entry.writeUInt16LE(1, 4); // color planes
    entry.writeUInt16LE(32, 6); // bits per pixel
    entry.writeUInt32LE(frame.png.length, 8);
    entry.writeUInt32LE(offset, 12);
    dirEntries.push(entry);
    offset += frame.png.length;
  }

  return Buffer.concat([header, ...dirEntries, ...frames.map((f) => f.png)]);
}

const SVG_SOURCE = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" fill="none">
  <defs>
    <linearGradient id="bg" x1="48" y1="36" x2="464" y2="476" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#183488"/>
      <stop offset="58%" stop-color="#2563eb"/>
      <stop offset="100%" stop-color="#0284c7"/>
    </linearGradient>
    <radialGradient id="glow" cx="34%" cy="30%" r="58%">
      <stop offset="0%" stop-color="#7dd3fc" stop-opacity="0.34"/>
      <stop offset="100%" stop-color="#7dd3fc" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="spark" x1="256" y1="184" x2="256" y2="328" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#ffffff"/>
      <stop offset="100%" stop-color="#7dd3fc"/>
    </linearGradient>
  </defs>
  <rect x="30" y="30" width="452" height="452" rx="112" fill="url(#bg)"/>
  <rect x="30" y="30" width="452" height="452" rx="112" fill="url(#glow)"/>
  <rect x="38" y="38" width="436" height="436" rx="104" stroke="#ffffff" stroke-opacity="0.18" stroke-width="6"/>
  <path d="M200 179 L123 256 L200 333" stroke="#f8fafc" stroke-width="34" stroke-linecap="round" stroke-linejoin="round"/>
  <path d="M312 179 L389 256 L312 333" stroke="#f8fafc" stroke-width="34" stroke-linecap="round" stroke-linejoin="round"/>
  <path d="M256 184 C264 232 280 248 328 256 C280 264 264 280 256 328 C248 280 232 264 184 256 C232 248 248 232 256 184 Z" fill="url(#spark)"/>
</svg>
`;

function main() {
  fs.mkdirSync(ASSETS_DIR, { recursive: true });

  // 1. Clean SVG master
  fs.writeFileSync(path.join(ASSETS_DIR, 'icon.svg'), SVG_SOURCE, 'utf8');

  // 2. Crisp 512x512 main app PNG
  const png512 = encodePng(512, 512, renderIconRgba(512));
  fs.writeFileSync(path.join(ASSETS_DIR, 'icon.png'), png512);

  // 3. Crisp 32x32 tray PNG
  const png32 = encodePng(32, 32, renderIconRgba(32));
  fs.writeFileSync(path.join(ASSETS_DIR, 'tray-icon.png'), png32);

  // 4. Multi-resolution Windows ICO (16, 32, 48, 64, 128, 256)
  const icoSizes = [16, 32, 48, 64, 128, 256];
  const frames = icoSizes.map((size) => ({
    size,
    png: size === 32 ? png32 : encodePng(size, size, renderIconRgba(size)),
  }));
  fs.writeFileSync(path.join(ASSETS_DIR, 'icon.ico'), encodeIco(frames));

  console.log('Generated desktop icons cleanly in', ASSETS_DIR);
}

main();

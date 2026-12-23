// A small QR code maker for short links. Byte mode, error level M, sizes 1 to 6.

// For each size: all codewords, check words per block, number of blocks.
const SIZES = [[26, 10, 1], [44, 16, 1], [70, 26, 1], [100, 18, 2], [134, 24, 2], [172, 16, 4]];

const EXP = [], LOG = [];
for (let i = 0, x = 1; i < 255; i++) { EXP[i] = x; LOG[x] = i; x = x << 1 ^ (x > 127 ? 0x11d : 0); }
const times = (a, b) => (a && b ? EXP[(LOG[a] + LOG[b]) % 255] : 0);

function checkWords(data, count) {
  let poly = [1];
  for (let i = 0; i < count; i++) {
    poly = [...poly, 0].map((v, k) => v ^ (k ? times(poly[k - 1], EXP[i]) : 0));
  }
  const rest = [...data, ...Array(count).fill(0)];
  for (let i = 0; i < data.length; i++) {
    const lead = rest[i];
    if (lead) poly.forEach((v, k) => { rest[i + k] ^= times(v, lead); });
  }
  return rest.slice(data.length);
}

function codewords(bytes, [total, check, blocks]) {
  const room = total - check * blocks;
  const bits = [];
  const put = (value, n) => { for (let i = n - 1; i >= 0; i--) bits.push(value >> i & 1); };
  put(4, 4);
  put(bytes.length, 8);
  bytes.forEach((b) => put(b, 8));
  put(0, Math.min(4, room * 8 - bits.length));
  while (bits.length % 8) bits.push(0);
  const data = [];
  for (let i = 0; i < bits.length; i += 8) data.push(parseInt(bits.slice(i, i + 8).join(""), 2));
  for (let pad = 0xec; data.length < room; pad ^= 0xec ^ 0x11) data.push(pad);
  const size = room / blocks;
  const parts = Array.from({ length: blocks }, (_, i) => data.slice(i * size, (i + 1) * size));
  const checks = parts.map((p) => checkWords(p, check));
  const mix = (rows) => rows[0].flatMap((_, i) => rows.map((r) => r[i]));
  return [...mix(parts), ...mix(checks)];
}

const MASKS = [
  (r, c) => (r + c) % 2 === 0, (r) => r % 2 === 0, (r, c) => c % 3 === 0, (r, c) => (r + c) % 3 === 0,
  (r, c) => (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0, (r, c) => (r * c) % 2 + (r * c) % 3 === 0,
  (r, c) => ((r * c) % 2 + (r * c) % 3) % 2 === 0, (r, c) => ((r + c) % 2 + (r * c) % 3) % 2 === 0,
];

// Lower is easier to scan.
function penalty(grid) {
  const n = grid.length;
  let score = 0, dark = 0;
  const line = (cells) => {
    let run = 1;
    for (let i = 1; i <= n; i++) {
      if (cells[i] === cells[i - 1]) run++;
      else { if (run >= 5) score += run - 2; run = 1; }
    }
    const text = cells.join("");
    for (const bad of ["10111010000", "00001011101"]) {
      for (let at = text.indexOf(bad); at >= 0; at = text.indexOf(bad, at + 1)) score += 40;
    }
  };
  for (let i = 0; i < n; i++) {
    line(grid[i]);
    line(grid.map((row) => row[i]));
    for (let j = 0; j < n; j++) {
      dark += grid[i][j];
      if (i && j && grid[i][j] === grid[i - 1][j] && grid[i][j] === grid[i][j - 1] && grid[i][j] === grid[i - 1][j - 1]) score += 3;
    }
  }
  return score + Math.floor(Math.abs(dark * 20 - n * n * 10) / (n * n)) * 10;
}

/** The code as rows of 0 and 1. */
export function qrGrid(text) {
  const bytes = [...new TextEncoder().encode(text)];
  const v = SIZES.findIndex(([total, check, blocks]) => bytes.length + 2 <= total - check * blocks) + 1;
  if (!v) throw new Error("That text is too long for a QR code.");
  const n = v * 4 + 17;
  const fixed = Array.from({ length: n }, () => Array(n).fill(null));
  const square = (row, col, reach, dark) => {
    for (let r = -reach; r <= reach; r++) for (let c = -reach; c <= reach; c++) {
      if (fixed[row + r]?.[col + c] !== undefined) fixed[row + r][col + c] = dark(Math.max(Math.abs(r), Math.abs(c))) ? 1 : 0;
    }
  };
  for (let i = 0; i < n; i++) fixed[6][i] = fixed[i][6] = (i + 1) % 2;
  for (const [r, c] of [[3, 3], [3, n - 4], [n - 4, 3]]) square(r, c, 4, (d) => d !== 2 && d !== 4);
  if (v > 1) square(n - 7, n - 7, 2, (d) => d !== 1);

  // The strips beside the corner squares hold the error level and the mask.
  const format = (grid, mask) => {
    let rest = mask << 10;
    for (let i = 14; i >= 10; i--) if (rest >> i & 1) rest ^= 0x537 << (i - 10);
    const word = (mask << 10 | rest) ^ 0x5412;
    for (let i = 0; i < 15; i++) {
      const bit = word >> i & 1;
      grid[i < 6 ? i : i < 8 ? i + 1 : n - 15 + i][8] = bit;
      grid[8][i < 8 ? n - 1 - i : i < 9 ? 7 : 14 - i] = bit;
    }
    grid[n - 8][8] = 1;
  };
  format(fixed, 0);

  const bits = codewords(bytes, SIZES[v - 1]).flatMap((w) => [7, 6, 5, 4, 3, 2, 1, 0].map((i) => w >> i & 1));
  const spots = [];
  for (let col = n - 1, up = true; col > 0; col -= 2, up = !up) {
    if (col === 6) col--;
    for (let i = 0; i < n; i++) for (const c of [col, col - 1]) {
      const r = up ? n - 1 - i : i;
      if (fixed[r][c] === null) spots.push([r, c]);
    }
  }
  const drawn = MASKS.map((mask, m) => {
    const grid = fixed.map((row) => [...row]);
    spots.forEach(([r, c], i) => { grid[r][c] = (bits[i] || 0) ^ (mask(r, c) ? 1 : 0); });
    format(grid, m);
    return grid;
  });
  return drawn.map((g) => [penalty(g), g]).sort((a, b) => a[0] - b[0])[0][1];
}

/** The code as a picture, with the quiet border scanners need. */
export function qrSvg(text, label) {
  const grid = qrGrid(text);
  const size = grid.length + 8;
  const d = grid.map((row, r) => row.map((on, c) => (on ? `M${c + 4} ${r + 4}h1v1h-1z` : "")).join("")).join("");
  return `<svg class="qr" viewBox="0 0 ${size} ${size}" role="img" aria-label="${label}" shape-rendering="crispEdges"><path fill="#fff" d="M0 0h${size}v${size}H0z"/><path fill="#000" d="${d}"/></svg>`;
}

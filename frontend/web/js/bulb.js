// Bulbos de presiones 3D, con el mismo método de la app original (tab_bulbos.py):
//   · Δσv exacto de Boussinesq/Fadum bajo cada zapata rectangular (B en X, L en Y),
//     medido desde su base; por encima de la base no hay incremento.
//   · Un bulbo por zapata: la superficie donde Δσv = umbral × q de esa zapata.
//   · Interferencia: la zona donde dos o más bulbos se superponen.
// Módulo de cálculo puro (sin three.js), para poder comprobarlo por separado.

// Factor de influencia bajo la esquina de un rectángulo a × b a profundidad z.
function cornerFactor(a, b, z) {
  const m = a / z, n = b / z, m2 = m * m, n2 = n * n;
  const root = Math.sqrt(m2 + n2 + 1);
  const t1 = (2 * m * n * root * (m2 + n2 + 2)) / ((m2 + n2 + 1 + m2 * n2) * (m2 + n2 + 1));
  const den = m2 + n2 + 1 - m2 * n2;
  let t2;
  if (Math.abs(den) < 1e-12) t2 = Math.PI / 2;
  else t2 = Math.atan((2 * m * n * root) / den) + (den < 0 ? Math.PI : 0);
  return (t1 + t2) / (4 * Math.PI);
}

function signedFactor(x, y, z) {
  const ax = Math.abs(x), ay = Math.abs(y);
  if (ax < 1e-9 || ay < 1e-9) return 0;
  return Math.sign(x) * Math.sign(y) * cornerFactor(ax, ay, z);
}

// Δσv (kPa) en un punto desplazado (dx, dy) del centro de la zapata, a profundidad z bajo su base.
export function stressIncrement(B, L, q, dx, dy, z) {
  if (z <= 0) return 0;
  const x1 = dx - B / 2, x2 = dx + B / 2, y1 = dy - L / 2, y2 = dy + L / 2;
  const factor = signedFactor(x2, y2, z) - signedFactor(x1, y2, z) - signedFactor(x2, y1, z) + signedFactor(x1, y1, z);
  return q * Math.max(factor, 0);
}

// Superficie donde el campo vale iso (tetraedros). value(i,j,k) sobre una malla regular.
// Devuelve posiciones en (x, y, profundidad), normales e índices.
export function isosurface(field, size, origin, step, iso) {
  const [nx, ny, nz] = size;
  const total = nx * ny * nz;
  const at = (i, j, k) => i + nx * (j + ny * k);
  const positions = [], normals = [], indices = [];
  const cache = new Map();
  const axis = (id, i, n, stride) => (field[id + (i < n - 1 ? stride : 0)] - field[id - (i > 0 ? stride : 0)]);
  const gradient = id => {
    const i = id % nx, j = Math.floor(id / nx) % ny, k = Math.floor(id / (nx * ny));
    return [axis(id, i, nx, 1) / step[0], axis(id, j, ny, nx) / step[1], axis(id, k, nz, nx * ny) / step[2]];
  };
  const coords = id => [
    origin[0] + (id % nx) * step[0],
    origin[1] + (Math.floor(id / nx) % ny) * step[1],
    origin[2] + Math.floor(id / (nx * ny)) * step[2],
  ];
  const vertex = (a, b) => {
    const key = a < b ? a * total + b : b * total + a;
    let index = cache.get(key);
    if (index !== undefined) return index;
    const t = (iso - field[a]) / (field[b] - field[a]);
    const pa = coords(a), pb = coords(b), ga = gradient(a), gb = gradient(b);
    index = positions.length / 3;
    const g = [0, 1, 2].map(c => ga[c] + t * (gb[c] - ga[c]));
    const len = Math.hypot(g[0], g[1], g[2]) || 1;
    for (let c = 0; c < 3; c++) {
      positions.push(pa[c] + t * (pb[c] - pa[c]));
      normals.push(-g[c] / len); // hacia fuera: donde el esfuerzo disminuye
    }
    cache.set(key, index);
    return index;
  };
  const TETS = [[0, 5, 1, 6], [0, 1, 2, 6], [0, 2, 3, 6], [0, 3, 7, 6], [0, 7, 4, 6], [0, 4, 5, 6]];
  for (let k = 0; k < nz - 1; k++) {
    for (let j = 0; j < ny - 1; j++) {
      for (let i = 0; i < nx - 1; i++) {
        const cube = [at(i, j, k), at(i + 1, j, k), at(i + 1, j + 1, k), at(i, j + 1, k),
          at(i, j, k + 1), at(i + 1, j, k + 1), at(i + 1, j + 1, k + 1), at(i, j + 1, k + 1)];
        let above = 0;
        for (const id of cube) if (field[id] >= iso) above++;
        if (above === 0 || above === 8) continue;
        for (const tet of TETS) {
          const inside = [], outside = [];
          for (const c of tet) (field[cube[c]] >= iso ? inside : outside).push(cube[c]);
          if (!inside.length || !outside.length) continue;
          if (inside.length === 1) {
            indices.push(...outside.map(o => vertex(inside[0], o)));
          } else if (outside.length === 1) {
            indices.push(...inside.map(n => vertex(n, outside[0])));
          } else {
            const [a, b] = inside, [c, d] = outside;
            const ac = vertex(a, c), ad = vertex(a, d), bd = vertex(b, d), bc = vertex(b, c);
            indices.push(ac, ad, bd, ac, bd, bc);
          }
        }
      }
    }
  }
  return { positions, normals, indices };
}

// Profundidad bajo la base, en el eje de la zapata, donde Δσv cae al umbral (limitada a zMax).
export function bulbBottom(f, threshold, zMax) {
  let low = 0, high = zMax;
  if (stressIncrement(f.B, f.L, 1, 0, 0, high) >= threshold) return zMax;
  for (let i = 0; i < 50; i++) {
    const mid = (low + high) / 2;
    if (stressIncrement(f.B, f.L, 1, 0, 0, mid) > threshold) low = mid; else high = mid;
  }
  return low;
}

// footings: [{ x, y, B, L, base }] con base = profundidad de la base (m).
// threshold: fracción de q de cada zapata. zMax: profundidad bajo la base.
// Devuelve { bulbs: [superficie], overlap: superficie o null, points, step }.
// points: un punto representativo por cada pareja que se solapa, donde ambos bulbos pesan más:
//         { pair: [i, j], x, y, depth }.
export function computeBulbs(footings, { threshold, zMax }) {
  if (!footings.length || !(threshold > 0) || !(zMax > 0)) return { bulbs: [], overlap: null, points: [], step: 0 };
  // El campo decae más despacio con umbrales bajos: el dominio crece para no cortar los bulbos.
  const scale = Math.min((0.1 / Math.max(threshold, 0.005)) ** 0.6, 6);
  const reach = f => Math.max(f.B, f.L) * 1.6 * scale;
  const x0 = Math.min(...footings.map(f => f.x - f.B / 2 - reach(f)));
  const x1 = Math.max(...footings.map(f => f.x + f.B / 2 + reach(f)));
  const y0 = Math.min(...footings.map(f => f.y - f.L / 2 - reach(f)));
  const y1 = Math.max(...footings.map(f => f.y + f.L / 2 + reach(f)));
  const top = Math.min(...footings.map(f => f.base));
  const bottom = Math.max(...footings.map(f => f.base)) + zMax;
  // Paso de malla: fino respecto a la zapata menor, limitando el número total de puntos.
  const smallest = Math.min(...footings.map(f => Math.min(f.B, f.L)));
  const h = Math.max(smallest / 14, Math.cbrt(((x1 - x0) * (y1 - y0) * (bottom - top)) / 700000), 0.04);
  const origin = [x0, y0, top - h];
  const size = [Math.ceil((x1 - x0) / h) + 1, Math.ceil((y1 - y0) / h) + 1, Math.ceil((bottom - origin[2]) / h) + 1];
  const step = [h, h, h];
  const [nx, ny, nz] = size;
  const first = new Float32Array(nx * ny * nz), second = new Float32Array(nx * ny * nz);
  // Zapata que aporta cada uno de esos dos valores.
  const firstId = new Int16Array(nx * ny * nz), secondId = new Int16Array(nx * ny * nz);

  const bulbs = footings.map((f, n) => {
    const r = reach(f);
    const range = (lo, hi, o, n) => [Math.max(0, Math.floor((lo - o) / h) - 1), Math.min(n - 1, Math.ceil((hi - o) / h) + 1)];
    const [i0, i1] = range(f.x - f.B / 2 - r, f.x + f.B / 2 + r, origin[0], nx);
    const [j0, j1] = range(f.y - f.L / 2 - r, f.y + f.L / 2 + r, origin[1], ny);
    const [k0, k1] = range(f.base, f.base + zMax, origin[2], nz);
    const local = [i1 - i0 + 1, j1 - j0 + 1, k1 - k0 + 1];
    const field = new Float32Array(local[0] * local[1] * local[2]);
    let p = 0;
    for (let k = k0; k <= k1; k++) {
      const z = origin[2] + k * h - f.base;
      for (let j = j0; j <= j1; j++) {
        const dy = origin[1] + j * h - f.y;
        for (let i = i0; i <= i1; i++, p++) {
          if (z <= 0 || z > zMax + h) continue;
          // Valor relativo: 1 es el umbral de esta zapata.
          const value = stressIncrement(f.B, f.L, 1, origin[0] + i * h - f.x, dy, z) / threshold;
          field[p] = value;
          const g = i + nx * (j + ny * k);
          if (value > first[g]) {
            second[g] = first[g]; secondId[g] = firstId[g];
            first[g] = value; firstId[g] = n;
          } else if (value > second[g]) {
            second[g] = value; secondId[g] = n;
          }
        }
      }
    }
    return isosurface(field, local, [origin[0] + i0 * h, origin[1] + j0 * h, origin[2] + k0 * h], step, 1);
  });

  // Donde el segundo mayor supera 1, al menos dos bulbos se superponen.
  const overlap = footings.length > 1 ? isosurface(second, size, origin, step, 1) : null;
  const best = new Map();
  for (let g = 0; g < second.length; g++) {
    if (second[g] < 1) continue;
    const pair = [firstId[g], secondId[g]].sort((a, b) => a - b);
    const key = pair.join("-");
    if (!best.has(key) || second[g] > best.get(key).value) best.set(key, { pair, g, value: second[g] });
  }
  const points = [...best.values()].map(({ pair, g, value }) => {
    // El punto se afina sobre el plano vertical que une los dos centros, que es donde se espera
    // leerlo. Si ahí no hay solape, queda el de la malla.
    const [a, b] = pair.map(n => footings[n]);
    const relative = (f, x, y, depth) => stressIncrement(f.B, f.L, 1, x - f.x, y - f.y, depth - f.base) / threshold;
    const start = Math.max(a.base, b.base);
    let found = null, top = 1;
    for (let s = 0; s <= 100; s++) {
      const x = a.x + (b.x - a.x) * s / 100, y = a.y + (b.y - a.y) * s / 100;
      for (let depth = start + h / 4; depth <= start + zMax; depth += h / 2) {
        const both = Math.min(relative(a, x, y, depth), relative(b, x, y, depth));
        if (both > top) { top = both; found = { pair, x, y, depth }; }
      }
    }
    if (found && top >= value * 0.98) return found;
    return {
      pair,
      x: origin[0] + (g % nx) * h,
      y: origin[1] + (Math.floor(g / nx) % ny) * h,
      depth: origin[2] + Math.floor(g / (nx * ny)) * h,
    };
  });
  return { bulbs, overlap: overlap && overlap.indices.length ? overlap : null, points, step: h };
}

/* Agent mascot — pixel maps (source of truth).
   Grid 26x24. One char per pixel; '.' = transparent.
   Usage:
     drawSprite(ctx, 'walkA', 4);            // scale 4x at 0,0
     drawSprite(ctx, 'mailA', 2, 10, 10);    // at x,y
*/

export interface MascotPalette {
  K: string; // outline
  g: string; // case
  G: string; // case shadow
  T: string; // cream panel
  S: string; // screen
  Y: string; // face
  [key: string]: string;
}

export const PALETTE: MascotPalette = {
  K: '#17140f', // outline
  g: '#a89a6e', // case
  G: '#6b5c3f', // case shadow
  T: '#f6f2d0', // cream panel
  S: '#2f6f62', // screen
  Y: '#eef98a', // face
};

export const GRID = { w: 26, h: 24 };

// Six color roles: K outline, G case shadow, g case, T light panel, S screen, Y face.
// PALETTE above is SCHEMES.original — pass any of these to drawSprite's 6th arg.
export const SCHEMES: Record<string, MascotPalette> = {
  original: {
    K: '#17140f',
    G: '#6b5c3f',
    g: '#a89a6e',
    T: '#f6f2d0',
    S: '#2f6f62',
    Y: '#eef98a',
  },
  phosphor: {
    K: '#0f1a0f',
    G: '#4a6b3a',
    g: '#93b26e',
    T: '#e8f0c8',
    S: '#1d3a1d',
    Y: '#9bff6b',
  },
  blueprint: {
    K: '#0e1420',
    G: '#3d5573',
    g: '#849fc0',
    T: '#eaf1f8',
    S: '#143a5c',
    Y: '#7fd4ff',
  },
  signal: {
    K: '#16120f',
    G: '#6f6a66',
    g: '#b2aca6',
    T: '#f3f2f2',
    S: '#2a2523',
    Y: '#ec3013',
  },
  synthwave: {
    K: '#140f22',
    G: '#4a2f7a',
    g: '#9074cf',
    T: '#ece3ff',
    S: '#241046',
    Y: '#ff5fd2',
  },
  ember: {
    K: '#24140a',
    G: '#8a4a1d',
    g: '#d09763',
    T: '#ffeedd',
    S: '#47261a',
    Y: '#ffb03b',
  },
  bubblegum: {
    K: '#2a1420',
    G: '#8c4a68',
    g: '#d492ae',
    T: '#ffeef4',
    S: '#5b2440',
    Y: '#ffd166',
  },
  graphite: {
    K: '#13161a',
    G: '#5a6470',
    g: '#a3aeb9',
    T: '#eef1f4',
    S: '#1d2730',
    Y: '#7df3c0',
  },
  midnight: {
    K: '#070a12',
    G: '#232a44',
    g: '#48547f',
    T: '#c3cbef',
    S: '#0f1226',
    Y: '#6ee7ff',
  },
  mint: {
    K: '#14231e',
    G: '#3e7a63',
    g: '#84cbab',
    T: '#eefdf4',
    S: '#17493a',
    Y: '#fff08a',
  },
  copper: {
    K: '#1d1209',
    G: '#8a5a28',
    g: '#c89a52',
    T: '#f7e8c8',
    S: '#3a220f',
    Y: '#ffc861',
  },
  ink: {
    K: '#101010',
    G: '#6e6e6e',
    g: '#acacac',
    T: '#ffffff',
    S: '#2b2b2b',
    Y: '#f4f4f4',
  },
  rust: {
    K: '#1c0d0f',
    G: '#7a2f33',
    g: '#c07068',
    T: '#ffe7db',
    S: '#421417',
    Y: '#ffd07a',
  },
  ice: {
    K: '#16202a',
    G: '#5f7d94',
    g: '#a9c6d6',
    T: '#f2fbff',
    S: '#29506b',
    Y: '#ffffff',
  },
  acid: {
    K: '#14140a',
    G: '#8e8a1c',
    g: '#d6d03f',
    T: '#fbf8d8',
    S: '#23220c',
    Y: '#ff3d8b',
  },
};

export type MascotSchemeName = keyof typeof SCHEMES;

// rows 0..13 — identical in every frame
export const HEAD = [
  '',
  '..KKKKKKKKKKKKKKKK',
  '.KgggTTTTTTTTTTTTTK',
  '.KgggTGGGGGGGGGGGTK',
  '.KgggTSSSSSSSSSSGTK',
  '.KgggTSSSSSSSSSSGTK',
  'KGGTgTSSSSSSSSSSGTK',
  'KGGTgTSYSSSSSSSYGTK',
  'KGGTgTSSSYSSSYSSGTK',
  '.KgggTSSSYYYYYSSGTK',
  '.KgggTSSSSSSSSSSGTK',
  '.KgggTSSSSSSSSSSGTK',
  '.KgggTTTTTTTTTTTTTK',
  '..KKKGGGGGGGGGGKKK',
];

// rows 14.. — per frame
export const BODIES: Record<string, string[]> = {
  idle: [
    '.....KGgggggggK',
    '.....KGgGTTTTgK',
    '.....KGgGTTTTgK',
    '.....KGgGTTTTgK',
    '.....KGgggggggK',
    '......KgKKKKgK',
    '......KTK..KTK',
    '.......K....K',
  ],
  walkA: [
    '.....KGgggggggK',
    '...KKKGgggggggKKK',
    '...K.KGgGTTTTgK.K',
    '.....KGgGTTTTgK',
    '.....KGgggggggK',
    '......KgKKKKgK',
    '.....KKTK..KTK',
    'G.G.........K',
  ],
  walkB: [
    '.....KGgggggggK',
    '....KKGgggggggKK',
    '....KKGgGTTTTgKK',
    '.....KGgGTTTTgK',
    '.....KGgggggggK',
    '......KgKKKKgK',
    '......KTK..KTKK',
    '.......K',
  ],
  mailA: [
    '.....KGgggggggK..KKKKKK',
    '....KKGgggggggK..KTTTTK',
    '....KKGgGTTTTgKKKKTTTTK',
    '...K.KGgGTTTTgK..KTTTTK',
    '.....KGgggggggK..KKKKKK',
    '......KgKKKKgK',
    '.....KKTK..KTK',
    'G.G.........K',
  ],
  mailB: [
    '.....KGgggggggK..KKKKKK',
    '....KKGgggggggK..KTTTTK',
    '....KKGgGTTTTgKKKKTTTTK',
    '.....KGgGTTTTgK..KTTTTK',
    '.....KGgggggggK..KKKKKK',
    '......KgKKKKgK',
    '......KTK..KTKK',
    '.......K',
  ],
  laptop: [
    '.....KGgggggggK.KKKKK',
    '....KKGgGTTTTgKKSSSSK',
    '....KKGgGTTTTgKKSSSSK',
    '.....KGgGTTTTgKKKKKKK',
    '.....KGgggggggKKTTTTK',
    '......KgKKKKgKKKKKKK',
    '......KTK..KTK',
    '.......K....K',
  ],
};

export interface FrameDefinition {
  body: string;
  dy: number;
}

// walkB sits 1px lower — the bob of the walk cycle
export const FRAMES: Record<string, FrameDefinition> = {
  idle: { body: 'idle', dy: 0 },
  walkA: { body: 'walkA', dy: 0 },
  walkB: { body: 'walkB', dy: 1 },
  mailA: { body: 'mailA', dy: 0 },
  mailB: { body: 'mailB', dy: 1 },
  laptop: { body: 'laptop', dy: 0 },
};

export type MascotFrameName = keyof typeof FRAMES;

export const WALK_CYCLE: MascotFrameName[] = ['walkA', 'walkB']; // ~380ms per frame
export const MAIL_CYCLE: MascotFrameName[] = ['mailA', 'mailB']; // walking while delivering

export function frameRows(name: string): { rows: string[]; dy: number } {
  const f = FRAMES[name] || FRAMES.idle;
  const bodyRows = BODIES[f.body] || BODIES.idle;
  return { rows: HEAD.concat(bodyRows), dy: f.dy };
}

export interface FrameBBox {
  minCol: number;
  maxCol: number;
  minRow: number;
  maxRow: number;
}

/** Bounding box thật của các pixel có vẽ (khác '.') trong 1 frame — dùng để canh giữa avatar,
    vì khung lưới GRID (26x24) rộng hơn phần "mực" thật của phần lớn frame. */
export function getFrameBBox(name: string): FrameBBox {
  const { rows, dy } = frameRows(name);
  let minCol = GRID.w;
  let maxCol = -1;
  let minRow = GRID.h;
  let maxRow = -1;

  rows.forEach((row, r) => {
    for (let c = 0; c < row.length; c++) {
      if (row[c] === '.' || row[c] === '') continue;
      if (c < minCol) minCol = c;
      if (c > maxCol) maxCol = c;
      const actualRow = r + dy;
      if (actualRow < minRow) minRow = actualRow;
      if (actualRow > maxRow) maxRow = actualRow;
    }
  });

  if (maxCol < 0) {
    return { minCol: 0, maxCol: GRID.w - 1, minRow: 0, maxRow: GRID.h - 1 };
  }
  return { minCol, maxCol, minRow, maxRow };
}

function contentBounds(rows: string[]): { minX: number; maxX: number } {
  let minX = Infinity;
  let maxX = -Infinity;
  for (const row of rows) {
    for (let c = 0; c < row.length; c++) {
      if (row[c] !== '.') {
        if (c < minX) minX = c;
        if (c > maxX) maxX = c;
      }
    }
  }
  return { minX, maxX };
}

const HEAD_BOUNDS = contentBounds(HEAD);
export const CHARACTER_CENTER_COL = (HEAD_BOUNDS.minX + HEAD_BOUNDS.maxX) / 2;

export function drawSprite(
  ctx: CanvasRenderingContext2D,
  name: string,
  scale = 1,
  x = 0,
  y = 0,
  palette: MascotPalette = PALETTE,
  flipX = false
): void {
  const { rows, dy } = frameRows(name);
  const s = scale || 1;
  const ox = x || 0;
  const oy = (y || 0) + dy * s;
  const pal = palette || PALETTE;
  ctx.imageSmoothingEnabled = false;

  if (flipX) {
    ctx.save();
    // Anchor flip along sprite width
    ctx.translate(ox + GRID.w * s, oy);
    ctx.scale(-1, 1);
    rows.forEach((row, r) => {
      for (let c = 0; c < row.length; c++) {
        const char = row[c];
        const hex = pal[char];
        if (!hex) continue;
        ctx.fillStyle = hex;
        ctx.fillRect(c * s, r * s, s, s);
      }
    });
    ctx.restore();
  } else {
    rows.forEach((row, r) => {
      for (let c = 0; c < row.length; c++) {
        const char = row[c];
        const hex = pal[char];
        if (!hex) continue;
        ctx.fillStyle = hex;
        ctx.fillRect(ox + c * s, oy + r * s, s, s);
      }
    });
  }
}

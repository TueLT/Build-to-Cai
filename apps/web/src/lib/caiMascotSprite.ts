export type CaiMascotColor = 'red' | 'blue' | 'yellow' | 'green' | 'purple'
  | 'orange' | 'pink' | 'teal' | 'sky' | 'lime' | 'indigo' | 'brown';
export type CaiMascotAnim = 'idle' | 'walk' | 'jump' | 'wave';

interface CaiMascotColorSet {
  label: string;
  B: string; // body
  D: string; // shadow
  H: string; // highlight
  E: string; // eye
  L: string; // limb (front)
  A: string; // limb (back)
  /** Màu chữ trên nền sáng (@nhắc agent, tên agent trong câu chào): cùng sắc độ với D, đủ tối để đạt ≥ 5:1 trên nền trắng
   * (WCAG AA kể cả trên nền vàng nhạt của thẻ ghim). D chỉ dùng cho hình mascot; nền tối dùng A. */
  T: string;
}

interface CaiMascotFrame {
  oy: number;
  legs: [number, 'p' | 'l'][];
  front?: number;
  back?: number;
  blink?: boolean;
}

interface CaiMascotAnimDef {
  fps: number;
  loop: boolean;
  frames: CaiMascotFrame[];
}

export const MASCOT_FRAME_W = 20;
export const MASCOT_FRAME_H = 14;

const BODY = [
  '...BBBBBBBBBB...',
  '..BBBBBBBBBBBB..',
  '..BBBBBBBBBBBB..',
  '..BBBBBBBBBBBB..',
  '..BHHBBBEBBBEB..',
  '..BHHHBBEBBBEB..',
  '..BHHHHBBBBBBB..',
  '..BBHHHBBBBBBB..',
  '..BBBBBBBBBBBB..',
  '..DBBBBBBBBBBD..',
  '...DDDDDDDDDD...',
];

export const MASCOT_COLORS: Record<CaiMascotColor, CaiMascotColorSet> = {
  red: { label: 'Đỏ (chính)', B: '#f0555a', D: '#d63f45', H: '#f68a8c', E: '#7a1a1e', L: '#dc3f46', A: '#f47f82', T: '#d22e35' },
  blue: { label: 'Xanh lam', B: '#3f7be8', D: '#2c5ec4', H: '#86adf3', E: '#13234d', L: '#2f66d1', A: '#78a2f0', T: '#2c5ec4' },
  yellow: { label: 'Vàng', B: '#f5c431', D: '#d9a51a', H: '#fbe07e', E: '#5a3f06', L: '#e0ab1c', A: '#f8d86a', T: '#8c6a11' },
  green: { label: 'Xanh lá', B: '#3fbf6a', D: '#2a9a50', H: '#84dca0', E: '#0f3d1e', L: '#2fa859', A: '#7bd598', T: '#227e41' },
  purple: { label: 'Tím', B: '#9a5ce6', D: '#7a3fc8', H: '#c29af2', E: '#2a1050', L: '#8447d6', A: '#b98bef', T: '#7a3fc8' },
  orange: { label: 'Cam', B: '#f58a2e', D: '#d96f16', H: '#fab57a', E: '#5a2a05', L: '#de7418', A: '#f7a561', T: '#ad5812' },
  pink: { label: 'Hồng', B: '#ec5fa5', D: '#cc4688', H: '#f496c6', E: '#561233', L: '#d44a8f', A: '#f283bb', T: '#c5367c' },
  teal: { label: 'Xanh ngọc', B: '#1fb5a8', D: '#139488', H: '#6fd6cd', E: '#06332f', L: '#17a094', A: '#5fd0c6', T: '#107b71' },
  sky: { label: 'Xanh da trời', B: '#36b3f0', D: '#1d93cf', H: '#82d3f7', E: '#0c3350', L: '#2799d6', A: '#75c9f4', T: '#1775a5' },
  lime: { label: 'Xanh chanh', B: '#9bd13a', D: '#7fb022', H: '#c4e57e', E: '#2f4208', L: '#86b82a', A: '#b7de6c', T: '#577817' },
  indigo: { label: 'Chàm', B: '#5a5fe0', D: '#4146bd', H: '#9a9df0', E: '#151850', L: '#484cc8', A: '#8d90ec', T: '#4146bd' },
  brown: { label: 'Nâu', B: '#a9744f', D: '#8b5b3a', H: '#cfa583', E: '#35200f', L: '#94623f', A: '#c29470', T: '#8b5b3a' },
};

/** Thứ tự màu trong bộ chọn (khớp `MascotColor` của backend). */
export const MASCOT_COLOR_ORDER = Object.keys(MASCOT_COLORS) as CaiMascotColor[];

export const MASCOT_ANIMS: Record<CaiMascotAnim, CaiMascotAnimDef> = {
  idle: {
    fps: 6,
    loop: true,
    frames: [
      { oy: 1, legs: [[6, 'p'], [11, 'p']] },
      { oy: 1, legs: [[6, 'p'], [11, 'p']] },
      { oy: 0, legs: [[6, 'p'], [11, 'p']] },
      { oy: 0, legs: [[6, 'p'], [11, 'p']] },
      { oy: 1, legs: [[6, 'p'], [11, 'p']], blink: true },
      { oy: 1, legs: [[6, 'p'], [11, 'p']] },
    ],
  },
  walk: {
    fps: 10,
    loop: true,
    frames: [
      { oy: 1, legs: [[6, 'p'], [11, 'p']], front: 6, back: 6 },
      { oy: 0, legs: [[5, 'l'], [12, 'p']], front: 5, back: 7 },
      { oy: 1, legs: [[6, 'p'], [11, 'p']], front: 6, back: 6 },
      { oy: 0, legs: [[7, 'p'], [10, 'l']], front: 7, back: 5 },
    ],
  },
  jump: {
    fps: 8,
    loop: false,
    frames: [
      { oy: 2, legs: [[6, 'p'], [11, 'p']] },
      { oy: 0, legs: [[6, 'l'], [11, 'l']], front: 3, back: 3 },
      { oy: 0, legs: [[6, 'l'], [11, 'l']], front: 2, back: 2 },
      { oy: 2, legs: [[6, 'p'], [11, 'p']] },
    ],
  },
  wave: {
    fps: 6,
    loop: true,
    frames: [
      { oy: 1, legs: [[6, 'p'], [11, 'p']], front: 2, back: 6 },
      { oy: 0, legs: [[6, 'p'], [11, 'p']], front: 0, back: 6 },
      { oy: 1, legs: [[6, 'p'], [11, 'p']], front: 2, back: 6 },
      { oy: 0, legs: [[6, 'p'], [11, 'p']], front: 0, back: 6, blink: true },
    ],
  },
};

export interface CaiMascotRect {
  key: string; // color key into a CaiMascotColorSet
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Danh sách rect (đơn vị pixel-grid, chưa scale) của một frame — dùng chung cho canvas & SVG renderer. */
export function getCaiMascotFrameRects(anim: CaiMascotAnim, frameIndex: number): CaiMascotRect[] {
  const f = MASCOT_ANIMS[anim].frames[frameIndex];
  const oy = f.oy;
  const rects: CaiMascotRect[] = [];
  const push = (key: string, x: number, y: number, w: number, h: number) => rects.push({ key, x, y, w, h });

  if (f.back != null) push('A', 2, oy + f.back, 2, 2);
  f.legs.forEach(([lx, st]) => push('D', lx, oy + 11, 2, st === 'p' ? MASCOT_FRAME_H - (oy + 11) : 1));
  BODY.forEach((row, ry) => {
    for (let i = 0; i < row.length; i++) {
      let ch = row[i];
      if (ch === '.') continue;
      if (ch === 'E' && f.blink) ch = 'B';
      push(ch, i + 2, ry + oy, 1, 1);
    }
  });
  if (f.front != null) push('L', 16, oy + f.front, 2, 2);

  return rects;
}

export function drawCaiMascotFrame(
  ctx: CanvasRenderingContext2D,
  color: CaiMascotColor,
  anim: CaiMascotAnim,
  frameIndex: number,
  x = 0,
  y = 0,
  scale = 1,
  flip = false,
): void {
  const c = MASCOT_COLORS[color] as unknown as Record<string, string>;
  getCaiMascotFrameRects(anim, frameIndex).forEach((r) => {
    ctx.fillStyle = c[r.key];
    const px = flip ? MASCOT_FRAME_W - r.x - r.w : r.x;
    ctx.fillRect(x + px * scale, y + r.y * scale, r.w * scale, r.h * scale);
  });
}

/* Mỗi frame vẽ sẵn một lần vào canvas phụ (theo màu/animation/frame/scale/lật) rồi chỉ `drawImage`: trước đây mỗi lần vẽ
   tạo ~130 object và ~130 lệnh fillRect. Số tổ hợp nhỏ (vài màu × vài animation × ≤ 8 frame) nên giữ cả phiên. */
const frameCache = new Map<string, HTMLCanvasElement | null>();

export function getCaiMascotFrameCanvas(
  color: CaiMascotColor, anim: CaiMascotAnim, frameIndex: number, scale: number, flip: boolean,
): HTMLCanvasElement | null {
  const key = `${color}|${anim}|${frameIndex}|${scale}|${flip ? 1 : 0}`;
  if (frameCache.has(key)) return frameCache.get(key)!;
  let canvas: HTMLCanvasElement | null = null;
  if (typeof document !== 'undefined') {
    const element = document.createElement('canvas');
    element.width = MASCOT_FRAME_W * scale;
    element.height = MASCOT_FRAME_H * scale;
    const ctx = element.getContext('2d');
    if (ctx) {
      drawCaiMascotFrame(ctx, color, anim, frameIndex, 0, 0, scale, flip);
      canvas = element;
    }
  }
  frameCache.set(key, canvas);
  return canvas;
}

const frameUrlCache = new Map<string, string | null>();

/** Frame dạng data URL (PNG) cho mascot nhúng trong SVG: một `<image>` thay cho ~130 `<rect>`; đổi frame chỉ đổi một
 * thuộc tính `href`. Môi trường không có canvas (jsdom) trả null — nơi dùng vẽ bằng `<rect>`. */
export function getCaiMascotFrameUrl(color: CaiMascotColor, anim: CaiMascotAnim, frameIndex: number, flip: boolean): string | null {
  const key = `${color}|${anim}|${frameIndex}|${flip ? 1 : 0}`;
  if (frameUrlCache.has(key)) return frameUrlCache.get(key)!;
  let url: string | null = null;
  try {
    url = getCaiMascotFrameCanvas(color, anim, frameIndex, 1, flip)?.toDataURL('image/png') ?? null;
  } catch {
    url = null;
  }
  if (url && !url.startsWith('data:image/png')) url = null;
  frameUrlCache.set(key, url);
  return url;
}

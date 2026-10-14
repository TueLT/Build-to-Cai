import { describe, expect, it } from 'vitest';
import { MASCOT_COLORS } from './caiMascotSprite';

function luminance(hex: string): number {
  const channel = (index: number) => {
    const value = parseInt(hex.slice(1 + index * 2, 3 + index * 2), 16) / 255;
    return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(0) + 0.7152 * channel(1) + 0.0722 * channel(2);
}

function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}

describe('màu chữ của mascot (@nhắc agent)', () => {
  it('T đạt ≥ 5:1 trên nền trắng; A (nền tối) đạt ≥ 4,5:1 trên nền tối', () => {
    for (const [name, colors] of Object.entries(MASCOT_COLORS)) {
      expect(contrast(colors.T, '#ffffff'), `${name}.T`).toBeGreaterThanOrEqual(5);
      // Nền tối của luồng chat: --background oklch(.22 0 0) ≈ #1f1f1f.
      expect(contrast(colors.A, '#1f1f1f'), `${name}.A`).toBeGreaterThanOrEqual(4.5);
    }
  });
});

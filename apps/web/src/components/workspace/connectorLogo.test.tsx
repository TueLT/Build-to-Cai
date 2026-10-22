import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ConnectorLogo, ConnectorTile } from './connectorLogo';

describe('logo connector', () => {
  it('Meta: quảng cáo → dấu vô cực, Page → Facebook, Instagram → Instagram; connector khác giữ chữ cái đầu', () => {
    const tile = (id: string, name: string) => render(<ConnectorTile id={id} name={name} />).container;
    expect(tile('meta-ads', 'Quảng cáo Meta').querySelector('path')?.getAttribute('stroke')).toBe('#0866FF');
    expect(tile('meta-pages', 'Facebook Page và Instagram').querySelector('path')?.getAttribute('fill')).toBe('#0866FF');
    expect(tile('instagram', 'Instagram').querySelector('radialGradient')).not.toBeNull();
    const other = tile('notes', 'Sổ ghi chú');
    expect(other.querySelector('svg')).toBeNull();
    expect(other).toHaveTextContent('S');
    // Cột ma trận theo tên connector.
    expect(render(<ConnectorLogo name="meta-ads" />).container.querySelector('path')?.getAttribute('stroke')).toBe('#0866FF');
  });

  it('TikTok: đăng bài và quảng cáo TikTok cùng logo TikTok (nốt nhạc trên ô đen)', () => {
    const fills = (container: HTMLElement) => [...container.querySelectorAll('rect, path')].map((node) => node.getAttribute('fill'));
    const expected = ['#010101', '#25F4EE', '#FE2C55', '#FFFFFF'];
    expect(fills(render(<ConnectorTile id="tiktok-content" name="TikTok" />).container)).toEqual(expected);
    expect(fills(render(<ConnectorTile id="tiktok-ads" name="Quảng cáo TikTok" />).container)).toEqual(expected);
    expect(fills(render(<ConnectorLogo name="tiktok-ads" />).container)).toEqual(expected);
  });

  it('hai logo Instagram cùng trang có id gradient riêng', () => {
    const { container } = render(<><ConnectorTile id="instagram" name="Instagram" /><ConnectorTile id="instagram" name="Instagram" /></>);
    const ids = [...container.querySelectorAll('radialGradient')].map((node) => node.id);
    expect(new Set(ids).size).toBe(2);
  });
});

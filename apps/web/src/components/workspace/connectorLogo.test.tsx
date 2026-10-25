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

  it('Google marketing: Ads, Analytics, YouTube, Search Console có logo riêng trước logo "G"; cột ma trận theo product', () => {
    const marks = (container: HTMLElement) => [...container.querySelectorAll('path, rect, circle')]
      .map((node) => node.getAttribute('fill') === 'none' ? node.getAttribute('stroke') : node.getAttribute('fill'));
    const ads = ['#FBBC04', '#4285F4', '#34A853'];
    const analytics = ['#F9AB00', '#E37400', '#E37400'];
    const youtube = ['#FF0000', '#FFFFFF'];
    const searchConsole = ['#E8EAED', '#5F6368', '#4285F4', '#4285F4'];
    expect(marks(render(<ConnectorTile id="google-ads" name="Google Ads" />).container)).toEqual(ads);
    expect(marks(render(<ConnectorTile id="google-analytics" name="Google Analytics" />).container)).toEqual(analytics);
    expect(marks(render(<ConnectorTile id="youtube" name="YouTube" />).container)).toEqual(youtube);
    expect(marks(render(<ConnectorTile id="search-console" name="Google Search Console" />).container)).toEqual(searchConsole);
    expect(marks(render(<ConnectorLogo product="ads" name="Google Ads" />).container)).toEqual(ads);
    expect(marks(render(<ConnectorLogo product="searchconsole" name="Google Search Console" />).container)).toEqual(searchConsole);
    // Connector Google khác vẫn dùng logo "G".
    expect(marks(render(<ConnectorTile id="google-workspace" name="Google Workspace" />).container)[0]).toBe('#EA4335');
  });

  it('hai logo Instagram cùng trang có id gradient riêng', () => {
    const { container } = render(<><ConnectorTile id="instagram" name="Instagram" /><ConnectorTile id="instagram" name="Instagram" /></>);
    const ids = [...container.querySelectorAll('radialGradient')].map((node) => node.id);
    expect(new Set(ids).size).toBe(2);
  });
});

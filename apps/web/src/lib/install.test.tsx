import { act, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { captureInstallPrompt, installPlatform, promptInstall, useInstallState } from './install';

/** Spec 140 §8d (MO-2): giữ sự kiện "có thể cài" của trình duyệt, gọi hộp cài một lần, biết khi đã cài. */
function State() {
  const { canPrompt, installed } = useInstallState();
  return <p>{`prompt:${canPrompt} installed:${installed}`}</p>;
}

function installEvent(outcome: 'accepted' | 'dismissed') {
  const event = new Event('beforeinstallprompt') as Event & { prompt: () => Promise<void>; userChoice: Promise<unknown> };
  event.prompt = vi.fn(async () => {});
  event.userChoice = Promise.resolve({ outcome });
  return event;
}

describe('cài cAI như ứng dụng', () => {
  it('chưa có sự kiện thì không gọi được; có thì gọi đúng một lần; đồng ý cài thì là đã cài', async () => {
    captureInstallPrompt();
    render(<State />);
    expect(screen.getByText('prompt:false installed:false')).toBeInTheDocument();
    expect(await promptInstall()).toBe('unavailable');

    const dismissed = installEvent('dismissed');
    act(() => { window.dispatchEvent(dismissed); });
    expect(screen.getByText('prompt:true installed:false')).toBeInTheDocument();
    await act(async () => { expect(await promptInstall()).toBe('dismissed'); });
    expect(dismissed.prompt).toHaveBeenCalledTimes(1);
    // Sự kiện đã dùng: phải chờ trình duyệt gửi sự kiện mới.
    expect(screen.getByText('prompt:false installed:false')).toBeInTheDocument();

    act(() => { window.dispatchEvent(installEvent('accepted')); });
    await act(async () => { expect(await promptInstall()).toBe('accepted'); });
    expect(screen.getByText('prompt:false installed:true')).toBeInTheDocument();
  });

  it('nền tảng theo user agent', () => {
    expect(installPlatform('Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1')).toBe('ios');
    expect(installPlatform('Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 Chrome/140.0 Mobile Safari/537.36')).toBe('android');
    expect(installPlatform('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/140.0 Safari/537.36')).toBe('desktop');
  });
});

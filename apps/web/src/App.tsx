import { useEffect, useState } from 'react';

type Connection = 'checking' | 'ready' | 'failed';

export default function App() {
  const [connection, setConnection] = useState<Connection>('checking');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setConnection('checking');

    async function checkHealth() {
      try {
        const response = await fetch('/api/health', { signal: controller.signal });
        if (!response.ok) throw new Error('API không sẵn sàng');
        const body: unknown = await response.json();
        if (!body || typeof body !== 'object' || !('status' in body)
            || body.status !== 'ok' || !('service' in body)
            || body.service !== 'cai-api') throw new Error('Response không hợp lệ');
        if (active) setConnection('ready');
      } catch {
        if (active) setConnection('failed');
      }
    }

    void checkHealth();
    return () => { active = false; controller.abort(); };
  }, [attempt]);

  return (
    <main>
      <p className="eyebrow">cAI · Development scaffold</p>
      <h1>Kết nối nền tảng</h1>
      <p>Trang kiểm tra môi trường dành cho team phát triển.</p>
      <section aria-label="Trạng thái kết nối">
        <h2>React → FastAPI</h2>
        <p role="status" aria-live="polite">
          {connection === 'checking' && 'Đang kiểm tra API…'}
          {connection === 'ready' && 'API sẵn sàng'}
          {connection === 'failed' && 'Không kết nối được API'}
        </p>
        {connection === 'failed' && (
          <button onClick={() => setAttempt((value) => value + 1)}>Thử lại</button>
        )}
      </section>
      <p className="note">Chưa triển khai nghiệp vụ, SSO/RBAC, RAG hoặc model call.</p>
    </main>
  );
}

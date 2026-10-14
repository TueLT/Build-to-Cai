import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useResolvedTheme } from '../../../lib/theme';

/**
 * Khung thẻ HTML của widget (bản thử Intelligent UI). Model viết một đoạn HTML (có thể kèm `<style>` và `<script>` nhỏ cho
 * tương tác); khung này lo phần còn lại:
 *
 * - **Cô lập:** `iframe srcdoc` với `sandbox="allow-scripts"` (không `allow-same-origin` → origin rỗng: không đọc được trang
 *   cha, cookie, sessionStorage, không gọi API dưới danh nghĩa người xem) + CSP `default-src 'none'` (không tải gì từ
 *   mạng, không gửi dữ liệu ra ngoài; chỉ ảnh `data:`). Khác HtmlPreview của Spec 067 (iframe không sandbox, PoC).
 * - **Đồng bộ giao diện:** token màu theo theme hiện hành và bộ class `k-*` (CARD_KIT_CSS) — model được dặn dùng bộ này.
 * - **Co giãn:** script cầu nối đo chiều cao nội dung, gửi `cai-card:height` lên trang cha; khung cao theo nội dung (thẻ
 *   dưới câu trả lời). `fill` (ô lưới của workspace, Spec 068 §5): khung cao bằng ô, nội dung dài hơn thì cuộn bên trong
 *   thẻ, không đổi cỡ ô.
 * - **Trạng thái:** thẻ đọc `window.caiCard.state` (trạng thái đã lưu) và gọi `caiCard.saveState(obj)` khi người dùng đổi gì
 *   đó (tick việc, thêm việc, lọc); workspace lưu ở server theo người xem (Spec 068) nên máy/trình duyệt khác vẫn thấy.
 *   Thẻ không tự lưu được vì sandbox không có storage.
 * - **Hành động:** phần tử có `data-cai-action="<câu giao việc>"` khi bấm gửi `cai-card:action`; trang cha giao việc cho agent
 *   như gõ ở ô soạn (qua kiểm quyền/duyệt bình thường). Trang cha chỉ nhận tin từ đúng iframe của thẻ.
 */

const TOKENS = [
  'background', 'foreground', 'card', 'secondary', 'muted-foreground', 'border',
  'blue', 'blue-soft', 'info', 'info-soft', 'green', 'green-soft', 'amber', 'amber-soft', 'red', 'red-soft', 'purple', 'purple-soft',
] as const;

/** Bộ class cho thẻ; giữ đồng bộ với bảng class trong skill `rendering-widgets` của Template (agent dựng thẻ theo đó). */
export const CARD_KIT_CSS = `
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:transparent;color:var(--fg);font:13px/1.5 -apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI Variable Text","Segoe UI","Inter Variable","Inter",Roboto,Arial,sans-serif;-webkit-font-smoothing:antialiased}
body{overflow:hidden}
.k-card{display:flex;flex-direction:column;gap:12px}
.k-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.k-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px}
.k-stat{background:var(--surface);border-radius:10px;padding:10px 12px;min-width:0}
.k-label{font-size:12px;color:var(--muted)}
.k-value{font-size:20px;font-weight:600;letter-spacing:-.01em;font-variant-numeric:tabular-nums}
.k-hint{font-size:11.5px;color:var(--muted)}
.k-title{font-size:12px;font-weight:600;color:var(--muted)}
.k-bars{display:flex;flex-direction:column;gap:6px}
.k-bar{display:grid;grid-template-columns:minmax(64px,7rem) minmax(0,1fr) auto;gap:8px;align-items:center;font-size:12px}
.k-bar>i{display:block;height:8px;border-radius:99px;background:var(--surface);overflow:hidden;position:relative}
.k-bar>i::after{content:"";position:absolute;inset:0 auto 0 0;width:var(--v,0%);border-radius:99px;background:var(--tone,var(--fg));animation:k-grow .7s cubic-bezier(.16,1,.3,1) both;transform-origin:left}
.k-bar>b{font-weight:400;color:var(--muted);font-variant-numeric:tabular-nums}
.k-progress{height:10px;border-radius:99px;background:var(--surface);overflow:hidden}
.k-row>.k-progress{flex:1 1 160px}
[hidden]{display:none!important}
.k-progress>i{display:block;height:100%;width:var(--v,0%);background:var(--tone,var(--info));border-radius:99px;animation:k-grow .7s cubic-bezier(.16,1,.3,1) both;transform-origin:left}
.k-list{list-style:none;margin:0;padding:0}
.k-list>li{display:flex;gap:10px;padding:8px 0;border-top:1px solid var(--line)}
.k-list>li:first-child{border-top:0}
.k-list>li::before{content:"";flex:none;width:6px;height:6px;margin-top:7px;border-radius:50%;background:var(--tone,var(--muted))}
.k-note{border-radius:10px;padding:8px 12px;font-size:12px;background:var(--surface)}
.k-chip{display:inline-flex;align-items:center;gap:4px;border-radius:99px;padding:1px 8px;font-size:11px;font-weight:500;background:var(--surface)}
.k-table{width:100%;border-collapse:collapse;font-size:12px}
.k-table th{text-align:left;font-weight:600;color:var(--muted);padding:6px 8px;border-bottom:1px solid var(--line)}
.k-table td{padding:6px 8px;border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums}
.k-btn{display:inline-flex;align-items:center;gap:4px;border:1px solid var(--line);background:transparent;color:var(--fg);border-radius:99px;padding:4px 10px;font:inherit;font-size:12px;font-weight:500;cursor:pointer}
.k-btn:hover{background:var(--surface)}
.k-btn.primary{background:var(--fg);color:var(--bg);border-color:var(--fg)}
.good{--tone:var(--green);color:var(--green)}.warn{--tone:var(--amber);color:var(--amber)}
.bad{--tone:var(--red);color:var(--red)}.info{--tone:var(--info);color:var(--info)}
.k-note.good{background:var(--green-soft)}.k-note.warn{background:var(--amber-soft)}
.k-note.bad{background:var(--red-soft)}.k-note.info{background:var(--info-soft)}
.k-bar.good,.k-bar.warn,.k-bar.bad,.k-bar.info,.k-list>li.good,.k-list>li.warn,.k-list>li.bad,.k-list>li.info{color:inherit}
@keyframes k-grow{from{transform:scaleX(0)}to{transform:scaleX(1)}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
`;

/**
 * Script cầu nối: báo chiều cao (đo khối `.k-card`, không đo `documentElement` — cái đó không nhỏ hơn khung hiện tại nên
 * thẻ không co lại khi widget rộng ra),  chuyển bấm `data-cai-action` lên trang cha. `nonce` để trang cha lọc tin của đúng thẻ. */
function bridgeScript(nonce: string): string {
  return `(function(){var n=${JSON.stringify(nonce)};
function post(m){m.nonce=n;parent.postMessage(m,"*");}
var c=document.querySelector(".k-card");
window.addEventListener("message",function(e){var d=e.data;if(e.source!==parent||!d||d.nonce!==n||d.type!=="cai-card:theme")return;
var s=document.getElementById("cai-theme");if(s)s.textContent=":root{"+String(d.tokens).replace(/[<{}]/g,"")+"}";});
function h(){post({type:"cai-card:height",height:Math.ceil(c.getBoundingClientRect().height)});}
new ResizeObserver(h).observe(c);window.addEventListener("load",h);h();
document.addEventListener("click",function(e){var t=e.target.closest&&e.target.closest("[data-cai-action]");
if(!t)return;e.preventDefault();post({type:"cai-card:action",prompt:String(t.getAttribute("data-cai-action")).slice(0,500)});});
})();`;
}

function readTokens(): string {
  const style = getComputedStyle(document.documentElement);
  const value = (name: string) => style.getPropertyValue(`--${name}`).trim();
  return [
    `color-scheme:${document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'}`, `--bg:${value('background')}`, `--fg:${value('foreground')}`, `--surface:${value('secondary')}`,
    `--muted:${value('muted-foreground')}`, `--line:${value('border')}`,
    ...TOKENS.filter((name) => /^(blue|info|green|amber|red|purple)/.test(name)).map((name) => `--${name}:${value(name)}`),
  ].join(';');
}

/** Trần kích thước trạng thái thẻ (JSON) trang cha nhận lưu. */
export const MAX_STATE_CHARS = 20_000;

/** Script đặt trước nội dung: `window.caiCard` cho script của thẻ đọc/lưu trạng thái. */
function stateScript(nonce: string, state: unknown): string {
  const json = JSON.stringify(state ?? null).replace(/</g, '\\u003c');
  return `(function(){var n=${JSON.stringify(nonce)};window.caiCard={state:${json},saveState:function(s){`
    + `parent.postMessage({type:"cai-card:state",state:s,nonce:n},"*");}};})();`;
}

/** Thẻ lấp đầy ô lưới: tài liệu cao bằng khung, nội dung dài thì cuộn trong thẻ (thanh cuộn mảnh). */
const FILL_CSS = 'html,body{height:100%}body{overflow:auto;scrollbar-width:thin}';

export function buildCardDocument(html: string, nonce: string, tokens: string, state?: unknown, fill = false): string {
  const csp = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; font-src data:";
  // `</script` trong HTML của model không đóng được script cầu nối vì cầu nối nằm sau và được dựng riêng.
  return `<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${csp}">`
    + `<style id="cai-theme">:root{${tokens}}</style><style>${CARD_KIT_CSS}${fill ? FILL_CSS : ''}</style><script>${stateScript(nonce, state)}</script></head><body><div class="k-card">${html}</div>`
    + `<script>${bridgeScript(nonce)}</script></body></html>`;
}

const MAX_HEIGHT = 1400;

export function HtmlCard({ html, title, onAction, initialState, onStateChange, fill = false }: {
  html: string; title: string; onAction?: (prompt: string) => void;
  /** Trạng thái thẻ đã lưu; chỉ đọc khi dựng khung (lưu trạng thái mới không dựng lại iframe). */
  initialState?: unknown;
  onStateChange?: (state: unknown) => void;
  /** Cao bằng khung cha (ô lưới), cuộn bên trong; bỏ qua chiều cao thẻ báo lên. */
  fill?: boolean;
}) {
  const { t } = useTranslation();
  const theme = useResolvedTheme();
  const frame = useRef<HTMLIFrameElement>(null);
  const [height, setHeight] = useState(120);
  const nonce = useMemo(() => Math.random().toString(36).slice(2), []);
  // Trạng thái mới nhất (đã lưu hoặc vừa nhận từ thẻ): đổi theme dựng lại khung vẫn giữ được.
  const stateRef = useRef(initialState);
  // Khung chỉ dựng lại khi HTML đổi. Đổi theme: gửi token mới vào thẻ (`cai-card:theme`), không tải lại iframe nên thẻ giữ
  // nguyên trạng thái đang làm dở. Token đọc sau khi theme mới đã ghi vào DOM (khung hình kế), vì lúc render
  // `data-theme` vẫn là theme cũ.
  const doc = useMemo(() => buildCardDocument(html, nonce, readTokens(), stateRef.current, fill), [html, nonce, fill]);
  useEffect(() => {
    const frameId = requestAnimationFrame(() => {
      frame.current?.contentWindow?.postMessage({ type: 'cai-card:theme', tokens: readTokens(), nonce }, '*');
    });
    return () => cancelAnimationFrame(frameId);
  }, [theme, nonce]);
  const actionRef = useRef(onAction);
  actionRef.current = onAction;
  const stateChangeRef = useRef(onStateChange);
  stateChangeRef.current = onStateChange;
  const fillRef = useRef(fill);
  fillRef.current = fill;

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.source !== frame.current?.contentWindow) return;
      const data = event.data as { type?: string; nonce?: string; height?: number; prompt?: string; state?: unknown } | null;
      if (!data || data.nonce !== nonce) return;
      if (data.type === 'cai-card:height' && typeof data.height === 'number') {
        if (fillRef.current) return; // ô lưới quyết định chiều cao, thẻ cuộn bên trong
        setHeight(Math.min(MAX_HEIGHT, Math.max(40, data.height)));
      } else if (data.type === 'cai-card:action' && typeof data.prompt === 'string' && data.prompt.trim()) {
        actionRef.current?.(data.prompt.trim());
      } else if (data.type === 'cai-card:state') {
        const json = JSON.stringify(data.state ?? null);
        if (json.length > MAX_STATE_CHARS) return;
        stateRef.current = JSON.parse(json);
        stateChangeRef.current?.(stateRef.current);
      }
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [nonce]);

  return (
    <iframe
      ref={frame}
      title={t('intelligentWs.cardFrame', { title })}
      sandbox="allow-scripts"
      srcDoc={doc}
      // color-scheme khớp theme: khác nhau thì trình duyệt tô nền trắng đục cho iframe ở dark mode.
      style={{ height: fill ? '100%' : height, colorScheme: theme }}
      className={`iw-enter block w-full border-0 bg-transparent ${fill ? '' : 'transition-[height] duration-300'}`}
    />
  );
}

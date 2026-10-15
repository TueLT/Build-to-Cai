/**
 * CSS của bộ component thẻ widget (Spec 068 §8.0): nhúng vào MỌI thẻ cùng 'cardKit.js' (HtmlCard). Là chuỗi TS (không phải file .css
 * nhập bằng '?raw') vì Vitest thay file .css bằng chuỗi rỗng, test sẽ không thấy CSS thật.
 */
export const CARD_COMPONENT_CSS = `
/* Bộ component của thẻ widget (Spec 068 §8.0): CSS do platform viết, nhúng vào MỌI thẻ (HtmlCard) cùng cardKit.js.
   Chỉ dùng token màu của thẻ (--fg, --bg, --card, --surface, --muted, --line, --green, --amber, --red, --amber-soft,
   --red-soft, --c2…--c4): đổi theme sáng/tối thì HtmlCard gửi token mới ('cai-card:theme'), không có màu cứng ở đây.
   Màu chỉ đến từ nghĩa (better, flag, chip trạng thái); số giữ màu chữ thường. Class nội bộ có tiền tố kc- để không đụng
   bộ class k-* cũ (CARD_KIT_CSS) mà thẻ HTML tự do vẫn dùng. */
k-stats,k-bars,k-breakdown,k-trend,k-table,k-section,k-cols{display:block;min-width:0}
k-stat,k-series,k-col{display:none}
k-section>.kc-title{margin:0 0 8px}
.kc-title{font-size:12px;font-weight:600;color:var(--muted)}
.kc-empty{font-size:11.5px;color:var(--muted)}

k-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(132px,1fr));gap:8px}
.kc-stat{background:var(--surface);border-radius:10px;padding:10px 12px 11px;min-width:0;display:flex;flex-direction:column;gap:2px}
.kc-label{font-size:12px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.kc-value{font-size:22px;font-weight:600;letter-spacing:-.015em;font-variant-numeric:tabular-nums;line-height:1.25;border-radius:4px}
.kc-value small{font-size:13px;font-weight:500;color:var(--muted);margin-left:3px;letter-spacing:0}
.kc-delta{display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 6px;font-size:11.5px;color:var(--muted)}
.kc-delta b{font-weight:600;font-variant-numeric:tabular-nums}
.kc-delta .good{color:var(--green)}.kc-delta .bad{color:var(--red)}.kc-delta .flat{color:var(--muted)}
.kc-sub{font-size:11.5px;color:var(--muted);font-variant-numeric:tabular-nums}

k-bars{display:flex;flex-direction:column;gap:9px}
.kc-bar{display:grid;grid-template-columns:minmax(48px,5.5rem) minmax(0,1fr) auto;gap:10px;align-items:center;font-size:12.5px}
.kc-bar .lab{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.kc-bar .trk{height:8px;border-radius:99px;background:var(--surface);overflow:hidden}
.kc-bar .trk i{display:block;height:100%;width:var(--v);border-radius:99px;background:color-mix(in oklch,var(--fg) 78%,transparent);transform-origin:left;animation:kc-grow .6s cubic-bezier(.16,1,.3,1) both}
.kc-bar.flag .trk i{background:var(--amber)}
.kc-bar .num{font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
.kc-bar .num small{color:var(--muted);margin-left:6px;font-size:11.5px}
.kc-bar.flag .num b{color:var(--amber)}
.kc-bar .num b{font-weight:500;border-radius:4px}

.kc-stack{display:flex;gap:2px;height:12px;border-radius:99px;overflow:hidden}
.kc-stack i{display:block;height:100%;transform-origin:left;animation:kc-grow .6s cubic-bezier(.16,1,.3,1) both}
.kc-break{list-style:none;margin:10px 0 0;padding:0;display:flex;flex-direction:column;gap:6px}
.kc-break li{display:grid;grid-template-columns:10px minmax(0,1fr) auto 3.2rem;gap:8px;align-items:center;font-size:12.5px}
.kc-break .sw{width:10px;height:10px;border-radius:3px}
.kc-break .lab{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.kc-break b{font-weight:500;font-variant-numeric:tabular-nums;text-align:right;border-radius:4px}
.kc-break .pct{color:var(--muted);text-align:right;font-variant-numeric:tabular-nums;font-size:11.5px}

.kc-trend{position:relative}
.kc-trend svg{display:block;width:100%;overflow:visible}
.kc-trend .axis{font-size:11.5px;fill:var(--muted);font-family:inherit;font-variant-numeric:tabular-nums}
.kc-trend .gridl{stroke:var(--line);stroke-width:1}
.kc-trend .end{font-size:13px;font-weight:600;fill:var(--fg);font-family:inherit}
.kc-trend .hair{stroke:var(--muted);stroke-dasharray:2 3}
.kc-legend{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:6px;font-size:11.5px;color:var(--muted)}
.kc-legend span{display:inline-flex;align-items:center;gap:5px;font-variant-numeric:tabular-nums}
.kc-legend i{width:10px;height:3px;border-radius:2px;display:inline-block}
.kc-legend b{color:var(--fg);font-weight:500}
.kc-tip{position:absolute;pointer-events:none;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:6px 8px;font-size:11.5px;box-shadow:0 6px 20px color-mix(in oklch,var(--fg) 14%,transparent);white-space:nowrap;font-variant-numeric:tabular-nums}
.kc-tip div{display:flex;gap:8px;justify-content:space-between}
.kc-tip .d{color:var(--muted);margin-bottom:2px}

.kc-tablewrap{overflow-x:auto}
.kc-table{width:100%;border-collapse:collapse;font-size:12.5px}
.kc-table th{text-align:left;font-weight:500;font-size:11.5px;color:var(--muted);padding:0 8px 6px;border-bottom:1px solid var(--line);white-space:nowrap}
.kc-table td{padding:7px 8px;border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums;white-space:nowrap}
.kc-table tr:last-child td{border-bottom:0}
.kc-table .n{text-align:right}
.kc-table td span.v{border-radius:4px}
.kc-chip{display:inline-flex;align-items:center;gap:5px;border-radius:99px;padding:1px 8px;font-size:11px;font-weight:500;background:var(--surface);color:var(--muted)}
.kc-chip::before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor}
.kc-chip.bad{background:var(--red-soft);color:var(--red)}
.kc-chip.warn{background:var(--amber-soft);color:var(--amber)}
.kc-chip.good{background:var(--green-soft);color:var(--green)}

k-cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:16px 24px}

.kc-flash{animation:kc-flash 1.4s ease-out}
@keyframes kc-flash{0%{background:var(--amber-soft)}100%{background:transparent}}
@keyframes kc-grow{from{transform:scaleX(0)}to{transform:scaleX(1)}}
@media (prefers-reduced-motion:reduce){.kc-bar .trk i,.kc-stack i,.kc-flash{animation:none!important}}
`;

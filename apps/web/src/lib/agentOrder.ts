/** Thứ tự hiển thị agent: theo tên (A01, A02, … theo giá trị số, không theo chữ). API trả theo mã agent nên A03 đứng trước A01. */
const nameOrder = new Intl.Collator(['vi', 'en'], { numeric: true, sensitivity: 'base' });

export const compareAgentNames = (a: { name: string }, b: { name: string }): number => nameOrder.compare(a.name, b.name);

import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, type ChoiceAnswerCommand, type ChoiceQuestionView } from '../../api/client';
import { changeLanguage } from '../../i18n';
import { ChoiceCard } from './ChoiceCard';

/** Dữ liệu tổng hợp cho thẻ trắc nghiệm (Spec 086); không phải dữ liệu thật. */
const WAREHOUSE: ChoiceQuestionView = {
  header: 'Kho', question: 'Kiểm kho nào trước?', options: [
    { label: 'Kho A', description: 'Gần cảng, nhiều hàng nhập' },
    { label: 'Kho B', description: 'Tồn lâu nhất', recommended: true },
  ],
};
const ITEMS: ChoiceQuestionView = {
  header: 'Mặt hàng', question: 'Đếm nhóm hàng nào?', multi_select: true, options: [
    { label: 'Gia dụng' }, { label: 'Điện tử' }, { label: 'Thực phẩm khô' },
  ],
};
const SHIFT: ChoiceQuestionView = {
  header: 'Ca', question: 'Làm vào ca nào?', options: [{ label: 'Ca sáng' }, { label: 'Ca chiều' }],
};

type Submit = (answers: ChoiceAnswerCommand[]) => Promise<ApiError | null>;

function renderCard(choices: ChoiceQuestionView[], extra: { onSubmit?: Submit; busy?: boolean; onReplyInText?: () => void } = {}) {
  const onSubmit = extra.onSubmit ?? vi.fn<Submit>(async () => null);
  const onReplyInText = extra.onReplyInText ?? vi.fn();
  const utils = render(<ChoiceCard choices={choices} onSubmit={onSubmit} onReplyInText={onReplyInText} busy={extra.busy} />);
  return { ...utils, onSubmit, onReplyInText, card: () => screen.getByTestId('choice-card') };
}

const option = (name: string) => screen.getByRole('button', { name: new RegExp(`^${name}`) });
const counter = () => screen.queryByTestId('choice-counter')?.textContent ?? null;

afterEach(async () => { await changeLanguage('vi'); });

describe('ChoiceCard (Spec 086)', () => {
  it('một câu chọn một: bấm một phương án là gửi đúng một reply `choice_answers`', async () => {
    const { onSubmit, card } = renderCard([WAREHOUSE]);
    expect(counter()).toBeNull();
    expect(screen.getByTestId('choice-header')).toHaveTextContent('Kho');
    expect(card()).toHaveTextContent('Kiểm kho nào trước?');
    // Nhãn đậm, mô tả phụ, huy hiệu "Đề xuất"; hàng cuối luôn là "Khác: …".
    expect(option('Kho B')).toHaveTextContent('Tồn lâu nhất');
    expect(within(option('Kho B')).getByTestId('choice-recommended')).toHaveTextContent('Đề xuất');
    expect(within(option('Kho A')).queryByTestId('choice-recommended')).toBeNull();
    expect(screen.getByTestId('choice-other')).toHaveTextContent('Khác:');
    expect(screen.getByRole('textbox', { name: 'Câu trả lời khác' })).toBeInTheDocument();
    // Không cần nút Gửi: bấm phương án là xong.
    expect(within(card()).queryByRole('button', { name: 'Gửi' })).toBeNull();

    await act(async () => { fireEvent.click(option('Kho B')); });
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit).toHaveBeenCalledWith([{ question_index: 0, selected: [1] }]);
    expect(option('Kho B')).toHaveAttribute('aria-pressed', 'true');
  });

  it('ba câu: "1/3" → "2/3" → "3/3"; câu chọn một bấm là sang câu kế; xem lại liệt kê câu trả lời, bấm dòng để sửa', async () => {
    const { onSubmit, card } = renderCard([WAREHOUSE, ITEMS, SHIFT]);
    expect(counter()).toBe('1/3');
    fireEvent.click(option('Kho A'));
    expect(counter()).toBe('2/3');
    expect(screen.getByTestId('choice-header')).toHaveTextContent('Mặt hàng');
    expect(card()).toHaveTextContent('Chọn một hoặc nhiều');
    fireEvent.click(screen.getByRole('checkbox', { name: /^Thực phẩm khô/ }));
    fireEvent.click(screen.getByRole('checkbox', { name: /^Gia dụng/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Tiếp' }));
    expect(counter()).toBe('3/3');
    // Quay lại: câu trước vẫn giữ lựa chọn.
    fireEvent.click(screen.getByRole('button', { name: 'Quay lại' }));
    expect(counter()).toBe('2/3');
    expect(screen.getByRole('checkbox', { name: /^Gia dụng/ })).toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: 'Tiếp' }));
    fireEvent.click(option('Ca chiều'));

    // Bước xem lại: mỗi câu một dòng `header → câu trả lời`; chưa gửi gì.
    expect(counter()).toBeNull();
    expect(card()).toHaveTextContent('Xem lại câu trả lời');
    const lines = () => screen.getAllByTestId('choice-review-line');
    expect(lines().map((line) => line.textContent)).toEqual(['Kho→Kho A', 'Mặt hàng→Gia dụng, Thực phẩm khô', 'Ca→Ca chiều']);
    expect(onSubmit).not.toHaveBeenCalled();
    // Bấm dòng "Kho" → quay về câu 1/3, đổi lựa chọn rồi về thẳng bước xem lại.
    fireEvent.click(screen.getByRole('button', { name: 'Sửa Kho: Kho A' }));
    expect(counter()).toBe('1/3');
    expect(option('Kho A')).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(option('Kho B'));
    expect(lines()[0]).toHaveTextContent('Kho→Kho B');

    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Gửi' })); });
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit).toHaveBeenCalledWith([
      { question_index: 0, selected: [1] },
      { question_index: 1, selected: [0, 2] },
      { question_index: 2, selected: [1] },
    ]);
  });

  it('câu chọn nhiều cần bấm Tiếp/Gửi; nút bị khóa tới khi có lựa chọn', async () => {
    const { onSubmit, unmount } = renderCard([ITEMS]);
    const send = screen.getByRole('button', { name: 'Gửi' });
    expect(send).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: /^Điện tử/ }));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(send).toBeEnabled();
    // Bỏ tick hết thì khóa lại.
    fireEvent.click(screen.getByRole('checkbox', { name: /^Điện tử/ }));
    expect(send).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: /^Thực phẩm khô/ }));
    fireEvent.click(screen.getByRole('checkbox', { name: /^Gia dụng/ }));
    await act(async () => { fireEvent.click(send); });
    expect(onSubmit).toHaveBeenCalledWith([{ question_index: 0, selected: [0, 2] }]);
    unmount();

    // Nhiều câu: câu chọn nhiều chưa có lựa chọn thì không qua được (Tiếp khóa), nên chưa tới được nút Gửi.
    const next = renderCard([ITEMS, SHIFT]);
    const card = next.card();
    expect(within(card).getByRole('button', { name: 'Tiếp' })).toBeDisabled();
    expect(within(card).queryByRole('button', { name: 'Gửi' })).toBeNull();
  });

  it('"Khác: …" gửi `other_text` (không gửi chữ "Khác"); gõ chữ thay phương án đang chọn của câu chọn một', async () => {
    const onSubmit = vi.fn<Submit>(async () => null);
    renderCard([WAREHOUSE, ITEMS], { onSubmit });
    fireEvent.click(option('Kho A'));
    fireEvent.click(screen.getByRole('button', { name: 'Quay lại' }));
    // Gõ ở "Khác" bỏ chọn Kho A; Enter = Tiếp.
    const otherInput = screen.getByRole('textbox', { name: 'Câu trả lời khác' });
    fireEvent.change(otherInput, { target: { value: '  Kho C ngoài danh mục ' } });
    expect(option('Kho A')).toHaveAttribute('aria-pressed', 'false');
    fireEvent.keyDown(otherInput, { key: 'Enter' });
    expect(counter()).toBe('2/2');

    // Câu chọn nhiều: tick "Khác" mà chưa có chữ thì chưa hợp lệ; có chữ thì được, kèm phương án.
    fireEvent.click(screen.getByRole('checkbox', { name: /^Điện tử/ }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Khác' }));
    expect(screen.getByRole('button', { name: 'Tiếp' })).toBeDisabled();
    fireEvent.change(screen.getByRole('textbox', { name: 'Câu trả lời khác' }), { target: { value: 'Văn phòng phẩm' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tiếp' }));
    expect(screen.getAllByTestId('choice-review-line').map((line) => line.textContent))
      .toEqual(['Kho→Kho C ngoài danh mục', 'Mặt hàng→Điện tử, Văn phòng phẩm']);

    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Gửi' })); });
    expect(onSubmit).toHaveBeenCalledWith([
      { question_index: 0, selected: [], other_text: 'Kho C ngoài danh mục' },
      { question_index: 1, selected: [1], other_text: 'Văn phòng phẩm' },
    ]);
    expect(JSON.stringify(onSubmit.mock.calls[0])).not.toContain('Khác');
  });

  it('một câu trả lời bằng "Khác": nút Gửi thay cho bước xem lại', async () => {
    const { onSubmit } = renderCard([WAREHOUSE]);
    fireEvent.change(screen.getByRole('textbox', { name: 'Câu trả lời khác' }), { target: { value: 'Kho D' } });
    expect(screen.getByTestId('choice-other')).toHaveClass('border-[var(--selected)]');
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Gửi' })); });
    expect(onSubmit).toHaveBeenCalledWith([{ question_index: 0, selected: [], other_text: 'Kho D' }]);
  });

  it('lỗi 422/409: hiện lỗi trên thẻ, giữ lựa chọn để gửi lại', async () => {
    const onSubmit = vi.fn<Submit>()
      .mockResolvedValueOnce(new ApiError(422, { code: 'invalid_choice_answer', message: 'câu 0 chỉ chọn một' }))
      .mockResolvedValueOnce(new ApiError(409, { code: 'conflict', message: 'wait này đã có reply' }))
      .mockResolvedValueOnce(null);
    const first = renderCard([WAREHOUSE, SHIFT], { onSubmit });
    fireEvent.click(option('Kho B'));
    fireEvent.click(option('Ca sáng'));
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Gửi' })); });
    expect(screen.getByRole('alert')).toHaveTextContent('Câu trả lời không khớp câu hỏi');
    // Vẫn ở bước xem lại với đúng câu trả lời; gửi lại được.
    expect(screen.getAllByTestId('choice-review-line').map((line) => line.textContent)).toEqual(['Kho→Kho B', 'Ca→Ca sáng']);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Gửi' })); });
    expect(screen.getByRole('alert')).toHaveTextContent('Câu hỏi đã được trả lời hoặc đã đổi');
    expect(onSubmit.mock.calls[1][0]).toEqual(onSubmit.mock.calls[0][0]);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Gửi' })); });
    expect(onSubmit).toHaveBeenCalledTimes(3);
    expect(screen.queryByRole('alert')).toBeNull();
    first.unmount();

    // Một câu: lựa chọn còn sáng sau lỗi, bấm lại là gửi lại.
    const single = vi.fn<Submit>().mockResolvedValueOnce(new ApiError(409, { code: 'conflict', message: 'stale' }));
    const { card } = renderCard([WAREHOUSE], { onSubmit: single });
    const kho = within(card()).getByRole('button', { name: /^Kho A/ });
    await act(async () => { fireEvent.click(kho); });
    expect(within(card()).getByRole('alert')).toHaveTextContent('Câu hỏi đã được trả lời hoặc đã đổi');
    expect(kho).toHaveAttribute('aria-pressed', 'true');
    await act(async () => { fireEvent.click(kho); });
    expect(single).toHaveBeenCalledTimes(2);
  });

  it('đang bận (đang gửi / chờ run nhận câu trả lời): khóa mọi ô chọn', () => {
    renderCard([WAREHOUSE], { busy: true });
    expect(option('Kho A')).toBeDisabled();
    expect(screen.getByRole('textbox', { name: 'Câu trả lời khác' })).toBeDisabled();
  });

  it('"Hoặc trả lời bằng chữ" gọi khung soạn', () => {
    const { onReplyInText, onSubmit } = renderCard([WAREHOUSE]);
    fireEvent.click(screen.getByRole('button', { name: 'Hoặc trả lời bằng chữ' }));
    expect(onReplyInText).toHaveBeenCalledTimes(1);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('không trả lời được (không có `onSubmit`): chỉ xem mọi câu và phương án, không ô chọn', () => {
    render(<ChoiceCard choices={[WAREHOUSE, ITEMS]} />);
    const card = screen.getByTestId('choice-card');
    expect(card).toHaveAttribute('data-readonly', 'true');
    expect(within(card).queryAllByRole('button')).toHaveLength(0);
    expect(within(card).queryAllByRole('checkbox')).toHaveLength(0);
    expect(within(card).queryAllByRole('textbox')).toHaveLength(0);
    expect(screen.getAllByTestId('choice-question')).toHaveLength(2);
    expect(card).toHaveTextContent('Kiểm kho nào trước?');
    expect(card).toHaveTextContent('Thực phẩm khô');
    expect(within(card).getAllByTestId('choice-counter').map((node) => node.textContent)).toEqual(['1/2', '2/2']);
  });

  it('tiếng Anh: Other / Next / Recommended', async () => {
    await changeLanguage('en');
    renderCard([WAREHOUSE, ITEMS]);
    expect(screen.getByTestId('choice-other')).toHaveTextContent('Other:');
    expect(within(option('Kho B')).getByTestId('choice-recommended')).toHaveTextContent('Recommended');
    fireEvent.click(option('Kho A'));
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Back' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Or reply in text' })).toBeInTheDocument();
  });
});

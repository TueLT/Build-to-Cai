# API `scripts/deck.py` và cách vẽ biểu đồ

Nạp: `import sys; sys.path.insert(0, "/work/skills/creating-pptx/scripts")` rồi
`from deck import Deck, file_name, summarize`.

## `Deck(font="Calibri", accent="1F4E79")`

Deck 16:9 (13,333 × 7,5 inch), mọi chữ cùng font; tiêu đề màu `accent`. Mỗi hàm thêm một slide và trả về slide đó.
Cảnh báo bố cục (tiêu đề > 80 ký tự, dòng > 110 ký tự, bảng > 12 dòng) gom vào `deck.warnings`.

| Hàm | Việc |
|---|---|
| `title_slide(title, subtitle=None, notes=None)` | Slide mở đầu |
| `bullets_slide(title, bullets, notes=None)` | Tối đa 6 dòng (quá thì `ValueError`); mục là chuỗi hoặc `(chuỗi, 1)` cho dòng phụ |
| `table_slide(title, header, rows, notes=None, font_size=14)` | Bảng ≤ 8 cột (quá thì `ValueError`); cột số tự nhận, căn phải, định dạng `1.234,5`; ngày `dd/mm/yyyy` |
| `chart_slide(title, image_path, caption=None, notes=None)` | Ảnh PNG co vừa khung, giữ tỉ lệ, căn giữa |
| `sources_slide(data_as_of, sources, assumptions=(), unverified=(), status="Dự thảo")` | Slide "Nguồn và giả định"; từ chối "Đã xác nhận" khi còn phần chưa xác minh |
| `save(name_or_path)` | Lưu vào `/work/<ten-file>.pptx`; từ chối tên không ASCII/có khoảng trắng |

`file_name(kind, scope, start, end)` → `<Loai>_<pham-vi>_<tu-ngay>_<den-ngay>.pptx` (bỏ dấu, ngày yyyy-mm-dd).
`summarize(path)` mở lại file: tỉ lệ khổ, số slide, tiêu đề từng slide, số dòng chữ, bảng/ảnh, shape tràn khung.

Cần thứ helper không có (hai cột, hình khối): dùng thẳng python-pptx trên `deck.prs` / slide trả về; giữ lề 0,6 inch
và vùng nội dung bắt đầu từ 1,7 inch.

## Biểu đồ bằng matplotlib

```python
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

fig, ax = plt.subplots(figsize=(11, 5))          # tỉ lệ gần khung nội dung 16:9
ax.bar(["XE-001", "XE-002", "XE-003"], [182.5, 97.0, 150.25], color="#1F4E79")
ax.set_ylabel("Quãng đường (km)")
ax.spines[["top", "right"]].set_visible(False)
for x, y in enumerate([182.5, 97.0, 150.25]):
    ax.annotate(f"{y:,.1f}".replace(",", "X").replace(".", ",").replace("X", "."), (x, y),
                ha="center", va="bottom")
fig.savefig("/work/quang-duong.png", dpi=200, bbox_inches="tight")
plt.close(fig)
```

- Bar cho so sánh nhóm, line cho chuỗi thời gian, không dùng pie khi có > 4 phần.
- Trục có đơn vị; chữ ≥ 12 pt ở khổ hình; một biểu đồ một thông điệp, tiêu đề slide nói thông điệp đó.
- Font mặc định DejaVu Sans hiển thị được tiếng Việt.
- Ảnh trung gian (`.png`) không cần `files_save`; chỉ lưu file `.pptx` cuối.

## Thứ tự gợi ý

1. Tiêu đề → 2. Tóm tắt kết luận (3–5 dòng) → 3–n. Mỗi phát hiện một slide (biểu đồ hoặc bảng, tiêu đề là kết luận)
→ việc cần làm → "Nguồn và giả định".

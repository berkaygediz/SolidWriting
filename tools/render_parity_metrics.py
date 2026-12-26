# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Page-by-page visual, typographic, and structural PDF parity metrics.

Compares candidate and reference PDFs at 150 DPI across page count, page size,
pixel diff %, 8x8 SSIM, CIEDE2000 delta-E, four-edge ink margin drift, LCS
line-break parity, text bbox drift, word recall, corrupt glyphs, image/drawing
counts, median font-size drift, and red/blue ink diff overlays.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf
from PIL import Image

__all__ = [
    "DocumentParityReport",
    "PageParityMetrics",
    "RasterParityMetrics",
    "ciede2000_map",
    "compare_pdfs",
    "compare_rgb_arrays",
    "ink_bbox_drift",
    "render_ink_overlay",
    "select_sample_page_indices",
    "ssim_8x8",
]


@dataclass(frozen=True, slots=True)
class RasterParityMetrics:
    pixel_diff_pct: float
    pixel_diff_aa_pct: float
    ssim_mean: float
    ssim_min_block: float
    delta_e_mean: float
    delta_e_max: float
    delta_e_worst_xy: tuple[int, int]
    ink_top_dy_px: float
    ink_bottom_dy_px: float
    ink_left_dx_px: float
    ink_right_dx_px: float
    diff_png_path: str | None = None


@dataclass(frozen=True, slots=True)
class PageParityMetrics:
    page_index: int
    page_width_delta_pt: float
    page_height_delta_pt: float
    pixel_diff_pct: float
    pixel_diff_aa_pct: float
    ssim_mean: float
    ssim_min_block: float
    delta_e_mean: float
    delta_e_max: float
    delta_e_worst_xy: tuple[int, int]
    ink_top_dy_px: float
    ink_bottom_dy_px: float
    ink_left_dx_px: float
    ink_right_dx_px: float
    same_break_pct: float
    median_abs_dy_px: float
    max_abs_dx_px: float
    page_start_same: bool
    ref_line_count: int
    cand_line_count: int
    word_recall_pct: float
    missing_words_count: int
    extra_words_count: int
    corrupt_glyph_count: int
    image_count_delta: int
    drawing_count_delta: int
    font_size_median_delta_pt: float
    diff_png_path: str | None = None


@dataclass(frozen=True, slots=True)
class DocumentParityReport:
    ref_pages: int
    cand_pages: int
    page_delta: int
    compared_pages: int
    max_page_size_delta_pt: float
    mean_pixel_diff_pct: float
    max_pixel_diff_pct: float
    mean_pixel_diff_aa_pct: float
    mean_ssim: float
    min_ssim: float
    mean_delta_e: float
    max_delta_e: float
    max_ink_margin_drift_px: float
    mean_same_break_pct: float
    median_abs_dy_px: float
    max_abs_dx_px: float
    page_start_same_pct: float
    mean_word_recall_pct: float
    total_missing_words: int
    total_corrupt_glyphs: int
    total_image_count_delta: int
    max_font_size_delta_pt: float
    pages: tuple[PageParityMetrics, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _rasterize_page(page: pymupdf.Page, dpi: int) -> np.ndarray:
    zoom = dpi / 72.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    return arr.copy()


def _pad_to_match(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    h = max(a.shape[0], b.shape[0])
    w = max(a.shape[1], b.shape[1])
    if a.shape[0] != h or a.shape[1] != w:
        pa = np.full((h, w, 3), 255, dtype=np.uint8)
        pa[: a.shape[0], : a.shape[1]] = a
        a = pa
    if b.shape[0] != h or b.shape[1] != w:
        pb = np.full((h, w, 3), 255, dtype=np.uint8)
        pb[: b.shape[0], : b.shape[1]] = b
        b = pb
    return a, b


def _rgb_to_luma(rgb: np.ndarray) -> np.ndarray:
    f = rgb.astype(np.float32)
    return 0.2126 * f[..., 0] + 0.7152 * f[..., 1] + 0.0722 * f[..., 2]


def ink_bbox_drift(
    ref_rgb: np.ndarray, cand_rgb: np.ndarray, threshold: float = 240.0
) -> tuple[float, float, float, float]:
    """Return signed (top_dy, bottom_dy, left_dx, right_dx) ink bbox drift in px."""
    ref_mask = _rgb_to_luma(ref_rgb) < threshold
    cand_mask = _rgb_to_luma(cand_rgb) < threshold
    if not bool(ref_mask.any()) or not bool(cand_mask.any()):
        return 0.0, 0.0, 0.0, 0.0
    rys, rxs = np.nonzero(ref_mask)
    cys, cxs = np.nonzero(cand_mask)
    top_dy = float(int(cys.min()) - int(rys.min()))
    bot_dy = float(int(cys.max()) - int(rys.max()))
    left_dx = float(int(cxs.min()) - int(rxs.min()))
    right_dx = float(int(cxs.max()) - int(rxs.max()))
    return top_dy, bot_dy, left_dx, right_dx


def ssim_8x8(ref_rgb: np.ndarray, cand_rgb: np.ndarray) -> tuple[float, float]:
    """Compute non-overlapping 8x8 block luminance SSIM (mean, min)."""
    l1 = _rgb_to_luma(ref_rgb)
    l2 = _rgb_to_luma(cand_rgb)
    bh = l1.shape[0] // 8
    bw = l1.shape[1] // 8
    if bh == 0 or bw == 0:
        return 1.0, 1.0
    b1 = l1[: bh * 8, : bw * 8].reshape(bh, 8, bw, 8).transpose(0, 2, 1, 3).reshape(bh, bw, 64)
    b2 = l2[: bh * 8, : bw * 8].reshape(bh, 8, bw, 8).transpose(0, 2, 1, 3).reshape(bh, bw, 64)
    mu1 = b1.mean(axis=2)
    mu2 = b2.mean(axis=2)
    s1 = ((b1 - mu1[..., None]) ** 2).mean(axis=2)
    s2 = ((b2 - mu2[..., None]) ** 2).mean(axis=2)
    s12 = ((b1 - mu1[..., None]) * (b2 - mu2[..., None])).mean(axis=2)
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    num = (2.0 * mu1 * mu2 + c1) * (2.0 * s12 + c2)
    den = (mu1 * mu1 + mu2 * mu2 + c1) * (s1 + s2 + c2)
    blocks = np.clip(num / den, -1.0, 1.0)
    return float(blocks.mean()), float(blocks.min())


def _srgb_to_lab(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    srgb = rgb.astype(np.float32) / 255.0
    lin = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    r, g, b = lin[..., 0], lin[..., 1], lin[..., 2]
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883
    eps = 216.0 / 24389.0
    kappa = 24389.0 / 27.0

    def _f(t: np.ndarray) -> np.ndarray:
        return np.where(t > eps, np.cbrt(t), (kappa * t + 16.0) / 116.0)

    fx, fy, fz = _f(x), _f(y), _f(z)
    l_star = 116.0 * fy - 16.0
    a_star = 500.0 * (fx - fy)
    b_star = 200.0 * (fy - fz)
    return l_star, a_star, b_star


def ciede2000_map(
    ref_rgb: np.ndarray, cand_rgb: np.ndarray
) -> tuple[float, float, tuple[int, int]]:
    """Compute exact CIEDE2000 delta-E summary (mean, max, worst (x, y))."""
    diff_mask = np.any(ref_rgb != cand_rgb, axis=2)
    total_px = int(ref_rgb.shape[0] * ref_rgb.shape[1])
    if total_px == 0 or not bool(diff_mask.any()):
        return 0.0, 0.0, (0, 0)

    ys, xs = np.nonzero(diff_mask)
    p1 = ref_rgb[ys, xs][None, :, :]
    p2 = cand_rgb[ys, xs][None, :, :]
    l1, a1, b1 = _srgb_to_lab(p1)
    l2, a2, b2 = _srgb_to_lab(p2)
    l1, a1, b1 = l1[0], a1[0], b1[0]
    l2, a2, b2 = l2[0], a2[0], b2[0]

    c1 = np.sqrt(a1 * a1 + b1 * b1)
    c2 = np.sqrt(a2 * a2 + b2 * b2)
    c_bar = 0.5 * (c1 + c2)
    c_bar7 = c_bar**7
    g = 0.5 * (1.0 - np.sqrt(c_bar7 / (c_bar7 + 25.0**7)))
    a1p = (1.0 + g) * a1
    a2p = (1.0 + g) * a2
    c1p = np.sqrt(a1p * a1p + b1 * b1)
    c2p = np.sqrt(a2p * a2p + b2 * b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360.0
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360.0

    dl_p = l2 - l1
    dc_p = c2p - c1p
    dh = h2p - h1p
    dh_p = np.where(
        (c1p * c2p) == 0.0,
        0.0,
        np.where(np.abs(dh) <= 180.0, dh, np.where(dh > 180.0, dh - 360.0, dh + 360.0)),
    )
    d_h_cap = 2.0 * np.sqrt(c1p * c2p) * np.sin(np.radians(0.5 * dh_p))

    l_bar_p = 0.5 * (l1 + l2)
    c_bar_p = 0.5 * (c1p + c2p)
    h_sum = h1p + h2p
    h_bar_p = np.where(
        (c1p * c2p) == 0.0,
        h_sum,
        np.where(
            np.abs(h1p - h2p) <= 180.0,
            0.5 * h_sum,
            np.where(h_sum < 360.0, 0.5 * (h_sum + 360.0), 0.5 * (h_sum - 360.0)),
        ),
    )

    t = (
        1.0
        - 0.17 * np.cos(np.radians(h_bar_p - 30.0))
        + 0.24 * np.cos(np.radians(2.0 * h_bar_p))
        + 0.32 * np.cos(np.radians(3.0 * h_bar_p + 6.0))
        - 0.20 * np.cos(np.radians(4.0 * h_bar_p - 63.0))
    )
    d_theta = 30.0 * np.exp(-(((h_bar_p - 275.0) / 25.0) ** 2))
    c_bar_p7 = c_bar_p**7
    r_c = 2.0 * np.sqrt(c_bar_p7 / (c_bar_p7 + 25.0**7))
    l_term = (l_bar_p - 50.0) ** 2
    s_l = 1.0 + (0.015 * l_term) / np.sqrt(20.0 + l_term)
    s_c = 1.0 + 0.045 * c_bar_p
    s_h = 1.0 + 0.015 * c_bar_p * t
    r_t = -np.sin(np.radians(2.0 * d_theta)) * r_c

    de = np.sqrt(
        (dl_p / s_l) ** 2
        + (dc_p / s_c) ** 2
        + (d_h_cap / s_h) ** 2
        + r_t * (dc_p / s_c) * (d_h_cap / s_h)
    )
    mean_de = float(de.sum() / total_px)
    worst_idx = int(np.argmax(de))
    max_de = float(de[worst_idx])
    return mean_de, max_de, (int(xs[worst_idx]), int(ys[worst_idx]))


def render_ink_overlay(ref_rgb: np.ndarray, cand_rgb: np.ndarray, out_path: Path) -> None:
    """Write a red/blue ink overlay PNG (reference=blue, candidate=red, shared=gray)."""
    ref_ink = _rgb_to_luma(ref_rgb) < 240.0
    cand_ink = _rgb_to_luma(cand_rgb) < 240.0
    out = np.full(ref_rgb.shape, 255, dtype=np.uint8)
    shared = ref_ink & cand_ink
    only_ref = ref_ink & ~cand_ink
    only_cand = cand_ink & ~ref_ink
    out[shared] = (90, 90, 90)
    out[only_ref] = (30, 100, 235)
    out[only_cand] = (230, 45, 45)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(out, mode="RGB").save(out_path)


def compare_rgb_arrays(
    ref_rgb: np.ndarray,
    cand_rgb: np.ndarray,
    *,
    diff_path: Path | None = None,
    compute_delta_e: bool = True,
) -> RasterParityMetrics:
    """Compare two RGB raster arrays (used for PDF-vs-PDF and Qt-screen-vs-PDF)."""
    r_img, c_img = _pad_to_match(ref_rgb, cand_rgb)
    l_diff = np.abs(_rgb_to_luma(r_img) - _rgb_to_luma(c_img))
    total = float(l_diff.size) if l_diff.size else 1.0
    px_diff = 100.0 * float((l_diff > 16.0).sum()) / total
    px_diff_aa = 100.0 * float((l_diff > 32.0).sum()) / total
    s_mean, s_min = ssim_8x8(r_img, c_img)
    if compute_delta_e:
        de_mean, de_max, de_xy = ciede2000_map(r_img, c_img)
    else:
        de_mean, de_max, de_xy = 0.0, 0.0, (0, 0)
    top_dy, bot_dy, left_dx, right_dx = ink_bbox_drift(r_img, c_img)
    saved: str | None = None
    if diff_path is not None and px_diff > 0.0:
        render_ink_overlay(r_img, c_img, diff_path)
        saved = str(diff_path)
    return RasterParityMetrics(
        pixel_diff_pct=round(px_diff, 4),
        pixel_diff_aa_pct=round(px_diff_aa, 4),
        ssim_mean=round(s_mean, 6),
        ssim_min_block=round(s_min, 6),
        delta_e_mean=round(de_mean, 4),
        delta_e_max=round(de_max, 4),
        delta_e_worst_xy=de_xy,
        ink_top_dy_px=round(top_dy, 2),
        ink_bottom_dy_px=round(bot_dy, 2),
        ink_left_dx_px=round(left_dx, 2),
        ink_right_dx_px=round(right_dx, 2),
        diff_png_path=saved,
    )


def _extract_page_structure(
    page: pymupdf.Page, dpi: int
) -> tuple[list[tuple[str, float, float]], Counter[str], int, float]:
    """Extract (lines, word_counts, corrupt_glyph_count, median_font_size_pt)."""
    scale = dpi / 72.0
    raw = page.get_text("dict")
    items: list[tuple[float, float, str]] = []
    words: Counter[str] = Counter()
    corrupt = 0
    font_sizes: list[float] = []
    for block in raw.get("blocks", ()):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", ()):
            parts: list[str] = []
            for span in line.get("spans", ()):
                stext = str(span.get("text", ""))
                parts.append(stext)
                for ch in stext:
                    code = ord(ch)
                    if (
                        code == 0xFFFD
                        or (0 <= code < 32 and code not in (9, 10, 13))
                        or 0xF0000 <= code <= 0x10FFFF
                    ):
                        corrupt += 1
                sz = float(span.get("size", 0.0))
                if sz > 0.0 and stext.strip():
                    font_sizes.append(sz)
            norm = " ".join("".join(parts).split())
            if not norm:
                continue
            for token in norm.lower().split():
                words[token] += 1
            bbox = line.get("bbox", (0.0, 0.0, 0.0, 0.0))
            items.append((float(bbox[1]) * scale, float(bbox[0]) * scale, norm))
    items.sort(key=lambda t: (round(t[0] / 3.0), t[1]))
    med_fs = 0.0
    if font_sizes:
        font_sizes.sort()
        mid = len(font_sizes) // 2
        med_fs = (
            font_sizes[mid]
            if len(font_sizes) % 2 == 1
            else 0.5 * (font_sizes[mid - 1] + font_sizes[mid])
        )
    return [(text, x0, y0) for y0, x0, text in items], words, corrupt, med_fs


def _word_bag_metrics(ref_words: Counter[str], cand_words: Counter[str]) -> tuple[float, int, int]:
    total_ref = sum(ref_words.values())
    if total_ref == 0:
        extra = sum(cand_words.values())
        return (100.0 if extra == 0 else 0.0), 0, extra
    matched = sum((ref_words & cand_words).values())
    missing = total_ref - matched
    extra = sum(cand_words.values()) - matched
    return 100.0 * matched / total_ref, missing, extra


def _line_layout_metrics(
    ref_lines: list[tuple[str, float, float]],
    cand_lines: list[tuple[str, float, float]],
) -> tuple[float, float, float, bool]:
    """Compute (same_break_pct, median_abs_dy_px, max_abs_dx_px, page_start_same)."""
    if not ref_lines and not cand_lines:
        return 100.0, 0.0, 0.0, True
    if not ref_lines or not cand_lines:
        return 0.0, 0.0, 0.0, False

    ref_texts = [t for t, _, _ in ref_lines]
    cand_texts = [t for t, _, _ in cand_lines]
    sm = SequenceMatcher(None, ref_texts, cand_texts, autojunk=False)
    matched = 0
    dys: list[float] = []
    dxs: list[float] = []
    for block in sm.get_matching_blocks():
        for offset in range(block.size):
            r = ref_lines[block.a + offset]
            c = cand_lines[block.b + offset]
            matched += 1
            dxs.append(abs(c[1] - r[1]))
            dys.append(abs(c[2] - r[2]))

    denom = max(len(ref_lines), len(cand_lines))
    same_break_pct = 100.0 * matched / denom if denom else 100.0
    if dys:
        dys.sort()
        mid = len(dys) // 2
        median_dy = dys[mid] if len(dys) % 2 == 1 else 0.5 * (dys[mid - 1] + dys[mid])
        max_dx = max(dxs)
    else:
        median_dy = 0.0
        max_dx = 0.0

    r0 = ref_texts[0][:32].lower()
    c0 = cand_texts[0][:32].lower()
    page_start_same = r0 == c0 or (len(r0) >= 8 and (r0 in c0 or c0 in r0))
    return same_break_pct, median_dy, max_dx, page_start_same


def select_sample_page_indices(overlap_count: int, max_pages: int | None) -> list[int]:
    """Select page indices covering first pages plus middle and last anchors."""
    if overlap_count <= 0:
        return []
    if max_pages is None or max_pages <= 0 or overlap_count <= max_pages:
        return list(range(overlap_count))
    if max_pages <= 3:
        return sorted({0, overlap_count // 2, overlap_count - 1})[:max_pages]
    # Reserve last 2 slots for middle and final page so tail drift is never hidden.
    head = list(range(max_pages - 2))
    tail_anchors = [overlap_count // 2, overlap_count - 1]
    return sorted(set(head + tail_anchors))


def compare_pdfs(
    ref_pdf: Path | bytes,
    cand_pdf: Path | bytes,
    *,
    dpi: int = 150,
    max_pages: int | None = None,
    diff_dir: Path | None = None,
    diff_prefix: str = "diff",
    compute_delta_e: bool = True,
) -> DocumentParityReport:
    """Compare overlapping pages of two PDFs across 12 visual and layout metrics."""
    doc_ref = (
        pymupdf.open(stream=ref_pdf, filetype="pdf")
        if isinstance(ref_pdf, bytes)
        else pymupdf.open(str(ref_pdf))
    )
    doc_cand = (
        pymupdf.open(stream=cand_pdf, filetype="pdf")
        if isinstance(cand_pdf, bytes)
        else pymupdf.open(str(cand_pdf))
    )
    try:
        ref_n = len(doc_ref)
        cand_n = len(doc_cand)
        overlap = min(ref_n, cand_n)
        indices = select_sample_page_indices(overlap, max_pages)

        page_metrics: list[PageParityMetrics] = []
        for idx in indices:
            r_page = doc_ref[idx]
            c_page = doc_cand[idx]
            pw_delta = float(c_page.rect.width - r_page.rect.width)
            ph_delta = float(c_page.rect.height - r_page.rect.height)

            r_img = _rasterize_page(r_page, dpi)
            c_img = _rasterize_page(c_page, dpi)
            out_png = (
                diff_dir / f"{diff_prefix}_p{idx + 1:03d}.png"
                if diff_dir is not None
                else None
            )
            rm = compare_rgb_arrays(
                r_img, c_img, diff_path=out_png, compute_delta_e=compute_delta_e
            )

            r_lines, r_words, _r_corrupt, r_fs = _extract_page_structure(r_page, dpi)
            c_lines, c_words, c_corrupt, c_fs = _extract_page_structure(c_page, dpi)
            same_brk, med_dy, max_dx, start_same = _line_layout_metrics(r_lines, c_lines)
            w_recall, w_missing, w_extra = _word_bag_metrics(r_words, c_words)
            img_delta = len(c_page.get_images(full=False)) - len(r_page.get_images(full=False))
            draw_delta = len(c_page.get_drawings()) - len(r_page.get_drawings())
            fs_delta = (c_fs - r_fs) if (r_fs > 0.0 and c_fs > 0.0) else 0.0

            page_metrics.append(
                PageParityMetrics(
                    page_index=idx + 1,
                    page_width_delta_pt=round(pw_delta, 2),
                    page_height_delta_pt=round(ph_delta, 2),
                    pixel_diff_pct=rm.pixel_diff_pct,
                    pixel_diff_aa_pct=rm.pixel_diff_aa_pct,
                    ssim_mean=rm.ssim_mean,
                    ssim_min_block=rm.ssim_min_block,
                    delta_e_mean=rm.delta_e_mean,
                    delta_e_max=rm.delta_e_max,
                    delta_e_worst_xy=rm.delta_e_worst_xy,
                    ink_top_dy_px=rm.ink_top_dy_px,
                    ink_bottom_dy_px=rm.ink_bottom_dy_px,
                    ink_left_dx_px=rm.ink_left_dx_px,
                    ink_right_dx_px=rm.ink_right_dx_px,
                    same_break_pct=round(same_brk, 2),
                    median_abs_dy_px=round(med_dy, 2),
                    max_abs_dx_px=round(max_dx, 2),
                    page_start_same=start_same,
                    ref_line_count=len(r_lines),
                    cand_line_count=len(c_lines),
                    word_recall_pct=round(w_recall, 2),
                    missing_words_count=w_missing,
                    extra_words_count=w_extra,
                    corrupt_glyph_count=c_corrupt,
                    image_count_delta=img_delta,
                    drawing_count_delta=draw_delta,
                    font_size_median_delta_pt=round(fs_delta, 2),
                    diff_png_path=rm.diff_png_path,
                )
            )
    finally:
        doc_ref.close()
        doc_cand.close()

    if page_metrics:
        n = len(page_metrics)
        max_pg_sz = max(
            max(abs(p.page_width_delta_pt), abs(p.page_height_delta_pt)) for p in page_metrics
        )
        mean_px = sum(p.pixel_diff_pct for p in page_metrics) / n
        max_px = max(p.pixel_diff_pct for p in page_metrics)
        mean_aa = sum(p.pixel_diff_aa_pct for p in page_metrics) / n
        mean_ssim = sum(p.ssim_mean for p in page_metrics) / n
        min_ssim = min(p.ssim_mean for p in page_metrics)
        mean_de = sum(p.delta_e_mean for p in page_metrics) / n
        max_de = max(p.delta_e_max for p in page_metrics)
        max_ink = max(
            max(
                abs(p.ink_top_dy_px),
                abs(p.ink_bottom_dy_px),
                abs(p.ink_left_dx_px),
                abs(p.ink_right_dx_px),
            )
            for p in page_metrics
        )
        mean_brk = sum(p.same_break_pct for p in page_metrics) / n
        med_dys = sorted(p.median_abs_dy_px for p in page_metrics)
        med_dy_all = (
            med_dys[n // 2]
            if n % 2 == 1
            else 0.5 * (med_dys[n // 2 - 1] + med_dys[n // 2])
        )
        max_dx_all = max(p.max_abs_dx_px for p in page_metrics)
        start_pct = 100.0 * sum(1 for p in page_metrics if p.page_start_same) / n
        mean_recall = sum(p.word_recall_pct for p in page_metrics) / n
        tot_missing = sum(p.missing_words_count for p in page_metrics)
        tot_corrupt = sum(p.corrupt_glyph_count for p in page_metrics)
        tot_img_delta = sum(p.image_count_delta for p in page_metrics)
        max_fs_delta = max(abs(p.font_size_median_delta_pt) for p in page_metrics)
    else:
        max_pg_sz = mean_px = max_px = mean_aa = mean_de = max_de = max_ink = 0.0
        med_dy_all = max_dx_all = mean_brk = start_pct = mean_recall = max_fs_delta = 0.0
        mean_ssim = min_ssim = 1.0
        tot_missing = tot_corrupt = tot_img_delta = 0

    def _r(val: float, digits: int = 4) -> float:
        return round(val, digits) if math.isfinite(val) else 0.0

    return DocumentParityReport(
        ref_pages=ref_n,
        cand_pages=cand_n,
        page_delta=cand_n - ref_n,
        compared_pages=len(page_metrics),
        max_page_size_delta_pt=_r(max_pg_sz, 2),
        mean_pixel_diff_pct=_r(mean_px),
        max_pixel_diff_pct=_r(max_px),
        mean_pixel_diff_aa_pct=_r(mean_aa),
        mean_ssim=_r(mean_ssim, 6),
        min_ssim=_r(min_ssim, 6),
        mean_delta_e=_r(mean_de),
        max_delta_e=_r(max_de),
        max_ink_margin_drift_px=_r(max_ink, 2),
        mean_same_break_pct=_r(mean_brk, 2),
        median_abs_dy_px=_r(med_dy_all, 2),
        max_abs_dx_px=_r(max_dx_all, 2),
        page_start_same_pct=_r(start_pct, 2),
        mean_word_recall_pct=_r(mean_recall, 2),
        total_missing_words=tot_missing,
        total_corrupt_glyphs=tot_corrupt,
        total_image_count_delta=tot_img_delta,
        max_font_size_delta_pt=_r(max_fs_delta, 2),
        pages=tuple(page_metrics),
    )

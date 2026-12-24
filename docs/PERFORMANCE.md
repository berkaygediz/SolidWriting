# Performance

This document summarizes the measured performance discipline and active capacity decisions for
SolidWriting 2.0.0. Detailed dated measurements and earlier work-item ledgers are excluded
from the public release tree and are not active guidance, so active documentation does not
retain stale or duplicated claims. Historical measurements used private local stress
fixtures; their names and paths are not recorded in active documentation.

## Measurement rules

- Time the real product path: import (`solidwriting.formats.document_input`/DOCX pipeline),
  layout (`create_layout_engine().layout`) and export (`run_export`), including the optional
  ReportLab PDF path when reporting PDF numbers.
- Report process CPU for phase splits and A/B comparisons; wall clock on a shared machine
  swings substantially for identical work. Compare with interleaved A/B runs in one process.
- Verify output neutrality (model digest, node-by-node tree equality or PDF extraction
  equality); a faster path that changes output is a regression.
- Record wall-clock measurements on an idle machine in the reference `tools/perf_suite.py`
  report with at least three repetitions. The default test suite is deterministic and
  universal without load/CPU skip guards; absolute wall-clock budgets live only in that
  reference report and budgets are never lowered.
- Check scaling on large owned/local stress documents without committing their names or
  content; active claims must be regenerated from a reproducible checkout or marked as
  historical environment measurements.
- The default suite remains deterministic and universal without CPU/load skip guards;
  the tracked hygiene baseline is zero and findings are fixed rather than baselined.

## Capacity decisions and landed architecture

- **Document import:** owned strict XML reader with expat fast path and optional native body
  scanner (pure-Python fallback). Streaming body/zip paths bound memory for large documents;
  output-neutral memoization reduces repeated property-bag decoding and allocation.
  Regression tests: `tests/test_docx_body_stream.py`, `tests/test_docx_zip_stream.py`,
  `tests/test_native_body_scanner.py`, and XML reader tests; the XML fast-parse and
  extracted library tests (`xml`, `msdoc`, `ooxml`, `opc`) live under
  `../../unified-libs/tests/`.
- **Layout:** three-tier incremental pagination with page-shifted convergence and progressive
  publishing of pending trees; measurement contexts are swappable and cache-safe.
  Profiling and invariant tests live under `tests/test_engine*.py`,
  `tests/test_flow_reuse_regressions.py` and layout cache tests.
- **Paint and canvas:** DPR/zoom-aware raster caches, paint deadline/page budget, low-resolution
  preview during zoom/scroll and caret overlay work are covered by the approved canvas
  optimization scope with behavioral regressions and before/after measurements. Do not
  restructure the canvas pipeline without explicit approval (`AGENTS.md` rule 2).
- **Bulk edit/copy/paste:** content-addressed block payloads avoid serializing huge HTML/text
  for internal copy; clone/paste paths keep models identical under bulk operations. Tests:
  `tests/test_editor_block_fragment.py`, `tests/test_clipboard_block_payload.py`,
  `tests/test_model_clone.py`, `tests/test_editor_bulk_paste.py`.
- **Memory and caches:** page/layout caches use bounded memoization and weak references;
  persistent page cache handling and security review follow A29 (memory-only LRU target; no
  untrusted pickle deserialization). Diagnostics/watchdog behavior is covered by
  `tests/test_diagnostics.py`.
- **PDF export:** ReportLab path with layout reuse, font/measure context reuse, optional
  uharfbuzz shaping and bounded text-sequence emission are covered by PDF export, font,
  RTL/shaping and PDF acceleration tests. The experimental fpdf2 backend was removed.
  Android PDF numbers apply to packages with the default `--pdf-runtime=required` native
  runtime staged via `--pdf-native-dir`/`SOLIDWRITING_ANDROID_PDF_NATIVE_DIR` using the
  extensions built by `packaging/android/pdf_native/build_pdf_native_android.py`; diagnostic
  `auto`/`disabled` builds without the native runtime honestly expose PDF export as
  unavailable instead of writing a 0-byte file.
- **Recovery and autosave:** recovery snapshots are encrypted per platform and pruned to
  20 drafts / 7 days; AutoRecovery timer runs on a worker thread. Tests cover retention,
  tamper handling, 0600 fallback and autosave debounce.

## Performance regression gate

Critical flows (open, large-document layout, edit latency, scroll/zoom, memory, DOCX/ODT/PDF
export) are guarded against regressions greater than 10% against the frozen baseline in the
reference `tools/perf_suite.py` report, using at least three repetitions on an idle machine. The default test suite remains deterministic and universal without load/CPU skip
guards. The exact live baseline and evidence are recorded with the measurement change/report
rather than inferred from stale document counts.

## Reference-hardware interaction budgets

Absolute interaction budgets apply only to the fixed reference hardware recorded with the
`tools/perf_suite.py` report; they are report data, never pytest failures or load/CPU skip
gates. The generated report compares measured medians against:

| Interaction | Reference budget |
| --- | ---: |
| Warm visible-set repaint frame (`paint_visible_frame`) | 16 ms |
| 50-character mounted typing burst (`typing_burst_50`) | 2.0 s |
| 17-character burst in a 500-paragraph chapter (`typing_burst_500`) | 1.0 s |

The default pytest suite pins the deterministic invariants behind these paths (mounted and
dirty page bounds, scroll/zoom and pinch damage, partial overlay updates, raster budgets and
layout/edit correctness) without wall-clock thresholds.

## Canvas pipeline before/after

The approved canvas pipeline optimizations were measured on the same 105-page synthetic document tree
through `PaintView`/`PaintLayer` with the offscreen Windows QPA on 2026-12-17. The `before` column is
the pre-optimization pipeline, `after_final` is the current pipeline, and each run used the same
document and viewport:

| Probe | Before | After (current) |
| --- | ---: | ---: |
| Pinch gesture: 20 updates + commit | 1.40 ms | 0.75 ms |
| Pinch gesture: intermediate dirty pages | 2 pages (0, 1) | 0 pages |
| Pinch gesture: intermediate raster replacement | raster changed each update | page images preserved until commit |
| 6x zoom page raster | 4896 x 6336 px (124,084,224 bytes) | 3516 x 4550 px (63,991,200 bytes) |
| 6x zoom commit | 261.24 ms | 166.27 ms |
| Dirty-slice flush (8 mounted pages) | 11.78 ms, 8 painted | 5.94 ms, 4 painted, 4 deferred |

The A1 behavior is pinned by `tests/test_canvas_pipeline_invariants.py` (transform-only pinch updates,
DPR/zoom raster clamping and buffer reuse, LRU raster eviction, low-resolution preview before the
crisp settle, bounded flush slices and caret overlays without full-raster repaint).

## Measured baseline

Pass a JSON baseline to `tools/perf_suite.py --check --baseline <path>` when
comparing runs. Baseline files are generated locally and are not committed, so
the repository stays free of machine-specific metadata.

- `paint_visible_frame`: 23.3 ms median (16 ms budget; over budget on this machine,
  report-only).
- `typing_burst_50`: 0.524 s median (2.0 s budget; within budget).
- `typing_burst_500`: 0.229 s median (1.0 s budget; within budget).

The absolute budgets apply only to fixed reference hardware and remain report data, never
pytest failures.


## Comparative DOCX & Extreme-Scale Benchmark (2.0.0)

Controlled isolated-subprocess measurements using SolidWriting 2.0.0's production font-backed `PdfMeasureContext` (`run_import` + `LayoutEngine.layout_progressive` + `run_export("pdf")`) against Reference Writer A (`16.0.17932`) and Reference Writer B (`26.8.3`). Memory figures report real OS `PeakWorkingSetSize` (`MiB`), not Python `tracemalloc`.

### Real-World Specification & Large-Corpus Scaling

| Workload | SolidWriting 2.0.0 (Open+Layout / PDF / Peak OS RSS) | Reference Writer A (Open+Layout / PDF / Peak OS RSS) | Reference Writer B (Headless CLI / Peak OS RSS) |
| --- | --- | --- | --- |
| OASIS ODF 1.3 Part 3 Schema (`0.86 MB`, 735 p.) | **`10.59 s`** / **`17.02 s`** (`5.73 MB` PDF, **735 p.**) / **`295.8 MiB`** (`502.1 MiB` w/ PDF) | `29.21 s` / `82.11 s` (`14.83 MB` PDF, 735 p.) / `416.0 MiB` | `18.98 s` combined (`14.03 MB` PDF, 688 p.) / `649.1 MiB` |
| Multi-thousand-page corpus (`~13.2k p.`, `192k` blocks) | **`33.97 s`** (`716.3 p/s`, 13,224 p.) / **`830.8 MiB`** (`252.3 MiB` model) | `80.51 s` (12,191 p.) / `1,565.1 MiB` | Timeout (`>180 s`) / `956.1 MiB` |
| Extreme-scale corpus (`~64.5k p.`, `905k` blocks) | **`96.17 s`** (`1,662.8 p/s`, 64,455 p.) / **`3,022.2 MiB`** (`834.9 MiB` model) | Timeout (`>240 s`) / `2,280.2 MiB` | Timeout (`>240 s`) / `1,108.0 MiB` |

### Document Model Mega-Scale Envelope (Derived from OASIS ODF 1.3 Part 3)

Scaling the 735-page OASIS specification structure with unique block IDs in isolated subprocesses demonstrates linear Document Model memory growth at **`5.09 MiB` per 1,000 pages**:

| Scaled Target | Blocks | Model OS RSS | MiB / 1,000 Pages |
| --- | ---: | ---: | ---: |
| `100,000` pages (`136×`) | `2,520,216` | `732.8 MiB` (`0.72 GB`) | `7.33` |
| `250,000` pages (`340×`) | `6,300,540` | `1,460.2 MiB` (`1.43 GB`) | `5.84` |
| `500,000` pages (`680×`) | `12,601,080` | `2,669.5 MiB` (`2.61 GB`) | `5.34` |
| `650,000` pages (`884×`) | `16,381,404` | `3,395.1 MiB` (`3.32 GB`) | `5.23` |
| **`1,000,335` pages (`1,361×`)** | **`25,220,691`** | **`5,091.8 MiB` (`4.97 GB`)** | **`5.09`** |

### Progressive Layout Memory Guard (2.0.0)

A cold progressive layout pass now leaves per-block touched tracking disabled until a previous pass has populated layout caches, so an initial full-document pass does not build a throwaway set proportional to the block count. Two derived documents were run through `layout_progressive(slice_s=0.05)` in isolated subprocesses with a 0.9 GiB free-RAM guard; both stopped at the guard before completing:

| Scaled Target | Blocks | Pages Before Guard | Layout Elapsed | Peak OS RSS | Free RAM After |
| --- | ---: | ---: | ---: | ---: | ---: |
| `100,000` pages (`136×`) | `2,520,216` | `74,679` | `109.3 s` | `6,569.1 MiB` | `0.87 GiB` |
| `650,000` pages (`884×`) | `16,381,404` | `15,268` | `74.7 s` | `6,632.6 MiB` | `1.28 GiB` |

The corresponding pre-optimization baseline placed `66,482` and `9,446` pages before the same guard in `97.3 s` and `66.7 s` at `6,043.2 MiB` and `6,217.5 MiB` peak RSS. Because the guard stops on host free RAM and the run started with `6.93 GiB` free, these single-run figures are reference points rather than a controlled speed ratio; model memory was unchanged (`732.9 MiB` and `3,394.5 MiB`).

### Extreme-Scale Layout Without a Memory Guard

`tools/extreme_layout_measure.py` runs the same production progressive layout pass
without a free-RAM guard so the operating system can back the pass with pagefile or
swap. Its default target is 600,000 pages (about 25.2 blocks per page, the documented
OASIS-derived ratio); `--blocks`, `--slice-ms`, `--max-seconds` and `--output` bound
and record a run. The JSON report contains only elapsed time, completed pages, peak
working-set MiB, peak pagefile MiB and aggregate system memory numbers, never machine
identifiers. These runs are diagnostic because absolute values depend on host memory
and pagefile configuration; they are not part of the deterministic pytest gate.

### Synthetic DOCX Fixtures

Controlled measurements on four synthetic `.docx` fixtures (1-page letter, 22-page report, 25-table breakdown, and 159-page manuscript):

| Fixture | SolidWriting (Import / Layout / PDF / Total) | SolidWriting PDF | Reference Writer A (Open + PDF, warm COM) | Reference Writer A PDF | Reference Writer B (Headless CLI) | Reference Writer B PDF |
| --- | --- | ---: | --- | ---: | --- | ---: |
| `01_small_letter` (1 p.) | `4.9` / `12.1` / `37.5` / **`54.4 ms`** | `28.0 KB` (1 p.) | `324.8 + 420.7` = `745.5 ms` | `39.7 KB` (1 p.) | `1503.3 ms` | `40.9 KB` (1 p.) |
| `02_medium_report` (22 p.) | `40.6` / `582.4` / `969.6` / **`1592.6 ms`** | `63.7 KB` (23 p.) | `151.2 + 175.1` = `326.3 ms` | `85.4 KB` (22 p.) | `1465.7 ms` | `110.7 KB` (21 p.) |
| `03_table_heavy` (25 tables) | `170.2` / `310.0` / `513.2` / **`993.3 ms`** | `41.7 KB` (7 p.) | `160.3 + 345.4` = `505.8 ms` | `119.7 KB` (6 p.) | `1417.7 ms` | `289.7 KB` (6 p.) |
| `04_large_manuscript` (159 p.) | `220.0` / `2040.3` / `4605.2` / **`6865.5 ms`** | `293.0 KB` (171 p.) | `766.3 + 1031.3` = `1797.6 ms` | `293.1 KB` (159 p.) | `1905.2 ms` | `503.8 KB` (158 p.) |

Interactive PDF exports run on a background worker thread behind `BusyProgressDialog` so the UI remains responsive on multi-hundred-page documents. Switching documents releases layout/textprep/width caches (`772.1 MiB` -> `372.2 MiB` immediate OS RSS drop verified on the 13k-page corpus).

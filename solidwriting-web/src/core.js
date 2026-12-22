/* SolidWriting Web UI core helpers.
 *
 * Layout normalization, selection/caret geometry extraction and hit-testing
 * helpers shared by the browser shell and Node tests. Everything here is pure
 * (no DOM, no worker) so the web client can consume the anticipated bridge
 * metadata defensively while remaining inspectable in isolation.
 */
(function (global) {
  "use strict";

  const ZOOM_MIN = 25;
  const ZOOM_MAX = 250;

  function clamp(value, min, max) {
    const n = Number(value);
    if (!Number.isFinite(n)) return min;
    return Math.max(min, Math.min(max, n));
  }

  function clampZoomPct(pct) {
    return Math.round(clamp(pct, ZOOM_MIN, ZOOM_MAX));
  }

  function firstNumber(values) {
    for (const value of values) {
      if (typeof value === "number" && Number.isFinite(value)) return value;
      if (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value))) {
        return Number(value);
      }
    }
    return null;
  }

  function firstString(values) {
    for (const value of values) {
      if (typeof value === "string" && value) return value;
    }
    return "";
  }

  function two(v) {
    if (v && typeof v === "object") return v;
    return {};
  }

  function formatCount(value, singular, plural) {
    const n = Math.max(0, Math.round(Number(value) || 0));
    return `${n} ${n === 1 ? singular : plural || singular}`;
  }

  function extractCssColor(doc, name, fallback) {
    try {
      if (!doc || !global.getComputedStyle) return fallback;
      const value = global.getComputedStyle(doc.documentElement).getPropertyValue(name);
      return value && value.trim() ? value.trim() : fallback;
    } catch (_err) {
      return fallback;
    }
  }

  function blockTextParts(block) {
    const parts = [];
    for (const line of (block && block.lines) || []) {
      for (const frag of line.fragments || []) {
        if (typeof frag.text === "string" && frag.text) parts.push(frag.text);
      }
    }
    return parts;
  }

  function rawRange(holder, textLength) {
    if (!holder || typeof holder !== "object") return null;
    let start = firstNumber([
      holder.source_start,
      holder.sourceStart,
      holder.start_offset,
      holder.startOffset,
      holder.doc_start,
      holder.docStart,
      holder.text_start,
      holder.textStart,
      holder.offset_start,
      holder.offsetStart,
      holder.start,
      holder.begin,
      holder.source && holder.source.start,
      holder.source && holder.source.start_offset,
      holder.range && holder.range[0],
      holder.offsets && holder.offsets[0],
    ]);
    let end = firstNumber([
      holder.source_end,
      holder.sourceEnd,
      holder.end_offset,
      holder.endOffset,
      holder.doc_end,
      holder.docEnd,
      holder.text_end,
      holder.textEnd,
      holder.offset_end,
      holder.offsetEnd,
      holder.end,
      holder.source && holder.source.end,
      holder.source && holder.source.end_offset,
      holder.range && holder.range[1],
      holder.offsets && holder.offsets[1],
    ]);
    if (start == null) {
      const single = firstNumber([holder.source_offset, holder.sourceOffset, holder.offset, holder.position]);
      if (single != null) start = single;
    }
    if (start == null && end == null) return null;
    if (start == null) start = Math.max(0, end - (textLength || 0));
    if (end == null) end = start + (textLength || 0);
    if (end < start) {
      const tmp = start;
      start = end;
      end = tmp;
    }
    return { start, end };
  }

  function lineHeightOf(line) {
    if (!line) return 0;
    const explicit = firstNumber([line.height]);
    if (explicit != null && explicit > 0) return explicit;
    const ascent = firstNumber([line.ascent]) || 0;
    const descent = firstNumber([line.descent]) || 0;
    return Math.max(1, ascent + descent);
  }

  function collectFragments(layout, options) {
    const pages = (layout && Array.isArray(layout.pages) ? layout.pages : []) || [];
    const requireOffsets = Boolean(options && options.requireOffsets);
    const out = [];
    const seq = { value: 0 };
    const seenBlocks = new Set();

    function pushParagraph(block, pageIndex, originX, originY) {
      if (!block || typeof block !== "object") return;
      const bx = (Number(originX) || 0) + (Number(block.x) || 0);
      const by = (Number(originY) || 0) + (Number(block.y) || 0);
      const blockId = String(block.block_id || block.blockId || block.id || "");
      const blockRange = rawRange(block, 0);
      let lineRunning = blockRange ? blockRange.start : null;
      for (let li = 0; li < (block.lines || []).length; li += 1) {
        const line = block.lines[li] || {};
        const lineRange = rawRange(line, 0);
        const lineTop = by + (Number(line.y) || 0);
        const height = lineHeightOf(line);
        let run = lineRange ? lineRange.start : lineRunning;
        for (let fi = 0; fi < (line.fragments || []).length; fi += 1) {
          const frag = line.fragments[fi] || {};
          const text = typeof frag.text === "string" ? frag.text : "";
          let range = rawRange(frag, text.length);
          if (!range && run != null) range = { start: run, end: run + text.length };
          const fx = (Number(originX) || 0) + (Number(block.x) || 0) + (Number(frag.x) || 0);
          const width = Number(frag.width) || 0;
          if (range) {
            const rec = {
              pageIndex,
              blockId,
              lineIndex: li,
              fragmentIndex: fi,
              text,
              start: range.start,
              end: range.end,
              x: fx,
              y: lineTop,
              width,
              height,
              lineHeight: height,
              baseline: lineTop + (Number(line.ascent) || height * 0.8),
              blockX: bx,
              blockY: by,
              line,
              frag,
              block,
            };
            if (requireOffsets ? range.end >= range.start : true) out.push(rec);
          } else if (!requireOffsets) {
            out.push({
              pageIndex,
              blockId,
              lineIndex: li,
              fragmentIndex: fi,
              text,
              start: null,
              end: null,
              x: fx,
              y: lineTop,
              width,
              height,
              lineHeight: height,
              baseline: lineTop + (Number(line.ascent) || height * 0.8),
              blockX: bx,
              blockY: by,
              line,
              frag,
              block,
            });
          }
          if (run != null) run += text.length;
        }
        if (lineRange && run != null) run = Math.max(run, lineRange.end);
        if (lineRunning != null && run != null) lineRunning = Math.max(lineRunning, run);
      }
    }

    function walkBlocks(blocks, pageIndex, originX, originY) {
      for (const block of blocks || []) {
        if (!block || typeof block !== "object") continue;
        const kind = block.kind || "";
        if (kind === "table") {
          for (const row of block.rows || []) {
            for (const cell of row.cells || []) {
              walkBlocks(cell.blocks || [], pageIndex, 0, 0);
            }
          }
        } else if (kind === "shape") {
          if (block.text) {
            const sx = (Number(originX) || 0) + (Number(block.x) || 0) + (Number(block.text.offset_x) || 0);
            const sy = (Number(originY) || 0) + (Number(block.y) || 0) + (Number(block.text.offset_y) || 0);
            for (const child of block.text.blocks || []) {
              if (child && (child.kind === "paragraph" || !child.kind)) {
                pushParagraph(child, pageIndex, sx, sy);
              } else {
                walkBlocks([child], pageIndex, sx, sy);
              }
            }
          }
        } else if (kind === "paragraph" || Array.isArray(block.lines)) {
          pushParagraph(block, pageIndex, originX, originY);
        }
      }
    }

    pages.forEach((page, pageIndex) => {
      for (const sectionName of ["header", "blocks", "footer"]) {
        const blocks = sectionName === "blocks" ? page.blocks : page[sectionName];
        if (Array.isArray(blocks)) walkBlocks(blocks, pageIndex, 0, 0);
      }
    });
    void seq;
    void seenBlocks;
    return out;
  }

  function resolvePageIndex(rect, pageCount, convention) {
    if (!rect || typeof rect !== "object") return 0;
    const count = Math.max(1, Number(pageCount) || 1);
    const indexKeys = [rect.page_index, rect.pageIndex, rect.pageIdx];
    for (const value of indexKeys) {
      if (typeof value === "number" && Number.isFinite(value)) {
        return Math.max(0, Math.min(count - 1, Math.round(value)));
      }
    }
    const numberKeys = [rect.page_number, rect.pageNumber, rect.pageNo, rect.page_no];
    for (const value of numberKeys) {
      if (typeof value === "number" && Number.isFinite(value)) {
        return Math.max(0, Math.min(count - 1, Math.round(value) - 1));
      }
    }
    const pageVal = firstNumber([rect.page, rect.pageNum]);
    if (pageVal != null) {
      if (convention === "zero") {
        return Math.max(0, Math.min(count - 1, Math.round(pageVal)));
      }
      return Math.max(0, Math.min(count - 1, Math.round(pageVal) - 1));
    }
    return 0;
  }

  function normalizeRect(rect, pageCount, convention) {
    if (!rect) return null;
    if (Array.isArray(rect) && rect.length >= 4) {
      return {
        pageIndex: 0,
        x: Number(rect[0]) || 0,
        y: Number(rect[1]) || 0,
        width: Number(rect[2]) || 0,
        height: Number(rect[3]) || 0,
      };
    }
    if (typeof rect !== "object") return null;
    const x = firstNumber([rect.x, rect.left, rect.x0, rect.origin_x]);
    const y = firstNumber([rect.y, rect.top, rect.y0, rect.origin_y]);
    const width = firstNumber([rect.width, rect.w, rect.x1 != null && x != null ? Number(rect.x1) - x : null]);
    const height = firstNumber([rect.height, rect.h, rect.y1 != null && y != null ? Number(rect.y1) - y : null]);
    if (x == null && y == null && width == null && height == null) return null;
    return {
      pageIndex: resolvePageIndex(rect, pageCount, convention),
      x: x == null ? 0 : x,
      y: y == null ? 0 : y,
      width: Math.max(0, width == null ? 0 : width),
      height: Math.max(0, height == null ? 0 : height),
      raw: rect,
    };
  }

  function detectPageConvention(rawRects, pageCount) {
    const count = Math.max(1, Number(pageCount) || 1);
    let sawZero = false;
    let sawAbove = false;
    for (const rect of rawRects) {
      if (!rect || typeof rect !== "object") continue;
      if (rect.page_index != null || rect.pageIndex != null || rect.page_number != null || rect.pageNumber != null)
        continue;
      const p = firstNumber([rect.page, rect.pageNum]);
      if (p == null) continue;
      if (p === 0) sawZero = true;
      if (p >= count) sawAbove = true;
    }
    if (sawZero) return "zero";
    if (sawAbove) return "one";
    return "one";
  }

  function rawRectsFromSelection(layout) {
    const out = [];
    if (!layout || typeof layout !== "object") return out;
    const sel = layout.selection;
    if (sel && typeof sel === "object") {
      if (Array.isArray(sel.rects)) out.push(...sel.rects);
      else if (Array.isArray(sel.selection_rects)) out.push(...sel.selection_rects);
      else if (Array.isArray(sel.highlights)) out.push(...sel.highlights);
    }
    if (Array.isArray(layout.selection_rects)) out.push(...layout.selection_rects);
    else if (Array.isArray(layout.selectionRects)) out.push(...layout.selectionRects);
    if (Array.isArray(sel)) out.push(...sel);
    if (layout.overlay && Array.isArray(layout.overlay.selection)) out.push(...layout.overlay.selection);
    return out;
  }

  function extractCaret(layout) {
    if (!layout || typeof layout !== "object") return null;
    const pages = Array.isArray(layout.pages) ? layout.pages : [];
    const candidates = [];
    if (layout.caret) candidates.push(layout.caret);
    if (layout.caret_rect) candidates.push(layout.caret_rect);
    if (layout.caretRect) candidates.push(layout.caretRect);
    if (layout.selection && typeof layout.selection === "object" && !Array.isArray(layout.selection)) {
      if (layout.selection.caret) candidates.push(layout.selection.caret);
      if (layout.selection.caret_rect) candidates.push(layout.selection.caret_rect);
    }
    if (layout.state && typeof layout.state === "object" && layout.state.caret) candidates.push(layout.state.caret);
    const raw = candidates.find((c) => c && typeof c === "object");
    if (!raw) return null;
    let convention = "one";
    if (raw.page_index == null && raw.pageIndex == null && raw.page_number == null && raw.pageNumber == null) {
      const p = firstNumber([raw.page]);
      if (p === 0) convention = "zero";
    }
    const rect = normalizeRect(raw, pages.length || 1, convention);
    if (!rect) return null;
    if (!(rect.height > 0)) rect.height = 18;
    if (!(rect.width > 0)) rect.width = 1.5;
    return rect;
  }

  function extractSelectionRaw(layout) {
    return rawRectsFromSelection(layout);
  }

  function selectionOffsetRange(layout) {
    if (!layout || typeof layout !== "object") return null;
    const sel =
      layout.selection && typeof layout.selection === "object" && !Array.isArray(layout.selection)
        ? layout.selection
        : {};
    // Only accept document/global numeric offsets here. Bridge positions such
    // as {block_id, offset} carry block-local offsets and are handled through
    // explicit layout.rects / layout.caret.
    const pick = (value) => {
      if (typeof value === "number" && Number.isFinite(value)) return value;
      if (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value))) return Number(value);
      if (value && typeof value === "object") {
        return firstNumber([value.global, value.global_offset, value.source_offset, value.doc_offset]);
      }
      return null;
    };
    let anchor = pick(sel.anchor);
    let focus = pick(sel.focus);
    if (anchor == null) anchor = pick(sel.start != null ? sel.start : sel.from);
    if (focus == null) focus = pick(sel.end != null ? sel.end : sel.to);
    if (anchor == null) anchor = pick(layout.selection_anchor != null ? layout.selection_anchor : layout.anchor);
    if (focus == null) focus = pick(layout.selection_focus != null ? layout.selection_focus : layout.focus);
    if (anchor == null || focus == null) return null;
    if (anchor === focus) return null;
    return { start: Math.min(anchor, focus), end: Math.max(anchor, focus), anchor, focus };
  }

  function rectsFromOffsets(fragments, range) {
    const rects = [];
    if (!range || !Array.isArray(fragments)) return rects;
    for (const frag of fragments) {
      if (frag.start == null || frag.end == null || frag.end <= frag.start) continue;
      if (frag.end <= range.start || frag.start >= range.end) continue;
      const len = Math.max(1, frag.end - frag.start);
      const textLen = frag.text ? frag.text.length : len;
      const s = Math.max(range.start, frag.start) - frag.start;
      const e = Math.min(range.end, frag.end) - frag.start;
      const fs = Math.min(1, Math.max(0, s / len));
      const fe = Math.min(1, Math.max(0, e / len));
      const x = frag.x + frag.width * fs;
      const width = Math.max(1, frag.width * (fe - fs));
      if (frag.text && textLen > 0 && width <= 0) continue;
      rects.push({
        pageIndex: frag.pageIndex,
        x,
        y: frag.y,
        width,
        height: Math.max(frag.height || frag.lineHeight || 14, 1),
      });
    }
    return rects;
  }

  function caretFromOffsets(fragments, focus) {
    if (focus == null || !Array.isArray(fragments)) return null;
    let best = null;
    for (const frag of fragments) {
      if (frag.start == null || frag.end == null) continue;
      const inside = focus >= frag.start && focus <= frag.end;
      if (!inside) continue;
      const len = Math.max(1, frag.end - frag.start);
      const frac = Math.min(1, Math.max(0, (focus - frag.start) / len));
      best = {
        pageIndex: frag.pageIndex,
        x: frag.x + frag.width * frac,
        y: frag.y,
        width: 1.5,
        height: Math.max(frag.height || frag.lineHeight || 16, 1),
      };
      break;
    }
    if (best) return best;
    for (const frag of fragments) {
      if (frag.start == null || frag.end == null) continue;
      if (focus >= frag.start && focus <= frag.end) {
        return {
          pageIndex: frag.pageIndex,
          x: frag.x + (focus === frag.end ? frag.width : 0),
          y: frag.y,
          width: 1.5,
          height: Math.max(frag.height || frag.lineHeight || 16, 1),
        };
      }
    }
    // Nearest fragment fallback.
    let nearest = null;
    let bestDist = Infinity;
    for (const frag of fragments) {
      if (frag.start == null || frag.end == null) continue;
      const dist = Math.min(Math.abs(focus - frag.start), Math.abs(focus - frag.end));
      if (dist < bestDist) {
        bestDist = dist;
        nearest = frag;
      }
    }
    if (!nearest) return null;
    return {
      pageIndex: nearest.pageIndex,
      x: nearest.x + (focus >= nearest.end ? nearest.width : 0),
      y: nearest.y,
      width: 1.5,
      height: Math.max(nearest.height || nearest.lineHeight || 16, 1),
    };
  }

  function normalizeFind(layout, pageCount, fragments) {
    const raw = layout && layout.find && typeof layout.find === "object" ? layout.find : {};
    const query = String(raw.query != null ? raw.query : raw.search || "");
    const items = Array.isArray(raw.items)
      ? raw.items
      : Array.isArray(raw.matches) && raw.matches.length && typeof raw.matches[0] === "object"
        ? raw.matches
        : [];
    let count = 0;
    if (typeof raw.matches === "number" && Number.isFinite(raw.matches)) count = Math.max(0, raw.matches);
    else if (Array.isArray(raw.matches)) count = raw.matches.length;
    else if (typeof raw.count === "number") count = Math.max(0, raw.count);
    else if (typeof raw.match_count === "number") count = Math.max(0, raw.match_count);
    else if (items.length) count = items.length;
    if (items.length && count === 0) count = items.length;

    const rawRects = [];
    for (const key of ["rects", "match_rects", "matchRects", "highlights"]) {
      if (Array.isArray(raw[key])) {
        for (const item of raw[key]) {
          if (item && typeof item === "object" && (item.rect || item.x != null || item.y != null)) {
            rawRects.push(item.rect && typeof item.rect === "object" ? item.rect : item);
          }
        }
        if (rawRects.length) break;
      }
    }
    if (!rawRects.length && items.length) {
      for (const item of items) {
        if (!item || typeof item !== "object") continue;
        if (Array.isArray(item.rects)) {
          for (const rect of item.rects) {
            if (rect && typeof rect === "object") rawRects.push(rect);
          }
        } else if (Array.isArray(item.rect)) {
          rawRects.push(...item.rect);
        }
      }
    }
    const convention = detectPageConvention(rawRects, pageCount);
    let rects = rawRects.map((rect) => normalizeRect(rect, pageCount, convention)).filter(Boolean);
    if (!rects.length && query && fragments && fragments.length) {
      const lowerQ = query.toLowerCase();
      for (const frag of fragments) {
        if (frag.start == null || !frag.text) continue;
        const lower = frag.text.toLowerCase();
        let from = 0;
        while (from <= lower.length) {
          const idx = lower.indexOf(lowerQ, from);
          if (idx < 0) break;
          const len = Math.max(1, frag.end - frag.start);
          const lenChars = Math.max(1, frag.text.length);
          const fs = idx / lenChars;
          const fe = Math.min(1, (idx + Math.max(1, lowerQ.length)) / lenChars);
          rects.push({
            pageIndex: frag.pageIndex,
            x: frag.x + frag.width * fs,
            y: frag.y,
            width: Math.max(1, frag.width * (fe - fs)),
            height: Math.max(frag.height || frag.lineHeight || 14, 1),
          });
          from = idx + Math.max(1, lowerQ.length);
          if (count === 0) count += 1;
        }
      }
      if (rects.length && count === 0) count = rects.length;
    }
    let current = firstNumber([
      raw.active_index,
      raw.activeIndex,
      raw.current,
      raw.current_index,
      raw.currentIndex,
      raw.index,
    ]);
    if (current == null && raw.active && typeof raw.active === "object") {
      current = firstNumber([raw.active.index]);
    }
    if (current != null) current = Math.round(current);
    if (current != null && current < 0) current = -1;
    if (current == null && count > 0) current = 0;
    let currentRects = [];
    const activeItem =
      raw.active && typeof raw.active === "object" && Array.isArray(raw.active.rects)
        ? raw.active
        : current != null && current >= 0 && items[current] && Array.isArray(items[current].rects)
          ? items[current]
          : null;
    if (activeItem) {
      currentRects = activeItem.rects.map((rect) => normalizeRect(rect, pageCount, "zero")).filter(Boolean);
    } else {
      for (const key of ["current_rect", "active_rect"]) {
        if (raw[key]) {
          const rect = normalizeRect(raw[key], pageCount, "one");
          if (rect) currentRects.push(rect);
        }
      }
      if (!currentRects.length && current != null && current >= 0 && rects[current]) {
        currentRects.push(rects[current]);
      }
    }
    const itemRects = items.map((item) => {
      if (!item || !Array.isArray(item.rects)) return [];
      return item.rects.map((rect) => normalizeRect(rect, pageCount, "zero")).filter(Boolean);
    });
    if (!rects.length && itemRects.some((list) => list.length)) {
      for (const list of itemRects) {
        if (list.length) rects.push(list[0]);
      }
    }
    return {
      query,
      count,
      current: count > 0 && current != null && current >= 0 ? current : -1,
      rects,
      currentRects,
      currentRect: currentRects[0] || null,
    };
  }

  function extractDocument(layout) {
    if (!layout || typeof layout !== "object") return {};
    const meta = layout.metadata && typeof layout.metadata === "object" ? layout.metadata : {};
    const doc = layout.document && typeof layout.document === "object" ? layout.document : {};
    const out = {};
    const title = firstString([
      doc.title,
      meta.title,
      doc.name,
      layout.title,
      layout.name,
      doc.filename,
      meta.filename,
      layout.filename,
    ]);
    if (title) out.title = title;
    const filename = firstString([doc.filename, meta.filename, doc.filename_or_path, doc.file_name, layout.filename]);
    if (filename) out.filename = filename;
    const dirty = [doc.dirty, meta.dirty, doc.modified, layout.dirty, layout.modified].find(
      (v) => typeof v === "boolean",
    );
    if (typeof dirty === "boolean") out.dirty = dirty;
    const saved = [doc.saved, layout.saved].find((v) => typeof v === "boolean");
    if (typeof saved === "boolean") out.saved = saved;
    const canUndo = [
      doc.can_undo,
      doc.canUndo,
      meta.can_undo,
      meta.canUndo,
      layout.can_undo,
      layout.canUndo,
      doc.undo_available,
    ].find((v) => typeof v === "boolean");
    if (typeof canUndo === "boolean") out.canUndo = canUndo;
    const canRedo = [
      doc.can_redo,
      doc.canRedo,
      meta.can_redo,
      meta.canRedo,
      layout.can_redo,
      layout.canRedo,
      doc.redo_available,
    ].find((v) => typeof v === "boolean");
    if (typeof canRedo === "boolean") out.canRedo = canRedo;
    if (Array.isArray(meta.warnings)) out.warnings = meta.warnings;
    if (Array.isArray(layout.warnings)) out.warnings = layout.warnings;
    return out;
  }

  function extractCapabilities(layout) {
    if (!layout || typeof layout !== "object") return {};
    const meta = layout.metadata && typeof layout.metadata === "object" ? layout.metadata : {};
    const raw =
      meta.capabilities && typeof meta.capabilities === "object"
        ? meta.capabilities
        : layout.capabilities && typeof layout.capabilities === "object"
          ? layout.capabilities
          : {};
    const out = {};
    if (raw.pdf && typeof raw.pdf === "object") out.pdf = raw.pdf;
    const actions = Array.isArray(raw.actions) ? raw.actions : Array.isArray(layout.actions) ? layout.actions : null;
    if (actions) out.actions = actions.filter((a) => typeof a === "string");
    const formatsCandidates = [raw.formats, raw.exports, raw.export_formats, layout.formats];
    const formats = formatsCandidates.find((value) => Array.isArray(value)) || null;
    if (formats) out.formats = formats.filter((f) => typeof f === "string");
    if (Array.isArray(raw.open_formats)) out.openFormats = raw.open_formats.filter((f) => typeof f === "string");
    if (Array.isArray(raw.templates)) out.templates = raw.templates;
    else if (Array.isArray(layout.templates)) out.templates = layout.templates;
    if (raw.engine) out.engine = raw.engine;
    return out;
  }

  function normalizeLayout(layout) {
    const raw = layout && typeof layout === "object" ? layout : {};
    const pages = Array.isArray(raw.pages) ? raw.pages : [];
    const fragments = collectFragments(raw);
    const pageCount = pages.length;
    const statsRaw = raw.stats && typeof raw.stats === "object" ? raw.stats : {};
    const words = firstNumber([statsRaw.words, statsRaw.word_count, raw.words]) || 0;
    const chars = firstNumber([statsRaw.chars, statsRaw.characters, statsRaw.character_count, raw.chars]) || 0;
    const blocks = firstNumber([statsRaw.blocks, statsRaw.block_count]) || 0;
    const stats = {
      words: Math.max(0, Math.round(words)),
      chars: Math.max(0, Math.round(chars)),
      pages: pageCount || firstNumber([statsRaw.pages, statsRaw.page_count]) || 0,
      blocks: Math.max(0, Math.round(blocks)),
    };

    const rawSelection = extractSelectionRaw(raw);
    const convention = detectPageConvention(rawSelection, pageCount);
    const seenSelectionRects = new Set();
    let selectionRects = [];
    for (const item of rawSelection) {
      const rect = normalizeRect(item, pageCount, convention);
      if (!rect || !(rect.width > 0) || !(rect.height > 0)) continue;
      const key = [
        rect.pageIndex,
        rect.x.toFixed(3),
        rect.y.toFixed(3),
        rect.width.toFixed(3),
        rect.height.toFixed(3),
      ].join(":");
      if (seenSelectionRects.has(key)) continue;
      seenSelectionRects.add(key);
      selectionRects.push(rect);
    }
    const offsetRange = selectionOffsetRange(raw);
    if (!selectionRects.length && offsetRange) {
      const derived = rectsFromOffsets(fragments, offsetRange);
      if (derived.length) selectionRects = derived;
    }

    let caret = extractCaret(raw);
    if (!caret && offsetRange) {
      const focus = offsetRange.focus;
      caret = caretFromOffsets(fragments, focus);
    }

    const find = normalizeFind(raw, pageCount, fragments);
    const documentInfo = extractDocument(raw);
    const capabilities = extractCapabilities(raw);

    return {
      raw,
      pages,
      pageCount,
      stats,
      document: documentInfo,
      capabilities,
      find,
      caret,
      selectionRects,
      selectionRange: offsetRange,
      fragments,
    };
  }

  function collectLayoutText(layout) {
    if (!layout || typeof layout !== "object") return "";
    if (typeof layout.text === "string") return layout.text;
    if (layout.document && typeof layout.document.text === "string") return layout.document.text;
    const lines = [];
    const seenParagraphs = new Set();
    const pages = Array.isArray(layout.pages) ? layout.pages : [];

    function pushParagraph(block) {
      const id = block && block.block_id;
      if (id && seenParagraphs.has(id)) return;
      if (id) seenParagraphs.add(id);
      const text = blockTextParts(block).join("");
      if (text.length || (block && block.lines && block.lines.length)) lines.push(text);
    }

    function walk(blocks) {
      for (const block of blocks || []) {
        if (!block || typeof block !== "object") continue;
        const kind = block.kind || "";
        if (kind === "table") {
          for (const row of block.rows || []) {
            for (const cell of row.cells || []) walk(cell.blocks || []);
          }
        } else if (kind === "shape") {
          if (block.text) walk(block.text.blocks || []);
        } else if (kind === "paragraph" || Array.isArray(block.lines)) {
          pushParagraph(block);
        }
      }
    }

    for (const page of pages) walk(page.blocks || []);
    return lines.join("\n");
  }

  function selectedTextFromLayout(layout, normalized) {
    const state = normalized || normalizeLayout(layout);
    const raw = layout || {};
    const sel = raw.selection && typeof raw.selection === "object" ? raw.selection : {};
    for (const candidate of [sel.text, raw.selection_text, raw.selected_text]) {
      if (typeof candidate === "string" && candidate.length) return candidate;
    }
    const range = state.selectionRange;
    if (!range) return "";
    const full = collectLayoutText(raw);
    if (!full) return "";
    const start = Math.max(0, Math.min(full.length, range.start));
    const end = Math.max(start, Math.min(full.length, range.end));
    return full.slice(start, end);
  }

  function hitTestLayout(layout, pageIndex, x, y) {
    const state = layout && layout._normalized ? layout : normalizeLayout(layout);
    const fragments = state.fragments || [];
    let best = null;
    let bestScore = Infinity;
    for (const frag of fragments) {
      if (frag.pageIndex !== pageIndex) continue;
      const dx = x < frag.x ? frag.x - x : x > frag.x + frag.width ? x - (frag.x + frag.width) : 0;
      const dy = y < frag.y ? frag.y - y : y > frag.y + frag.height ? y - (frag.y + frag.height) : 0;
      const score = dy * 1000 + dx;
      if (score < bestScore) {
        bestScore = score;
        best = frag;
      }
    }
    if (!best) return null;
    const textLen = best.text ? best.text.length : 0;
    const frac = best.width > 0 ? Math.min(1, Math.max(0, (x - best.x) / best.width)) : 0;
    const localOffset = Math.round(frac * textLen);
    let offset = null;
    if (best.start != null) offset = best.start + localOffset;
    return {
      fragment: best,
      pageIndex,
      blockId: best.blockId,
      offset,
      localOffset,
      x: best.x,
      y: best.y,
      width: best.width,
      height: best.height,
    };
  }

  function mergePendingEdit(queue, task) {
    if (!Array.isArray(queue) || !task || task.kind !== "edit") return false;
    const last = queue[queue.length - 1];
    if (!last || last.kind !== "edit") return false;
    if (last.action === "insert_text" && task.action === "insert_text") {
      last.value = String(last.value == null ? "" : last.value) + String(task.value == null ? "" : task.value);
      if (task.options && task.options.dirty) last.dirty = true;
      return true;
    }
    if (last.action === "set_caret_pointer" && task.action === "set_caret_pointer") {
      const a = last.value || {};
      const b = task.value || {};
      if (Boolean(a.extend) === Boolean(b.extend) && Boolean(a.collapse) === Boolean(b.collapse)) {
        last.value = task.value;
        last.options = task.options;
        return true;
      }
    }
    return false;
  }

  function isStaleLayoutResponse(response, activeRequestId, lastAppliedRequestId) {
    if (!response || typeof response !== "object") return true;
    const id = response.requestId;
    if (id == null) return false;
    if (typeof id !== "number" || !Number.isFinite(id)) return true;
    if (typeof lastAppliedRequestId === "number" && id < lastAppliedRequestId) return true;
    if (activeRequestId != null && id !== activeRequestId) return true;
    return false;
  }

  function caretGlideVisual(from, to, elapsed, duration) {
    const dur = Math.max(1, Number(duration) || 1);
    const t = Math.max(0, Math.min(1, Number(elapsed) / dur));
    const eased = 1 - Math.pow(1 - t, 3);
    const done = t >= 1;
    const lerp = (a, b) => {
      const va = Number(a) || 0;
      const vb = Number(b) || 0;
      return done ? vb : va + (vb - va) * eased;
    };
    return {
      done,
      pageIndex: to.pageIndex,
      x: lerp(from.x, to.x),
      y: lerp(from.y, to.y),
      height: Math.max(1, lerp(from.height, to.height)),
      width: Math.max(1, Number(to.width) || 1.5),
      zoom: to.zoom,
    };
  }

  function docxSnapshotName(name) {
    const base = String(name || "recovered").replace(/^.*[\\/]/, "");
    const stem = base.replace(/\.[^./]+$/, "") || "recovered";
    return `${stem}.docx`;
  }

  function deriveSelectionRectsJS(layout) {
    return normalizeLayout(layout).selectionRects;
  }

  const api = {
    ZOOM_MIN,
    ZOOM_MAX,
    clamp,
    clampZoomPct,
    formatCount,
    extractCssColor,
    collectFragments,
    normalizeRect,
    extractCaret,
    extractSelectionRects: deriveSelectionRectsJS,
    selectionOffsetRange,
    rectsFromOffsets,
    caretFromOffsets,
    mergePendingEdit,
    isStaleLayoutResponse,
    caretGlideVisual,
    docxSnapshotName,
    normalizeFind,
    extractDocument,
    extractCapabilities,
    normalizeLayout,
    collectLayoutText,
    selectedTextFromLayout,
    hitTestLayout,
  };

  global.SolidWritingCore = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);

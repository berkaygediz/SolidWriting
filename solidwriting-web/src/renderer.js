/* SolidWriting Web Canvas2D renderer.
 *
 * Draws the positioned geometry produced by SolidWriting's Python layout engine:
 * wrapped line boxes, positioned styled fragments, tables, images, vector shapes,
 * and typeset math boxes. It intentionally performs no text re-layout of its own,
 * so line wrapping and alignment come from the same engine as the desktop app.
 */
(function (global) {
  "use strict";

  const DEFAULT_COLOR = "#202124";
  const IMAGE_PLACEHOLDER_FILL = "#eef2f7";
  const IMAGE_PLACEHOLDER_STROKE = "#94a3b8";
  const SEARCH_HIGHLIGHT = "rgba(250, 204, 21, 0.45)";
  const SEARCH_HIGHLIGHT_ACTIVE = "rgba(250, 204, 21, 0.72)";
  const DEFAULT_SELECTION_COLOR = "rgba(43, 87, 154, 0.26)";
  const DEFAULT_CARET_COLOR = "#1a1a2e";

  function clamp(value, lo, hi) {
    return Math.max(lo, Math.min(hi, value));
  }

  function num(value, fallback) {
    const n = value == null || value === "" ? NaN : Number(value);
    return Number.isFinite(n) ? n : fallback;
  }

  function firstNum(values) {
    for (const value of values) {
      if (typeof value === "number" && Number.isFinite(value)) return value;
      if (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value))) {
        return Number(value);
      }
    }
    return null;
  }

  function cssFamily(font) {
    const raw = String(font || "").trim();
    if (!raw) return "Georgia, serif";
    if (raw.includes(",")) return raw;
    const lower = raw.toLowerCase();
    if (/(courier|consolas|mono|menlo)/.test(lower)) {
      return `"${raw}", "Courier New", monospace`;
    }
    if (/(arial|helvetica|sans|arimo|carlito|segoe|system-ui)/.test(lower)) {
      return `"${raw}", Arial, sans-serif`;
    }
    return `"${raw}", Georgia, serif`;
  }

  function fontString(style, sizePx) {
    const italic = style && style.italic ? "italic " : "";
    const weight = style && style.bold ? "700" : "400";
    const size = Math.max(1, num(sizePx, 15));
    return `${italic}${weight} ${size}px ${cssFamily(style && style.font)}`;
  }

  function createCanvas(doc, cssW, cssH, dpr) {
    const canvas = doc.createElement("canvas");
    canvas.className = "page";
    canvas.style.width = `${cssW}px`;
    canvas.style.height = `${cssH}px`;
    canvas.width = Math.max(1, Math.round(cssW * dpr));
    canvas.height = Math.max(1, Math.round(cssH * dpr));
    return canvas;
  }

  function collectImageUrls(layout) {
    const urls = new Map();
    const images = (layout && layout.images) || {};
    for (const key of Object.keys(images)) {
      if (images[key]) urls.set(key, images[key]);
    }
    function add(key, url) {
      if (typeof key === "string" && key && typeof url === "string" && url && !urls.has(key)) {
        urls.set(key, url);
      }
    }
    function walkBlocks(blocks) {
      for (const block of blocks || []) {
        if (!block || typeof block !== "object") continue;
        if (block.kind === "image") add(block.src, block.data_url);
        else if (block.kind === "shape") {
          add(block.fill_image_src, block.fill_image_url);
          for (const child of block.children || []) {
            const shape = child && child.shape;
            if (shape) {
              add(shape.fill_image_src, shape.fill_image_url);
              walkShape(shape);
            }
          }
          if (block.text) walkBlocks(block.text.blocks || []);
        } else if (block.kind === "table") {
          for (const row of block.rows || []) {
            for (const cell of row.cells || []) walkBlocks(cell.blocks || []);
          }
        } else if (Array.isArray(block.lines)) {
          for (const line of block.lines) {
            for (const frag of line.fragments || []) {
              if (frag.inline_image) add(frag.inline_image.src, frag.inline_image.data_url);
            }
          }
        }
      }
    }
    function walkShape(shape) {
      if (!shape || typeof shape !== "object") return;
      add(shape.fill_image_src, shape.fill_image_url);
      for (const child of shape.children || []) walkShape(child && child.shape);
      if (shape.text) walkBlocks(shape.text.blocks || []);
    }
    for (const pg of (layout && layout.pages) || []) {
      for (const key of ["header", "blocks", "footer"]) {
        if (Array.isArray(pg[key])) walkBlocks(pg[key]);
      }
    }
    return urls;
  }

  function loadImageMap(layout, options = {}) {
    const urls = collectImageUrls(layout);
    const loader = options.imageLoader;
    const ImageCtor =
      options.ImageCtor || (typeof global.Image === "function" ? global.Image : null);
    const jobs = [];
    for (const [src, url] of urls.entries()) {
      if (typeof loader === "function") {
        jobs.push(
          Promise.resolve(loader(src, url))
            .then((img) => [src, img || null])
            .catch(() => [src, null])
        );
        continue;
      }
      if (!ImageCtor) continue;
      jobs.push(
        new Promise((resolve) => {
          const img = new ImageCtor();
          let settled = false;
          const done = (value) => {
            if (!settled) {
              settled = true;
              resolve([src, value]);
            }
          };
          img.onload = () => done(img);
          img.onerror = () => done(null);
          img.src = url;
          if (img.complete && (img.naturalWidth || img.width)) done(img);
        })
      );
    }
    return Promise.all(jobs).then((entries) => new Map(entries.filter(([, img]) => img)));
  }

  function strokePlaceholder(ctx, x, y, w, h, label) {
    ctx.save();
    ctx.fillStyle = IMAGE_PLACEHOLDER_FILL;
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = IMAGE_PLACEHOLDER_STROKE;
    ctx.lineWidth = 1;
    if (typeof ctx.setLineDash === "function") ctx.setLineDash([4, 3]);
    ctx.strokeRect(x + 0.5, y + 0.5, Math.max(1, w - 1), Math.max(1, h - 1));
    if (typeof ctx.setLineDash === "function") ctx.setLineDash([]);
    if (label && w > 30 && h > 18) {
      ctx.fillStyle = "#475569";
      ctx.font = "11px Arial, sans-serif";
      ctx.textBaseline = "top";
      ctx.textAlign = "left";
      ctx.fillText(label, x + 5, y + 5, Math.max(10, w - 10));
    }
    ctx.restore();
  }

  function drawImageBox(ctx, block, images) {
    const x = num(block.x, 0);
    const y = num(block.y, 0);
    const w = Math.max(1, num(block.width, 1));
    const h = Math.max(1, num(block.height, 1));
    const img = images.get(block.src) || (block.data_url ? images.get(block.data_url) : null);
    const clip = block.clip;
    const rotation = num(block.rotation, 0);
    ctx.save();
    if (clip) {
      ctx.beginPath();
      ctx.rect(clip.x, clip.y, clip.width, clip.height);
      ctx.clip();
    }
    if (rotation) {
      const cx = x + w / 2;
      const cy = y + h / 2;
      ctx.translate(cx, cy);
      ctx.rotate((rotation * Math.PI) / 180);
      ctx.translate(-cx, -cy);
    }
    if (img) {
      const naturalW = num(img.naturalWidth, 0) || num(img.width, 0) || w;
      const naturalH = num(img.naturalHeight, 0) || num(img.height, 0) || h;
      const crop = block.crop;
      try {
        if (crop) {
          const l = clamp(num(crop.left, 0), 0, 0.99);
          const t = clamp(num(crop.top, 0), 0, 0.99);
          const r = clamp(num(crop.right, 0), 0, 0.99 - l);
          const b = clamp(num(crop.bottom, 0), 0, 0.99 - t);
          const sx = l * naturalW;
          const sy = t * naturalH;
          const sw = Math.max(1, (1 - l - r) * naturalW);
          const sh = Math.max(1, (1 - t - b) * naturalH);
          ctx.drawImage(img, sx, sy, sw, sh, x, y, w, h);
        } else {
          ctx.drawImage(img, x, y, w, h);
        }
      } catch (_err) {
        strokePlaceholder(ctx, x, y, w, h, block.src || "Image unavailable");
      }
    } else {
      strokePlaceholder(ctx, x, y, w, h, block.src || "Image unavailable");
    }
    ctx.restore();
  }

  function traceShapePath(ctx, preset, x, y, w, h) {
    const poly = (pts) => {
      ctx.moveTo(pts[0][0], pts[0][1]);
      for (let i = 1; i < pts.length; i += 1) ctx.lineTo(pts[i][0], pts[i][1]);
      ctx.closePath();
    };
    ctx.beginPath();
    if (preset === "ellipse") {
      ctx.ellipse(x + w / 2, y + h / 2, w / 2, h / 2, 0, 0, Math.PI * 2);
      return;
    }
    if (preset === "line") {
      ctx.moveTo(x, y);
      ctx.lineTo(x + w, y + h);
      return;
    }
    if (preset === "roundRect") {
      const r = Math.min(w, h) * 0.18;
      if (typeof ctx.roundRect === "function") {
        ctx.roundRect(x, y, w, h, r);
        return;
      }
      poly([
        [x + r, y],
        [x + w - r, y],
        [x + w, y + r],
        [x + w, y + h - r],
        [x + w - r, y + h],
        [x + r, y + h],
        [x, y + h - r],
        [x, y + r],
      ]);
      return;
    }
    if (preset === "triangle") {
      poly([
        [x + w / 2, y],
        [x + w, y + h],
        [x, y + h],
      ]);
      return;
    }
    if (preset === "diamond") {
      poly([
        [x + w / 2, y],
        [x + w, y + h / 2],
        [x + w / 2, y + h],
        [x, y + h / 2],
      ]);
      return;
    }
    if (preset === "rightArrow") {
      const head = Math.min(0.4 * w, w);
      const t = y + h * 0.25;
      const b = y + h * 0.75;
      poly([
        [x, t],
        [x + w - head, t],
        [x + w - head, y],
        [x + w, y + h / 2],
        [x + w - head, y + h],
        [x + w - head, b],
        [x, b],
      ]);
      return;
    }
    if (preset === "leftArrow") {
      const head = Math.min(0.4 * w, w);
      const t = y + h * 0.25;
      const b = y + h * 0.75;
      poly([
        [x + w, t],
        [x + head, t],
        [x + head, y],
        [x, y + h / 2],
        [x + head, y + h],
        [x + head, b],
        [x + w, b],
      ]);
      return;
    }
    if (preset === "pentagon") {
      poly([
        [x + w / 2, y],
        [x + w * 0.82, y + h * 0.38],
        [x + w * 0.68, y + h],
        [x + w * 0.32, y + h],
        [x + w * 0.18, y + h * 0.38],
      ]);
      return;
    }
    if (preset === "hexagon") {
      poly([
        [x + w * 0.25, y],
        [x + w * 0.75, y],
        [x + w, y + h / 2],
        [x + w * 0.75, y + h],
        [x + w * 0.25, y + h],
        [x, y + h / 2],
      ]);
      return;
    }
    if (preset === "star5") {
      const cx = x + w / 2;
      const cy = y + h / 2;
      const pts = [];
      for (let i = 0; i < 10; i += 1) {
        const ang = -Math.PI / 2 + (i * Math.PI) / 5;
        const rx = (i % 2 === 0 ? 0.5 : 0.38) * w;
        const ry = (i % 2 === 0 ? 0.5 : 0.38) * h;
        pts.push([cx + rx * Math.cos(ang), cy + ry * Math.sin(ang)]);
      }
      poly(pts);
      return;
    }
    if (preset === "parallelogram") {
      poly([
        [x + w * 0.25, y],
        [x + w, y],
        [x + w * 0.75, y + h],
        [x, y + h],
      ]);
      return;
    }
    if (preset === "trapezoid") {
      poly([
        [x + w * 0.25, y],
        [x + w * 0.75, y],
        [x + w, y + h],
        [x, y + h],
      ]);
      return;
    }
    if (preset === "upArrow") {
      const head = Math.min(0.4 * h, h);
      const lx = x + w * 0.25;
      const rx = x + w * 0.75;
      poly([
        [lx, y + h],
        [lx, y + head],
        [x, y + head],
        [x + w / 2, y],
        [x + w, y + head],
        [rx, y + head],
        [rx, y + h],
      ]);
      return;
    }
    if (preset === "downArrow") {
      const head = Math.min(0.4 * h, h);
      const lx = x + w * 0.25;
      const rx = x + w * 0.75;
      poly([
        [lx, y],
        [lx, y + h - head],
        [x, y + h - head],
        [x + w / 2, y + h],
        [x + w, y + h - head],
        [rx, y + h - head],
        [rx, y],
      ]);
      return;
    }
    ctx.rect(x, y, w, h);
  }

  function traceCustomPath(ctx, segments, x, y, w, h) {
    ctx.beginPath();
    for (const seg of segments || []) {
      if (seg.type === "moveTo") ctx.moveTo(x + seg.x * w, y + seg.y * h);
      else if (seg.type === "lineTo") ctx.lineTo(x + seg.x * w, y + seg.y * h);
      else if (seg.type === "cubicBezierTo") {
        ctx.bezierCurveTo(
          x + seg.x1 * w,
          y + seg.y1 * h,
          x + seg.x2 * w,
          y + seg.y2 * h,
          x + seg.x * w,
          y + seg.y * h
        );
      } else ctx.closePath();
    }
  }

  function paintValue(value, fallback) {
    if (typeof value === "string" && value) return value;
    if (value && typeof value === "object") {
      if (typeof value.color === "string" && value.color) return value.color;
      if (Array.isArray(value.stops) && value.stops.length) {
        const first = value.stops[0];
        if (typeof first === "string") return first;
        if (first && typeof first.color === "string") return first.color;
      }
    }
    return fallback;
  }

  function drawShape(ctx, shape, x, y, images) {
    const w = Math.max(1, num(shape.width, 1));
    const h = Math.max(1, num(shape.height, 1));
    ctx.save();
    if (num(shape.rotation, 0)) {
      const cx = x + w / 2;
      const cy = y + h / 2;
      ctx.translate(cx, cy);
      ctx.rotate((shape.rotation * Math.PI) / 180);
      ctx.translate(-cx, -cy);
    }
    const trace = () => {
      if (shape.custom && shape.custom.length > 0) {
        traceCustomPath(ctx, shape.custom, x, y, w, h);
      } else {
        traceShapePath(ctx, shape.preset || "rect", x, y, w, h);
      }
    };
    const hasInterior = !(shape.custom && shape.custom.length > 0) ? shape.preset !== "line" : true;
    const fillImg =
      (shape.fill_image_src && images.get(shape.fill_image_src)) ||
      (shape.fill_image_url && images.get(shape.fill_image_url));
    if (fillImg && hasInterior) {
      ctx.save();
      trace();
      ctx.clip();
      if (shape.fill_image_stretch) {
        ctx.drawImage(fillImg, x, y, w, h);
      } else {
        const iw = num(fillImg.naturalWidth, 0) || num(fillImg.width, 0) || w;
        const ih = num(fillImg.naturalHeight, 0) || num(fillImg.height, 0) || h;
        const scale = Math.min(w / Math.max(1, iw), h / Math.max(1, ih));
        const dw = iw * scale;
        const dh = ih * scale;
        ctx.drawImage(fillImg, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh);
      }
      ctx.restore();
    } else if (shape.fill && hasInterior) {
      trace();
      ctx.fillStyle = paintValue(shape.fill, "transparent");
      ctx.fill();
    }
    if (shape.stroke) {
      trace();
      ctx.strokeStyle = paintValue(shape.stroke.color, "#334155");
      ctx.lineWidth = Math.max(0.5, num(shape.stroke.width, 1));
      if (typeof ctx.setLineDash === "function") {
        ctx.setLineDash(Array.isArray(shape.stroke.dash) ? shape.stroke.dash : []);
      }
      ctx.stroke();
      if (typeof ctx.setLineDash === "function") ctx.setLineDash([]);
    }
    if (shape.children && shape.children.length > 0) {
      for (const child of shape.children) {
        drawShape(ctx, child.shape, x + num(child.x, 0), y + num(child.y, 0), images);
      }
    }
    if (shape.text) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(x, y, w, h);
      ctx.clip();
      ctx.translate(x + num(shape.text.offset_x, 0), y + num(shape.text.offset_y, 0));
      drawBlocks(ctx, shape.text.blocks || [], images, { findQuery: "" });
      ctx.restore();
    }
    ctx.restore();
  }

  function drawMathBox(ctx, box, originX, baselineY, colorOverride) {
    if (!box) return;
    const color = colorOverride || box.color || DEFAULT_COLOR;
    ctx.save();
    ctx.textBaseline = "alphabetic";
    ctx.textAlign = "left";
    ctx.fillStyle = color;
    for (const rule of box.rules || []) {
      ctx.fillRect(originX + rule.x, baselineY + rule.y, rule.w, rule.h);
    }
    for (const glyph of box.glyphs || []) {
      const italic = glyph.italic ? "italic " : "";
      const weight = glyph.bold ? "700" : "400";
      const size = Math.max(1, num(glyph.size, 16));
      ctx.font = `${italic}${weight} ${size}px "STIX Two Math", "Cambria Math", Georgia, serif`;
      const scaleX = num(glyph.scaleX != null ? glyph.scaleX : glyph.scale_x, 1);
      if (Math.abs(scaleX - 1) > 1e-6) {
        ctx.save();
        ctx.translate(originX + glyph.x, baselineY + glyph.y);
        ctx.scale(scaleX, 1);
        ctx.fillText(glyph.text, 0, 0);
        ctx.restore();
      } else {
        ctx.fillText(glyph.text, originX + glyph.x, baselineY + glyph.y);
      }
    }
    ctx.restore();
  }

  function drawLeaders(ctx, block, line, baselineY) {
    for (const leader of line.leaders || []) {
      ctx.save();
      ctx.strokeStyle = leader.color || DEFAULT_COLOR;
      const width = Math.max(1, num(leader.font_size, 12) * 0.07);
      ctx.lineWidth = width;
      if (typeof ctx.setLineDash === "function") {
        if (leader.kind === "dot" || leader.kind === "dots" || leader.kind === "middleDot") {
          ctx.setLineDash([1, 3]);
        } else if (leader.kind === "dash" || leader.kind === "dashes") {
          ctx.setLineDash([6, 4]);
        } else if (leader.kind === "underscore" || leader.kind === "none" || !leader.kind) {
          ctx.setLineDash([]);
        } else {
          ctx.setLineDash([1, 3]);
        }
      }
      ctx.beginPath();
      ctx.moveTo(block.x + num(leader.x1, 0), baselineY);
      ctx.lineTo(block.x + num(leader.x2, 0), baselineY);
      ctx.stroke();
      ctx.restore();
    }
  }

  function displayText(text, style) {
    if (!text) return text;
    if (style && style.caps) return String(text).toUpperCase();
    if (style && style.small_caps) {
      return String(text).replace(/[a-z]/g, (ch) => ch.toUpperCase());
    }
    return text;
  }

  function drawFragmentText(ctx, text, x, y, width, style, findQuery, rtl, lineTop, lineHeight) {
    if (!text) return;
    const size = Math.max(1, num(style.size, 15));
    const color = style.color || DEFAULT_COLOR;
    const vShift = num(style.v_shift, 0);
    const baselineY = y + vShift;
    const scale = num(style.width_scale, 1);
    const top = lineTop != null ? lineTop : baselineY - size * 0.95;
    const height = lineHeight != null ? lineHeight : size * 1.35;
    if (style.highlight) {
      ctx.fillStyle = paintValue(style.highlight, style.highlight);
      ctx.fillRect(x, top, width, height);
    }
    ctx.save();
    const letterSpacing = num(style.letter_spacing, 0);
    if (letterSpacing && "letterSpacing" in ctx) {
      ctx.letterSpacing = `${letterSpacing}px`;
    }
    ctx.font = fontString(style, size);
    ctx.textBaseline = "alphabetic";
    ctx.fillStyle = color;

    const query = String(findQuery || "").toLowerCase();
    if (query && width > 0) {
      const lower = text.toLowerCase();
      let from = 0;
      while (from <= lower.length) {
        const idx = lower.indexOf(query, from);
        if (idx === -1) break;
        const before = ctx.measureText(text.slice(0, idx)).width;
        const matchW = ctx.measureText(text.slice(idx, idx + query.length)).width;
        ctx.fillStyle = SEARCH_HIGHLIGHT;
        ctx.fillRect(x + before, top, Math.max(1, matchW), height);
        ctx.fillStyle = color;
        from = idx + Math.max(1, query.length);
      }
    }

    const targetW = width > 0 ? width : undefined;
    if (scale !== 1) {
      ctx.save();
      ctx.translate(x, 0);
      ctx.scale(scale, 1);
      ctx.translate(-x, 0);
    }
    const drawnText = displayText(text, style);
    const spacing = num(style.word_spacing, 0);
    if (rtl) {
      ctx.direction = "rtl";
      ctx.textAlign = "right";
      ctx.fillText(drawnText, x + width, baselineY, targetW);
      ctx.direction = "ltr";
      ctx.textAlign = "left";
    } else if (spacing > 0.01) {
      const parts = drawnText.split(/(\s+)/);
      let pen = x;
      const spaceW = ctx.measureText(" ").width;
      for (const part of parts) {
        if (!part) continue;
        if (/^\s+$/.test(part)) {
          pen += spaceW * part.length + spacing * part.length;
        } else {
          const w = ctx.measureText(part).width;
          ctx.fillText(part, pen, baselineY);
          pen += w;
        }
      }
    } else {
      ctx.textAlign = "left";
      ctx.fillText(drawnText, x, baselineY, targetW);
    }
    if (scale !== 1) ctx.restore();
    if (letterSpacing && "letterSpacing" in ctx) {
      ctx.letterSpacing = "0px";
    }

    const thickness = Math.max(1, num(style.underline_thickness, size / 14));
    if (style.underline) {
      const uColor = style.underline_color || color;
      const uY = baselineY + 1.5 + Math.max(0, num(style.underline_offset, 0));
      ctx.fillStyle = uColor;
      if (style.underline_style === "double") {
        ctx.fillRect(x, uY, width, thickness);
        ctx.fillRect(x, uY + thickness + 1, width, thickness);
      } else if (style.underline_style === "wave") {
        ctx.save();
        ctx.strokeStyle = uColor;
        ctx.lineWidth = thickness;
        ctx.beginPath();
        for (let px = 0; px <= width; px += 2) {
          const py = uY + Math.sin(px / 3) * 1.2;
          if (px === 0) ctx.moveTo(x + px, py);
          else ctx.lineTo(x + px, py);
        }
        ctx.stroke();
        ctx.restore();
      } else if (style.underline_style && style.underline_style !== "single") {
        ctx.save();
        ctx.strokeStyle = uColor;
        ctx.lineWidth = thickness;
        if (typeof ctx.setLineDash === "function") {
          let dash;
          if (style.underline_style === "dotted") {
            dash = [thickness, thickness * 1.5];
          } else {
            dash = [thickness * 3, thickness * 2];
          }
          ctx.setLineDash(dash);
        }
        ctx.beginPath();
        ctx.moveTo(x, uY + thickness / 2);
        ctx.lineTo(x + width, uY + thickness / 2);
        ctx.stroke();
        ctx.restore();
      } else {
        ctx.fillRect(x, uY, width, thickness);
      }
    }
    const strikeThickness = Math.max(1, num(style.strike_thickness, size / 15));
    if (style.strike) {
      ctx.fillStyle = color;
      const sY = baselineY - 0.28 * size;
      ctx.fillRect(x, sY, width, strikeThickness);
      if (style.double_strike) {
        const gap = Math.max(1.5, size / 11);
        ctx.fillRect(x, sY - gap / 2, width, strikeThickness);
        ctx.fillRect(x, sY + gap / 2, width, strikeThickness);
      }
    }
    ctx.restore();
  }

  function strokeEdge(ctx, edge, x1, y1, x2, y2, fallbackColor) {
    if (!edge) return;
    const color = edge.color || fallbackColor || "#cbd5e1";
    const width = Math.max(0.5, num(edge.width, 1));
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    if (typeof ctx.setLineDash === "function") {
      if (edge.style === "dotted") ctx.setLineDash([1, 2]);
      else if (edge.style === "dashed") ctx.setLineDash([4, 3]);
      else ctx.setLineDash([]);
    }
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
    if (edge.style === "double") {
      const horizontal = Math.abs(y1 - y2) < 0.01;
      const vertical = Math.abs(x1 - x2) < 0.01;
      const off = width + 1;
      ctx.beginPath();
      ctx.moveTo(x1 + (vertical ? off : 0), y1 + (horizontal ? off : 0));
      ctx.lineTo(x2 + (vertical ? off : 0), y2 + (horizontal ? off : 0));
      ctx.stroke();
    }
    ctx.restore();
  }

  function drawCellBorders(ctx, cell) {
    const b = cell.borders;
    const x1 = cell.x;
    const y1 = cell.y;
    const x2 = cell.x + cell.width;
    const y2 = cell.y + cell.height;
    if (!b) {
      ctx.save();
      ctx.strokeStyle = "#cbd5e1";
      ctx.lineWidth = 1;
      ctx.strokeRect(x1, y1, cell.width, cell.height);
      ctx.restore();
      return;
    }
    strokeEdge(ctx, b.top, x1, y1, x2, y1);
    strokeEdge(ctx, b.bottom, x1, y2, x2, y2);
    strokeEdge(ctx, b.left, x1, y1, x1, y2);
    strokeEdge(ctx, b.right, x2, y1, x2, y2);
  }

  function drawTable(ctx, block, images, state) {
    const cells = [];
    for (const row of block.rows || []) {
      for (const cell of row.cells || []) cells.push(cell);
    }
    for (const cell of cells) {
      if (cell.shading) {
        ctx.fillStyle = paintValue(cell.shading, cell.shading);
        ctx.fillRect(cell.x, cell.y, cell.width, cell.height);
      }
    }
    for (const cell of cells) {
      const clip = cell.content_clip;
      ctx.save();
      if (clip) {
        ctx.beginPath();
        ctx.rect(clip.x, clip.y, clip.width, clip.height);
        ctx.clip();
      } else {
        ctx.beginPath();
        ctx.rect(cell.x, cell.y, cell.width, cell.height);
        ctx.clip();
      }
      if (cell.rotation) {
        const originX = num(cell.rotation.origin_x, cell.x);
        const originY = num(cell.rotation.origin_y, cell.y);
        ctx.translate(originX, originY);
        ctx.rotate(num(cell.rotation.angle, 0));
        ctx.translate(-originX, -originY);
      }
      drawBlocks(ctx, cell.blocks || [], images, state);
      ctx.restore();
    }
    for (const cell of cells) drawCellBorders(ctx, cell);
  }

  function drawDecor(ctx, block) {
    const decor = block.decor;
    if (!decor) return;
    if (decor.shading) {
      ctx.fillStyle = paintValue(decor.shading, decor.shading);
      ctx.fillRect(decor.x, decor.y, decor.width, decor.height);
    }
    const b = decor.borders;
    if (!b) return;
    const x1 = decor.x;
    const y1 = decor.y;
    const x2 = decor.x + decor.width;
    const y2 = decor.y + decor.height;
    strokeEdge(ctx, b.top, x1, y1, x2, y1);
    strokeEdge(ctx, b.bottom, x1, y2, x2, y2);
    strokeEdge(ctx, b.left, x1, y1, x1, y2);
    strokeEdge(ctx, b.right, x2, y1, x2, y2);
  }

  function drawParagraph(ctx, block, images, state) {
    drawDecor(ctx, block);
    const lines = block.lines || [];
    if (block.marker && lines.length > 0) {
      const marker = block.marker;
      const first = lines[0];
      const baseline = block.y + first.y + first.ascent;
      const style = marker.style || {};
      ctx.save();
      ctx.font = fontString(style, num(style.size, 15));
      ctx.fillStyle = style.color || DEFAULT_COLOR;
      ctx.textBaseline = "alphabetic";
      ctx.textAlign = "left";
      ctx.fillText(marker.text, marker.x, baseline + num(style.v_shift, 0));
      ctx.restore();
    }
    for (const line of lines) {
      const lineTop = block.y + line.y;
      const baseline = lineTop + num(line.ascent, num(line.height, 16) * 0.8);
      const lineHeight = Math.max(1, num(line.height, num(line.ascent, 12) + num(line.descent, 4)));
      drawLeaders(ctx, block, line, baseline);
      for (const frag of line.fragments || []) {
        const x = block.x + num(frag.x, 0);
        const width = num(frag.width, 0);
        const style = frag.style || {};
        if (frag.inline_image) {
          const inline = frag.inline_image;
          drawImageBox(
            ctx,
            {
              x,
              y: baseline - num(inline.height, 0),
              width: num(inline.width, 0),
              height: num(inline.height, 0),
              src: inline.src,
              data_url: inline.data_url,
              crop: inline.crop,
              rotation: inline.rotation,
            },
            images
          );
          continue;
        }
        if (frag.equation) {
          drawMathBox(ctx, frag.equation, x, baseline, style.color || DEFAULT_COLOR);
          continue;
        }
        const fragStyle = Object.assign({}, style, {
          word_spacing: frag.word_spacing != null ? frag.word_spacing : style.word_spacing,
        });
        drawFragmentText(
          ctx,
          String(frag.text || ""),
          x,
          baseline,
          width,
          fragStyle,
          state.findQuery,
          Boolean(frag.rtl),
          lineTop,
          lineHeight
        );
      }
    }
  }

  function blockRank(block) {
    if (block.behind) return 0;
    if (block.front) return 2;
    return 1;
  }

  function drawBlocks(ctx, blocks, images, state) {
    const ordered = (blocks || [])
      .map((block, index) => ({ block, index }))
      .sort((a, b) => {
        const rankDiff = blockRank(a.block) - blockRank(b.block);
        if (rankDiff !== 0) return rankDiff;
        const zA = num(a.block.z, 0);
        const zB = num(b.block.z, 0);
        if (zA !== zB) return zA - zB;
        return a.index - b.index;
      })
      .map((entry) => entry.block);
    for (const block of ordered) {
      if (!block || typeof block !== "object") continue;
      if (block.kind === "image") drawImageBox(ctx, block, images);
      else if (block.kind === "shape") {
        drawShape(ctx, block, num(block.x, 0), num(block.y, 0), images);
      } else if (block.kind === "equation") {
        drawMathBox(
          ctx,
          block.box,
          num(block.x, 0),
          num(block.y, 0) + num(block.baseline, block.box ? block.box.ascent : 0)
        );
      } else if (block.kind === "table") {
        drawTable(ctx, block, images, state);
      } else if (block.kind === "custom") {
        strokePlaceholder(
          ctx,
          num(block.x, 0),
          num(block.y, 0),
          num(block.width, 40),
          num(block.height, 24),
          `Embedded block: ${block.custom_type || "custom"}`
        );
      } else if (block.kind === "paragraph" || Array.isArray(block.lines)) {
        drawParagraph(ctx, block, images, state);
      } else if (block.kind) {
        strokePlaceholder(
          ctx,
          num(block.x, 0),
          num(block.y, 0),
          num(block.width, 80),
          num(block.height, 24),
          `Unsupported block: ${block.kind}`
        );
      } else {
        drawParagraph(ctx, block, images, state);
      }
    }
  }

  function resolvePageIndex(rect, pageCount) {
    if (!rect || typeof rect !== "object") return 0;
    const count = Math.max(1, pageCount);
    const idx = firstNum([rect.pageIndex, rect.page_index]);
    if (idx != null) return Math.max(0, Math.min(count - 1, Math.round(idx)));
    const numPage = firstNum([rect.pageNumber, rect.page_number]);
    if (numPage != null) return Math.max(0, Math.min(count - 1, Math.round(numPage) - 1));
    const p = firstNum([rect.page]);
    if (p != null) return Math.max(0, Math.min(count - 1, Math.round(p) - 1));
    return 0;
  }

  function normalizeRectList(list, pageCount) {
    const out = [];
    for (const rect of list || []) {
      if (!rect || typeof rect !== "object") continue;
      const width = firstNum([rect.width, rect.w]);
      const height = firstNum([rect.height, rect.h]);
      const x = firstNum([rect.x, rect.left]);
      const y = firstNum([rect.y, rect.top]);
      if (x == null || y == null || width == null || height == null) continue;
      out.push({
        pageIndex: resolvePageIndex(rect, pageCount),
        x,
        y,
        width: Math.max(0, width),
        height: Math.max(0, height),
      });
    }
    return out;
  }

  function layoutSelectionRects(layout, pageCount) {
    const out = [];
    if (!layout || typeof layout !== "object") return out;
    const sel = layout.selection;
    if (sel && typeof sel === "object" && !Array.isArray(sel)) {
      if (Array.isArray(sel.rects)) out.push(...sel.rects);
      else if (Array.isArray(sel.selection_rects)) out.push(...sel.selection_rects);
    }
    if (Array.isArray(layout.selection_rects)) out.push(...layout.selection_rects);
    else if (Array.isArray(layout.selectionRects)) out.push(...layout.selectionRects);
    if (Array.isArray(sel)) out.push(...sel);
    return normalizeRectList(out, pageCount);
  }

  function layoutCaret(layout, pageCount) {
    if (!layout || typeof layout !== "object") return [];
    const candidates = [
      layout.caret,
      layout.caret_rect,
      layout.caretRect,
      layout.selection && typeof layout.selection === "object" ? layout.selection.caret : null,
    ];
    const raw = candidates.find((c) => c && typeof c === "object" && !Array.isArray(c));
    if (!raw) return [];
    const normalizedCaret = Object.assign({}, raw, {
      width: raw.width == null ? 1.5 : raw.width,
      height: raw.height == null ? 18 : raw.height,
    });
    const out = normalizeRectList([normalizedCaret], pageCount);
    return out;
  }

  function layoutFindRects(layout, pageCount) {
    const out = [];
    if (!layout || typeof layout !== "object" || !layout.find) return out;
    const find = layout.find;
    const activeIndex = firstNum([
      find.active_index,
      find.activeIndex,
      find.current_index,
      find.currentIndex,
      find.current,
      find.index,
    ]);
    if (find.active && typeof find.active === "object" && Array.isArray(find.active.rects)) {
      out.push(...normalizeRectList(find.active.rects, pageCount));
    }
    if (!out.length && Array.isArray(find.items)) {
      const item =
        activeIndex != null && activeIndex >= 0
          ? find.items[activeIndex]
          : find.items.find((entry) => entry && entry.active);
      if (item && Array.isArray(item.rects)) {
        out.push(...normalizeRectList(item.rects, pageCount));
      }
    }
    if (!out.length) {
      for (const key of ["current_rect", "active_rect"]) {
        if (find[key] && typeof find[key] === "object") {
          out.push(...normalizeRectList([find[key]], pageCount));
        }
      }
    }
    if (!out.length && Array.isArray(find.rects)) {
      if (activeIndex != null && activeIndex >= 0 && find.rects[activeIndex]) {
        out.push(...normalizeRectList([find.rects[activeIndex]], pageCount));
      }
    }
    return out;
  }

  function drawSelectionRects(ctx, rects, color) {
    if (!Array.isArray(rects) || rects.length === 0) return;
    ctx.save();
    ctx.fillStyle = color || DEFAULT_SELECTION_COLOR;
    for (const rect of rects) {
      if (!rect) continue;
      ctx.fillRect(rect.x, rect.y, rect.width, rect.height);
    }
    ctx.restore();
  }

  function drawCaret(ctx, caret, color, width) {
    if (!caret) return;
    ctx.save();
    ctx.fillStyle = color || DEFAULT_CARET_COLOR;
    const w = Math.max(1, num(width, num(caret.width, 1.5)));
    ctx.fillRect(caret.x, caret.y, w, Math.max(1, num(caret.height, 18)));
    ctx.restore();
  }

  function renderLayoutToContainer(container, layout, options = {}) {
    const zoom = clamp(num(options.zoom, 1.0), 0.4, 3.0);
    const findQuery = String((layout && layout.find && layout.find.query) || "").toLowerCase();
    const win = options.window || (typeof global.window === "object" ? global.window : null);
    const doc =
      options.document ||
      (container && container.ownerDocument) ||
      (typeof global.document === "object" ? global.document : null);
    if (!doc || !container) {
      return Promise.reject(new Error("renderLayoutToContainer requires a DOM container"));
    }
    const dpr = Math.max(1, num(options.dpr, win && win.devicePixelRatio ? win.devicePixelRatio : 1));
    const token = (container.__swRenderToken || 0) + 1;
    container.__swRenderToken = token;

    return loadImageMap(layout, options).then((images) => {
      if (container.__swRenderToken !== token) return { pages: 0, stale: true };
      container.innerHTML = "";
      const pages = (layout && layout.pages) || [];
      const showOverlays = options.overlays !== false;
      const selectionRects = showOverlays
        ? options.selectionRects && options.selectionRects.length
          ? normalizeRectList(options.selectionRects, pages.length || 1)
          : layoutSelectionRects(layout, pages.length || 1)
        : [];
      const carets = showOverlays
        ? options.caret
          ? normalizeRectList([options.caret], pages.length || 1)
          : layoutCaret(layout, pages.length || 1)
        : [];
      const activeFindRects = showOverlays
        ? options.findActiveRects && options.findActiveRects.length
          ? normalizeRectList(options.findActiveRects, pages.length || 1)
          : layoutFindRects(layout, pages.length || 1)
        : [];
      for (let pageIndex = 0; pageIndex < pages.length; pageIndex += 1) {
        const pg = pages[pageIndex];
        const cssW = Math.round(num(pg.width, 816) * zoom);
        const cssH = Math.round(num(pg.height, 1056) * zoom);
        const canvas = createCanvas(doc, cssW, cssH, dpr);
        const ctx = canvas.getContext("2d");
        ctx.setTransform(dpr * zoom, 0, 0, dpr * zoom, 0, 0);
        ctx.fillStyle = pg.background || "#ffffff";
        ctx.fillRect(0, 0, num(pg.width, 816), num(pg.height, 1056));
        const state = { findQuery };
        drawBlocks(ctx, pg.header || [], images, state);
        drawBlocks(ctx, pg.blocks || [], images, state);
        drawBlocks(ctx, pg.footer || [], images, state);
        if (showOverlays) {
          const pageSelection = selectionRects.filter((rect) => rect.pageIndex === pageIndex);
          drawSelectionRects(ctx, pageSelection, options.selectionColor);
          const pageFind = activeFindRects.filter((rect) => rect.pageIndex === pageIndex);
          if (pageFind.length) {
            ctx.save();
            ctx.fillStyle = options.findActiveColor || SEARCH_HIGHLIGHT_ACTIVE;
            for (const rect of pageFind) ctx.fillRect(rect.x, rect.y, rect.width, rect.height);
            ctx.restore();
          }
          const pageCarets = carets.filter((rect) => rect.pageIndex === pageIndex);
          for (const caret of pageCarets) drawCaret(ctx, caret, options.caretColor);
        }
        container.appendChild(canvas);
      }
      return { pages: pages.length };
    });
  }

  const api = {
    renderLayoutToContainer,
    loadImageMap,
    collectImageUrls,
    drawBlock: (ctx, block, images, state) =>
      drawBlocks(ctx, [block], images, state || { findQuery: "" }),
    drawBlocks,
    drawMathBox,
    drawShape,
    drawImageBox,
    drawTable,
    drawParagraph,
    drawSelectionRects,
    drawCaret,
    traceShapePath,
    traceCustomPath,
    fontString,
    cssFamily,
    SEARCH_HIGHLIGHT,
    DEFAULT_SELECTION_COLOR,
    DEFAULT_CARET_COLOR,
  };
  global.SolidWritingRenderer = api;
  global.renderLayoutToContainer = renderLayoutToContainer;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this);

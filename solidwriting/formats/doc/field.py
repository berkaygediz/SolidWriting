# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Field (``\\x13``/``\\x14``/``\\x15``) structure: hidden instructions + links."""

from __future__ import annotations

import re
from dataclasses import dataclass

from solidwriting.model.fields import is_builtin_field, parse_field_instruction

__all__ = ["FieldSpans", "parse_fields"]

#: Keyword that opens a hyperlink field; instruction case insensitive
#: (OOXML writes it upper-case, producers vary).
_HYPERLINK = re.compile(r"HYPERLINK\b", re.IGNORECASE)

#: Quoted or bare token - same shape as the model's field tokenizer.
_TOKEN = re.compile(r'"([^"]*)"|(\S+)')

#: Control characters never part of a readable instruction body.
_CONTROLS = "\x01\x02\x03\x04\x05\x07\x08\x13\x14\x15"

#: Field control characters.
_BEGIN = "\x13"
_SEP = "\x14"
_END = "\x15"


@dataclass(frozen=True, slots=True)
class FieldSpans:
    """CP ranges of one parsed story.

    ``hidden`` - ``[start, end)`` spans the emitter must drop entirely (instruction zones +
    control marks); spans may overlap (nesting), which is harmless for the flag-fill consumer.
    ``tokens`` - ``(start, end, token_str)`` live header/footer field replacements
    (``{page}`` / ``{pages}``) when ``field_tokens=True``.
    """

    hidden: tuple[tuple[int, int], ...]
    links: tuple[tuple[int, int, str], ...]
    custom: tuple[tuple[int, str], ...]
    tokens: tuple[tuple[int, int, str], ...] = ()


def _clean_instruction(raw: str) -> str:
    """Readable instruction body: control marks -> space, collapse runs."""
    return " ".join(
        "".join(" " if ch in _CONTROLS else ch for ch in raw).split()
    )


def _splice(text: str, a: int, b: int, cuts: list[tuple[int, int]]) -> str:
    """``text[a:b]`` with (possibly nested) cut ranges removed."""
    out: list[str] = []
    cur = a
    for start, end in sorted(cuts):
        if start > cur:
            out.append(text[cur:start])
        cur = max(cur, end)
    if cur < b:
        out.append(text[cur:b])
    return "".join(out)


def _hyperlink_target(instr: str) -> str | None:
    """Target of a ``HYPERLINK`` instruction: URL, or ``#anchor`` for ``\\l``.

    Switches each consume their argument (``\\o`` screentip, ``\\t`` frame,
    ``\\s`` cache, ``\\l`` anchor); the first remaining token is the target
    (``HYPERLINK "url"`` or a bare URL). A switch glued to its argument
    (``\\l"anchor"``) is split too. ``\\l`` wins outright - docx parity:
    ``link_anchor`` becomes ``#anchor``.
    """
    match = _HYPERLINK.search(instr)
    if match is None:
        return None
    # findall yields "" (not None) for the non-participating group, so a
    # bare token arrives as ("", tok).
    values = [(q or b or "") for q, b in _TOKEN.findall(instr[match.end() :])]
    i = 0
    while i < len(values):
        value = values[i]
        if len(value) >= 2 and value[0] == "\\" and value[1].isalpha():
            switch = value[1].lower()
            glued = value[2:].strip('"')
            if glued:
                arg, step = glued, 1
            elif i + 1 < len(values):
                arg, step = values[i + 1], 2
            else:
                arg, step = None, 1
            i += step
            if switch == "l" and arg:
                return f"#{arg}"
            continue
        if value:
            return value
        i += 1
    return None


def parse_fields(text: str, ccp_text: int, *, field_tokens: bool = False) -> FieldSpans:
    """Walk the main story's field characters into hidden/link spans.

    ``ccp_text`` caps the walk at the main story (the buffer may be longer
    when a caller passes the whole piece decode). When ``field_tokens`` is
    True (header/footer bands), ``PAGE`` and ``NUMPAGES`` fields record live
    ``{page}`` / ``{pages}`` replacements instead of keeping frozen cached text.
    """
    limit = min(len(text), max(ccp_text, 0))
    # Each frame: [begin_cp, separator_cp] (-1 = no separator yet).
    stack: list[list[int]] = []
    # Popped frames: (begin, separator | -1, end) - lets an enclosing frame
    # splice out nested RESULT zones when it builds its instruction.
    completed: list[tuple[int, int, int]] = []
    hidden: list[tuple[int, int]] = []
    links: list[tuple[int, int, str]] = []
    custom: list[tuple[int, str]] = []
    tokens: list[tuple[int, int, str]] = []

    for cp in range(limit):
        ch = text[cp]
        if ch == _BEGIN:
            stack.append([cp, -1])
        elif ch == _SEP:
            if stack:
                stack[-1][1] = cp
            # stray separator -> left for sanitize
        elif ch == _END:
            if not stack:
                continue  # stray end mark -> left for sanitize
            was_top = not stack[:-1]  # this frame sits at the stack bottom
            begin, sep = stack.pop()
            if sep < 0:
                # No result: the instruction (and every mark) is invisible.
                hidden.append((begin, cp + 1))
                raw_a, raw_b = begin + 1, cp
            else:
                hidden.append((begin, sep + 1))  # \x13 .. \x14
                hidden.append((cp, cp + 1))  # \x15
                raw_a, raw_b = begin + 1, sep
            # Docx parity: the instruction is instrText-only, so splice out
            # every DESCENDANT's result zone (stack discipline: a completed
            # frame that began after this one can only be a descendant).
            cuts = [
                (c_sep, min(c_end + 1, raw_b))
                for c_begin, c_sep, c_end in completed
                if c_begin > begin and raw_a <= c_sep < raw_b
            ]
            instruction = _clean_instruction(_splice(text, raw_a, raw_b, cuts))
            completed.append((begin, sep, cp))
            if sep >= 0 and instruction:
                fname = parse_field_instruction(instruction).name
                if fname == "HYPERLINK":
                    url = _hyperlink_target(instruction)
                    if url is not None:
                        links.append((sep + 1, cp, url))
                elif field_tokens and fname in ("PAGE", "NUMPAGES"):
                    tok = "{page}" if fname == "PAGE" else "{pages}"
                    tokens.append((sep + 1, cp, tok))
            elif field_tokens and sep < 0 and instruction:
                fname = parse_field_instruction(instruction).name
                if fname in ("PAGE", "NUMPAGES"):
                    tok = "{page}" if fname == "PAGE" else "{pages}"
                    tokens.append((begin, cp + 1, tok))
            # Top-level non-built-ins become Document.fields entries
            # (docx decide_custom_field parity; nested frames are part of
            # the enclosing instruction, never separate definitions).
            if was_top and instruction:
                name = parse_field_instruction(instruction).name
                if name and not is_builtin_field(name):
                    custom.append((begin, instruction))

    # Truncated document: open frames hide whatever remains.
    for begin, _sep in stack:
        hidden.append((begin, limit))

    hidden.sort()
    links.sort()
    custom.sort()
    tokens.sort()
    return FieldSpans(
        hidden=tuple(hidden), links=tuple(links), custom=tuple(custom), tokens=tuple(tokens)
    )

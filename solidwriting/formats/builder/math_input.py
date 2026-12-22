# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""
Turn an author-friendly LaTeX or MathML string into the model's
``MathEquation`` AST. Both converters are the same ones the editor uses
(``unified_libs.math.mathml.latex`` /
``unified_libs.math.mathml.parse``), so a builder equation is
identical to one typed in the visual editor - and round-trips to OMML on docx
export.

This module is why the whole builder package lives in ``solidwriting.formats`` rather than
``solidwriting.model``. It imports the shared LaTeX helpers directly, following the
``solidwriting/io/recalc/``). No Qt.
"""

from __future__ import annotations

from dataclasses import replace

from unified_libs.math.math_ast import MathEquation
from unified_libs.math.mathml.latex import latex_to_math
from unified_libs.math.mathml.parse import parse_mathml

__all__ = ["equation_from_latex", "equation_from_mathml"]


def equation_from_latex(latex: str, display: bool) -> MathEquation:
    r"""
    ``display`` picks block (centered, own line) vs inline rendering.
    """
    return MathEquation(root=latex_to_math(latex), display=display)


def equation_from_mathml(mathml: str, display: bool) -> MathEquation:
    """
    The string's own ``display`` attribute is overridden by ``display``.
    """
    return replace(parse_mathml(mathml), display=display)

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Display equation sizes are written on the visible math runs."""

from xml.etree import ElementTree as ET

from test_docx_rt_equation import (
    _first_equation,
    _frac_doc,
    document_xml_of,
    export_bytes,
    imported,
)


def test_display_equation_export_emits_measured_run_size() -> None:
    data = export_bytes(_frac_doc(scale=1.5))
    root = ET.fromstring(document_xml_of(data))
    ns = {
        "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
        "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    }
    runs = root.findall(".//m:oMathPara//m:r", ns)
    assert len(runs) >= 3
    for run in runs:
        size = run.find("w:rPr/w:sz", ns)
        assert size is not None
        assert size.get(f"{{{ns['w']}}}val") == "50"
        assert list(run)[-1].tag == f"{{{ns['m']}}}t"
    equation = _first_equation(imported(data))
    assert equation is not None and equation.scale is not None
    assert abs(equation.scale - 1.5) < 0.02

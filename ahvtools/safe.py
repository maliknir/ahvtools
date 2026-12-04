# SPDX-FileCopyrightText: 2026 Nir (maliknir)
# SPDX-License-Identifier: Apache-2.0

"""Defences against spreadsheet formula injection (CSV/Excel "DDE" injection).

VM names, descriptions, categories etc. are controlled by anyone who can edit
a VM in Prism. A value such as =HYPERLINK("http://evil","click") must never
become a live formula in a report someone opens in Excel.
"""

from __future__ import annotations

from typing import Any

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(v: Any) -> Any:
    """OWASP-style neutralisation for CSV: prefix risky text with an apostrophe."""
    if isinstance(v, str) and v.startswith(FORMULA_PREFIXES):
        return "'" + v
    return v


def defuse_worksheet(ws, min_row: int = 1) -> int:
    """Force every cell openpyxl would write as a formula to be plain text.

    The value is kept exactly as-is; Excel shows it as text and never evaluates it.
    Returns the number of cells neutralised.
    """
    n = 0
    for row in ws.iter_rows(min_row=min_row):
        for c in row:
            if c.data_type == "f":
                c.data_type = "s"
                n += 1
    return n

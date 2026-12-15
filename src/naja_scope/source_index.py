# SPDX-License-Identifier: Apache-2.0
"""Source range value type.

A netlist object's HDL origin is read on demand from its raw SNL source
references wherever a tool needs it. `SrcRange` carries a
`file:start-end` span. Source evidence for an unloaded net is checked on
demand, using the declaration and model ranges as bounds.
"""

from __future__ import annotations

import gzip
import re
from dataclasses import dataclass
from typing import List, Tuple

_GZIP_MAGIC = b"\x1f\x8b"


def read_source_lines(path: str) -> List[str]:
    """Lines of a source file, inflating it when gzip-compressed.

    najaeda (0.8.5+) reads gzip inputs in every format, recognising them by
    content rather than name, so a source reference may point at a `.sv.gz`
    (or any compressed file). Sniff the magic bytes the same way.
    """
    with open(path, "rb") as f:
        compressed = f.read(2) == _GZIP_MAGIC
    opener = gzip.open if compressed else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as f:
        return f.readlines()


@dataclass(frozen=True)
class SrcRange:
    file: str
    line: int
    end_line: int
    column: int = 0
    end_column: int = 0

    def to_ref(self) -> str:
        """Compact `file:start-end` form used in tool responses."""
        if self.end_line and self.end_line != self.line:
            return f"{self.file}:{self.line}-{self.end_line}"
        return f"{self.file}:{self.line}"

    @staticmethod
    def from_loc(loc: Tuple[str, int, int, int, int]) -> "SrcRange":
        # loc is snl.source_loc order: (file, line, end_line, column, end_column)
        return SrcRange(*loc)


def sv_condition_reads(session, name: str, declaration: SrcRange, module: SrcRange) -> dict:
    """Find source-backed simple SV conditions, declining ambiguous names.

    The retained AST binding exposes symbols but no reference visitor. Only
    recognize an unqualified identifier used as the entire if condition, and
    require every other occurrence in the model to be the recorded declaration
    or a plain assignment target. In particular, shadow declarations, macros
    involving the name, and unsupported uses make the evidence insufficient.
    """
    if not re.fullmatch(r"[a-zA-Z_][\w$]*", name, re.ASCII):
        return {}
    path = session.find_source_file(module.file)
    if path is None or not re.search(r"\.s?v(?:h)?(?:\.gz)?$", path):
        return {}
    try:
        lines = read_source_lines(path)
    except (OSError, EOFError):
        return {}
    if not 0 < module.line <= declaration.line <= module.end_line <= len(lines):
        return {}
    body = "".join(lines[module.line - 1:module.end_line])
    # Keep line/column offsets while ignoring comments and string literals.
    body = re.sub(r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"',
                  lambda m: re.sub(r"[^\n]", " ", m[0]), body)
    token = re.compile(r"(?<![\w$])" + re.escape(name) + r"(?![\w$])")
    targets = re.compile(r"\s*(?:assign\s+)?" + re.escape(name) + r"\s*(?:<=|=(?!=))")
    conditions = re.compile(r"(?P<indent>\s*)(?:else\s+)?if\s*\(\s*!?\s*(?P<name>"
                            + re.escape(name) + r")\s*\)")
    reads = {}
    declared = False
    for line_no, line in enumerate(body.splitlines(), module.line):
        matches = list(token.finditer(line))
        if not matches:
            continue
        if len(matches) != 1:
            return {}
        start = matches[0].start()
        if line_no == declaration.line and start + 1 == declaration.column:
            declared = True
            continue
        if targets.match(line):
            continue
        condition = conditions.match(line)
        if not condition or condition.start("name") != start:
            return {}
        reads[line_no] = (condition.end("indent") + 1, lines[line_no - 1].strip()[:200])
    return reads if declared else {}

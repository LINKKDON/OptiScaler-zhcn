#!/usr/bin/env python3
"""Apply Chinese localization to a pristine OptiScaler checkout.

This is the "thin repo" variant of the old in-tree script: the upstream source
tree is NOT part of this repository, it is checked out at build time, so the
target checkout has to be passed explicitly with ``--repo``.

- Applies tools_cn/dict_v10.json to <repo>/OptiScaler/menu/*.cpp
- Embeds the CJK font: adds #include and the merge block to menu_common.cpp
- Idempotent: safe to run multiple times (second run reports 0 keys translated).
- Whole-sentence keys: a key may also be the joined text of adjacent C++
  literals ("ab" for `"a" "b"`), so a sentence upstream wraps over several
  lines is translated as one unit. Those runs are replaced first (the first
  literal gets the translation, the others become ""); every other literal is
  then translated on its own exactly as before.

Usage:
    python tools_cn/localize.py --repo src --tools tools_cn
    python tools_cn/localize.py --check-dict --tools tools_cn
    python tools_cn/localize.py --repo src --tools tools_cn --dry-run
    python tools_cn/localize.py --repo src --tools tools_cn --manifest dist/injected-strings.json

The string-substitution core (decode_c / encode_c / process_line /
FONT_MERGE_BLOCK / apply_font) is kept byte-for-byte identical to the version
that was validated against the upstream menus. apply_dict() only gained the
apply_units() pre-pass: without a whole-sentence key in the dictionary its
output is byte-identical to the validated version.
"""
import difflib
from decimal import Decimal, ROUND_CEILING
import json
import math
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

import argparse


def _force_utf8_stdio() -> None:
    """Make print() safe on hosts whose stdio defaults to a legacy code page.

    Windows runners hand Python a cp1252 stdout, but several diagnostics below
    print dictionary keys and Chinese values. Without this, a *failing* check
    dies with UnicodeEncodeError and hides the real message.
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


_force_utf8_stdio()

REPO = Path(".")
MENU = Path(".")
DICT_PATH = Path("dict_v10.json")
FONT_HEADER = "font/CJK_Compressed.h"

DICT = {}


# Context-scoped overrides for literals that mean different things at different
# call sites. Each tuple is (filename, prefix_regex, suffix_regex, source_literal, target),
# checked on the tokenizer's non-comment code view (prior string contents masked).
# "Light" is the light UI theme in RenderThemeSettings, while in the
# OptiSharpen Texture Strength row it is the weak preset button next to "Strong".
CONTEXT_OVERRIDES = (
    ("menu_common.cpp", re.compile(r'\bImGui::CalcTextSize\s*\(\s*$'), re.compile(r'^\s*[,)]'), "Light", "轻"),
    ("menu_common.cpp", re.compile(r'\bImGui::Button\s*\(\s*$'), re.compile(r'^\s*[,)]'), "Light", "轻"),
)


def decode_c(s: str) -> str:
    out, i, n = [], 0, len(s)
    while i < n:
        c = s[i]
        if c != "\\":
            out.append(c); i += 1; continue
        i += 1
        if i >= n:
            out.append("\\"); break
        e = s[i]; i += 1
        if e in "01234567":
            oct_digits = e
            while len(oct_digits) < 3 and i < n and s[i] in "01234567":
                oct_digits += s[i]
                i += 1
            val = int(oct_digits, 8)
            if val <= 0xFF:
                out.append(chr(val))
            else:
                out.append("\\" + oct_digits)
            continue
        m = {"n": "\n", "r": "\r", "t": "\t", "a": "\a", "b": "\b",
             "f": "\f", "v": "\v"}.get(e)
        if m:
            out.append(m)
        elif e in "\\\"'?":
            out.append(e)
        elif e == "x":
            j = i
            while j < n and s[j] in "0123456789abcdefABCDEF":
                j += 1
            h = s[i:j]
            if h:
                val = int(h, 16)
                if val <= 0xFF:
                    out.append(chr(val))
                else:
                    out.append("\\x" + h)
                i = j
            else:
                out.append("\\x")
        elif e == "u":
            h = s[i:i + 4]
            if len(h) == 4 and all(ch in "0123456789abcdefABCDEF" for ch in h):
                cp = int(h, 16)
                if 0xD800 <= cp <= 0xDFFF:
                    out.append("\\u" + h)
                else:
                    out.append(chr(cp))
                i += 4
            else:
                out.append("\\u")
        elif e == "U":
            h = s[i:i + 8]
            if len(h) == 8 and all(ch in "0123456789abcdefABCDEF" for ch in h):
                cp = int(h, 16)
                if cp <= 0x10FFFF and not (0xD800 <= cp <= 0xDFFF):
                    out.append(chr(cp))
                else:
                    out.append("\\U" + h)
                i += 8
            else:
                out.append("\\U")
        else:
            out.append(e)
    return "".join(out)


def encode_c(s: str) -> str:
    out = []
    n = len(s)
    for idx, ch in enumerate(s):
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\a":
            out.append("\\a")
        elif ch == "\b":
            out.append("\\b")
        elif ch == "\f":
            out.append("\\f")
        elif ch == "\v":
            out.append("\\v")
        elif ch == "\0":
            out.append("\\000" if idx + 1 < n and s[idx + 1] in "01234567" else "\\0")
        else:
            out.append(ch)
    return "".join(out)


_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")
_DEC_DIGITS = frozenset("0123456789")
_BIN_PREFIX_RE = re.compile(r"^0[bB][01](?:'?[01])*$")
_HEX_PREFIX_RE = re.compile(
    r"^0[xX](?:[0-9a-fA-F](?:'?[0-9a-fA-F])*(?:\.(?:[0-9a-fA-F](?:'?[0-9a-fA-F])*)?)?"
    r"|\.[0-9a-fA-F](?:'?[0-9a-fA-F])*)$"
)
_HEX_EXP_PREFIX_RE = re.compile(
    r"^0[xX](?:[0-9a-fA-F](?:'?[0-9a-fA-F])*(?:\.(?:[0-9a-fA-F](?:'?[0-9a-fA-F])*)?)?"
    r"|\.[0-9a-fA-F](?:'?[0-9a-fA-F])*)[pP][+-]?[0-9](?:'?[0-9])*$"
)
_DEC_PREFIX_RE = re.compile(
    r"^(?:[0-9](?:'?[0-9])*(?:\.(?:[0-9](?:'?[0-9])*)?)?|\.[0-9](?:'?[0-9])*)$"
)
_DEC_EXP_PREFIX_RE = re.compile(
    r"^(?:[0-9](?:'?[0-9])*(?:\.(?:[0-9](?:'?[0-9])*)?)?|\.[0-9](?:'?[0-9])*)[eE][+-]?[0-9](?:'?[0-9])*$"
)
_OCT_PREFIX_RE = re.compile(r"^0(?:'?[0-7])*$")
_DEC_FLOAT_TAIL_RE = re.compile(r"[0-9']*(?:\.|[eE])")


def _is_digit_separator(text: str, pos: int) -> bool:
    """Return True when text[pos] is a C++14/17/20 numeric digit separator."""
    if pos <= 0 or pos + 1 >= len(text) or text[pos] != "'":
        return False
    nxt = text[pos + 1]
    if text[pos - 1] not in _HEX_DIGITS or nxt not in _HEX_DIGITS:
        return False
    # Walk back to the start of the enclosing literal token so a UTF-8 char
    # literal like u8'a' is not mistaken for a numeric digit separator.
    k = pos
    while k > 0:
        prev = text[k - 1]
        if prev in _HEX_DIGITS or prev in "'xXbBpP.":
            k -= 1
        elif prev in "+-" and k >= 2 and text[k - 2] in "eEpP":
            k -= 1
        else:
            break
    if k > 0 and (text[k - 1].isalpha() or text[k - 1] == "_"):
        return False
    prefix = text[k:pos]
    if not prefix:
        return False
    if _BIN_PREFIX_RE.match(prefix):
        return nxt in "01"
    if _HEX_PREFIX_RE.match(prefix):
        return nxt in _HEX_DIGITS
    if _HEX_EXP_PREFIX_RE.match(prefix):
        return nxt in _DEC_DIGITS
    if _DEC_EXP_PREFIX_RE.match(prefix):
        return nxt in _DEC_DIGITS
    if _DEC_PREFIX_RE.match(prefix):
        if nxt not in _DEC_DIGITS:
            return False
        # Leading-zero integer literals are octal unless a float tail follows.
        if prefix.startswith("0") and not prefix.startswith("0.") and "." not in prefix:
            if _OCT_PREFIX_RE.match(prefix) and nxt in "01234567":
                return True
            return bool(_DEC_FLOAT_TAIL_RE.match(text, pos + 1))
        return True
    return False


def _mask_code_literals(code_text: str) -> str:
    """Replace string-literal interiors with spaces while keeping offsets intact."""
    out = list(code_text)
    i, n = 0, len(code_text)
    while i < n:
        c = code_text[i]
        if c == "'":
            if _is_digit_separator(code_text, i):
                i += 1
                continue
            j = i + 1
            while j < n:
                if code_text[j] == "\\":
                    j += 2; continue
                if code_text[j] == "\n":
                    break
                if code_text[j] == "'":
                    break
                j += 1
            if j < n and code_text[j] == "'":
                for k in range(i + 1, j):
                    if out[k] != "\n":
                        out[k] = " "
                i = j + 1
            else:
                i += 1
            continue
        if c == '"':
            j = i + 1
            while j < n:
                if code_text[j] == "\\":
                    j += 2; continue
                if code_text[j] == '"':
                    break
                j += 1
            for k in range(i + 1, min(j, n)):
                if out[k] != "\n":
                    out[k] = " "
            i = min(j + 1, n)
            continue
        i += 1
    return "".join(out)


def _process_line_counted(line: str, in_block: bool, context_rules=(),
                          code_line: str | None = None,
                          code_view: str | None = None,
                          skip_starts=None, line_offset: int = 0):
    out, i, n, replaced = [], 0, len(line), 0
    code_buf = [] if context_rules else None
    after_line = code_line if code_line is not None else line
    while i < n:
        c = line[i]
        if in_block:
            end = line.find("*/", i)
            if end == -1:
                out.append(line[i:]); return "".join(out), True, replaced
            out.append(line[i:end + 2])
            if code_buf is not None:
                code_buf.append(" " * (end + 2 - i))
            i = end + 2; in_block = False; continue
        if line.startswith("//", i):
            out.append(line[i:]); return "".join(out), False, replaced
        if c == "/" and i + 1 < n and line[i + 1] == "*":
            end = line.find("*/", i + 2)
            if end == -1:
                out.append(line[i:]); return "".join(out), True, replaced
            out.append(line[i:end + 2])
            if code_buf is not None:
                code_buf.append(" " * (end + 2 - i))
            i = end + 2; continue
        if c == '"':
            j = i + 1
            while j < n:
                if line[j] == "\\":
                    j += 2; continue
                if line[j] == '"':
                    j += 1; break
                j += 1
            if skip_starts and (line_offset + i) in skip_starts:
                out.append(line[i:j])
            else:
                value = decode_c(line[i + 1:j - 1])
                override_target = None
                if context_rules and code_buf is not None:
                    # Only apply if the literal itself sits in live code (not #if 0)
                    in_live_code = (code_line is None) or (code_line[i:j] == line[i:j])
                    if in_live_code:
                        if code_view is not None:
                            abs_i = line_offset + i
                            abs_j = line_offset + j
                            prefix = code_view[max(0, abs_i - 256):abs_i]
                            suffix = code_view[abs_j:abs_j + 256]
                        else:
                            prefix = "".join(code_buf)
                            suffix = after_line[j:]
                        for prefix_re, suffix_re, src, dst in context_rules:
                            if value == src and prefix_re.search(prefix) and suffix_re.match(suffix):
                                override_target = dst
                                break
                if override_target is not None:
                    target = override_target
                    out.append('"' + encode_c(target) + '"')
                    if target != value:
                        replaced += 1
                elif value in DICT:
                    target = DICT[value]
                    out.append('"' + encode_c(target) + '"')
                    if target != value:
                        replaced += 1
                else:
                    out.append(line[i:j])
            if code_buf is not None:
                code_buf.append('"' + (" " * max(0, j - i - 2)) + ('"' if j - i >= 2 else ''))
            i = j; continue
        out.append(c)
        if code_buf is not None:
            code_buf.append(after_line[i] if i < len(after_line) else c)
        i += 1
    return "".join(out), in_block, replaced


def process_line(line: str, in_block: bool, context_rules=(), code_line: str | None = None):
    new_line, in_block, _ = _process_line_counted(
        line, in_block, context_rules=context_rules, code_line=code_line,
    )
    return new_line, in_block


def _skip_continued(text: str, j: int) -> int:
    """Return the index just past a literal continued by backslash-newline.

    j is where scan_runs() stopped reading the literal on its own line: the
    backslash of a continuation, or the newline / end of text of a literal
    that is simply unterminated. Only the first case is followed onto the
    next lines, up to the closing quote, so the tail of the literal is never
    scanned as code (a quote in it would open a phantom literal). In the
    second case scanning resumes at j, as before.
    """
    n = len(text)
    if text[j:j + 1] != "\\":
        return j
    while j < n:
        ch = text[j]
        if ch == "\\":
            j += 2  # an escape, or the backslash-newline itself
            continue
        if ch == '"':
            return j + 1
        if ch == "\n":
            return j  # the continued line ends unterminated: give up here
        j += 1
    return n


def scan_runs(text: str) -> list:
    """Group the string literals of C++ source into runs of adjacent literals.

    Returns one list per run, each item (start, end, value) with
    text[start:end] being the quoted literal. Literals separated only by
    whitespace and comments form one run, because C++ concatenates them. The
    scanning rules match process_line(): // and /* */ comments are skipped,
    char and raw literals are not special-cased. Anything else between two
    literals (a comma, a macro such as PRIu64, a u8 prefix) ends the run.
    A literal that does not close on its own line (backslash-newline
    continuation) is left out entirely: process_line() works per line and
    could not rewrite it either, so joining it could swallow a line.
    Scanning resumes after its closing quote on a later line, so nothing
    inside it is read as code; literals after it start a new run.
    """
    runs, cur = [], []
    glue = False
    i, n = 0, len(text)
    while i < n:
        if text.startswith("//", i):
            end = text.find("\n", i)
            i = n if end == -1 else end
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        c = text[i]
        if c == '"':
            j = i + 1
            closed = False
            while j < n and text[j] != "\n":
                if text[j] == "\\":
                    if text[j + 1:j + 2] in ("\n", ""):
                        break
                    j += 2
                    continue
                if text[j] == '"':
                    j += 1
                    closed = True
                    break
                j += 1
            if not closed:
                if cur:
                    runs.append(cur)
                cur = []
                glue = False
                i = _skip_continued(text, j)
                continue
            lit = (i, j, decode_c(text[i + 1:j - 1]))
            if cur and glue:
                cur.append(lit)
            else:
                if cur:
                    runs.append(cur)
                cur = [lit]
            glue = True
            i = j
            continue
        if not c.isspace():
            glue = False
        i += 1
    if cur:
        runs.append(cur)
    return runs


def _apply_units_with_spans(text: str):
    """Translate stretches of adjacent literals whose joined value is a DICT key.

    Within a run the longest matching stretch starting at each literal wins.
    The first literal of the stretch gets the translation and the others are
    emptied to "", which keeps the line structure (and so compiler messages
    and the per-line pass after this one) intact: "x" "" is the same C++
    string as "x". Returns (new_text, number of stretches replaced, written_starts).
    """
    pieces, last, out_len, count = [], 0, 0, 0
    written_starts = set()
    for run in scan_runs(text):
        i = 0
        while i < len(run) - 1:
            hit = None
            for j in range(len(run), i + 1, -1):
                joined = "".join(v for _, _, v in run[i:j])
                if joined in DICT:
                    hit = (j, joined, DICT[joined])
                    break
            if hit is None:
                i += 1
                continue
            j, joined, value = hit
            if value != joined:  # an identity entry would never settle
                start, end, _ = run[i]
                chunk = text[last:start]
                pieces.append(chunk)
                out_len += len(chunk)
                written_starts.add(out_len)
                rep = '"' + encode_c(value) + '"'
                pieces.append(rep)
                out_len += len(rep)
                last = end
                for s, e, _ in run[i + 1:j]:
                    gap = text[last:s]
                    pieces.append(gap)
                    out_len += len(gap)
                    written_starts.add(out_len)
                    pieces.append('""')
                    out_len += 2
                    last = e
                count += 1
            i = j
    pieces.append(text[last:])
    return "".join(pieces), count, written_starts


def apply_units(text: str):
    """Public wrapper returning (new_text, number of stretches replaced)."""
    new_text, count, _ = _apply_units_with_spans(text)
    return new_text, count


def apply_dict(path: Path) -> int:
    data = path.read_bytes()
    had_bom = data.startswith(b"\xef\xbb\xbf")
    crlf = b"\r\n" in data
    text = data.decode("utf-8-sig")
    # Whole-sentence keys first, on the same line-normalised text the per-line
    # pass works on. encode_c() escapes newlines, so the line split survives.
    unit_text, unit_count, written_starts = _apply_units_with_spans("\n".join(text.splitlines()))
    lines = unit_text.split("\n")
    file_rules = [(pre, suf, src, dst) for fname, pre, suf, src, dst in CONTEXT_OVERRIDES
                  if fname == path.name]
    code_text = strip_noncode(unit_text) if file_rules else None
    code_lines = code_text.split("\n") if code_text is not None else None
    code_view = _mask_code_literals(code_text) if code_text is not None else None
    in_block = False
    line_count = 0
    line_offset = 0
    for li, line in enumerate(lines):
        lines[li], in_block, n_rep = _process_line_counted(
            line, in_block, context_rules=file_rules,
            code_line=code_lines[li] if code_lines is not None else None,
            code_view=code_view,
            skip_starts=written_starts, line_offset=line_offset,
        )
        line_count += n_rep
        line_offset += len(line) + 1
    new_text = "\n".join(lines)
    if text.endswith("\n") and not new_text.endswith("\n"):
        new_text += "\n"
    cnt = unit_count + line_count
    path.write_text(new_text, encoding="utf-8-sig" if had_bom else "utf-8",
                    newline="\r\n" if crlf else "\n")
    return cnt


def injected_values(text: str, values) -> set:
    """Distinct non-ASCII translations present as literals in localized source.

    ``values`` is the set of dictionary values. verify_binary.py --expect-from
    looks for these strings in the compiled DLL, so the artifact check follows
    whatever the dictionary translated in this build instead of a few
    hard-coded sentences that upstream may delete. Matching against the values
    (not "what changed") keeps the list the same on a second, idempotent run.
    """
    return {v for run in scan_runs(text) for _, _, v in run
            if v in values and any(ord(c) > 127 for c in v)}


def write_manifest(path: Path, values) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"count": len(values), "values": sorted(values)}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8", newline="\n")
    print(f"manifest: {len(values)} injected string(s) -> {path}")


FONT_MERGE_BLOCK = """
    // [CN] Merge the embedded CJK subset font so the Chinese UI renders correctly.
    {
        ImFontAtlas* atlas = io.Fonts;

        // Ensure a base font exists even when the HQ font is disabled.
        if (atlas->Fonts.empty())
            io.FontDefault = atlas->AddFontDefault();

        ImFontConfig cjkConfig;
        cjkConfig.MergeMode = true;
        cjkConfig.FontNo = 0;
        cjkConfig.OversampleH = 1;
        cjkConfig.OversampleV = 1;

        static const ImWchar cjkGlyphRanges[] = {
            0x0020, 0x00FF, // Basic Latin + Latin-1 Supplement
            0x2000, 0x2BFF, // Punctuation, symbols, arrows, math
            0x3000, 0x303F, // CJK Symbols and Punctuation
            0xFF00, 0xFFEF, // Halfwidth and Fullwidth Forms
            0x4E00, 0x9FAF, // CJK Unified Ideographs
            0,
        };

        atlas->AddFontFromMemoryCompressedTTF(cjk_compressed_data, cjk_compressed_size, fontSize, &cjkConfig,
                                              cjkGlyphRanges);
    }
"""


class LocalizationError(RuntimeError):
    """An upstream anchor the localization relies on has drifted or is gone."""


FONT_INCLUDE_ANCHOR = '#include "font/Hack_Compressed.h"'
FONT_INCLUDE_LINE = '#include "font/CJK_Compressed.h"'
FONT_BLOCK_MARKER = "[CN] Merge the embedded CJK subset font"
FONT_BLOCK_ANCHOR = "    if (!Config::Instance()->OverlayMenu.value_or_default())"


def _count(text: str, needle: str) -> int:
    return text.count(needle)


DIRECTIVE_RE = re.compile(r"([A-Za-z_]+)(.*)")


def _directive(line: str):
    """Split one preprocessor line into (keyword, condition)."""
    body = line[1:].strip()
    m = DIRECTIVE_RE.match(body)
    if not m:
        return "", ""
    keyword, condition = m.group(1), m.group(2)
    condition = condition.split("//", 1)[0]
    while "/*" in condition:
        head, _, rest = condition.partition("/*")
        _, _, tail = rest.partition("*/")
        condition = head + " " + tail
    return keyword, condition.strip()


def strip_noncode(text: str, keep_line_comments: bool = False) -> str:
    """Blank out C/C++ comments and ``#if 0`` regions, keeping every offset.

    Returns a string of exactly ``len(text)`` characters: comments and disabled
    preprocessor branches become spaces, newlines are left untouched, and real
    code (including the contents of string and character literals) is copied
    verbatim. Because the length and the newlines survive, an offset found in the
    stripped view is also valid in the original text - that is what lets
    :func:`apply_font` count anchors on the code view and still splice the
    original string.

    Why this exists: plain ``str.count()`` cannot tell code from a comment. When
    upstream wraps the font-loading anchor in ``/* ... */``, the naive count is
    still 1, the merge block is spliced into the comment, ``cjk_compressed_data``
    ends up declared but never referenced, and cl.exe compiles it happily - a DLL
    advertised as localized with no Chinese glyphs, and a green CI run. Counting
    on the stripped view makes that case a hard error.

    ``keep_line_comments`` exists for one caller: the merge-block marker is
    itself a ``//`` comment by design, so it can never survive the full strip.
    With ``keep_line_comments=True`` only block comments and ``#if 0`` regions
    are blanked, which answers the question that actually matters for it - "was
    this marker swallowed by a surrounding ``/* */`` or a disabled branch?" -
    while leaving the marker line itself readable.

    Handled lexical states: ``//`` to end of line, ``/* */`` across lines, ``"``
    and ``'`` literals with backslash escapes (so ``"http://host"`` and ``"/*"``
    are not mistaken for comments), C++ raw strings (``R"delim(...)delim"``),
    and ``#if 0`` / ``#if 1`` / ``#else`` / ``#elif`` / ``#endif`` nesting.
    ``#if 0`` regions are stripped only when the ``0`` is the whole condition;
    anything else is treated as live code, because guessing wrong in that
    direction would hide real code from the anchor search.
    """
    out = list(text)
    n = len(text)
    i = 0
    in_block = False
    line_start = True
    # One frame per open #if: parent_dead is whether the enclosing region is
    # already dead, branch_dead is whether the branch we are in is #if 0.
    frames = []

    def dead() -> bool:
        return bool(frames) and (frames[-1]["parent_dead"] or frames[-1]["branch_dead"])

    def blank(start: int, stop: int) -> None:
        for k in range(start, min(stop, n)):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        c = text[i]

        if c == "\n":
            i += 1
            line_start = True
            continue

        if in_block:
            if text.startswith("*/", i):
                blank(i, i + 2)
                i += 2
                in_block = False
            else:
                blank(i, i + 1)
                i += 1
            line_start = False
            continue

        if line_start and c == "#":
            eol = text.find("\n", i)
            if eol == -1:
                eol = n
            keyword, condition = _directive(text[i:eol])
            if keyword in ("if", "ifdef", "ifndef"):
                frames.append({"parent_dead": dead(),
                               "branch_dead": keyword == "if" and condition == "0"})
            elif keyword == "else":
                if frames:
                    frames[-1]["branch_dead"] = False
            elif keyword == "elif":
                if frames:
                    frames[-1]["branch_dead"] = condition == "0"
            elif keyword == "endif":
                if frames:
                    frames.pop()
            if dead():
                blank(i, eol)
            i = eol
            continue

        if dead():
            blank(i, i + 1)
            i += 1
            if c not in " \t":
                line_start = False
            continue

        if text.startswith("//", i):
            eol = text.find("\n", i)
            if eol == -1:
                eol = n
            if not keep_line_comments:
                blank(i, eol)
            i = eol
            line_start = False
            continue

        if text.startswith("/*", i):
            blank(i, i + 2)
            i += 2
            in_block = True
            line_start = False
            continue

        if (c == "R" and i + 1 < n and text[i + 1] == '"'
                and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_"))):
            opening = text.find("(", i + 2)
            if opening != -1 and opening - (i + 2) <= 16:
                delimiter = text[i + 2:opening]
                terminator = ")" + delimiter + '"'
                end = text.find(terminator, opening + 1)
                if end != -1:
                    i = end + len(terminator)
                    line_start = False
                    continue

        if c == "'" and _is_digit_separator(text, i):
            i += 1
            line_start = False
            continue

        if c in ('"', "'"):
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == c:
                    j += 1
                    break
                if text[j] == "\n":
                    break
                j += 1
            i = j
            line_start = False
            continue

        if not c.isspace():
            line_start = False
        i += 1

    return "".join(out)


def apply_font() -> str:
    """Integrate the CJK font into menu_common.cpp.

    Returns ``"applied"`` when the include and the merge block were just
    inserted, ``"unchanged"`` when both were already present.

    Raises :class:`LocalizationError` when an anchor is missing, when an anchor
    is ambiguous (more than one match) or when exactly one of the two pieces is
    already present. All three cases used to be silent no-ops: the old version
    set ``changed = True`` even when ``str.replace()`` had nothing to replace,
    and it skipped the merge block entirely when its anchor had drifted. That
    produced a DLL advertised as localized but compiled without the Chinese
    font, with a green CI run.
    """
    p = MENU / "menu_common.cpp"
    text = p.read_text(encoding="utf-8")

    # Anchors are searched in the code view, never in the raw text: a comment or
    # an #if 0 branch can contain the anchor text while being dead code, and
    # splicing the merge block there compiles fine but ships no Chinese glyphs.
    # The marker is a // comment by design, so it is checked with line comments
    # kept - only a surrounding /* */ or a disabled branch can hide it.
    code = strip_noncode(text)
    code_with_line_comments = strip_noncode(text, keep_line_comments=True)

    has_inc = FONT_INCLUDE_LINE in code
    has_block = FONT_BLOCK_MARKER in code_with_line_comments

    if has_inc and has_block:
        return "unchanged"
    if has_inc != has_block:
        missing = "merge block" if has_inc else 'the #include "font/CJK_Compressed.h" line'
        raise LocalizationError(
            f"{p} is in a half-injected state: {missing} is missing while the "
            f"other half is present. Refusing to guess; restore the pristine "
            f"file (or delete both halves) and re-run.")

    # Neither half is present, so both anchors have to be reachable.
    n_inc = _count(code, FONT_INCLUDE_ANCHOR)
    if n_inc == 0:
        raise LocalizationError(
            f'{p}: anchor {FONT_INCLUDE_ANCHOR!r} not found in code (comments and '
            f'#if 0 regions are ignored). Upstream renamed or moved it; without '
            f'it the CJK header is never included and the build would silently '
            f'ship a DLL without Chinese glyphs.')
    if n_inc > 1:
        raise LocalizationError(
            f'{p}: anchor {FONT_INCLUDE_ANCHOR!r} occurs {n_inc} times, the '
            f'injection point is ambiguous.')

    n_block = _count(code, FONT_BLOCK_ANCHOR)
    if n_block == 0:
        raise LocalizationError(
            f'{p}: anchor {FONT_BLOCK_ANCHOR!r} not found in code (comments and '
            f'#if 0 regions are ignored). Upstream changed the font-loading '
            f'block, or commented it out; either way the CJK font would never be '
            f'merged into the ImGui atlas.')
    if n_block > 1:
        raise LocalizationError(
            f'{p}: anchor {FONT_BLOCK_ANCHOR!r} occurs {n_block} times, the '
            f'injection point is ambiguous.')

    # 1. Add #include
    text = text.replace(FONT_INCLUDE_ANCHOR,
                        FONT_INCLUDE_ANCHOR + "\n" + FONT_INCLUDE_LINE, 1)

    # 2. Add merge block after the font-loading if-block
    text = text.replace(FONT_BLOCK_ANCHOR,
                        FONT_MERGE_BLOCK.strip("\n") + "\n\n" + FONT_BLOCK_ANCHOR, 1)

    # 3. Prove the block landed in live code, not inside a comment.
    after = strip_noncode(text, keep_line_comments=True)
    if _count(after, FONT_BLOCK_MARKER) != 1:
        raise LocalizationError(
            f"{p}: the merge block landed inside a comment; the anchor was "
            f"commented out upstream. The block would be dead code and the DLL "
            f"would ship without Chinese glyphs, so this is fatal.")
    if _count(strip_noncode(text), "atlas->AddFontFromMemoryCompressedTTF(") < 1:
        raise LocalizationError(
            f"{p}: the injected merge block is not reachable as code; the font "
            f"would never be loaded into the atlas.")

    # preserve line endings
    data = p.read_bytes()
    crlf = b"\r\n" in data
    p.write_text(text, encoding="utf-8", newline="\r\n" if crlf else "\n")
    return "applied"


def verify_overlay(menu: Path, require_font_header: bool = True) -> int:
    """Re-read the checkout and prove the localization is really in place.

    Deliberately independent of :func:`apply_font`'s return value: it parses the
    files back from disk, so a no-op injection cannot pass. Returns 0 / 1.
    """
    problems = []

    cpp = menu / "menu_common.cpp"
    if not cpp.is_file():
        _error(f"{cpp} is missing; there is nothing to localize.")
        return 1
    try:
        text = cpp.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        _error(f"{cpp} is not valid UTF-8 after injection: {exc}")
        return 1

    # Everything below is counted in the code view. A marker that only exists
    # inside a comment proves nothing: the merge block would be dead code. The
    # marker is itself a // comment, so it is checked with line comments kept.
    code = strip_noncode(text)
    code_with_line_comments = strip_noncode(text, keep_line_comments=True)

    n_inc = _count(code, FONT_INCLUDE_LINE)
    if n_inc != 1:
        problems.append(f"{cpp}: expected exactly 1 {FONT_INCLUDE_LINE!r} in code "
                        f"(comments ignored), found {n_inc}")
    n_marker = _count(code_with_line_comments, FONT_BLOCK_MARKER)
    if n_marker != 1:
        problems.append(f"{cpp}: expected exactly 1 {FONT_BLOCK_MARKER!r} marker "
                        f"outside /* */ and #if 0, found {n_marker}")
    if "cjk_compressed_data" not in code:
        problems.append(f"{cpp}: the merge block does not reference "
                        f"cjk_compressed_data outside comments")
    if "cjk_compressed_size" not in code:
        problems.append(f"{cpp}: the merge block does not reference "
                        f"cjk_compressed_size outside comments")
    if _count(code, "atlas->AddFontFromMemoryCompressedTTF(") < 1:
        problems.append(f"{cpp}: no live atlas->AddFontFromMemoryCompressedTTF("
                        f" call; the CJK font is never merged into the atlas")

    if not text.isascii():
        # Informational: the translations themselves are UTF-8, so this is the
        # proof that the dictionary part ran too.
        print(f"  menu_common.cpp contains {sum(1 for c in text if ord(c) > 127)} "
              f"non-ASCII character(s)")

    if require_font_header:
        problems.extend(_check_font_header(menu / "font" / "CJK_Compressed.h"))
    else:
        header = menu / "font" / "CJK_Compressed.h"
        if not header.is_file():
            print(f"  note: {header} absent, skipped the font header assertions "
                  f"(nothing is written in this mode, so no build can consume it)")

    for line in problems:
        _error(line)
    if problems:
        return 1
    print("CJK font integration verified in menu_common.cpp")
    return 0


def _check_font_header(header: Path) -> list:
    """Check that the generated header exists and is self-consistent."""
    if not header.is_file():
        return [f"{header} is missing; build_font.py did not produce it before "
                f"localize.py ran"]
    raw = header.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        return [f"{header} has a UTF-8 BOM"]
    text = raw.decode("utf-8", errors="replace")
    problems = []
    if "cjk_compressed_data" not in text:
        problems.append(f"{header} does not define cjk_compressed_data")
    size_match = re.search(r"cjk_compressed_size\s*=\s*(\d+)", text)
    array_match = re.search(r"cjk_compressed_data\s*\[\s*(\d+)\s*\]", text)
    if not size_match:
        problems.append(f"{header}: cjk_compressed_size declaration not found")
    if not array_match:
        problems.append(f"{header}: cjk_compressed_data[N] declaration not found")
    if size_match and array_match and size_match.group(1) != array_match.group(1):
        problems.append(f"{header}: cjk_compressed_size ({size_match.group(1)}) does "
                        f"not match cjk_compressed_data[{array_match.group(1)}]")
    return problems


def _error(message: str) -> None:
    """Report a hard failure both to stderr and as a GitHub Actions annotation."""
    print(f"::error::{message}")
    print(f"ERROR: {message}", file=sys.stderr)


# --------------------------------------------------------------------------- #
# dictionary validation (used by .github/workflows/ci-check.yml)
# --------------------------------------------------------------------------- #
# printf / std::format style conversion specifiers. "%%" is a literal percent
# sign, not a conversion, and is therefore not counted.
# "100% is" and "50% of" read like "% i" / "% o" with the space flag. A match
# with that flag followed by another letter is taken as prose and not counted
# (see _conversions()). Known blind spot: "% dms" is skipped as well although
# printf reads it as "% d" + "ms"; no dictionary key is written that way.
CONV_RE = re.compile(r"%(?:%|[-+ 0#']*[0-9]*(?:\.[0-9]+)?(?:hh|h|ll|l|j|z|t|L)?[diouxXeEfFgGaAcspn])")


def _conversions(text: str) -> list:
    found = []
    for m in CONV_RE.finditer(text):
        spec = m.group(0)
        if spec == "%%":
            continue
        after = text[m.end():m.end() + 1]
        if " " in spec and after.isascii() and after.isalpha():
            continue
        found.append(spec)
    return found


def check_dict(dict_path: Path, strict_case_dup: bool = False) -> int:
    """Validate dict_v10.json.

    Hard failures (exit 1):
      1. the file is not valid JSON / not an object / empty key / empty value
      2. exact duplicate keys in the file
      3. keys containing "##" must keep the same "##<id>" suffix in the value
      4. the number of printf conversions must match the key
      5. the number of {} placeholders must match the key (std::format)
      6. case-only duplicate keys whose translations differ (two spellings of
         one upstream string must not end up saying different things)
    Advisory only: case-only duplicate keys that share one translation.
    dict_v10.json intentionally keeps such pairs (upstream has both "ON"/"On"
    and "OFF"/"Off" spellings and they are distinct strings in the C++ source),
    so failing on them would reject a valid dictionary. Pass --strict-case-dup
    to turn them into failures as well.
    """
    if not dict_path.exists():
        print(f"ERROR: dictionary not found: {dict_path}", file=sys.stderr)
        return 1
    raw = dict_path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        print(f"ERROR: {dict_path} has a UTF-8 BOM, expected none", file=sys.stderr)
        return 1
    if b"\r\n" in raw:
        print(f"ERROR: {dict_path} uses CRLF line endings, expected LF", file=sys.stderr)
        return 1

    dups = []

    def hook(pairs):
        seen = set()
        for k, v in pairs:
            if k in seen:
                dups.append(k)
            seen.add(k)
        return dict(pairs)

    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=hook)
    except (UnicodeDecodeError, ValueError) as exc:
        print(f"ERROR: {dict_path} is not valid JSON: {exc}", file=sys.stderr)
        return 1
    if not isinstance(data, dict):
        print(f"ERROR: {dict_path} must contain a JSON object", file=sys.stderr)
        return 1

    print(f"dictionary: {dict_path}")
    print(f"  entries: {len(data)}")

    failures = 0

    if dups:
        failures += 1
        print(f"  FAIL exact duplicate keys ({len(dups)}): {dups}", file=sys.stderr)

    non_str = [(k, type(v).__name__) for k, v in data.items() if not isinstance(v, str)]
    if non_str:
        failures += 1
        print(f"  FAIL non-string values ({len(non_str)}): {non_str[:10]}", file=sys.stderr)

    str_data = {k: v for k, v in data.items() if isinstance(v, str)}

    empty = [k for k, v in str_data.items() if not k or not v.strip()]
    if empty:
        failures += 1
        print(f"  FAIL empty key/value ({len(empty)}): {empty[:10]}", file=sys.stderr)

    bad_ids = []
    for k, v in str_data.items():
        if "##" in k:
            suffix = k[k.index("##"):].rstrip()
            if not v.rstrip().endswith(suffix):
                bad_ids.append((k, v, suffix))
    if bad_ids:
        failures += 1
        print(f"  FAIL ## id-suffix not preserved ({len(bad_ids)}):", file=sys.stderr)
        for k, v, s in bad_ids[:10]:
            print(f"        {k!r} -> {v!r} lacks suffix {s!r}", file=sys.stderr)

    bad_conv = [(k, v) for k, v in str_data.items() if _conversions(k) != _conversions(v)]
    if bad_conv:
        failures += 1
        print(f"  FAIL printf conversion mismatch ({len(bad_conv)}):", file=sys.stderr)
        for k, v in bad_conv[:10]:
            print(f"        {k!r} {_conversions(k)} -> {v!r} {_conversions(v)}", file=sys.stderr)

    bad_brace = [(k, v) for k, v in str_data.items()
                 if k.count("{") != v.count("{") or k.count("}") != v.count("}")]
    if bad_brace:
        failures += 1
        print(f"  FAIL brace placeholder mismatch ({len(bad_brace)}):", file=sys.stderr)
        for k, v in bad_brace[:10]:
            print(f"        {k!r} -> {v!r}", file=sys.stderr)

    # A filesystem path component is not UI text. "Fonts" is
    # std::filesystem::path(windowsDir) / L"Fonts" in menu_common.cpp (the
    # directory the theme font is loaded from): translating it turns the path
    # into C:\Windows\字体, every AddFontFromFileTTF call fails and the user
    # only sees "the theme font did nothing". Keep the known path components
    # untranslated so a later batch cannot re-introduce the bug.
    path_components = {"Fonts", "fonts"}
    bad_paths = [(k, v) for k, v in str_data.items()
                 if k in path_components and v != k]
    if bad_paths:
        failures += 1
        print(f"  FAIL filesystem path component translated ({len(bad_paths)}):",
              file=sys.stderr)
        for k, v in bad_paths[:10]:
            print(f"        {k!r} -> {v!r} (path component, must stay as is)",
                  file=sys.stderr)

    folded = {}
    for k in str_data:
        folded.setdefault(k.casefold(), []).append(k)
    case_dups = [v for v in folded.values() if len(v) > 1]
    mixed = [g for g in case_dups if len({str_data[k] for k in g}) > 1]
    same = [g for g in case_dups if len({str_data[k] for k in g}) == 1]
    if mixed:
        # Not advisory: the two spellings are both live upstream strings, so a
        # different translation means the same label reads two ways depending
        # on which call site drew it (or, worse, one of them was never updated
        # when the other was reworded).
        failures += 1
        print(f"  FAIL case-only duplicate keys with different translations ({len(mixed)} groups):",
              file=sys.stderr)
        for grp in mixed[:10]:
            print(f"        {grp}", file=sys.stderr)
            for k in grp:
                print(f"          {k!r} -> {str_data[k]!r}", file=sys.stderr)
    if same:
        level = "FAIL" if strict_case_dup else "WARNING"
        stream = sys.stderr if strict_case_dup else sys.stdout
        if strict_case_dup:
            failures += 1
        print(f"  {level} case-only duplicate keys sharing one translation ({len(same)} groups)",
              file=stream)
        for grp in same[:10]:
            print(f"        {grp}", file=stream)
        if not strict_case_dup:
            print("        (expected: dict_v10.json keeps upstream's ON/On and OFF/Off "
                  "spellings; use --strict-case-dup to treat this as an error)", file=stream)

    if failures:
        print(f"dictionary check FAILED ({failures} problem group(s))", file=sys.stderr)
        return 1
    print("dictionary check OK")
    return 0


def load_dict(path: Path) -> None:
    global DICT
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    for k, v in data.items():
        if not isinstance(k, str) or not isinstance(v, str) or not v.strip():
            raise ValueError(f"{path}: invalid entry {k!r} -> {v!r}")
    DICT = data


# --------------------------------------------------------------------------- #
# coverage reporting (used by the build workflows and by ci-check.yml)
# --------------------------------------------------------------------------- #
# Why this exists: the dictionary can lose touch with upstream without anything
# failing. When upstream rewords or deletes a menu string, the corresponding
# dict entry silently becomes a dead key, the menu item falls back to English,
# and every check in this repository stays green because --check-dict only
# validates the dictionary against itself. Measured on 2026-11-16: master had
# 1223 live keys against a 11-13 snapshot's 1248 - 25 keys gone in three days,
# 0 added, while upstream grew by ~90 new literals.
#
# `translated` deliberately reuses apply_dict()'s counting recipe (exact
# `"<escaped>"` byte match through encode_c) so the number here is the same one
# `Total keys translated:` reports, and so it is comparable with the baseline.
#
# IMPORTANT - this measures the *pristine* tree, which is why the workflow runs
# it before the injection step, not after. Injection replaces every key literal
# with its translation, so a byte scan for the keys finds nothing afterwards;
# counting the translations instead is not comparable either, because 46 values
# are shared by two keys and the merge block adds literals of its own. The
# quantity this reports is a property of (dictionary, upstream sources), which
# is exactly what coverage-baseline.json records, so both sides have to be
# measured on unmodified sources.
#
# Whole-sentence keys (see apply_units) never occur as one literal, so they are
# matched against the joined text of adjacent literals instead, and each one
# counts as the distinct fragments it covers. Folding a run of fragment keys
# into one whole-sentence key therefore leaves `translated` where it was.
GUID_RE = re.compile(r"^\{\{[^}]*\}\}$")

# Percentage points of coverage that may vanish before a ::warning:: is raised
# while the absolute key drop is still inside the --max-drop budget. See the
# percent_delta branch in run_coverage() for why this is not a hard gate.
PERCENT_WARN_DROP = 5.0


def _source_literals_from_text(text: str) -> list:
    """Decode the string literals of already comment/#if-0-stripped C++ text."""
    out = []
    in_block = False
    for line in text.splitlines():
        i, n = 0, len(line)
        while i < n:
            if in_block:
                end = line.find("*/", i)
                if end == -1:
                    i = n
                    break
                i = end + 2
                in_block = False
                continue
            if line.startswith("//", i):
                break
            c = line[i]
            if c == "/" and i + 1 < n and line[i + 1] == "*":
                end = line.find("*/", i + 2)
                if end == -1:
                    in_block = True
                    i = n
                    break
                i = end + 2
                continue
            if c == '"':
                j = i + 1
                while j < n:
                    if line[j] == "\\":
                        j += 2
                        continue
                    if line[j] == '"':
                        j += 1
                        break
                    j += 1
                out.append(decode_c(line[i + 1:j - 1]))
                i = j
                continue
            i += 1
    return out


def _source_literals(path: Path) -> list:
    """Decode live string literals of one C++ file (skipping comments and #if 0)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    return _source_literals_from_text(strip_noncode(text))


def _is_countable_literal(value: str) -> bool:
    """A literal that a translator could plausibly own.

    len >= 3 drops "" / "x" / "%d"; requiring a letter drops "%s %u.%u.%u" and
    "{}X"; GUID placeholders like {{4d36e968-...}} are registry keys, not UI
    text. These three rules are what reproduce the numbers recorded in
    coverage-baseline.json - change them and the baseline has to be re-recorded.
    """
    return (len(value) >= 3
            and any(ch.isalpha() for ch in value)
            and not GUID_RE.match(value))


def measure_coverage(menu: Path, dict_path: Path) -> dict:
    """Return the coverage numbers for one menu directory. Read-only.

    Must be called on a pristine (not yet localized) checkout - see the note
    above GUID_RE.
    """
    table = json.loads(dict_path.read_text(encoding="utf-8"))

    literals = set()
    blobs = []
    runs = []
    for path in sorted(menu.glob("*.cpp")):
        text = path.read_text(encoding="utf-8", errors="replace")
        stripped = strip_noncode(text)
        literals.update(_source_literals_from_text(stripped))
        blobs.append(stripped)
        runs.extend([v for _, _, v in run] for run in scan_runs(stripped))
    blob = "".join(blobs)

    countable = {v for v in literals if _is_countable_literal(v)}
    live = {key for key in table if f'"{encode_c(key)}"' in blob}
    # Same matching as apply_units() (longest stretch first, then skip past it),
    # so overlapping whole-sentence keys cannot be counted twice.
    covered_set = set(live)
    whole = set()
    for parts in runs:
        for i, j in _stretch_hits(parts, table):
            whole.add("".join(parts[i:j]))
            covered_set.update(part for part in parts[i:j] if part)
    covered = len(covered_set & countable)

    total = len(countable)
    percent = (100.0 * covered / total) if total else 0.0
    return {"translated": covered, "total": total, "percent": round(percent, 1),
            "dictionary_entries": len(table),
            "files": len(blobs), "whole_sentence_keys": len(whole)}


def run_coverage(menu: Path, dict_path: Path, baseline_path, json_path,
                 max_drop: int, report_only: bool = False,
                 soft_drop: bool = False,
                 min_ratio: float | None = None) -> int:
    """Print one machine-readable coverage line and enforce the drop budget.

    Exit codes: 0 = fine (possibly with a ::warning::), 1 = the gate failed
    (drop exceeded --max-drop without --soft-drop, or fell below --min-ratio),
    2 = the baseline or dictionary could not be read.
    With report_only the numbers are printed and written the same way, but
    once they are measured nothing is judged and the exit code is 0 (builds
    of an older upstream tag sit below the master baseline by nature);
    an unreadable dictionary or baseline still exits 2.
    With soft_drop a drop beyond --max-drop emits a ::warning:: instead of
    failing; combine it with --min-ratio to keep a catastrophic-collapse floor.
    """
    try:
        data = measure_coverage(menu, dict_path)
    except (OSError, ValueError) as exc:
        print(f"ERROR: could not measure the coverage: {exc}", file=sys.stderr)
        return 2

    baseline = data["translated"]
    upstream_sha = ""
    recorded_baseline = None
    if baseline_path is None:
        # Without a baseline the delta is 0 by construction, so say so out loud:
        # a silent "delta=0" is exactly the kind of quiet pass this repository is
        # trying not to ship. The build workflows always pass --baseline.
        print("  note: no --baseline given, so delta is 0 by construction and no "
              "drop can be detected")
    if baseline_path is not None:
        try:
            recorded = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"ERROR: could not read the baseline {baseline_path}: {exc}",
                  file=sys.stderr)
            return 2
        if not isinstance(recorded, dict) or "translated" not in recorded:
            print(f"ERROR: {baseline_path} is not a coverage baseline (no "
                  f"'translated' field)", file=sys.stderr)
            return 2
        if "total" not in recorded:
            # Without a recorded total the percent guard disables itself: the
            # baseline percent would be computed against the *current* total, so
            # "upstream added 200 untranslated strings" would read as no change.
            # A baseline without a total is malformed, not lenient.
            print(f"ERROR: {baseline_path} has no 'total' field, so the percent "
                  f"guard cannot work; re-record it (localize.py --coverage "
                  f"--coverage-json) or add the total by hand", file=sys.stderr)
            return 2
        recorded_baseline = recorded
        baseline = int(recorded["translated"])
        upstream_sha = str(recorded.get("upstream_sha", ""))

    delta = data["translated"] - baseline
    baseline_total = data["total"]
    if isinstance(recorded_baseline, dict):
        try:
            baseline_total = int(recorded_baseline["total"])
        except (TypeError, ValueError):
            print(f"ERROR: {baseline_path} has a non-numeric 'total' "
                  f"({recorded_baseline['total']!r})", file=sys.stderr)
            return 2
    baseline_percent = (round(100.0 * baseline / baseline_total, 1)
                        if baseline_total else 0.0)
    percent_delta = round(data["percent"] - baseline_percent, 1)
    ratio_to_baseline = ((data["translated"] / baseline)
                         if baseline > 0 else None)
    min_translated = (
        int((Decimal(baseline) * Decimal(str(min_ratio)))
            .to_integral_value(rounding=ROUND_CEILING))
        if (min_ratio is not None and baseline > 0) else None
    )
    catastrophic = (not report_only and min_translated is not None
                    and data["translated"] < min_translated)
    below_budget = (not report_only and delta < -max_drop)

    print(f"coverage: translated={data['translated']} total={data['total']} "
          f"percent={data['percent']} baseline={baseline} delta={delta} "
          f"baseline_percent={baseline_percent} percent_delta={percent_delta}")
    print(f"  dictionary entries: {data['dictionary_entries']}, "
          f"menu sources scanned: {data['files']}")
    if upstream_sha:
        print(f"  baseline recorded against upstream {upstream_sha}")
        # The delta only means something when both numbers come from the same
        # upstream tree. The build workflows export the commit they checked out;
        # a mismatch is how a stale baseline slips past the gate unnoticed, so
        # say it out loud (advisory: --max-drop still decides the verdict).
        checked_out = os.environ.get("UPSTREAM_SHA", "").strip()
        if checked_out and not (checked_out.startswith(upstream_sha[:7])
                                or upstream_sha.startswith(checked_out[:7])):
            print(f"::warning::the baseline was recorded against upstream "
                  f"{upstream_sha[:12]} but this build checks out "
                  f"{checked_out[:12]}; delta {delta:+d} compares different "
                  f"trees. Re-record tools_cn/coverage-baseline.json against "
                  f"the checked-out commit.")

    # baseline_total is the `total` that was recorded alongside `translated` in
    # the baseline file. It is what makes percent_delta meaningful: without it a
    # run that gains 400 untranslated upstream strings looks identical to a run
    # that gained nothing, because `translated` does not move.
    payload = dict(data, baseline=baseline, delta=delta,
                   baseline_percent=baseline_percent,
                   baseline_total=baseline_total,
                   percent_delta=percent_delta,
                   upstream_sha=upstream_sha, max_drop=max_drop,
                   report_only=report_only,
                   soft_drop=soft_drop,
                   min_ratio=min_ratio,
                   min_translated=min_translated,
                   ratio_to_baseline=ratio_to_baseline,
                   below_soft_budget=bool(soft_drop and below_budget and not catastrophic),
                   catastrophic_drop=catastrophic)
    if json_path is not None:
        out = Path(json_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n",
                       encoding="utf-8", newline="\n")
        print(f"  wrote {out}")

    if report_only:
        print(f"  report only: the baseline tracks upstream master, so delta "
              f"{delta:+d} and percent_delta {percent_delta:+} are for reference "
              "only; nothing is gated")
        return 0
    if catastrophic:
        floor_pct = round(min_ratio * 100.0, 1)
        actual_pct = round(ratio_to_baseline * 100.0, 1) if ratio_to_baseline is not None else 0.0
        _error(f"translation coverage collapsed to {data['translated']}/{baseline} "
               f"({actual_pct}% of baseline, below "
               f"catastrophic floor {floor_pct}% = {min_translated} keys); "
               f"check dictionary integrity, scanner rules, or major upstream "
               f"restructuring.")
        return 1
    if delta < -max_drop:
        if soft_drop:
            floor_note = ""
            if min_ratio is not None and min_translated is not None:
                floor_note = (f" (still above catastrophic floor "
                              f"{round(min_ratio * 100.0, 1)}% = {min_translated})")
            print(f"::warning::translation coverage dropped by {-delta} keys "
                  f"(baseline {baseline}, actual {data['translated']}), "
                  f"exceeding the {max_drop}-key advisory budget{floor_note}; "
                  f"continuing because --soft-drop is enabled. Re-record "
                  f"tools_cn/coverage-baseline.json or extend dict_v10.json.")
            return 0
        _error(f"translation coverage dropped by {-delta} keys (baseline "
               f"{baseline}, actual {data['translated']}); upstream reworded the "
               f"UI. Re-record tools_cn/coverage-baseline.json or restore the "
               f"dictionary.")
        return 1
    if delta < 0:
        print(f"::warning::translation coverage dropped by {-delta} keys "
              f"(baseline {baseline}, actual {data['translated']}); within the "
              f"{max_drop}-key budget, but upstream reworded the UI. Re-record "
              f"tools_cn/coverage-baseline.json when the loss is confirmed.")
    elif percent_delta < -PERCENT_WARN_DROP:
        # A percent drop with delta >= 0 means `total` grew: upstream added UI
        # strings that the dictionary does not cover yet. That is a normal kind
        # of drift, so it is only a warning - never a failure. Without this line
        # the gate would be blind to "upstream added 100 strings, none of them
        # translated", which leaves `translated` unchanged.
        added = data["total"] - baseline_total
        print(f"::warning::translation coverage percent dropped from "
              f"{baseline_percent}% to {data['percent']}% (baseline total "
              f"{baseline_total}, actual total {data['total']}); upstream added "
              f"{added} untranslated string(s). Extend dict_v10.json or re-record "
              f"tools_cn/coverage-baseline.json.")
    return 0


# --------------------------------------------------------------------------- #
# drift report (advisory; the build workflows append it to the Step Summary)
# --------------------------------------------------------------------------- #
LOG_CALL_RE = re.compile(r"\bLOG_[A-Z_]+\s*\(\s*$")
DRIFT_CUTOFF = 0.6
# Short keys match almost anything at 0.6 ("AntiLag 2" ~ "Vulkan AntiLag"), so
# keys shorter than DRIFT_SHORT need a closer match to be called a rewording.
DRIFT_SHORT = 16
DRIFT_SHORT_CUTOFF = 0.8
# Lower-case and camelCase identifiers ("fg_reprojection", "lowLatencyFrame")
# and bare ImGui ids ("##FrameTime") are config names and ids, never the new
# wording of a menu label.
IDENT_RE = re.compile(r"^(?:[a-z][A-Za-z0-9_.\-]*|##\S*)$")
# File names ("SegoeUI.ttf", "nvngx.dll") are never menu wording either.
FILE_RE = re.compile(r"\.(?:ttf|ttc|otf|dll|exe|ini|json|log|h|hpp|cpp|txt)$", re.I)
# Literals on preprocessor lines (#include "pch.h") never reach the menu.
PREPROC_RE = re.compile(r"^\s*#")


def _drift_candidates(key: str, pool, n: int = 2) -> list:
    """The closest untranslated upstream texts for one dead key, best first."""
    cutoff = DRIFT_CUTOFF if len(key) >= DRIFT_SHORT else DRIFT_SHORT_CUTOFF
    sm = difflib.SequenceMatcher()
    sm.set_seq2(key)
    scored = []
    for cand in pool:
        if IDENT_RE.match(cand) or FILE_RE.search(cand):
            continue
        sm.set_seq1(cand)
        if sm.real_quick_ratio() < cutoff or sm.quick_ratio() < cutoff:
            continue
        ratio = sm.ratio()
        if ratio >= cutoff:
            scored.append((ratio, cand))
    scored.sort(key=lambda item: -item[0])
    return [cand for _, cand in scored[:n]]


def _stretches(runs) -> dict:
    """Joined text -> fragments, for every stretch of >= 2 adjacent literals."""
    out = {}
    for parts in runs:
        for i in range(len(parts) - 1):
            for j in range(i + 2, len(parts) + 1):
                out.setdefault("".join(parts[i:j]), parts[i:j])
    return out


def _stretch_hits(parts: list, table: dict) -> list:
    """The (i, j) stretches of one run that apply_units() replaces, in order."""
    hits, i = [], 0
    while i < len(parts) - 1:
        for j in range(len(parts), i + 1, -1):
            if "".join(parts[i:j]) in table:
                hits.append((i, j))
                i = j
                break
        else:
            i += 1
    return hits


def _covered_parts(parts: list, table: dict) -> list:
    """Which literals of one run end up translated, mirroring apply_dict()."""
    done = [p in table for p in parts]
    for i, j in _stretch_hits(parts, table):
        done[i:j] = [True] * (j - i)
    return done


def _j(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def write_drift_report(menu: Path, dict_path: Path, out_path: Path,
                       todo_path=None) -> dict:
    """Write a markdown drift report for one pristine menu directory. Read-only.

    Lists (1) dictionary keys this upstream no longer contains that have a close
    match among the untranslated upstream text - most likely rewordings, shown
    with the old translation next to the new text - and (2) every untranslated
    unit, where a run of adjacent literals is one unit whose joined text is a
    ready-to-use whole-sentence key. Literals handed straight to LOG_* are
    skipped: they never reach the menu.
    """
    table = json.loads(dict_path.read_text(encoding="utf-8"))
    blobs, units, n_log = [], [], 0
    for path in sorted(menu.glob("*.cpp")):
        text = path.read_text(encoding="utf-8", errors="replace")
        stripped = strip_noncode(text)
        blobs.append(stripped)
        for run in scan_runs(stripped):
            start = run[0][0]
            line_no = stripped.count("\n", 0, start) + 1
            prefix = stripped[stripped.rfind("\n", 0, start) + 1:start]
            if PREPROC_RE.match(prefix):
                continue
            units.append((f"{path.name}:{line_no}", [v for _, _, v in run],
                          bool(LOG_CALL_RE.search(stripped[max(0, start - 200):start]))))
    blob = "".join(blobs)
    stretches = _stretches([parts for _, parts, _ in units])
    live = {k for k in table if f'"{encode_c(k)}"' in blob or k in stretches}

    untranslated, where = [], {}
    for loc, parts, is_log in units:
        if is_log:
            n_log += 1
            continue
        missing = [p for p, ok in zip(parts, _covered_parts(parts, table))
                   if not ok and _is_countable_literal(p) and not IDENT_RE.match(p)
                   and not FILE_RE.search(p)]
        if not missing:
            continue
        key = "".join(parts)
        if key in where:
            continue
        where[key] = loc
        untranslated.append((loc, key, len(missing), len(parts)))
        for p in missing:
            where.setdefault(p, loc)

    pool = list(where)
    dead = sorted(set(table) - live)
    reworded = []
    for key in dead:
        cands = _drift_candidates(key, pool)
        if cands:
            reworded.append((key, cands))

    out = [
        "### 汉化漂移报告 / drift report",
        "",
        f"- 上游菜单字面量单元：{len(units) - n_log}（相邻字面量拼接算一个单元；"
        f"另有 {n_log} 个 LOG_* 日志单元不计）",
        f"- 未翻译单元：{len(untranslated)}",
        f"- 字典条目：{len(table)}，在这份上游源码里失效：{len(dead)}，"
        f"其中疑似被改写（有相近的未翻译新原文）：{len(reworded)}",
        "",
        "失效的 key 不必删除，用 `upstream_ref` 构建旧 tag 时还会用到。疑似被改写的条目："
        "把新原文作为 key 加进 `tools_cn/dict_v10.json`，旧译文可以改改沿用。"
        "相邻字面量拼成的整句可以直接作为一个 key 整句翻译。",
        "",
    ]
    if reworded:
        out += [f"#### 疑似被上游改写的 key（{len(reworded)}）", "", "```text"]
        for key, cands in reworded:
            out.append(f"- {_j(key)}")
            out.append(f"    原译文：{_j(table[key])}")
            for cand in cands:
                out.append(f"    新原文：{_j(cand)}  ({where[cand]})")
        out += ["```", ""]
    out += [f"<details><summary>未翻译单元（{len(untranslated)}，按位置排序；"
            f"每行的 JSON 字符串可直接作为字典 key）</summary>", "", "```text"]
    for loc, key, missing, parts in untranslated:
        tag = f"  [{missing}/{parts} 段未译]" if parts > 1 else ""
        out.append(f"{loc}  {_j(key)}{tag}")
    out += ["```", "", "</details>", ""]

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(out), encoding="utf-8", newline="\n")
    if todo_path is not None:
        # A worklist, not a dictionary: every value is "", so --check-dict and
        # load_dict() refuse it if it is merged unfilled.
        todo = {key: "" for _, key, _, _ in untranslated}
        todo_path = Path(todo_path)
        todo_path.parent.mkdir(parents=True, exist_ok=True)
        todo_path.write_text(json.dumps(todo, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8", newline="\n")
        print(f"todo: {len(todo)} untranslated unit(s) -> {todo_path}")
    summary = {"units": len(units) - n_log, "log_units": n_log,
               "untranslated": len(untranslated), "dead_keys": len(dead),
               "likely_reworded": len(reworded)}
    print(f"drift report: {summary['units']} units ({n_log} LOG_* skipped), "
          f"{summary['untranslated']} untranslated, {summary['dead_keys']} dead keys, "
          f"{summary['likely_reworded']} likely reworded -> {out_path}")
    return summary


def main() -> int:
    global REPO, MENU, DICT_PATH

    ap = argparse.ArgumentParser(
        description="Inject the Chinese menu translations and the embedded CJK "
                    "font into a pristine OptiScaler checkout.")
    ap.add_argument("--repo", type=Path,
                    help="root of the upstream OptiScaler checkout (the directory "
                         "that contains OptiScaler/menu)")
    ap.add_argument("--tools", type=Path, default=Path(__file__).resolve().parent,
                    help="directory holding dict_v10.json (default: this script's dir)")
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would change without touching the checkout")
    ap.add_argument("--check-dict", action="store_true",
                    help="only validate dict_v10.json, do not touch any source file")
    ap.add_argument("--strict-case-dup", action="store_true",
                    help="with --check-dict: also fail on case-only duplicate keys "
                         "that share one translation (groups whose translations "
                         "differ already fail without this flag)")
    ap.add_argument("--verify", action="store_true",
                    help="only re-check that the checkout carries the localization "
                         "(no file is written); exits non-zero when the include, the "
                         "merge block or the font header is missing")
    ap.add_argument("--coverage", action="store_true",
                    help="only measure how much of the upstream menu the dictionary "
                         "still covers (no file is written); in strict mode "
                         "(default), exits non-zero when coverage drops by more "
                         "than --max-drop keys")
    ap.add_argument("--coverage-json", type=Path,
                    help="with --coverage: also write the numbers as JSON")
    ap.add_argument("--baseline", type=Path,
                    help="with --coverage: coverage-baseline.json to compare against")
    ap.add_argument("--max-drop", type=int, default=20,
                    help="with --coverage: how many keys may be lost before this "
                         "fails (or warns when --soft-drop is set; default: 20)")
    ap.add_argument("--soft-drop", action="store_true",
                    help="with --coverage: warn instead of failing when delta "
                         "drops below -max-drop; pair with --min-ratio to keep "
                         "a catastrophic-collapse hard gate")
    ap.add_argument("--min-ratio", type=float, default=None,
                    help="with --coverage: fail when translated/baseline falls "
                         "below this ratio in [0, 1] (catastrophic floor)")
    ap.add_argument("--report-only", action="store_true",
                    help="with --coverage: print and write the numbers without "
                         "judging them and exit 0 (builds of an older upstream "
                         "tag; the baseline tracks master); an unreadable "
                         "dictionary or baseline still exits 2")
    ap.add_argument("--drift-report", type=Path,
                    help="write a markdown report of dead dictionary keys (with the "
                         "closest new upstream text) and untranslated literals; "
                         "read-only, can be combined with --coverage")
    ap.add_argument("--todo-json", type=Path,
                    help="with --drift-report: also write every untranslated unit as "
                         "a JSON object (key -> \"\"), a draft to translate and "
                         "append to dict_v10.json")
    ap.add_argument("--manifest", type=Path,
                    help="when injecting: write the distinct Chinese strings now in "
                         "the sources as JSON; verify_binary.py --expect-from checks "
                         "the compiled DLL against it")
    args = ap.parse_args()
    if args.todo_json is not None and args.drift_report is None:
        ap.error("--todo-json needs --drift-report")
    if args.report_only and not args.coverage:
        ap.error("--report-only needs --coverage")
    if args.soft_drop and not args.coverage:
        ap.error("--soft-drop needs --coverage")
    if args.min_ratio is not None:
        if not args.coverage:
            ap.error("--min-ratio needs --coverage")
        if not math.isfinite(args.min_ratio) or not (0.0 <= args.min_ratio <= 1.0):
            ap.error("--min-ratio must be a finite number between 0 and 1")
    if args.max_drop < 0:
        ap.error("--max-drop must be non-negative")
    if args.strict_case_dup and not args.check_dict:
        ap.error("--strict-case-dup only applies with --check-dict")

    tools = args.tools.resolve()
    DICT_PATH = tools / "dict_v10.json"

    if args.check_dict:
        return check_dict(DICT_PATH, args.strict_case_dup)

    if args.repo is None:
        ap.error("--repo is required (root of the upstream OptiScaler checkout)")

    REPO = args.repo.resolve()
    if not REPO.is_dir():
        print(f"ERROR: --repo does not exist or is not a directory: {REPO}", file=sys.stderr)
        return 2
    MENU = REPO / "OptiScaler" / "menu"
    if not MENU.is_dir():
        print(f"ERROR: {MENU} not found - is --repo the root of an OptiScaler checkout?",
              file=sys.stderr)
        return 2

    if args.coverage or args.drift_report:
        # Read-only, like --verify: it reports, it never rewrites the tree.
        print(f"repository: {REPO}")
        rc = 0
        if args.coverage:
            rc = run_coverage(MENU, DICT_PATH, args.baseline, args.coverage_json,
                              args.max_drop, args.report_only,
                              soft_drop=args.soft_drop,
                              min_ratio=args.min_ratio)
        if args.drift_report:
            # Advisory only: a broken report must never change the verdict.
            try:
                write_drift_report(MENU, DICT_PATH, args.drift_report, args.todo_json)
            except Exception as exc:  # noqa: BLE001
                print(f"::warning::could not write the drift report: {exc}")
        return rc

    if args.verify:
        # Read-only mode: the dictionary is irrelevant, only the injected state
        # and the generated font header matter.
        print(f"repository: {REPO}")
        return verify_overlay(MENU, require_font_header=True)

    if not DICT_PATH.exists():
        print(f"ERROR: dictionary not found: {DICT_PATH}", file=sys.stderr)
        return 2

    load_dict(DICT_PATH)
    print(f"repository: {REPO}")
    print(f"dictionary: {DICT_PATH} ({len(DICT)} entries)")

    tmp_root = None
    if args.dry_run:
        tmp_root = Path(tempfile.mkdtemp(prefix="localize-dryrun-"))
        shutil.copytree(MENU, tmp_root / "menu")
        MENU = tmp_root / "menu"
        print(f"dry-run: working on a temporary copy ({MENU})")

    try:
        total = 0
        injected = set()
        values = set(DICT.values()) | {dst for _, _, _, _, dst in CONTEXT_OVERRIDES}
        for f in sorted(MENU.glob("*.cpp")):
            n = apply_dict(f)
            total += n
            if args.manifest is not None:
                injected |= injected_values(f.read_text(encoding="utf-8-sig"), values)
            print(f"{f.name}: {n} keys translated")
        print(f"Total keys translated: {total}")

        try:
            state = apply_font()
        except LocalizationError as exc:
            _error(str(exc))
            return 1
        if state == "applied":
            print("CJK font integration applied to menu_common.cpp")
        else:
            print("CJK font integration already present")

        # Post-condition check, parsed back from disk. It does not trust the
        # return value above: an injection that silently did nothing has to
        # fail here rather than ship a DLL that claims to be localized.
        # A dry run works on a throwaway copy, so the font header assertions are
        # relaxed there (nothing is compiled from that copy).
        if verify_overlay(MENU, require_font_header=not args.dry_run) != 0:
            _error("the checkout does not carry the localization that was just "
                   "applied; refusing to report success")
            return 1
        if args.manifest is not None:
            write_manifest(args.manifest, injected)
    finally:
        if tmp_root is not None:
            shutil.rmtree(tmp_root, ignore_errors=True)

    if args.dry_run:
        print("dry-run: no source file was modified")
    return 0


if __name__ == "__main__":
    sys.exit(main())

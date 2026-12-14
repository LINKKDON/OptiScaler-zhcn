#!/usr/bin/env python3
"""Prove that the Chinese strings really made it into the built DLL.

The old fork never looked at the artifact: a green build only meant that
MSBuild exited 0, not that the binary contained a single translated glyph. A
mislabelled encoding (cl.exe reading the injected UTF-8 source with the system
ANSI code page) or a silently skipped injection both produce a DLL that builds
fine and renders nothing, so the check has to be done on bytes, not on logs.

What this checks
----------------
Every ``--expect-utf8`` value is encoded to UTF-8 and searched for as a raw
byte sequence in the file. Finding it proves two things at once:

* the translation reached the compiler (the injection ran), and
* it was encoded as UTF-8 in the binary (``/utf-8`` was in effect), because a
  mojibake build would store the same characters under a different byte
  sequence (typically the ANSI code page, or UTF-16 for wide literals).

Limitations, stated on purpose
------------------------------
* A byte match is necessary, not sufficient. It cannot prove that the string is
  reachable from the menu; it only proves the bytes are present. Use it as a
  tripwire for encoding/injection regressions, not as a functional test.
* A UTF-16 encoded literal would not match, which is intended: this build
  compiles the menu strings as narrow ``char`` literals.
* Compilers are allowed to drop unreferenced literals, so an assertion must
  name a string the menu actually displays. ``--expect-utf8`` values are
  therefore taken from dict_v10.json values, not invented.

Manifest mode (what the builds use)
-----------------------------------
``--expect-from`` reads the JSON that ``localize.py --manifest`` wrote during
the injection: every Chinese string that build actually put into the sources.
The check is a ratio, not a fixed list, so it keeps working when upstream
deletes or rewrites the menu a hard-coded sentence came from. Measured on the
2026-12-14 release (upstream c8603e54): of 1265 injected strings, 1170 are at
least MIN_PROBE_BYTES long and are probed, and 1168 of those are in the DLL
(99.8%); the two misses are std::format strings of a function the linker
dropped. A mojibake or skipped injection finds close to none, so the default
threshold of 90% separates the two cleanly. Only strings of at least
MIN_PROBE_BYTES UTF-8 bytes are probed: a 3-byte sequence (one CJK
character) turns up by chance in 30 MB of compressed font data, which would
let a broken build score hits.

Usage:
    python tools_cn/verify_binary.py --dll x64/Release/a/OptiScaler.dll \
        --expect-from dist/injected-strings.json
    python tools_cn/verify_binary.py --dll x64/Release/a/OptiScaler.dll \
        --expect-utf8 重投影设置 --expect-utf8 正在打开 ImGui
"""
import argparse
import json
import sys
from pathlib import Path

# Windows runners (and most non-Unix hosts) do not default stdout/stderr to
# UTF-8. The assertions below print the matched Chinese string, so without
# this reconfigure the whole step crashes with UnicodeEncodeError on a build
# that actually succeeded. Keep this at import time, before any print().
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# Three CJK characters. Shorter needles match random bytes too often.
MIN_PROBE_BYTES = 9


def find_all(haystack: bytes, needle: bytes) -> list:
    """Return every offset at which *needle* occurs in *haystack*."""
    offsets = []
    start = 0
    while True:
        idx = haystack.find(needle, start)
        if idx < 0:
            return offsets
        offsets.append(idx)
        start = idx + 1


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Assert that UTF-8 encoded Chinese strings are present in a "
                    "built OptiScaler.dll. Exits non-zero when any of them is "
                    "missing, which means the localization or the /utf-8 compile "
                    "flag did not take effect.")
    ap.add_argument("--dll", type=Path, required=True,
                    help="path to the built OptiScaler.dll")
    ap.add_argument("--expect-utf8", action="append", default=[], metavar="TEXT",
                    help="a string that must appear UTF-8 encoded in the binary "
                         "(repeatable)")
    ap.add_argument("--expect-utf16", action="append", default=[], metavar="TEXT",
                    help="a string that must appear UTF-16LE encoded in the binary "
                         "(repeatable; for wide-character literals)")
    ap.add_argument("--expect-from", type=Path, metavar="MANIFEST",
                    help="JSON written by localize.py --manifest; at least "
                         "--min-ratio of its strings (those of at least "
                         f"{MIN_PROBE_BYTES} UTF-8 bytes) must be in the binary")
    ap.add_argument("--min-ratio", type=float, default=0.9,
                    help="with --expect-from: share of probe strings that must be "
                         "present (default: 0.9)")
    ap.add_argument("--min-values", type=int, default=20,
                    help="with --expect-from: fewer probe strings than this means "
                         "the injection translated almost nothing (default: 20)")
    ap.add_argument("--show-bytes", action="store_true",
                    help="also print the expected byte sequence in hex")
    args = ap.parse_args()

    if not args.expect_utf8 and not args.expect_utf16 and args.expect_from is None:
        print("ERROR: at least one --expect-utf8, --expect-utf16 or --expect-from is "
              "required; an empty invocation would pass unconditionally", file=sys.stderr)
        return 2
    if not 0.0 < args.min_ratio <= 1.0:
        print(f"ERROR: --min-ratio must be in (0, 1], got {args.min_ratio}", file=sys.stderr)
        return 2
    if args.min_values < 1:
        print(f"ERROR: --min-values must be at least 1, got {args.min_values}", file=sys.stderr)
        return 2
    if not args.dll.is_file():
        print(f"ERROR: dll not found: {args.dll}", file=sys.stderr)
        return 2

    blob = args.dll.read_bytes()
    print(f"binary: {args.dll} ({len(blob)} bytes)")

    failures = 0

    for text in args.expect_utf8:
        needle = text.encode("utf-8")
        hits = find_all(blob, needle)
        if hits:
            shown = ", ".join(f"0x{o:X}" for o in hits[:5])
            extra = "" if len(hits) <= 5 else f" (+{len(hits) - 5} more)"
            print(f"  OK   utf-8  {text!r}  {len(needle)} bytes at {shown}{extra}")
        else:
            failures += 1
            print(f"  FAIL utf-8  {text!r} not found in the binary", file=sys.stderr)
            print(f"         expected bytes: {needle.hex(' ')}", file=sys.stderr)
            if args.show_bytes:
                print(f"         codepoints: {' '.join(f'U+{ord(c):04X}' for c in text)}",
                      file=sys.stderr)

    for text in args.expect_utf16:
        needle = text.encode("utf-16-le")
        hits = find_all(blob, needle)
        if hits:
            shown = ", ".join(f"0x{o:X}" for o in hits[:5])
            extra = "" if len(hits) <= 5 else f" (+{len(hits) - 5} more)"
            print(f"  OK   utf-16 {text!r}  {len(needle)} bytes at {shown}{extra}")
        else:
            failures += 1
            print(f"  FAIL utf-16 {text!r} not found in the binary", file=sys.stderr)
            print(f"         expected bytes: {needle.hex(' ')}", file=sys.stderr)

    if args.expect_from is not None:
        try:
            data = json.loads(args.expect_from.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"ERROR: could not read the manifest {args.expect_from}: {exc}",
                  file=sys.stderr)
            return 2
        values = data.get("values") if isinstance(data, dict) else data
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            print(f"ERROR: {args.expect_from} is not a localize.py --manifest file",
                  file=sys.stderr)
            return 2
        probes = sorted({v for v in values if len(v.encode("utf-8")) >= MIN_PROBE_BYTES})
        if len(probes) < args.min_values:
            failures += 1
            print(f"  FAIL manifest: only {len(probes)} probe string(s) of at least "
                  f"{MIN_PROBE_BYTES} UTF-8 bytes (need {args.min_values}); the "
                  f"injection translated almost nothing", file=sys.stderr)
        else:
            missing = [v for v in probes if v.encode("utf-8") not in blob]
            found = len(probes) - len(missing)
            ratio = found / len(probes)
            ok = ratio >= args.min_ratio
            stream = sys.stdout if ok else sys.stderr
            print(f"  {'OK  ' if ok else 'FAIL'} manifest {args.expect_from.name}: "
                  f"{found}/{len(probes)} injected strings present ({ratio:.1%}, "
                  f"need {args.min_ratio:.0%})", file=stream)
            for v in missing[:10]:
                print(f"         missing: {v!r}", file=stream)
            if len(missing) > 10:
                print(f"         ... and {len(missing) - 10} more", file=stream)
            if not ok:
                failures += 1

    if failures:
        print(f"binary verification FAILED ({failures} missing string(s))", file=sys.stderr)
        print("  A missing UTF-8 string means the localization ran but the source "
              "was not read as UTF-8 (check CL=/utf-8), or the injection step was "
              "skipped.", file=sys.stderr)
        return 1

    total = len(args.expect_utf8) + len(args.expect_utf16) + (args.expect_from is not None)
    print(f"binary verification OK ({total} check(s) passed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

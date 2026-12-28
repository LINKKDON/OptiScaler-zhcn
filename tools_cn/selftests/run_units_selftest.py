#!/usr/bin/env python3
"""Self test for whole-sentence keys and the drift report in localize.py.

Covers what run_drift_selftest.py does not: apply_units() (runs of adjacent
literals translated as one unit) and its precedence over fragment keys, the
measure_coverage() accounting for whole-sentence keys, and
write_drift_report(). Offline and fast, like the other self tests.

Usage:
    python tools_cn/selftests/run_units_selftest.py
"""
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import localize as L  # noqa: E402

SOURCE = r'''#include "menu_common.h"

void Menu()
{
    ShowTooltip("Line one,\n"
                "line two.\n" // a comment between the pieces
                "Tail");
    ImGui::Text("Line one,\n" /* inline */ "line two.\n");
    ImGui::Text("Solo");
    ImGui::Text("x" FMT "y");
    LOG_INFO("Line one,\n" "not shown");
    Combo("A", "B");
    ImGui::Text("Old wording there");
    ImGui::Text("Brand new text nobody translated");
    Config("lowLatencyFrame");
    LOG_WARN(
        "Multi line log message");
    ImGui::Text("Cont\
inued text");
    LoadFont("SegoeUI.ttf");
}
'''

TABLE = {
    "Line one,\nline two.\nTail": "第一行，\n第二行。\n结尾",
    "Line one,\nline two.\n": "第一行，\n第二行。\n",
    "Solo": "单独",
    "A": "甲",
    "B": "乙",
    "Tail": "残片",
    "xy": "不该出现",
    "Old wording here": "旧措辞",
}

failures = []


def check(cond: bool, what: str) -> None:
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        failures.append(what)


def joined_runs(text: str) -> list:
    return ["".join(v for _, _, v in run) for run in L.scan_runs(text)]


L.DICT = TABLE
out, n = L.apply_units(SOURCE)
runs = joined_runs(out)
check(n == 2, f"two stretches replaced (got {n})")
check(TABLE["Line one,\nline two.\nTail"] in runs, "3-piece tooltip became one translated string")
check(TABLE["Line one,\nline two.\n"] in runs, "2-piece run across an inline comment translated")
check(out.count("\n") == SOURCE.count("\n"), "line structure kept")
check("a comment between the pieces" in out and "/* inline */" in out, "comments kept")
check('"x" FMT "y"' in out, "literals split by a macro are not joined")
check("Line one,\nnot shown" in runs, "a run without a matching stretch is untouched")
check(not any("Cont" in v for r in L.scan_runs(SOURCE) for _, _, v in r),
      "a backslash-continued literal never joins a run")
out2, n2 = L.apply_units(out)
check(n2 == 0 and out2 == out, "apply_units is idempotent")

with tempfile.TemporaryDirectory() as tmp:
    menu = Path(tmp) / "OptiScaler" / "menu"
    menu.mkdir(parents=True)
    cpp = menu / "menu_common.cpp"
    cpp.write_text(SOURCE, encoding="utf-8", newline="\n")
    dict_path = Path(tmp) / "dict_v10.json"
    dict_path.write_text(json.dumps(TABLE, ensure_ascii=False), encoding="utf-8")

    data = L.measure_coverage(menu, dict_path)
    check(data["whole_sentence_keys"] == 2,
          f"coverage sees 2 whole-sentence keys (got {data['whole_sentence_keys']})")
    check(data["translated"] == 4,
          f"whole-sentence keys count only countable covered fragments (got {data['translated']})")

    report = Path(tmp) / "drift.md"
    todo_path = Path(tmp) / "todo.json"
    L.write_drift_report(menu, dict_path, report, todo_path)
    text = report.read_text(encoding="utf-8")
    check('"Old wording here"' in text and '"Old wording there"' in text,
          "reworded key is paired with the new upstream text")
    check('"Brand new text nobody translated"' in text, "untranslated literal is listed")
    check("not shown" not in text, "LOG_* literals are skipped")
    check("menu_common.h" not in text, "preprocessor literals are skipped")
    check("lowLatencyFrame" not in text, "identifiers are not listed as untranslated")
    check("Multi line log message" not in text, "multi-line LOG_* calls are skipped")
    check("SegoeUI.ttf" not in text, "file names are not listed as untranslated")
    check('"Solo"' not in text and "Tail" not in text, "translated literals are not listed")
    todo = json.loads(todo_path.read_text(encoding="utf-8"))
    check("Brand new text nobody translated" in todo and "Old wording there" in todo,
          "todo.json lists the untranslated units as keys")
    check(all(v == "" for v in todo.values()), "todo.json leaves every value empty")
    check("Solo" not in todo and "not shown" not in "".join(todo),
          "todo.json skips translated and LOG_* literals")

    L.apply_dict(cpp)
    final = cpp.read_text(encoding="utf-8")
    check("单独" in final and "甲" in final and "乙" in final, "fragment keys still applied")
    check("残片" not in final, "whole-sentence key wins over its fragment keys")
    check("不该出现" not in final, "literals split by a macro are never joined")
    check(final.count("\n") == SOURCE.count("\n"), "apply_dict keeps the line count")
    check(L.apply_dict(cpp) == 0, "second apply_dict reports 0 keys translated")
    shown = L.injected_values(cpp.read_text(encoding="utf-8"), set(TABLE.values()))
    check({"单独", "甲", "乙", TABLE["Line one,\nline two.\nTail"]} <= shown,
          "manifest lists the translations that are in the source")
    check("残片" not in shown and "不该出现" not in shown,
          "manifest skips translations that were never injected")

# Overlapping whole-sentence keys: injection and coverage must pick the same
# stretch, so neither can count a literal twice.
L.DICT = {"ab": "甲乙", "bc": "乙丙"}
out3, n3 = L.apply_units('T("a" "b" "c");\n')
check(n3 == 1 and '"甲乙" "" "c"' in out3, f"overlapping keys: the first stretch wins ({out3.strip()})")
check(L._stretch_hits(["a", "b", "c"], L.DICT) == [(0, 2)],
      "coverage walks overlapping keys the same way as the injection")

# A literal continued with backslash-newline is skipped up to its closing
# quote on the next line: the literals after it there still form one run,
# and nothing inside it is read as code.
cont = 'T("Cont\\\ninued" "x" "y");\n'
check(joined_runs(cont) == ["xy"],
      f"literals after a continued one form their own run ({joined_runs(cont)})")
L.DICT = {"xy": "甲乙"}
out4, n4 = L.apply_units(cont)
check(n4 == 1 and 'T("Cont\\\ninued" "甲乙" "");' in out4,
      "a run after a continued literal is translated, the literal itself is kept")

# check_dict: "100% is" / "50% of" are prose, not "% i" / "% o" conversions
# with the space flag; "% d" followed by a non-letter still is one.
check(L._conversions("Close to 100% is what you want") == [], "'100% is' is not a conversion")
check(L._conversions("50% of frames, 100% speed") == [],
      "'50% of' and '100% speed' are not conversions")
check(L._conversions("% d items, %5.1f ms, 100%%") == ["% d", "%5.1f"],
      "real conversions are still found")
with tempfile.TemporaryDirectory() as tmp:
    good = Path(tmp) / "good.json"
    good.write_text(json.dumps({"Close to 100% is fine": "接近 100%% 就好",
                                "%d of %s": "%d / %s"}, ensure_ascii=False),
                    encoding="utf-8", newline="\n")
    bad = Path(tmp) / "bad.json"
    bad.write_text(json.dumps({"Got %d frames": "收到若干帧"}, ensure_ascii=False),
                   encoding="utf-8", newline="\n")
    check(L.check_dict(good) == 0, "check_dict accepts '100% is' translated as '100%%'")
    check(L.check_dict(bad) == 1, "check_dict still rejects a dropped %d")

    # Case-only duplicate keys: upstream really does use both spellings, so the
    # pair may stay as long as it reads the same way. Two different translations
    # for one upstream label is a real inconsistency and must fail the check.
    same = Path(tmp) / "same-case.json"
    same.write_text(json.dumps({"ON": "开", "On": "开"}, ensure_ascii=False),
                    encoding="utf-8", newline="\n")
    mixed = Path(tmp) / "mixed-case.json"
    mixed.write_text(json.dumps({"Display Res. MV": "显示分辨率运动矢量",
                                 "Display res. MV": "显示分辨率 MV"},
                                ensure_ascii=False),
                     encoding="utf-8", newline="\n")
    check(L.check_dict(same) == 0,
          "check_dict tolerates case variants that share one translation")
    check(L.check_dict(same, strict_case_dup=True) == 1,
          "--strict-case-dup turns even the shared-translation pair into a failure")
    check(L.check_dict(mixed) == 1,
          "check_dict rejects case variants with different translations")

if failures:
    print(f"units selftest FAILED ({len(failures)} check(s))")
    sys.exit(1)
print("units selftest OK")

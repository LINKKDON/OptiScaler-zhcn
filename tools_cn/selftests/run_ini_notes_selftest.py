#!/usr/bin/env python3
"""Offline self-tests for localize_ini.py, render_notes.py, and localize.py fixes."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))

import localize  # noqa: E402
import localize_ini  # noqa: E402


def test_localize_ini_helpers() -> None:
    assert localize_ini.split_comment(";   hello world  ") == (";   ", "hello world", "  ")
    assert localize_ini.split_comment("Key=Value ; inline") is None
    assert localize_ini.split_comment("[Section]") is None
    assert localize_ini.split_comment("   ; indented") == ("   ; ", "indented", "")
    assert localize_ini.structure("0.0 to 1.0 - Default (auto) is 0.5") == (
        localize_ini.structure("0.0 到 1.0 - 默认（auto）为 0.5")
    )
    assert localize_ini.structure("Default is 0.5") != localize_ini.structure("Default is 0.8")
    assert localize_ini.compare_guard(
        ["[Sec]", "Foo=1", ";   Hello"],
        ["[Sec]", "Foo=1", ";   你好"],
    ) == []
    assert localize_ini.compare_guard(
        ["[Sec]", "Foo=1"],
        ["[Sec]", "Foo=2"],
    )
    assert localize_ini.compare_guard(
        [";   Hello"],
        ["; Hello"],
    )
    assert localize_ini.compare_guard(
        [";   Hello", ";   World"],
        [";   你好"],
    )


def test_localize_ini_check_dict_and_roundtrip() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        good = root / "dict_ok.json"
        good.write_text(
            json.dumps({"Hello world": "你好世界"}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        assert localize_ini.check_dict(good) == 0

        cases = {
            "bom": b"\xef\xbb\xbf{\"a\": \"b\"}\n",
            "crlf": b"{\"a\": \"b\"}\r\n",
            "non_str": b"{\"a\": 123}\n",
            "unstripped_key": b"{\" a\": \"b\"}\n",
            "unstripped_val": b"{\"a\": \"b \"}\n",
            "dup": b"{\"a\": \"b\", \"a\": \"c\"}\n",
            "newline_val": json.dumps({"a": "b\nc"}).encode("utf-8") + b"\n",
        }
        for name, raw in cases.items():
            bad = root / f"{name}.json"
            bad.write_bytes(raw)
            assert localize_ini.check_dict(bad) != 0, f"check_dict accepted {name}"

        ini = root / "in.ini"
        out = root / "out.ini"
        ini.write_text("[General]\r\n;   Hello world\r\nKey=1\r\n", encoding="utf-8", newline="")
        tool = TOOLS / "localize_ini.py"
        r1 = subprocess.run(
            [sys.executable, str(tool), "--ini", str(ini), "--dict", str(good), "--out", str(out)],
            capture_output=True, text=True, check=False,
        )
        assert r1.returncode == 0, r1.stderr
        assert out.read_bytes() == "[General]\r\n;   你好世界\r\nKey=1\r\n".encode("utf-8")

        r2 = subprocess.run(
            [sys.executable, str(tool), "--ini", str(ini), "--dict", str(good), "--out", str(out), "--check"],
            capture_output=True, text=True, check=False,
        )
        assert r2.returncode == 0, r2.stderr

        # Idempotency: re-running over the already localized output translates 0 lines.
        out2 = root / "out2.ini"
        r3 = subprocess.run(
            [sys.executable, str(tool), "--ini", str(out), "--dict", str(good), "--out", str(out2)],
            capture_output=True, text=True, check=False,
        )
        assert r3.returncode == 0, r3.stderr
        assert out2.read_bytes() == out.read_bytes()


def test_render_notes() -> None:
    tool = TOOLS / "render_notes.py"
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        tpl = root / "tpl.md"
        out = root / "notes.md"
        tpl.write_text("SHA={{SHA}} DROP={{MAX_DROP}}\n", encoding="utf-8", newline="\n")

        env_ok = dict(os.environ, SHA="abc123", MAX_DROP="25")
        r_ok = subprocess.run(
            [sys.executable, str(tool), "--template", str(tpl), "--out", str(out), "--require", "SHA", "MAX_DROP"],
            env=env_ok, capture_output=True, text=True, check=False,
        )
        assert r_ok.returncode == 0, r_ok.stderr
        assert out.read_text(encoding="utf-8") == "SHA=abc123 DROP=25\n"

        env_missing = dict(os.environ)
        env_missing.pop("MAX_DROP", None)
        env_missing["SHA"] = "abc123"
        r_miss = subprocess.run(
            [sys.executable, str(tool), "--template", str(tpl), "--out", str(out)],
            env=env_missing, capture_output=True, text=True, check=False,
        )
        assert r_miss.returncode != 0, "render_notes accepted missing MAX_DROP"


def test_localize_edges() -> None:
    # decode_c / encode_c boundary cases
    assert localize.decode_c(r"\00") == "\0"
    assert localize.decode_c(r"\07") == "\x07"
    assert localize.decode_c(r"\08") == "\0" + "8"
    assert localize.decode_c(r"\101") == "A"
    assert localize.decode_c(r"\17") == "\x0f"
    assert localize.decode_c(r"\777") == r"\777"
    assert localize.decode_c(r"\xAG") == "\nG"
    assert localize.decode_c(r"\x041") == "A"
    assert localize.decode_c(r"\x1FF") == r"\x1FF"
    assert localize.decode_c(r"\xZZ") == r"\x" + "ZZ"
    assert localize.decode_c(r"\u12") == r"\u" + "12"
    assert localize.decode_c(r"\uD800") == r"\uD800"
    assert localize.decode_c(r"\UFFFFFFFF") == r"\UFFFFFFFF"
    assert localize.encode_c("\a\b\f\v\0" + "1") == r"\a\b\f\v\0001"
    assert localize.encode_c("\0" + "a") == r"\0a"

    # Context override for "Light" vs theme selector
    old_dict = localize.DICT
    try:
        localize.DICT = {"Light": "浅色", "Strong": "强", "Dark": "深色", "AB": "X", "X": "Y"}
        with tempfile.TemporaryDirectory() as td:
            cpp = Path(td) / "menu_common.cpp"
            cpp.write_text(
                'const char* themes[] = { "Dark", "Light" };\n'
                'ImGui::CalcTextSize("Light").x + ImGui::CalcTextSize("Strong").x;\n'
                'if (ImGui::Button("Light")) {}\n',
                encoding="utf-8",
                newline="\n",
            )
            count = localize.apply_dict(cpp)
            text = cpp.read_text(encoding="utf-8")
            assert count == 5, f"expected 5 replacements, got {count}"
            assert '{ "深色", "浅色" }' in text
            assert 'CalcTextSize("轻").x + ImGui::CalcTextSize("强").x' in text
            assert 'Button("轻")' in text
            assert localize.apply_dict(cpp) == 0

            # Comment interference, same-line mixed, whitespace, extra arg, chained unit
            edge_cpp = Path(td) / "menu_common.cpp"
            edge_cpp.write_text(
                'const char *t = "Light"; // ImGui::Button("Light")\n'
                'const char *u = "Light"; if (ImGui::Button( "Light" , size )) {}\n'
                'const char *v = /* ImGui::Button( */ "Light";\n'
                'if (ImGui::Button(\n    "Light", size)) {}\n'
                "constexpr auto n = 1'000'000;\n"
                'if (ImGui::Button("Light")) {}\n'
                "constexpr auto h = 0xDE'AD;\n"
                "const char q = u8'a';\n"
                'if (ImGui::Button("Light")) {}\n'
                'const char *w = "A" "B";\n',
                encoding="utf-8",
                newline="\n",
            )
            edge_count = localize.apply_dict(edge_cpp)
            edge_text = edge_cpp.read_text(encoding="utf-8")
            assert 'const char *t = "浅色"; // ImGui::Button("Light")' in edge_text
            assert 'const char *u = "浅色"; if (ImGui::Button( "轻" , size )) {}' in edge_text
            assert 'const char *v = /* ImGui::Button( */ "浅色";' in edge_text
            assert 'if (ImGui::Button(\n    "轻", size)) {}' in edge_text
            assert "constexpr auto n = 1'000'000;\n" + 'if (ImGui::Button("轻")) {}' in edge_text
            assert "const char q = u8'a';\n" + 'if (ImGui::Button("轻")) {}' in edge_text
            assert 'const char *w = "X" "";' in edge_text
            assert edge_count == 8, f"expected 8 edge replacements, got {edge_count}: {edge_text!r}"
            # Stray apostrophe must stop at unescaped newline and not hide next line
            assert localize._mask_code_literals("auto a = '\nImGui::Button(\"Light\");") == (
                "auto a = '\nImGui::Button(\"     \");"
            )
            assert localize._is_digit_separator("1'000", 1)
            assert localize._is_digit_separator("0xDE'AD", 4)
            assert localize._is_digit_separator("0b10'10", 4)
            assert localize._is_digit_separator(".5'0", 2)
            assert localize._is_digit_separator("0x1p1'0", 5)
            assert localize._is_digit_separator("0x1p+1'0", 6)
            assert localize._is_digit_separator("1.5e-1'0", 6)
            assert localize._is_digit_separator("0'77", 1)
            assert localize._is_digit_separator("0'89.5", 1)
            assert not localize._is_digit_separator("1'a", 1)
            assert not localize._is_digit_separator("0b1'2", 3)
            assert not localize._is_digit_separator("0x1p1'a", 5)
            assert not localize._is_digit_separator("1a'2", 2)
            assert not localize._is_digit_separator("1a2", 1)
            assert not localize._is_digit_separator("0.'5", 2)
            assert not localize._is_digit_separator("0'89", 1)
            assert not localize._is_digit_separator("u8'a'", 2)
            assert not localize._is_digit_separator("L'a'", 1)
            assert not localize._is_digit_separator("if (c == '0')", 9)
            # strip_noncode() must not treat a digit separator as a char literal start
            stripped_sep = localize.strip_noncode("constexpr auto x = 1'000; // 'comment'\nImGui::Text(\"Dark\");")
            assert "'comment'" not in stripped_sep and 'ImGui::Text("Dark");' in stripped_sep
            # Remove the synthetic chain entry before asserting second-pass idempotency
            # (pass 1 deliberately skipped re-matching "X" emitted by apply_units).
            del localize.DICT["X"]
            assert localize.apply_dict(edge_cpp) == 0

            # Non-string value rejected by check_dict()
            bad_dict = Path(td) / "dict_v10.json"
            bad_dict.write_text('{"Hello": 42}\n', encoding="utf-8")
            assert localize.check_dict(bad_dict) != 0

            # strip_noncode() excludes commented / #if 0 literals from coverage & todo
            # while preserving live code after indented #else / #endif and nested branches.
            cov_menu = Path(td) / "menu"
            cov_menu.mkdir()
            (cov_menu / "menu_common.cpp").write_text(
                'void f() { ImGui::Text("Dark"); }\n'
                '// ImGui::Text("Light");\n'
                '  #if 0\n'
                'ImGui::Text("Strong");\n'
                'ImGui::Text("A" "B");\n'
                'ImGui::Text("UntranslatedInsideDisabled");\n'
                '    #if 1\n'
                'ImGui::Text("NestedInsideDisabled");\n'
                '    #else\n'
                'ImGui::Text("NestedElseInsideDisabled");\n'
                '    #endif\n'
                '  #endif\n'
                'void g() { ImGui::Text("On"); }\n'
                'void h() { ImGui::Text("New external string"); }\n',
                encoding="utf-8",
            )
            good_dict = Path(td) / "dict_v10.json"
            good_dict.write_text(
                json.dumps({"Dark": "深色", "Light": "浅色", "Strong": "强", "AB": "X", "On": "开"}, ensure_ascii=False),
                encoding="utf-8",
            )
            cov = localize.measure_coverage(cov_menu, good_dict)
            assert cov["translated"] == 1 and cov["total"] == 2 and cov["whole_sentence_keys"] == 0, (
                f"expected strict 1/2 with 0 whole-sentence hits, got {cov}"
            )
            todo_out = Path(td) / "todo.json"
            drift_out = Path(td) / "drift.md"
            localize.write_drift_report(cov_menu, good_dict, drift_out, todo_path=todo_out)
            todo_data = json.loads(todo_out.read_text(encoding="utf-8"))
            todo_text = json.dumps(todo_data, ensure_ascii=False)
            assert "UntranslatedInsideDisabled" not in todo_text, f"disabled literal leaked into todo: {todo_data}"
            assert "NestedInsideDisabled" not in todo_text, f"nested disabled literal leaked into todo: {todo_data}"
            assert "NestedElseInsideDisabled" not in todo_text, f"nested else disabled literal leaked into todo: {todo_data}"
            assert "New external string" in todo_data, f"live untranslated literal missing from todo: {todo_data}"

            # Coverage soft-drop & catastrophic floor (--soft-drop / --min-ratio)
            base_high = Path(td) / "baseline_high.json"
            cov_json = Path(td) / "cov.json"
            base_high.write_text(
                json.dumps({"upstream_sha": "0" * 40, "translated": 100, "total": 120,
                            "recorded_at": "2026-12-28T00:00:00+00:00", "note": "t"}),
                encoding="utf-8",
            )
            # Without --soft-drop: 1 vs 100 fails at default max_drop=20
            assert localize.run_coverage(cov_menu, good_dict, base_high, cov_json, max_drop=20) == 1
            # With --soft-drop and floor below actual (0.01 = 1): warns and passes
            assert localize.run_coverage(
                cov_menu, good_dict, base_high, cov_json, max_drop=20, soft_drop=True, min_ratio=0.01
            ) == 0
            cj = json.loads(cov_json.read_text(encoding="utf-8"))
            assert cj["below_soft_budget"] is True and cj["catastrophic_drop"] is False
            assert cj["min_ratio"] == 0.01 and cj["min_translated"] == 1
            # With --soft-drop and floor above actual (0.70 = 70): hard fails
            assert localize.run_coverage(
                cov_menu, good_dict, base_high, cov_json, max_drop=20, soft_drop=True, min_ratio=0.70
            ) == 1
            cj2 = json.loads(cov_json.read_text(encoding="utf-8"))
            assert cj2["catastrophic_drop"] is True and cj2["below_soft_budget"] is False
            assert cj2["min_translated"] == 70 and cj2["ratio_to_baseline"] == 0.01

            # Exact boundary & Decimal precision checks via temporary measure_coverage override
            orig_measure = localize.measure_coverage
            try:
                def _fake_cov(val: int, tot: int = 120):
                    return lambda _m, _d: {
                        "translated": val, "total": tot,
                        "percent": round(100.0 * val / tot, 1) if tot else 0.0,
                        "dictionary_entries": 5, "files": 1, "whole_sentence_keys": 0,
                    }
                # Strict mode: -20 passes, -21 fails
                localize.measure_coverage = _fake_cov(80)
                assert localize.run_coverage(cov_menu, good_dict, base_high, cov_json, max_drop=20) == 0
                localize.measure_coverage = _fake_cov(79)
                assert localize.run_coverage(cov_menu, good_dict, base_high, cov_json, max_drop=20) == 1
                # Exact Decimal ceiling: no 1e-12 epsilon bypass
                localize.measure_coverage = _fake_cov(70)
                assert localize.run_coverage(
                    cov_menu, good_dict, base_high, cov_json, max_drop=20,
                    soft_drop=True, min_ratio=0.7000000000005,
                ) == 1
                cj_prec = json.loads(cov_json.read_text(encoding="utf-8"))
                assert cj_prec["min_translated"] == 71 and cj_prec["catastrophic_drop"] is True
                assert cj_prec["below_soft_budget"] is False
                localize.measure_coverage = _fake_cov(0)
                assert localize.run_coverage(
                    cov_menu, good_dict, base_high, cov_json, max_drop=20,
                    soft_drop=True, min_ratio=1e-13,
                ) == 1
                cj_tiny = json.loads(cov_json.read_text(encoding="utf-8"))
                assert cj_tiny["min_translated"] == 1 and cj_tiny["catastrophic_drop"] is True
                # report_only overrides soft_drop and min_ratio
                localize.measure_coverage = _fake_cov(1)
                assert localize.run_coverage(
                    cov_menu, good_dict, base_high, cov_json, max_drop=20,
                    report_only=True, soft_drop=True, min_ratio=0.70,
                ) == 0
                cj_ro = json.loads(cov_json.read_text(encoding="utf-8"))
                assert cj_ro["catastrophic_drop"] is False and cj_ro["below_soft_budget"] is False
                # Real baseline 1554 with 0.70 floor => min_translated = 1088
                base_real = Path(td) / "baseline_real.json"
                base_real.write_text(
                    json.dumps({"upstream_sha": "0" * 40, "translated": 1554, "total": 2010,
                                "recorded_at": "2026-12-28T00:00:00+00:00", "note": "t"}),
                    encoding="utf-8",
                )
                localize.measure_coverage = _fake_cov(1088, 2010)
                assert localize.run_coverage(
                    cov_menu, good_dict, base_real, cov_json, max_drop=20,
                    soft_drop=True, min_ratio=0.70,
                ) == 0
                cj_1088 = json.loads(cov_json.read_text(encoding="utf-8"))
                assert cj_1088["min_translated"] == 1088 and cj_1088["below_soft_budget"] is True
                assert cj_1088["catastrophic_drop"] is False
                assert abs(cj_1088["ratio_to_baseline"] - (1088 / 1554)) < 1e-12
                localize.measure_coverage = _fake_cov(1087, 2010)
                assert localize.run_coverage(
                    cov_menu, good_dict, base_real, cov_json, max_drop=20,
                    soft_drop=True, min_ratio=0.70,
                ) == 1
                cj_1087 = json.loads(cov_json.read_text(encoding="utf-8"))
                assert cj_1087["min_translated"] == 1088 and cj_1087["catastrophic_drop"] is True
                assert cj_1087["below_soft_budget"] is False
                # Zero baseline => ratio_to_baseline is None (null in JSON)
                base_zero = Path(td) / "baseline_zero.json"
                base_zero.write_text(
                    json.dumps({"upstream_sha": "0" * 40, "translated": 0, "total": 0,
                                "recorded_at": "2026-12-28T00:00:00+00:00", "note": "t"}),
                    encoding="utf-8",
                )
                localize.measure_coverage = _fake_cov(0, 0)
                assert localize.run_coverage(
                    cov_menu, good_dict, base_zero, cov_json, max_drop=20,
                    soft_drop=True, min_ratio=0.70,
                ) == 0
                cj_zero = json.loads(cov_json.read_text(encoding="utf-8"))
                assert cj_zero["ratio_to_baseline"] is None and cj_zero["min_translated"] is None
                assert cj_zero["catastrophic_drop"] is False
            finally:
                localize.measure_coverage = orig_measure

            # Ensure reusable workflow checks catastrophic_drop before below_soft_budget
            wf_text = (TOOLS.parent / ".github" / "workflows" / "_build_zhcn_reusable.yml").read_text(encoding="utf-8")
            cat_idx = wf_text.index("$c.catastrophic_drop")
            soft_idx = wf_text.index("$c.below_soft_budget")
            assert cat_idx < soft_idx, "workflow must report catastrophic_drop before below_soft_budget"

            # build_font.collect_chars() must load CONTEXT_OVERRIDES from tool's HERE/localize.py
            # even when --dict points to an unrelated directory.
            import build_font
            ext_dict = Path(td) / "other" / "custom_dict.json"
            ext_dict.parent.mkdir()
            ext_dict.write_text(json.dumps({"Light": "浅色"}, ensure_ascii=False), encoding="utf-8")
            font_chars, _ = build_font.collect_chars(ext_dict)
            assert "轻" in font_chars, "CONTEXT_OVERRIDES char '轻' missing with external --dict path"
    finally:
        localize.DICT = old_dict


def main() -> int:
    test_localize_ini_helpers()
    test_localize_ini_check_dict_and_roundtrip()
    test_render_notes()
    test_localize_edges()
    print("ini/notes/localize edge self-test OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())

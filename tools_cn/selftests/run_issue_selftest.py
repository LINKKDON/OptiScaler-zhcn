#!/usr/bin/env python3
"""Offline self test for tools_cn/report_issue.py.

The real script talks to GitHub through the gh CLI. Here gh() is replaced by a
fake that records every call and answers `issue list` from a canned list, so
the open / update / comment / close decisions are pinned without a token or a
network connection.

Usage:
    python tools_cn/selftests/run_issue_selftest.py
"""
import json
import sys
import tempfile
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import report_issue as R  # noqa: E402

TITLE = "上游变化需要跟进汉化"
LABEL = "upstream-drift"
failures = []


def check(cond: bool, what: str) -> None:
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        failures.append(what)


class FakeGh:
    def __init__(self, issues, fail_on=None):
        self.issues, self.fail_on = issues, fail_on
        self.calls, self.bodies = [], []

    def __call__(self, *args, check=True):
        self.calls.append(list(args))
        if self.fail_on and list(args[:2]) == self.fail_on:
            raise RuntimeError("simulated gh failure")
        if "--body-file" in args:
            path = Path(args[args.index("--body-file") + 1])
            self.bodies.append(path.read_text(encoding="utf-8"))
        out = ""
        if args[:2] == ("issue", "list"):
            out = json.dumps(self.issues)
        elif args[:2] == ("issue", "create"):
            out = "https://github.com/o/r/issues/9\n"
        return types.SimpleNamespace(returncode=0, stdout=out, stderr="")

    def verbs(self):
        return [" ".join(c[:2]) for c in self.calls]


def run(argv, issues, fail_on=None):
    fake = FakeGh(issues, fail_on)
    R.gh = fake
    return R.main(argv), fake


with tempfile.TemporaryDirectory() as tmp:
    body = Path(tmp) / "issue.md"
    body.write_text("正文\n", encoding="utf-8")
    base = ["open", "--label", LABEL, "--title", TITLE, "--body-file", str(body)]

    rc, fake = run(base + ["--marker", "fail-abc"], [])
    check(rc == 0 and fake.verbs() == ["label create", "issue list", "issue create"],
          f"no open issue: label, list, create ({fake.verbs()})")
    create = fake.calls[-1]
    check(TITLE in create and LABEL in create, "create carries the title and the label")
    check(fake.bodies and fake.bodies[0].startswith("<!-- marker: fail-abc -->\n正文"),
          "the marker is stored at the top of the body")
    check("--force" not in fake.calls[0], "label create never overwrites an existing label")

    other = [{"number": 5, "title": "something else", "body": ""}]
    rc, fake = run(base + ["--marker", "fail-abc"], other)
    check("issue create" in fake.verbs() and "issue edit" not in fake.verbs(),
          "an open issue with the same label but another title is ignored")

    same = [{"number": 3, "title": TITLE, "body": "<!-- marker: fail-abc -->\nold"}]
    rc, fake = run(base + ["--marker", "fail-abc"], same)
    check(rc == 0 and fake.verbs() == ["label create", "issue list", "issue edit"],
          f"same marker: body refreshed, no comment ({fake.verbs()})")
    check(fake.calls[-1][2] == "3", "the existing issue number is edited")

    rc, fake = run(base + ["--marker", "fail-def"], same)
    check(fake.verbs()[-2:] == ["issue edit", "issue comment"],
          f"new marker: body refreshed and a comment added ({fake.verbs()})")

    rc, fake = run(base + ["--marker", "fail-def"], same, fail_on=["issue", "edit"])
    check(rc == 1, "a gh failure returns 1 instead of raising")

    close = ["close", "--label", LABEL, "--title", TITLE, "--comment", "已恢复"]
    rc, fake = run(close, [])
    check(rc == 0 and fake.verbs() == ["issue list"], "close without an open issue is a no-op")
    rc, fake = run(close, same)
    check(fake.verbs() == ["issue list", "issue comment", "issue close"]
          and fake.calls[-1][2] == "3", f"close comments and closes #3 ({fake.verbs()})")

long = R.fit("```text\n" + "x" * 70000)
check(len(long) <= R.BODY_LIMIT + 200, f"a long body is truncated (len {len(long)})")
check(long.count("```") % 2 == 0, "truncation keeps the code fences balanced")
det = R.fit("<details><summary>s</summary>\n\n```text\n" + "y" * 70000)
check(det.count("```") % 2 == 0 and det.count("<details>") == det.count("</details>"),
      "truncation inside <details> closes the fence and the details block")

if failures:
    print(f"issue selftest FAILED ({len(failures)} check(s))")
    sys.exit(1)
print("issue selftest OK")

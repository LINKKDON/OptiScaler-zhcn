#!/usr/bin/env python3
"""Open, update or close the one GitHub issue that tracks a recurring problem.

The workflows call this so a failure leaves something a maintainer actually
sees (GitHub notifies on issue activity; a red scheduled run is easy to miss),
and so a problem that persists for a week is one issue, not seven:

* ``open``  - look for the open issue with this label *and* this exact title.
  None: create it. One: replace its body (no notification) and, when
  ``--marker`` differs from the marker stored in the old body, add a short
  comment so subscribers hear that the situation changed.
* ``close`` - comment on and close that issue if it is open, otherwise no-op.

GitHub is reached through the gh CLI with GH_TOKEN / GH_REPO from the
environment, like every other gh call in the workflows; the token needs
``issues: write``. A failure is reported as a ::warning:: and exit code 1, it
never raises a traceback.

Usage:
    python tools_cn/report_issue.py open  --label L --title T --body-file B [--marker M]
    python tools_cn/report_issue.py close --label L --title T --comment C
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

# GitHub rejects issue bodies above 65536 characters; keep room for the marker
# and the truncation note.
BODY_LIMIT = 60000
MARKER_RE = re.compile(r"<!-- marker: (\S+) -->")


def gh(*args, check=True):
    proc = subprocess.run(["gh", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if check and proc.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:2])} failed with exit code "
                           f"{proc.returncode}: {proc.stderr.strip()}")
    return proc


def find_issue(label: str, title: str):
    out = gh("issue", "list", "--label", label, "--state", "open", "--limit", "100",
             "--json", "number,title,body").stdout
    for item in json.loads(out or "[]"):
        if item.get("title") == title:
            return item
    return None


def fit(body: str, marker: str = "") -> str:
    """Prefix the marker and cut the body to what GitHub accepts."""
    if marker:
        body = f"<!-- marker: {marker} -->\n{body}"
    if len(body) > BODY_LIMIT:
        body = body[:BODY_LIMIT]
        if body.count("```") % 2:
            body += "\n```"
        # A cut inside <details> would fold the truncation note away.
        body += "\n</details>" * max(0, body.count("<details>") - body.count("</details>"))
        body += "\n\n...（正文过长，已截断。完整内容见这次运行的 Step Summary 和 artifact）\n"
    return body


def cmd_open(a) -> int:
    marker = re.sub(r"\s+", "_", a.marker.strip())
    body = fit(Path(a.body_file).read_text(encoding="utf-8-sig"), marker)
    with tempfile.TemporaryDirectory(prefix="report-issue-") as td:
        tmp = Path(td) / "issue.md"
        tmp.write_text(body, encoding="utf-8", newline="\n")
        # No --force: a label a maintainer recoloured or re-described on the web is
        # left alone. create fails harmlessly when the label already exists (or on
        # an old gh / missing permission), and that must not stop the issue itself
        # from being filed.
        gh("label", "create", a.label, "--color", a.color, "--description",
           a.description, check=False)
        issue = find_issue(a.label, a.title)
        if issue is None:
            url = gh("issue", "create", "--title", a.title, "--label", a.label,
                     "--body-file", str(tmp)).stdout.strip()
            print(f"opened {url}")
            return 0
        number = str(issue["number"])
        old = MARKER_RE.search(issue.get("body") or "")
        gh("issue", "edit", number, "--body-file", str(tmp))
        print(f"updated the body of issue #{number}")
        if marker and (old is None or old.group(1) != marker):
            gh("issue", "comment", number, "--body",
               a.comment or f"情况有变化（`{marker}`），正文已更新。")
            print(f"commented on issue #{number}: marker {old.group(1) if old else '-'} -> {marker}")
        return 0


def cmd_close(a) -> int:
    issue = find_issue(a.label, a.title)
    if issue is None:
        print("no open issue to close")
        return 0
    number = str(issue["number"])
    gh("issue", "comment", number, "--body", a.comment)
    gh("issue", "close", number)
    print(f"closed issue #{number}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Open, update or close the single issue that tracks one "
                    "recurring workflow problem (identified by label + title).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_open = sub.add_parser("open", help="create the issue or refresh its body")
    p_close = sub.add_parser("close", help="close the issue if it is open")
    for p in (p_open, p_close):
        p.add_argument("--label", required=True)
        p.add_argument("--title", required=True)
    p_open.add_argument("--body-file", type=Path, required=True)
    p_open.add_argument("--marker", default="",
                        help="state id stored in the body; a change adds a comment")
    p_open.add_argument("--comment", default="",
                        help="comment text used when the marker changed")
    p_open.add_argument("--color", default="d93f0b")
    p_open.add_argument("--description", default="Opened and closed by a workflow")
    p_close.add_argument("--comment", required=True)
    a = ap.parse_args(argv)
    try:
        return cmd_open(a) if a.cmd == "open" else cmd_close(a)
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"::warning::issue reporting failed: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

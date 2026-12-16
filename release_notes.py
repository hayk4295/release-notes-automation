#!/usr/bin/env python3
"""Produce a Markdown draft from commit metadata without writing to Git."""

import argparse
import html
import json
import os
import re
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

CONVENTIONAL = re.compile(
    r"(?P<kind>[a-z][a-z0-9-]*)(?:\((?P<scope>[^()]+)\))?"
    r"(?P<bang>!)?: (?P<summary>\S.*)"
)
BREAKING_FOOTER = re.compile(r"^BREAKING(?: CHANGE|-CHANGE):\s*\S")
COMMIT_ID = re.compile(r"[0-9a-fA-F]{7,64}")
VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z._+-]{0,79}")
GROUPS = (
    "Breaking changes",
    "Features",
    "Fixes",
    "Performance",
    "Documentation",
    "Maintenance",
    "Other changes",
)
TYPES = {
    "feat": "Features",
    "fix": "Fixes",
    "perf": "Performance",
    "docs": "Documentation",
}
MAINTENANCE = {"build", "chore", "ci", "refactor", "style", "test"}


@dataclass(frozen=True)
class Commit:
    id: str
    subject: str
    body: str = ""


def validate(records):
    seen = set()
    commits = []
    for row, entry in enumerate(records, 1):
        if not isinstance(entry, dict):
            raise ValueError(f"Commit {row} must be an object")
        commit_id = entry.get("id")
        subject = entry.get("subject")
        body = entry.get("body", "")
        if not isinstance(commit_id, str) or not COMMIT_ID.fullmatch(commit_id):
            raise ValueError(f"Commit {row} needs a hexadecimal ID of 7 to 64 characters")
        commit_id = commit_id.lower()
        if commit_id in seen:
            raise ValueError(f"Commit {row} duplicates an earlier ID")
        if (
            not isinstance(subject, str)
            or not subject.strip()
            or len(subject) > 500
            or any(unicodedata.category(char)[0] == "C" or char in "\u2028\u2029"
                   for char in subject)
        ):
            raise ValueError(f"Commit {row} needs a printable, single-line subject (1–500 characters)")
        if not isinstance(body, str):
            raise ValueError(f"Commit {row} body must be a string")
        seen.add(commit_id)
        commits.append(Commit(commit_id, subject.strip(), body))
    return commits


def read_fixture(path):
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Could not read a UTF-8 JSON fixture") from exc
    if not isinstance(entries, list):
        raise ValueError("Fixture must be a JSON array")
    return validate(entries)


def git(repo, *args):
    # Do not inherit repository redirects or transport settings. The CLI never asks
    # for credentials or permits Git's missing-object lazy fetch.
    env = {key: val for key, val in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    command = [
        "git", "--no-pager", "-C", str(repo), "-c", "protocol.allow=never",
        "-c", "log.showSignature=false", *args,
    ]
    try:
        return subprocess.run(command, env=env, check=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=20).stdout.decode("utf-8")
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        raise ValueError(
            "Local Git could not read the requested commits; check the directory and refs"
        ) from exc


def read_git(repo, since, until):
    # Resolve through rev-parse before passing a range to the log subcommand.
    def resolve(ref):
        value = git(repo, "rev-parse", "--verify", "--end-of-options",
                    ref + "^{commit}").strip()
        if not COMMIT_ID.fullmatch(value):
            raise ValueError("Local Git did not return a valid commit ID")
        return value

    start, end = resolve(since), resolve(until)
    output = git(repo, "log", "--topo-order", "--no-merges", "--no-notes",
                 "--no-decorate", "-z", "--format=%H%x00%s%x00%b",
                 f"{start}..{end}", "--")
    if not output:
        return []
    if not output.endswith("\x00"):
        raise ValueError("Unexpected local Git log framing")
    fields = output[:-1].split("\x00")
    if len(fields) % 3:
        raise ValueError("Unexpected local Git log framing")
    return validate({"id": fields[i], "subject": fields[i + 1], "body": fields[i + 2]}
                    for i in range(0, len(fields), 3))


def classify(commit):
    match = CONVENTIONAL.fullmatch(commit.subject)
    footer = any(BREAKING_FOOTER.match(line) for line in commit.body.splitlines())
    if not match:
        return ("Breaking changes" if footer else "Other changes"), commit.subject
    kind, scope, bang, summary = match.group("kind", "scope", "bang", "summary")
    group = ("Breaking changes" if bang or footer else
             "Maintenance" if kind in MAINTENANCE else TYPES.get(kind, "Other changes"))
    return group, f"({scope}) {summary}" if scope else summary


def markdown_literal(value):
    # Escape input so a subject cannot add formatting, images, or HTML to a draft.
    return re.sub(r"([\\\x60*_[\]{}@#+!|~])", r"\\\1", html.escape(value, quote=False))


def render(commits, version, show_maintenance=False):
    groups = {title: [] for title in GROUPS}
    hidden = 0
    for commit in commits:
        group, summary = classify(commit)
        if group == "Maintenance" and not show_maintenance:
            hidden += 1
            continue
        groups[group].append(f"- {markdown_literal(summary)} (`{commit.id[:12]}`)")
    lines = [f"# Release {markdown_literal(version)}", ""]
    for title, items in groups.items():
        if items:
            lines.extend((f"## {title}", "", *items, ""))
    if not any(groups.values()):
        lines.extend(("No user-facing changes found in this range.", ""))
    if hidden:
        lines.extend((f"Maintenance commits omitted: {hidden}. "
                      "Use `--include-maintenance` to list them.", ""))
    return "\n".join(lines).rstrip("\n") + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--input", type=Path, metavar="FIXTURE.json")
    inputs.add_argument("--repo", type=Path, metavar="LOCAL_REPO")
    parser.add_argument("--from", dest="since", help="Exclude this local ref and its ancestors")
    parser.add_argument("--to", dest="until", help="Include history reachable from this local ref")
    parser.add_argument("--version", required=True, help="Heading label, e.g. v1.2.0")
    parser.add_argument("--include-maintenance", action="store_true")
    args = parser.parse_args(argv)
    if not VERSION.fullmatch(args.version):
        parser.error("--version must be a simple release label (1–80 characters)")
    if args.repo and not (args.since and args.until):
        parser.error("--repo requires both --from and --to")
    if args.input and (args.since is not None or args.until is not None):
        parser.error("--from and --to apply only to --repo")
    try:
        commits = read_fixture(args.input) if args.input else read_git(
            args.repo, args.since, args.until)
        notes = render(commits, args.version, args.include_maintenance)
    except (ValueError, OSError) as exc:
        print(f"release-notes: {exc}", file=sys.stderr)
        return 2
    sys.stdout.write(notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())

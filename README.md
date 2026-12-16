# Release Notes Automation

Turn a commit range into a reviewable Markdown release draft. The tool separates breaking changes from ordinary fixes and hides routine maintenance by default, so a small release isn't buried under CI and test commits. No dependencies beyond Python 3.9+; Git is optional for the fixture mode.

## Try the example

```sh
python3 release_notes.py --input commits.example.json --version v1.2.0
```

The included log is fictional data, not this repository's history. The draft puts the ISO date format and old export reader removal under **Breaking changes**, shows the leading-zero fix under **Fixes**, and counts one omitted test commit at the end.

To inspect an existing local checkout without changing its history:

```sh
python3 release_notes.py --repo /path/to/local/checkout \
  --from v1.1.0 --to HEAD --version v1.2.0 > draft-release.md
```

Replace the tags and paths with ones that exist locally. Both range endpoints are required; the draft covers commits reachable from `--to` but not `--from`, omitting merge commits. The tool does not fetch, tag, commit, push, or publish. The optional shell redirect above writes a draft file.

## Grouping rules

- A subject in the form `type(scope): summary` uses the last part as its description, retaining the optional scope. A `!` before the colon or a nonempty `BREAKING CHANGE:` / `BREAKING-CHANGE:` line in the body moves the commit to **Breaking changes**. It appears once, even if both signals are present.
- `feat`, `fix`, `perf`, and `docs` go into named sections. Unknown types and nonconventional subjects go into **Other changes**, rather than disappearing.
- `build`, `chore`, `ci`, `refactor`, `style`, and `test` go into **Maintenance**. The draft gives an omitted count by default; pass `--include-maintenance` to show them. Breaking changes override this filter.
- The fixture uses a UTF-8 JSON array of objects containing `id` (a unique hexadecimal string, 7–64 characters), `subject` (a printable, single-line string, no more than 500 characters), and optional `body` (a string). The tool preserves input order inside each group and shows at most 12 characters of each ID. It never publishes commit bodies or emails; it only looks in the body for a breaking-change marker.

The output is a draft. It does not infer business impact, pair a revert with an earlier commit, or deduplicate squash/cherry-pick messages. Check for sensitive subjects, repeated changes, and migrations before sharing. Refs and commit objects must already be available locally; the tool will fail rather than fetch missing objects. Invalid input exits with status 2 without writing a partial draft to standard output.

## Practice exercise

Add a fictional `feat(access): export reviewer notes` row to a copy of the example fixture. Generate the draft and locate **Features**. Then add `!` before the colon and compare drafts: the item should move to **Breaking changes** without being listed twice. Run once with `--include-maintenance` to check how the test commit is handled.

## Tests

```sh
python3 -m unittest -v
```

The local Git integration test makes a temporary disposable repository with test metadata, checks a range and verifies the same HEAD and a clean worktree afterward. It never touches your checkout and is skipped if Git isn't installed.

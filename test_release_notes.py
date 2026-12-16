import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import release_notes as notes

ROOT = Path(__file__).resolve().parent


def cli(*args):
    return subprocess.run([sys.executable, str(ROOT / "release_notes.py"), *args],
                          text=True, capture_output=True, check=False)


class ReleaseNotesTests(unittest.TestCase):
    def test_fixture_cli_groups_and_never_exposes_the_body(self):
        result = cli("--input", str(ROOT / "commits.example.json"), "--version", "v1.2.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("# Release v1.2.0\n"))
        self.assertIn("## Breaking changes\n\n- (exports) use ISO dates", result.stdout)
        self.assertIn("- remove the old reader", result.stdout)
        self.assertNotIn("old exports need the new reader", result.stdout)
        self.assertIn("## Fixes", result.stdout)
        self.assertIn("## Performance", result.stdout)
        self.assertIn("## Documentation", result.stdout)
        self.assertIn("## Other changes", result.stdout)
        self.assertIn("Maintenance commits omitted: 1", result.stdout)
        self.assertNotIn("## Maintenance", result.stdout)
        self.assertNotIn("## Features", result.stdout)

    def test_include_maintenance_does_not_demote_breaking_chore(self):
        commits = notes.read_fixture(ROOT / "commits.example.json")
        output = notes.render(commits, "v1.2.0", show_maintenance=True)
        self.assertIn("## Maintenance\n\n- cover imports", output)
        self.assertIn("- remove the old reader", output.split("## Fixes")[0])
        self.assertNotIn("omitted", output)

    def test_features_and_retained_input_order(self):
        commits = [
            notes.Commit("f000000", "feat(api): first item"),
            notes.Commit("a000000", "feat(api): second item"),
        ]
        output = notes.render(commits, "2027.01")
        self.assertIn("## Features", output)
        self.assertLess(output.index("first item"), output.index("second item"))

    def test_commit_text_is_rendered_as_literal_markdown(self):
        commit = notes.Commit("badcafe", "fix: <script> ![image](file) @someone `code`")
        output = notes.render([commit], "v1")
        self.assertNotIn("<script>", output)
        self.assertIn("&lt;script&gt;", output)
        self.assertIn(r"\!\[image\](file) \@someone \`code\`", output)

    def test_empty_and_maintenance_only_ranges_are_reported(self):
        self.assertIn("No user-facing changes", notes.render([], "v0"))
        only = [notes.Commit("1234567", "ci: run lint")]
        draft = notes.render(only, "v0")
        self.assertIn("No user-facing changes", draft)
        self.assertIn("omitted: 1", draft)

    def test_invalid_fixture_has_nonzero_exit_and_no_partial_draft(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = Path(folder) / "bad.json"
            entry = {"id": "abcdef0", "subject": "fix: test"}
            for values in (
                [entry, entry],
                [dict(entry, subject="split\u2028line")],
                [dict(entry, body=1)],
                {"commits": [entry]},
            ):
                with self.subTest(values=values):
                    fixture.write_text(json.dumps(values), encoding="utf-8")
                    result = cli("--input", str(fixture), "--version", "v1")
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("release-notes:", result.stderr)

    def test_sources_and_refs_have_to_match(self):
        self.assertEqual(cli("--repo", ".", "--version", "v1").returncode, 2)
        result = cli("--input", str(ROOT / "commits.example.json"),
                     "--from", "A", "--version", "v1")
        self.assertEqual(result.returncode, 2)


@unittest.skipUnless(shutil.which("git"), "Git executable not installed")
class GitIntegrationTests(unittest.TestCase):
    def test_git_cli_uses_the_given_range_and_leaves_head_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            env = {key: val for key, val in os.environ.items()
                   if not key.startswith("GIT_")}
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

            def run(*args):
                return subprocess.run(["git", "-C", folder, *args], env=env,
                                      check=True, text=True, capture_output=True).stdout

            run("init", "-q")
            run("config", "user.name", "Fixture Author")
            run("config", "user.email", "fixture@example.invalid")
            run("commit", "-q", "--allow-empty", "-m", "docs: history before release")
            run("tag", "start")
            run("commit", "-q", "--allow-empty", "-m", "feat(sync): add reconciliation")
            run("commit", "-q", "--allow-empty", "-m", "fix: update schema",
                "-m", "BREAKING-CHANGE: schema needs migration")
            head_before = run("rev-parse", "HEAD")
            result = cli("--repo", folder, "--from", "start", "--to", "HEAD", "--version", "v2")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("## Breaking changes\n\n- update schema", result.stdout)
            self.assertIn("## Features\n\n- (sync) add reconciliation", result.stdout)
            self.assertNotIn("history before release", result.stdout)
            self.assertEqual(run("rev-parse", "HEAD"), head_before)
            self.assertEqual(run("status", "--porcelain"), "")
            same = cli("--repo", folder, "--from", "HEAD", "--to", "HEAD", "--version", "v2")
            self.assertEqual(same.returncode, 0, same.stderr)
            self.assertIn("No user-facing changes", same.stdout)
            bad = cli("--repo", folder, "--from=--all", "--to", "HEAD", "--version", "v2")
            self.assertEqual(bad.returncode, 2)
            self.assertEqual(bad.stdout, "")


if __name__ == "__main__":
    unittest.main()

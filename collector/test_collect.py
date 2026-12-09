#!/usr/bin/env python3
"""Tests for the state-file rule in collect.py (status-translations#20, #21).

Standard library and git only. Run from the repository root:

    python3 -m unittest discover -s collector -p 'test_*.py'
"""

import os
import pathlib
import subprocess
import tempfile
import unittest

import collect

GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}

LECTURE = "---\ntitle: x\n---\n\n# Title\n\n## One\n\ntext\n\n### Sub\n\n## Two\n\ntext\n"


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, env=GIT_ENV, check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(repo, files, message):
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        git(repo, "add", name)
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def write_state(repo, slug, text):
    path = repo / ".translate" / "state" / f"{slug}.md.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class ReadState(unittest.TestCase):
    def test_flat_keys_quotes_nested_and_comments(self):
        with tempfile.TemporaryDirectory() as d:
            repo = pathlib.Path(d)
            write_state(repo, "intro", (
                "source-sha: a2a37636bb525ddcad0c82f6825bcd3287807c4b\n"
                'synced-at: "2026-10-19"\n'
                "model: some-model  # a comment\n"
                "section-count: 0\n"
                "# a whole-line comment\n"
                "reviewed:\n"
                "  source-sha: 0000000\n"))
            state = collect.read_state(repo, "intro")
            self.assertEqual(state["source-sha"], "a2a37636bb525ddcad0c82f6825bcd3287807c4b")
            self.assertEqual(state["synced-at"], "2026-10-19")
            self.assertEqual(state["model"], "some-model")
            self.assertEqual(state["section-count"], "0")
            self.assertEqual(state["reviewed"], "")  # the nested block is not read

    def test_quoted_values_with_trailing_comments(self):
        with tempfile.TemporaryDirectory() as d:
            repo = pathlib.Path(d)
            write_state(repo, "intro", (
                'source-sha: "a2a37636bb525ddcad0c82f6825bcd3287807c4b" # synced upstream\n'
                "synced-at: '2026-10-19'\t# single quotes, tab before the comment\n"
                'model: "a # inside quotes"\n'
                "mode: UPDATE\t# a tab before the comment\n"))
            state = collect.read_state(repo, "intro")
            self.assertEqual(state["source-sha"], "a2a37636bb525ddcad0c82f6825bcd3287807c4b")
            self.assertEqual(state["synced-at"], "2026-10-19")
            self.assertEqual(state["model"], "a # inside quotes")
            self.assertEqual(state["mode"], "UPDATE")

    def test_absent_and_symlinked_files_read_as_none(self):
        with tempfile.TemporaryDirectory() as d:
            repo = pathlib.Path(d)
            self.assertIsNone(collect.read_state(repo, "intro"))
            target = repo / "elsewhere.yml"
            target.write_text("source-sha: abcd\n")
            link = repo / ".translate" / "state" / "intro.md.yml"
            link.parent.mkdir(parents=True)
            link.symlink_to(target)
            self.assertIsNone(collect.read_state(repo, "intro"))


class SectionCount(unittest.TestCase):
    def test_counts_level_two_headings_after_front_matter(self):
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "x.md"
            path.write_text("---\n## a YAML comment, not a heading\n---\n" + LECTURE.split("---\n", 2)[2])
            self.assertEqual(collect.section_count(path), 2)
            self.assertIsNone(collect.section_count(pathlib.Path(d) / "absent.md"))


class StateStaleness(unittest.TestCase):
    """A source with three commits: the lecture is written (old), rewritten
    (new), then another file changes (later), so HEAD's lecture is `new`."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        root = pathlib.Path(self._dir.name)
        self.src, self.tgt = root / "src", root / "tgt"
        for repo in (self.src, self.tgt):
            repo.mkdir()
            git(repo, "init", "-q")
        self.old = commit(self.src, {"lectures/a.md": LECTURE}, "old")
        self.new = commit(self.src, {"lectures/a.md": LECTURE + "\nmore\n"}, "new")
        self.later = commit(self.src, {"lectures/b.md": LECTURE}, "later")
        commit(self.tgt, {"lectures/a.md": LECTURE}, "translation")

    def tearDown(self):
        self._dir.cleanup()

    def why(self, sha):
        return collect.state_staleness(self.src, self.tgt, "a", {"source-sha": sha})

    def test_current_when_the_file_is_unchanged_since_the_recorded_commit(self):
        self.assertIsNone(self.why(self.new))
        # a recorded commit that did not touch the file (a merge commit) is current
        self.assertIsNone(self.why(self.later))
        self.assertIsNone(self.why(self.later[:7]))

    def test_stale_when_the_file_changed_since_the_recorded_commit(self):
        self.assertEqual(self.why(self.old), "source")

    def test_stale_when_git_cannot_tell(self):
        self.assertEqual(self.why("deadbeefdeadbeef"), "source")  # not in the clone
        self.assertEqual(self.why("--output=/tmp/x"), "source")   # not an object name
        self.assertEqual(self.why(""), "source")
        tree = git(self.src, "rev-parse", "HEAD^{tree}")
        self.assertEqual(self.why(tree), "source")                # not a commit
        # renamed: the recorded commit has no file at this path
        renamed = collect.state_staleness(self.src, self.tgt, "b", {"source-sha": self.new})
        self.assertEqual(renamed, "source")

    def test_sections_differ_at_the_current_commit(self):
        commit(self.tgt, {"lectures/a.md": LECTURE.replace("## Two", "Two")}, "drop a heading")
        self.assertEqual(self.why(self.new), "sections")


if __name__ == "__main__":
    unittest.main()

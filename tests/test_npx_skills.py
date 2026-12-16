#!/usr/bin/env python3
"""Checks that every skill installs cleanly with `npx skills add` (vercel-labs/skills).

The CLI copies only a skill's own folder, so a skill must not link outside it, and it
installs under its frontmatter `name`. Run with no arguments to check this repo, or with
`--installed <dir>` to check skill folders an install wrote (e.g. a temp ~/.agents/skills).
"""

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
SKILLS = REPO / "skills"
# Antigravity reads only this many bytes of a SKILL.md.
MAX_SKILL_BYTES = 24000
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
PLUGIN_PREFIX = re.compile(r"\b(superpowers|agent-skills|mattpocock-skills):[a-z]")
MD_LINK = re.compile(r"\]\(([^)\s]+)\)")
PARENT_PATH = re.compile(r"(?<![\w.])(\.\./[\w./-]*[\w-])")
# The CLI drops these from an install; links into them are as broken as links outside.
IGNORED_PARTS = {"node_modules", ".git", "__pycache__"}
AGENT_LOADED_DIRS = ("skills", "agents", "commands", ".claude/commands", ".gemini/commands")
# A script calling a sibling by its own folder, e.g. "$here/sdd-repo".
SIBLING_CALL = re.compile(r"\$\{?(?:here|sdd)\}?/([\w.-]+)")
# `scripts/task-done` or `shared/tool-maps/` named in a skill's backticks.
DOCUMENTED_PATH = re.compile(r"`((?:scripts|shared)/[\w./-]+)")
# Paths inside fenced blocks are examples of the reader's project, not this skill's files.
FENCE = re.compile(r"^(```|~~~).*?^\1", re.S | re.M)


def skill_dirs(root):
    return sorted(p.parent for p in root.rglob("SKILL.md")
                  if not IGNORED_PARTS & set(p.parts))


def frontmatter(skill_md):
    text = skill_md.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise ValueError("no frontmatter")
    end = text.index("\n---", 4)
    return yaml.safe_load(text[4:end]) or {}


def is_internal(skill_dir):
    # The CLI installs these only when named; they are unfinished and not vouched for here.
    meta = frontmatter(skill_dir / "SKILL.md").get("metadata") or {}
    return str(meta.get("internal", "")).lower() in {"true", "1"}


def link_problems(skill_dir):
    """Relative links in a skill's Markdown that leave its folder or point at nothing."""
    problems = []
    for md in skill_dir.rglob("*.md"):
        text = FENCE.sub("", md.read_text(encoding="utf-8", errors="replace"))
        targets = [t for t in MD_LINK.findall(text)
                   if not re.match(r"^([a-z]+:|#|/|<)", t)]
        targets += PARENT_PATH.findall(text)
        for target in targets:
            path = target.split("#")[0]
            if not path or "$" in path or "{" in path or "<" in path:
                continue
            resolved = (md.parent / path).resolve()
            rel = md.relative_to(skill_dir.parent)
            if not resolved.is_relative_to(skill_dir.resolve()):
                problems.append(f"{rel}: '{target}' leaves the skill folder")
            elif not resolved.exists():
                problems.append(f"{rel}: '{target}' points at nothing")
    return problems


class RepoSkills(unittest.TestCase):
    def test_no_root_skill_md(self):
        # A root SKILL.md makes the CLI return that one skill and hide the rest.
        self.assertFalse((REPO / "SKILL.md").exists())

    def test_frontmatter(self):
        names = {}
        for d in skill_dirs(SKILLS):
            with self.subTest(skill=str(d.relative_to(REPO))):
                meta = frontmatter(d / "SKILL.md")
                name, desc = meta.get("name"), meta.get("description")
                self.assertIsInstance(name, str)
                self.assertIsInstance(desc, str)
                self.assertEqual(name, d.name, "name must equal the folder")
                self.assertRegex(name, NAME)
                self.assertLessEqual(len(name), 64)
                self.assertTrue(0 < len(desc) <= 1024, "description 1-1024 chars")
                self.assertNotIn(name, names, f"also at {names.get(name)}")
                names[name] = d

    def test_skill_md_size(self):
        for d in skill_dirs(SKILLS):
            with self.subTest(skill=d.name):
                self.assertLess((d / "SKILL.md").stat().st_size, MAX_SKILL_BYTES)

    def test_links_stay_in_skill(self):
        problems = [p for d in skill_dirs(SKILLS) if not is_internal(d)
                    for p in link_problems(d)]
        self.assertEqual(problems, [])

    def test_executing_plans_installs_alone(self):
        # `npx skills add --skill obra-executing-plans` copies only that folder, so nothing
        # it links, names or calls may live in a sibling skill or elsewhere in the repo.
        source = SKILLS / "obra-executing-plans"
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp) / ".agents" / "skills" / "obra-executing-plans"
            shutil.copytree(source, installed,
                            ignore=shutil.ignore_patterns(*IGNORED_PARTS))
            self.assertEqual(
                link_problems(installed) + documented_path_problems(installed)
                + sibling_helper_problems(installed), [])

    def test_bare_skill_names(self):
        # Only what an agent loads; READMEs show `/plugin:command` syntax users type,
        # and release notes are history.
        hits = []
        roots = [REPO / d for d in AGENT_LOADED_DIRS if (REPO / d).is_dir()]
        for f in (f for root in roots for f in root.rglob("*")):
            if f.is_file() and f.suffix in {".md", ".toml"} and not IGNORED_PARTS & set(f.parts):
                for n, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
                    # Hermes registers the skills under the plugin's namespace: `skill_view` ids are code.
                    if "skill_view(" in line:
                        continue
                    if PLUGIN_PREFIX.search(line):
                        hits.append(f"{f.relative_to(REPO)}:{n}")
        self.assertEqual(hits, [], "name other skills by bare name")

    def test_synced_copies_match(self):
        syncs = [REPO / "scripts" / n for n in ("sync-shared-files.js", "sync-shared-references.js")]
        sync = next((s for s in syncs if s.exists()), None)
        if sync is None:
            self.skipTest("no shared files")
        result = subprocess.run(["node", str(sync), "--check"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


def sibling_helper_problems(skill_dir):
    """Helpers a skill's scripts call through their own folder that are not in the skill."""
    problems = []
    for script in (skill_dir / "scripts").glob("*"):
        text = script.read_text(encoding="utf-8", errors="replace")
        for helper in SIBLING_CALL.findall(text):
            if not (script.parent / helper).exists():
                problems.append(f"scripts/{script.name}: calls '{helper}', which is not installed")
    return problems


def documented_path_problems(skill_dir):
    """Files SKILL.md names under scripts/ or shared/ that the skill folder lacks."""
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    paths = {m.rstrip("/") for m in DOCUMENTED_PATH.findall(text)}
    return [f"SKILL.md: '{p}' is not installed" for p in sorted(paths)
            if not (skill_dir / p).exists()]


def check_installed(root):
    problems = [p for d in skill_dirs(Path(root)) for p in link_problems(d)]
    print(f"{len(skill_dirs(Path(root)))} skills installed under {root}")
    for p in problems:
        print("  " + p)
    return 1 if problems else 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--installed":
        sys.exit(check_installed(sys.argv[2]))
    unittest.main()

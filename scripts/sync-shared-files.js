#!/usr/bin/env node
// Copies files that one skill takes from another into the skill that uses them.
// Installers such as `npx skills` copy only a skill's own folder, so a skill must
// carry everything it reads or runs. Edit the source, then run this script.
//
// Usage: node scripts/sync-shared-files.js [--check]
//   --check writes nothing, lists missing or differing copies and exits 1.

import { chmodSync, existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');

const copy = (file, fromDir, toDir) => ({
  source: `skills/${fromDir}/${file}`,
  destination: `skills/${toDir}/${file}`,
});

const toolMaps = ['antigravity', 'claude-code', 'codex', 'gemini', 'hermes', 'muse', 'pi']
  .map((harness) => `${harness}-tools.md`);

const SHARED_FILES = [
  copy('code-reviewer.md', 'obra-requesting-code-review', 'obra-executing-plans/shared'),
  copy('code-reviewer.md', 'obra-requesting-code-review', 'obra-subagent-driven-development/shared'),
  // The scripts find each other as siblings, so they all land beside task-start and task-done.
  ...['review-package', 'sdd-repo', 'sdd-workspace', 'task-brief']
    .map((file) => copy(file, 'obra-subagent-driven-development/scripts', 'obra-executing-plans/scripts')),
  ...toolMaps.map((file) => copy(file, 'obra-using-superpowers/references', 'obra-executing-plans/shared/tool-maps')),
  ...['codex-tools.md', 'gemini-tools.md']
    .map((file) => copy(file, 'obra-using-superpowers/references', 'obra-writing-skills/shared')),
];

const args = process.argv.slice(2);
if (args.some((arg) => arg !== '--check')) {
  console.error('usage: sync-shared-files.js [--check]');
  process.exit(2);
}
const check = args.includes('--check');

// Windows file systems carry no executable bit to compare.
const executable = (path) => process.platform !== 'win32' && (statSync(path).mode & 0o111) !== 0;

let stale = 0;
for (const { source, destination } of SHARED_FILES) {
  const from = join(root, source);
  const to = join(root, destination);
  let problem = null;
  if (!existsSync(to)) problem = 'missing';
  else if (!readFileSync(from).equals(readFileSync(to))) problem = 'differs';
  else if (executable(from) !== executable(to)) problem = 'executable bit differs';
  if (!problem) continue;

  stale += 1;
  if (check) {
    console.log(`${problem}: ${destination} (source: ${source})`);
  } else {
    mkdirSync(dirname(to), { recursive: true });
    writeFileSync(to, readFileSync(from));
    chmodSync(to, statSync(from).mode & 0o777);
    console.log(`copied: ${source} -> ${destination}`);
  }
}

if (check && stale > 0) {
  console.log('Run: node scripts/sync-shared-files.js');
  process.exit(1);
}

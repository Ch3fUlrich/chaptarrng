import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

import {
  formatCuratedNotes,
  hasExplicitNoReleaseNote,
  parseReleaseNote,
  prepareReleaseBodies,
  readReleaseNotes,
} from './release-notes.mjs';

const pullRequestTemplate = fs.readFileSync(
  new URL('../.github/pull_request_template.md', import.meta.url),
  'utf8'
);

test('the default unchecked internal-only option is not an opt-out', () => {
  assert.equal(hasExplicitNoReleaseNote(pullRequestTemplate), false);
});

test('the checked internal-only option is an explicit opt-out', () => {
  const checkedTemplate = pullRequestTemplate.replace(
    '- [ ] This change is internal-only',
    '- [x] This change is internal-only'
  );

  assert.equal(hasExplicitNoReleaseNote(checkedTemplate), true);
});

test('a standalone release-note trailer is accepted', () => {
  assert.equal(hasExplicitNoReleaseNote('release-note: none'), true);
});

test('the undocumented release-note:none spelling is rejected', () => {
  assert.equal(hasExplicitNoReleaseNote('release-note:none'), false);
});

test('release-note markers inside HTML comments are ignored', () => {
  assert.equal(hasExplicitNoReleaseNote('<!-- release-note: none -->'), false);
  assert.equal(hasExplicitNoReleaseNote('<!-- release-note: none'), false);
});

test('release-note markers inside fenced code examples are ignored', () => {
  assert.equal(hasExplicitNoReleaseNote('```text\nrelease-note: none\n```'), false);
  assert.equal(hasExplicitNoReleaseNote('~~~\nrelease-note: none\n~~~'), false);
});

test('the CodeQL internal-note marker remains supported', () => {
  assert.equal(hasExplicitNoReleaseNote('release-note-none-codeql-action'), true);
});

test('release-note fragments are read from the exact commit, not the working tree', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'chaptarr-release-note-ref-'));
  const relativePath = 'release-notes/exact-head.md';
  const noteContent = [
    '---',
    'category: fixed',
    'audience: users',
    'area: metadata',
    'action: none',
    'breaking: false',
    '---',
    'Search terms stay out of logs when a metadata lookup fails.',
    '',
  ].join('\n');

  const git = (...args) => execFileSync('git', args, { cwd: root, stdio: 'ignore' });

  try {
    git('init', '-q');
    git('config', 'user.name', 'Release note test');
    git('config', 'user.email', 'release-note-test@example.invalid');
    fs.mkdirSync(path.join(root, 'release-notes'));
    fs.writeFileSync(path.join(root, relativePath), noteContent);
    git('add', relativePath);
    git('commit', '-q', '-m', 'add test release note');
    const head = execFileSync('git', ['rev-parse', 'HEAD'], { cwd: root, encoding: 'utf8' }).trim();
    fs.rmSync(path.join(root, relativePath));

    const { notes, errors } = readReleaseNotes([{ status: 'A', file: relativePath }], { ref: head, cwd: root });

    assert.deepEqual(errors, []);
    assert.equal(notes.length, 1);
    assert.match(notes[0].body, /Search terms stay out of logs/u);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('a correction fragment preserves direct fork credit without claiming upstream attribution', () => {
  const oldFragment = 'release-notes/2026-12-30-community-contribution-credits.md';
  const correctionFragment = 'release-notes/2026-12-30-upstream-attribution-correction.md';
  const output = formatCuratedNotes([
    {
      file: oldFragment,
      category: 'changed',
      area: 'community-contributions',
      action: 'none',
      breaking: false,
      body: 'This release credits a contributor for the two imported behaviors.',
    },
    {
      file: correctionFragment,
      category: 'changed',
      area: 'community-contributions',
      action: 'none',
      breaking: false,
      supersedes: oldFragment,
      body: 'Credit [@ncbudd](https://github.com/ncbudd) for the series-number sidecar fix in [PR #351](https://github.com/snapetech-org/chaptarrng/pull/351). Their report and proposed fix in closed [PR #188](https://github.com/snapetech-org/chaptarrng/pull/188) informed narratorless pinned imports; ChaptarrNG integrated the behavior after validation. Both PRs are from ChaptarrNG, not upstream Chaptarr.',
    },
  ]);

  assert.match(output, /@ncbudd/u);
  assert.match(output, /PR #351/u);
  assert.match(output, /PR #188/u);
  assert.match(output, /Both PRs are from ChaptarrNG, not upstream Chaptarr/u);
  assert.doesNotMatch(output, /no upstream attribution/u);
});

test('a release-note correction can supersede only another release-note fragment', () => {
  const correction = parseReleaseNote(
    'release-notes/correction.md',
    [
      '---',
      'category: changed',
      'audience: operators',
      'area: attribution',
      'action: none',
      'breaking: false',
      'supersedes: ../UPSTREAM_ATTRIBUTION.md',
      '---',
      'This correction points to a source outside the release-note directory.',
    ].join('\n')
  );

  assert.ok(
    correction.errors.includes(
      'supersedes must name a different release-note fragment path'
    )
  );
});

test('tagged legacy fragments normalize without changing their source files', () => {
  const legacyNotes = [
    {
      file: 'release-notes/20261120-chocolatey-zip-extraction.md',
      category: 'fixed',
      audience: ['users', 'operators'],
      area: 'windows-installer',
    },
    {
      file: 'release-notes/20261120-release-version-sync.md',
      category: 'fixed',
      audience: ['operators'],
      area: 'release-pipeline',
    },
  ];

  for (const expected of legacyNotes) {
    const source = fs.readFileSync(new URL('../' + expected.file, import.meta.url), 'utf8');
    const note = parseReleaseNote(expected.file, source);

    assert.deepEqual(note.errors, []);
    assert.equal(note.category, expected.category);
    assert.deepEqual(note.audience, expected.audience);
    assert.equal(note.area, expected.area);
    assert.equal(note.action, 'none');
    assert.equal(note.breaking, false);
    assert.ok(note.body.length >= 30 && note.body.length <= 400);
  }

  assert.deepEqual(
    parseReleaseNote('release-notes/other-legacy.md', '### Fixed\n\n- A legacy note.').errors,
    ['must contain YAML frontmatter delimited by ---']
  );
});

test('release bodies below the limit retain the complete changelog', () => {
  const changelog = '# Changelog\n\n## 0.9.978\n\n- Fixed one issue.\n';
  const bodies = prepareReleaseBodies(changelog, '### User-facing changes\n\n- One fix.', {
    maxLength: 500,
    overflowAssetName: 'chaptarrng-v0.9.978-full-changelog.md',
  });

  assert.equal(bodies.overflowed, false);
  assert.equal(bodies.releaseBody, bodies.fullBody);
  assert.match(bodies.releaseBody, /One fix/u);
  assert.match(bodies.releaseBody, /Fixed one issue/u);
});

test('oversized release bodies retain curated notes and attach the complete changelog', () => {
  const changelog = '# Changelog\n\n## 0.9.978\n\n' + '- Commit detail.\n'.repeat(100);
  const bodies = prepareReleaseBodies(
    changelog,
    '### User-facing changes\n\n- Migration and rollback are ready.',
    {
      maxLength: 300,
      overflowAssetName: 'chaptarrng-v0.9.978-full-changelog.md',
    }
  );

  assert.equal(bodies.overflowed, true);
  assert.ok(bodies.releaseBody.length <= 300);
  assert.match(bodies.releaseBody, /Migration and rollback are ready/u);
  assert.match(bodies.releaseBody, /chaptarrng-v0\.9\.978-full-changelog\.md/u);
  assert.match(bodies.fullBody, /Commit detail/u);
  assert.ok(bodies.fullBody.length > bodies.releaseBody.length);
});

test('oversized curated notes fail instead of being silently truncated', () => {
  assert.throws(
    () =>
      prepareReleaseBodies('# Changelog\n\n## 0.9.978\n\n' + 'x'.repeat(500), 'y'.repeat(500), {
        maxLength: 200,
        overflowAssetName: 'chaptarrng-v0.9.978-full-changelog.md',
      }),
    /Curated release notes exceed/u
  );
});

import assert from 'node:assert/strict';
import test from 'node:test';
import { readingPlan, sharePlan } from './readingPlan.js';
test('omnibus, uncertainty and edits survive catalogue refresh without silently requesting a new edition', () => {
  const books = ['1', '2', '3', '4'].map((position) => ({
    position,
    title: 'v' + position,
    foreignBookId: 'gr:' + position
  }));
  const plan = {
    buffer: 3,
    entries: {
      'work/gr:1': { status: 'finished' },
      'work/gr:2': { status: 'full', source: 'collection' },
      'work/gr:3': { status: 'partial', source: 'collection' }
    }
  };
  const result = readingPlan(books, plan);
  assert.deepEqual(result.next.map((r) => r.title), ['v2', 'v3']);
  assert.match(result.stop, /v4/);
  assert.deepEqual(JSON.parse(sharePlan(result.next, 'ebook', 'en')).works, [
    { id: 'gr:3', title: 'v3' }
  ]);
  assert.deepEqual(readingPlan(books, { ...plan, paused: true }).next, []);
  plan.entries['work/gr:3'].snapshot = 'old';
  assert.deepEqual(readingPlan(books, plan).gaps, []);
  assert.deepEqual(readingPlan([...books, books[1]], plan).next, []);
});

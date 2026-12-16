import { readingPlan, sharePlan } from './readingPlan';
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
  expect(result.next.map((r) => r.title)).toEqual(['v2', 'v3']);
  expect(result.stop).toContain('v4');
  expect(JSON.parse(sharePlan(result.next, 'ebook', 'en')).works).toEqual([
    { id: 'gr:3', title: 'v3' }
  ]);
  expect(readingPlan(books, { ...plan, paused: true }).next).toEqual([]);
  plan.entries['work/gr:3'].snapshot = 'old';
  expect(readingPlan(books, plan).gaps).toEqual([]);
  expect(readingPlan([...books, books[1]], plan).next).toEqual([]);
});

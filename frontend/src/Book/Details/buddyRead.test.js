import { code, merge, receive, send, unlocked } from './reactionExchange';
test('reaction exchange binds the edition, hides future chapters and never re-shares private fields', () => {
  const key = code('123-4');
  const mine = { chapter: 4, name: 'A', text: '🐉', mine: true };
  const raw = send(key, [mine]);
  expect(() => receive(raw, 'other')).toThrow();
  const received = receive(raw, key);
  expect(received[0].mine).toBeUndefined();
  expect(merge(received, received)).toHaveLength(1);
  expect(unlocked(received, 3)).toEqual([]);
  expect(unlocked(received, 4)[0].text).toBe(mine.text);
});

import assert from 'node:assert/strict';
import test from 'node:test';
import { code, merge, receive, send, unlocked } from './reactionExchange.js';
test('reaction exchange binds the edition, hides future chapters and never re-shares private fields', () => {
  const key = code('123-4');
  const mine = { chapter: 4, name: 'A', text: '🐉', mine: true };
  const raw = send(key, [mine]);
  assert.throws(() => receive(raw, 'other'));
  assert.throws(() => receive('x'.repeat(100001), key));
  assert.throws(() => receive(send(key, [{ ...mine, chapter: 0 }]), key));
  const received = receive(raw, key);
  assert.equal(received[0].mine, undefined);
  assert.equal(merge(received, received).length, 1);
  assert.deepEqual(unlocked(received, 3), []);
  assert.deepEqual(unlocked(received, 4)[0].text, mine.text);
});

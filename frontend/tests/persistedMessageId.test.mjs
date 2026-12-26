import test from 'node:test';
import assert from 'node:assert/strict';
import { idFromHistory, idFromSaved, canSubmitFeedback } from '../src/utils/persistedMessageId.js';

test('history supports exact long string and safe old backend id', () => {
  assert.equal(idFromHistory({ id: 42 }), '42');
  assert.equal(idFromHistory({ id: 9007199254740992, persistedMessageId: '9007199254740993' }), '9007199254740993');
  assert.equal(idFromHistory({ id: 9007199254740992 }), null);
});

test('saved is the only SSE event granting a persisted id', () => {
  assert.equal(idFromSaved({ type: 'end', messageId: 42 }), null);
  assert.equal(idFromSaved({ type: 'saved', messageId: 0 }), null);
  assert.equal(idFromSaved({ type: 'saved', messageId: 42 }), '42');
  assert.equal(idFromSaved({ type: 'saved', messageId: 9007199254740992, persistedMessageId: '9007199254740993' }), '9007199254740993');
  assert.equal(idFromSaved({ type: 'saved', persistedMessageId: '9223372036854775808' }), null);
});

test('unsaved aborted and user messages do not show feedback', () => {
  const temporary = { id: Date.now(), role: 'assistant', isStreaming: false };
  assert.equal(canSubmitFeedback(temporary), false);
  assert.equal(canSubmitFeedback({ ...temporary, persistedMessageId: '42', isStreaming: true }), false);
  assert.equal(canSubmitFeedback({ ...temporary, role: 'user', persistedMessageId: '42' }), false);
  assert.equal(canSubmitFeedback({ ...temporary, persistedMessageId: '42' }), true);
});

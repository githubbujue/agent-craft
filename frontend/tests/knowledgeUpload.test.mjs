import test from 'node:test';
import assert from 'node:assert/strict';
import { KNOWLEDGE_UPLOAD_ACCEPT, uploadErrorMessage } from '../src/utils/knowledgeUpload.js';

test('upload accept only advertises supported and OCR formats', () => {
  assert.deepEqual(KNOWLEDGE_UPLOAD_ACCEPT.split(','), ['.txt','.md','.pdf','.docx','.png','.jpg','.jpeg']);
});
test('only safe fixed upload errors are rendered', () => {
  const unsafe = 'synthetic hidden server path';
  for (const status of [400, 413, 415, 500]) {
    const msg = uploadErrorMessage({response: {status, data: {message: unsafe}}, message: unsafe});
    assert.ok(!msg.includes(unsafe));
    if (status === 413) assert.match(msg, /大小限制/);
    if (status === 415) assert.match(msg, /不支持/);
  }
});

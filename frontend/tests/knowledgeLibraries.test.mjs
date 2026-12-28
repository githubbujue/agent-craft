import { test } from 'node:test';
import assert from 'node:assert/strict';
import { availableLibraries, canManageLibrary, scopedSelection, libraryLabel, sourceLibraryLabel, knowledgeForm, MAX_KB_SELECTION, scopeRequest, ordinaryDocumentStatus, canDeleteOrdinaryDocument } from '../src/utils/knowledgeLibraries.js';
import userAxios, { knowledgeAPI, chatAPI } from '../src/api/index.js';
import adminAxios, { knowledgeManagementAPI } from '../src/api/admin.js';

const shared = { id: 1, visibility: 'SHARED', ownerId: null, status: 'ACTIVE', name: '默认共享库' };
const own = { id: 2, visibility: 'PERSONAL', ownerId: 7, status: 'ACTIVE', name: '私库' };
const other = { ...own, id: 3, ownerId: 8 };
const archived = { ...own, id: 4, status: 'ARCHIVED' };

test('UI catalog denies admin personal visibility and inactive libraries', () => {
  assert.deepEqual(availableLibraries([shared, own, archived], false), [shared, own]);
  assert.deepEqual(availableLibraries([shared, own, archived], true), [shared]);
  assert.equal(canManageLibrary(shared, 7, false), false);
  assert.equal(canManageLibrary(own, '7', false), true);
  assert.equal(canManageLibrary(other, 7, false), false);
  assert.equal(canManageLibrary(own, 7, true), false);
  assert.equal(canManageLibrary(shared, 7, true), true);
  assert.equal(canManageLibrary(archived, 7, false), false);
  assert.equal(libraryLabel(own), '私库 (个人)');
  assert.equal(sourceLibraryLabel({ kb_name: '私库' }), ' · 私库');
});

test('default scope shared only and no reuse across user/conversation changes', () => {
  const libraries = [shared, own];
  const scope = { contextKey: 'user:7:100', ids: [1, 2, 2, 999] };
  assert.deepEqual(scopedSelection(null, 'user:7:100', libraries), [1]);
  assert.deepEqual(scopedSelection(scope, 'user:7:100', libraries), [1, 2]);
  assert.deepEqual(scopedSelection(scope, 'user:7:101', libraries), [1]);
  assert.deepEqual(scopedSelection(scope, 'user:8:100', [shared, other]), [1]);
  assert.deepEqual(scopedSelection(scope, 'user:7:100', [shared]), [1]);
  assert.deepEqual(scopedSelection(null, 'user:7:100', [own]), []);
  const many = Array.from({ length: 9 }, (_, i) => ({ id: i+1 }));
  assert.equal(scopedSelection({ contextKey: 'x', ids: many.map(m => m.id) }, 'x', many).length, MAX_KB_SELECTION);
});

test('auto mode is explicit and sends no IDs; manual mode requires explicit selection', () => {
  assert.deepEqual(scopeRequest(undefined, [2]), { kbMode: 'auto' });
  assert.deepEqual(scopeRequest('auto', [1,2]), { kbMode: 'auto' });
  assert.deepEqual(scopeRequest('manual', [1,2]), { kbMode: 'manual', kbIds: [1,2] });
  assert.throws(() => scopeRequest('manual', []));
  assert.throws(() => scopeRequest('manual', [1,2,3,4,5,6]));
});

test('multipart contains explicit scoped KB, optional legacy category', () => {
  const form = knowledgeForm(new Blob(['demo']), null, 2);
  assert.equal(form.get('kbId'), '2');
  assert.equal(form.get('categoryId'), null);
  assert.equal(knowledgeForm(new Blob(['demo']), 5, 1).get('categoryId'), '5');
});

test('actual ordinary and admin Axios wrappers use correct scoped paths/roles; downloads authenticated as blob', async () => {
  globalThis.document = { cookie: 'accessToken=synthetic-user' };
  globalThis.localStorage = { getItem(key) { return key === 'adminToken' ? 'synthetic-admin' : null; } };
  const logs = [];
  const adapter = async config => {
    logs.push(config);
    return { data: config.responseType === 'blob' ? new Blob(['synthetic'], { type: 'text/plain' }) : { code: 200, data: [] }, status: 200, statusText: 'OK', headers: {}, config };
  };
  userAxios.defaults.adapter = adapter;
  adminAxios.defaults.adapter = adapter;
  await knowledgeAPI.bases();
  await knowledgeAPI.list(undefined, 2);
  await knowledgeAPI.upload(new Blob(['x']), undefined, 2);
  assert.ok(await knowledgeAPI.download(12) instanceof Blob);
  await knowledgeManagementAPI.bases();
  await knowledgeManagementAPI.createBase({ name: 'demo', visibility: 'SHARED' });
  await knowledgeManagementAPI.list(undefined, 3);
  await knowledgeManagementAPI.upload(new Blob(['x']), undefined, 3);
  await knowledgeManagementAPI.retryParse(15);
  assert.equal(logs[0].url, '/knowledge/bases');
  assert.equal(logs[0].headers.Authorization, 'Bearer synthetic-user');
  assert.equal(logs[1].params.kbId, 2);
  assert.equal(logs[2].data.get('kbId'), '2');
  assert.equal(logs[3].url, '/knowledge/download/12');
  assert.equal(logs[3].responseType, 'blob');
  assert.equal(logs[4].baseURL, '/api');
  assert.equal(logs[4].headers.Authorization, 'Bearer synthetic-admin');
  assert.equal(logs[5].baseURL, '/api');
  assert.equal(logs[6].params.kbId, 3);
  assert.equal(logs[7].data.get('kbId'), '3');
  assert.equal(logs[8].baseURL, '/api/admin');
  assert.deepEqual(JSON.parse(logs[8].data), { id: 15 });
});

test('actual user SSE client sends kbIds without altering the SSE event contract', async () => {
  globalThis.document = { cookie: 'accessToken=synthetic-user' };
  let captured;
  const oldFetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    captured = { url, body: JSON.parse(options.body), authorization: options.headers.Authorization };
    const bytes = new TextEncoder().encode('data: {"type":"end","content":"ok"}\n\ndata: {"type":"saved","messageId":42}\n\n');
    return new Response(bytes, { status: 200 });
  };
  try {
    const events = [];
    await chatAPI.sendMessageStream({ userId: 7, conversationId: 1, content: 'demo', ...scopeRequest('manual', [1,2]) }, { onEvent: event => events.push(event), onError: error => { throw error; } });
    assert.equal(captured.url, '/api/chat/stream');
    assert.deepEqual(captured.body.kbIds, [1,2]);
    assert.equal(captured.body.kbMode, 'manual');
    assert.equal(captured.authorization, 'Bearer synthetic-user');
    assert.deepEqual(events.map(e => e.type), ['end', 'saved']);
    await chatAPI.sendMessageStream({ userId: 7, conversationId: 1, content: 'auto', ...scopeRequest() }, { onError: error => { throw error; } });
    assert.deepEqual(captured.body, { userId: 7, conversationId: 1, content: 'auto', kbMode: 'auto' });
  } finally { globalThis.fetch = oldFetch; }
});


test('ordinary management displays governance statuses but blocks lifecycle deletion', () => {
  assert.deepEqual(ordinaryDocumentStatus('ARCHIVED'), {text:'已归档（仅治理台恢复）', className:'archived'});
  assert.deepEqual(ordinaryDocumentStatus('DELETING'), {text:'删除处理中／需治理处理', className:'deleting'});
  assert.equal(canDeleteOrdinaryDocument({status:'COMPLETED'}), true);
  assert.equal(canDeleteOrdinaryDocument({status:'FAILED'}), true);
  for (const status of ['ARCHIVED','DELETING','PENDING','PROCESSING','UNKNOWN',undefined]) assert.equal(canDeleteOrdinaryDocument({status}), false);
});

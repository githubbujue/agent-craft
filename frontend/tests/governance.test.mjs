import { test } from 'node:test';
import assert from 'node:assert/strict';
import adminAxios, { governanceAPI } from '../src/api/admin.js';
import { isSuperAdmin, governanceDenied, governanceReason, governanceId, renameDocument, splitDocumentName, previewKind, supportsPreview, canArchive, canRemove } from '../src/utils/governance.js';

test('governance capability is exact server boolean, never cached role labels', () => {
  assert.equal(isSuperAdmin({ data: { superAdmin: true } }), true);
  for (const response of [null, {}, { data: { superAdmin: 'true' } }, { data: { role: 'SUPER_ADMIN' } }, { data: { superAdmin: false } }]) assert.equal(isSuperAdmin(response), false);
  assert.equal(governanceDenied({ response: { status:403 } }), true);
  assert.equal(governanceDenied({ resultCode:403 }), true);
  assert.equal(governanceDenied({ resultCode:4030 }), true);
  assert.equal(governanceDenied({ response: { status:400,data:{code:4010} } }), true);
  assert.equal(governanceDenied({ response: { status:404 } }), false);
});
test('mandatory reason whitelist, canonical positive resource identity, extension-preserving rename', () => {
  assert.deepEqual(governanceReason('SECURITY_REVIEW'), { reasonCode: 'SECURITY_REVIEW' });
  for (const reason of ['', 'notes', 'OTHER', undefined]) assert.throws(() => governanceReason(reason));
  assert.equal(governanceId('9007199254740993'), '9007199254740993');
  for (const id of ['../../secret', '', 0, -1, '1?a=2']) assert.throws(() => governanceId(id));
  assert.deepEqual(splitDocumentName('my.paper.PDF'), { stem:'my.paper', extension:'.PDF' });
  assert.equal(renameDocument('updated', 'my.paper.PDF'), 'updated.PDF');
  for (const input of ['','..','../private','folder\\data','a:secret','a.','a?b']) assert.throws(() => renameDocument(input, 'original.txt'));
});
test('preview MIME allowlist refuses HTML, SVG, DOCX and oversized text; archive state restrictions', () => {
  assert.equal(previewKind(new Blob(['raw'], { type:'application/pdf' }), 'document.pdf'), 'pdf');
  assert.equal(previewKind(new Blob(['raw'], { type:'image/png' }), 'document.png'), 'image');
  assert.equal(previewKind(new Blob(['raw'], { type:'image/jpeg' }), 'document.jpeg'), 'image');
  assert.equal(previewKind(new Blob(['<script>'], { type:'text/plain;charset=UTF-8' }), 'document.txt'), 'text');
  assert.equal(previewKind(new Blob(['<script>'], { type:'text/html' }), 'document.txt'), null);
  assert.equal(previewKind(new Blob(['raw'], { type:'image/svg+xml' }), 'document.png'), null);
  assert.equal(previewKind(new Blob(['raw'], { type:'application/pdf' }), 'document.docx'), null);
  assert.equal(previewKind(new Blob([new Uint8Array(2*1024*1024+1)], {type:'text/plain'}), 'large.txt'), null);
  assert.equal(supportsPreview('paper.docx'), false);
  assert.equal(supportsPreview('paper.PDF'), true);
  assert.equal(canArchive({status:'ARCHIVED'}), false);
  assert.equal(canArchive({status:'FAILED'}), true);
  assert.equal(canRemove({status:'PROCESSING'}), false);
  assert.equal(canRemove({status:'ARCHIVED'}), true);
});
test('actual Axios wrappers use isolated governance paths, admin bearer, mandatory reason and confirm', async () => {
  const existingStorage = globalThis.localStorage;
  const originalAdapter = adminAxios.defaults.adapter;
  globalThis.localStorage = { getItem: key => key === 'adminToken' ? 'synthetic-governor' : null };
  const logs = [];
  adminAxios.defaults.adapter = async config => {
    logs.push(config);
    return { data: config.responseType === 'blob' ? new Blob(['synthetic'],{type:'text/plain'}) : { code:200, data:config.url.endsWith('/capability') ? {superAdmin:true} : { items:[], total:0, page:1, size:20 } }, status:200, headers:{}, statusText:'OK', config };
  };
  try {
    assert.equal(isSuperAdmin(await governanceAPI.capability()), true);
    await governanceAPI.libraries(2,20);
    await governanceAPI.documents('5',3,20);
    await governanceAPI.audit(4,20);
    assert.ok(await governanceAPI.preview(11, 'OWNER_REQUEST') instanceof Blob);
    assert.ok(await governanceAPI.download(11, 'LEGAL_COMPLIANCE') instanceof Blob);
    await governanceAPI.rename(11,'new.txt','CONTENT_GOVERNANCE');
    await governanceAPI.archive(11,'SECURITY_REVIEW');
    await governanceAPI.restore(11,'SUPPORT_REQUEST');
    await governanceAPI.delete(11,'OWNER_REQUEST',true);
    assert.throws(() => governanceAPI.delete(11,'OWNER_REQUEST',false));
    assert.throws(() => governanceAPI.preview(11,''));
    assert.equal(logs.length,10);
    for (const log of logs) { assert.equal(log.baseURL, '/api/admin'); assert.equal(log.headers.Authorization, 'Bearer synthetic-governor'); assert.ok(log.url.startsWith('/governance/')); }
    assert.deepEqual(logs[1].params,{page:2,size:20});
    assert.equal(logs[2].url,'/governance/libraries/5/documents');
    assert.equal(logs[4].method,'post');
    assert.equal(logs[4].responseType,'blob');
    assert.deepEqual(JSON.parse(logs[4].data),{reasonCode:'OWNER_REQUEST'});
    assert.equal(logs[5].url,'/governance/documents/11/download');
    assert.equal(logs[6].method,'patch');
    assert.deepEqual(JSON.parse(logs[6].data),{name:'new.txt',reasonCode:'CONTENT_GOVERNANCE'});
    assert.equal(logs[9].method,'delete');
    assert.deepEqual(JSON.parse(logs[9].data),{reasonCode:'OWNER_REQUEST',confirm:true});
  } finally { adminAxios.defaults.adapter=originalAdapter; globalThis.localStorage=existingStorage; }
});

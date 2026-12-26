import test from 'node:test';
import assert from 'node:assert/strict';
import { validatePasswordChange, clearAdminSession, clearOrdinarySession, adminPasswordBody, ordinaryPasswordBody, ordinaryProfileBody } from '../src/utils/accountSecurity.js';
import ordinaryApi, { authAPI } from '../src/api/index.js';
import adminApi, { adminAuthAPI } from '../src/api/admin.js';

test('password validation uses UTF-8 bytes and Unicode code points', () => {
  assert.equal(validatePasswordChange('old', '新'.repeat(24), '新'.repeat(24)), '');
  assert.ok(validatePasswordChange('old', '新'.repeat(25), '新'.repeat(25)));
  assert.ok(validatePasswordChange('old', '😀'.repeat(7), '😀'.repeat(7)));
  assert.equal(validatePasswordChange('x'.repeat(1024), '😀'.repeat(8), '😀'.repeat(8)), '');
  assert.ok(validatePasswordChange('x'.repeat(1025), 'abcdefgh', 'abcdefgh'));
  assert.ok(validatePasswordChange('old', 'abcdefgh', 'abcdefgh '));
  assert.ok(validatePasswordChange('abcdefgh', 'abcdefgh', 'abcdefgh'));
});
test('scope-specific clearing preserves other role and unrelated keys', () => {
  const keys = new Map([['adminToken','synthetic'],['adminInfo','{}'],['adminId','1'],['user','{}'],['userId','2'],['other','yes']]);
  const storage = { removeItem: k => keys.delete(k) };
  const cleared = []; const doc = {set cookie(v){cleared.push(v);}};
  clearAdminSession(storage);
  assert.deepEqual([...keys.keys()], ['user','userId','other']);
  keys.set('adminToken','synthetic');
  clearOrdinarySession(storage, doc);
  assert.deepEqual([...keys.keys()], ['other','adminToken']);
  assert.equal(cleared.length,2);
  assert.ok(cleared.every(s => s.includes('Max-Age=0')));
});
test('payload excludes caller ID and confirmation, and only username is trimmed', () => {
  assert.deepEqual(adminPasswordBody(' a ', ' b '),{currentPassword:' a ',newPassword:' b '});
  assert.deepEqual(ordinaryPasswordBody(' a ', ' b '),{currentPassword:' a ',password:' b '});
  assert.deepEqual(ordinaryProfileBody(' name '),{username:'name'});
});
test('actual API methods preserve scope and refresh bearer; retry only once', async () => {
  let cookies = new Map([['accessToken','synthetic-access'],['refreshToken','synthetic-refresh']]);
  globalThis.document = {get cookie(){return [...cookies].map(([k,v])=>k+'='+v).join('; ');},set cookie(v){const [k,val]=v.split(';')[0].split('=');cookies.set(k,val);}};
  const store = new Map([['adminToken','synthetic-admin'],['user','{}']]);
  globalThis.localStorage = {getItem:k=>store.get(k),removeItem:k=>store.delete(k)};
  globalThis.window = {location:{href:''}};
  const calls=[];
  const good = (config,data={})=>({status:200,config,data:{code:200,data}});
  const denied = config=>Promise.reject(Object.assign(new Error('synthetic unauthorized'),{config,response:{status:401}}));
  let attempts=0;
  ordinaryApi.defaults.adapter = async config=>{
    calls.push([config.url,config.headers.Authorization,config.data]);
    if(config.url==='/auth/update' && attempts++===0) return denied(config);
    if(config.url==='/auth/refresh') return good(config,{accessToken:'synthetic-new-access',refreshToken:'synthetic-new-refresh'});
    return good(config);
  };
  await authAPI.updateUser(ordinaryProfileBody('name'));
  assert.deepEqual(calls.map(x=>x.slice(0,2)),[['/auth/update','Bearer synthetic-access'],['/auth/refresh','Bearer synthetic-refresh'],['/auth/update','Bearer synthetic-new-access']]);
  calls.length=0;
  await authAPI.login({phone:'synthetic',password:'synthetic'});
  assert.equal(calls[0][1],undefined);
  calls.length=0;
  ordinaryApi.defaults.adapter = async config=>{calls.push(config.url);return denied(config);};
  await assert.rejects(authAPI.updateUser(ordinaryProfileBody('name')));
  assert.deepEqual(calls,['/auth/update','/auth/refresh']);
  assert.equal(window.location.href,'/login');
  assert.equal(store.get('adminToken'),'synthetic-admin');
  adminApi.defaults.adapter = async config=>{
    assert.equal(config.url,'/password');
    assert.equal(config.headers.Authorization,'Bearer synthetic-admin');
    assert.deepEqual(JSON.parse(config.data),{currentPassword:'synthetic-old',newPassword:'synthetic-new'});
    return good(config);
  };
  await adminAuthAPI.changePassword(adminPasswordBody('synthetic-old','synthetic-new'));
});

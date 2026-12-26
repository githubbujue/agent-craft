export const utf8Bytes = value => new TextEncoder().encode(value).length;
export function validatePasswordChange(current, next, confirmation) {
  if (!current || utf8Bytes(current) > 1024) return '请输入当前密码（最多 1024 字节）';
  if (Array.from(next).length < 8 || utf8Bytes(next) > 72) return '新密码至少 8 个字符，最多 72 个 UTF-8 字节';
  if (current === next) return '新密码不能与当前密码相同';
  if (next !== confirmation) return '两次输入的新密码不一致';
  return '';
}
export function clearAdminSession(storage = localStorage) {
  ['adminToken', 'adminInfo', 'adminId'].forEach(key => storage.removeItem(key));
}
export function clearOrdinarySession(storage = localStorage, doc = document) {
  for (const name of ['accessToken', 'refreshToken']) doc.cookie = name + '=; Max-Age=0; path=/; SameSite=Lax';
  ['user', 'userId'].forEach(key => storage.removeItem(key));
}
export const adminPasswordBody = (currentPassword, newPassword) => ({ currentPassword, newPassword });
export const ordinaryPasswordBody = (currentPassword, password) => ({ currentPassword, password });
export const ordinaryProfileBody = username => ({ username: username.trim() });

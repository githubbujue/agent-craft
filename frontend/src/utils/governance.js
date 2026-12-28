export const GOVERNANCE_REASONS = Object.freeze([
  ['OWNER_REQUEST', '文档所有者请求'],
  ['SUPPORT_REQUEST', '技术支持请求'],
  ['SECURITY_REVIEW', '安全审查'],
  ['CONTENT_GOVERNANCE', '内容治理'],
  ['LEGAL_COMPLIANCE', '法律合规'],
]);
export const GOVERNANCE_ACTIONS = Object.freeze(['preview', 'download', 'rename', 'archive', 'restore', 'delete']);

export const isSuperAdmin = result => result?.data?.superAdmin === true;
export function governanceDenied(error) {
  return [error?.response?.status, error?.response?.data?.code, error?.resultCode].some(code => [401, 403, 4010, 4030].includes(Number(code)));
}
export function governanceReason(reasonCode) {
  if (!GOVERNANCE_REASONS.some(([code]) => code === reasonCode)) throw new Error('必须选择治理原因');
  return { reasonCode };
}
export function governanceId(id) {
  const value = String(id ?? '');
  if (!/^[1-9]\d*$/.test(value)) throw new Error('无效资源编号');
  return value;
}
export function splitDocumentName(name) {
  const value = String(name ?? '');
  const index = value.lastIndexOf('.');
  return index > 0 && index < value.length - 1 ? { stem: value.slice(0,index), extension: value.slice(index) } : { stem: value, extension: '' };
}
export function renameDocument(stem, original) {
  const value = String(stem ?? '').trim();
  const { extension } = splitDocumentName(original);
  if (!value || /[\\/:*?"<>|\x00-\x1f]/.test(value) || value === '.' || value === '..' || /[.\s]$/.test(value) || (value + extension).length > 255) throw new Error('请输入合法文档名称');
  return value + extension;
}
export function supportsPreview(name) {
  return ['.pdf','.png','.jpg','.jpeg','.txt','.md','.csv'].includes(splitDocumentName(name).extension.toLowerCase());
}
export function previewKind(blob, name) {
  const type = String(blob?.type ?? '').toLowerCase().split(';')[0];
  const ext = splitDocumentName(name).extension.toLowerCase();
  if (ext === '.pdf' && type === 'application/pdf') return 'pdf';
  if (ext === '.png' && type === 'image/png') return 'image';
  if (['.jpg','.jpeg'].includes(ext) && type === 'image/jpeg') return 'image';
  if (['.txt','.md','.csv'].includes(ext) && ['text/plain','text/markdown','text/csv'].includes(type) && blob.size <= 2 * 1024 * 1024) return 'text';
  return null;
}
export function isArchived(doc) { return doc?.status === 'ARCHIVED'; }
export function canArchive(doc) { return ['COMPLETED', 'FAILED'].includes(doc?.status); }
export function canRemove(doc) { return ['COMPLETED','FAILED','ARCHIVED'].includes(doc?.status); }

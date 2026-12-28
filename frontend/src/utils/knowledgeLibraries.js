export const DEFAULT_KB_ID = 1;
export const MAX_KB_SELECTION = 5;

// UI convenience only. Server authorization remains mandatory on every request.
export function availableLibraries(items, admin = false) {
  return (Array.isArray(items) ? items : []).filter(kb =>
    Number.isSafeInteger(Number(kb?.id)) && Number(kb.id) > 0 &&
    kb.status === 'ACTIVE' && (kb.visibility === 'SHARED' || (!admin && kb.visibility === 'PERSONAL'))
  );
}

export function libraryLabel(kb) {
  return `${kb.name} (${kb.visibility === 'PERSONAL' ? '个人' : '共享'})`;
}

export function canManageLibrary(kb, actorId, admin = false) {
  if (!kb || kb.status !== 'ACTIVE') return false;
  if (admin) return kb.visibility === 'SHARED';
  return kb.visibility === 'PERSONAL' && Number(kb.ownerId) === Number(actorId) && Number(actorId) > 0;
}

export function scopedSelection(scope, contextKey, libraries) {
  const allowed = new Set(libraries.map(kb => Number(kb.id)));
  const preferred = scope?.contextKey === contextKey ? scope.ids : [DEFAULT_KB_ID];
  return [...new Set(preferred.map(Number))].filter(id => allowed.has(id)).slice(0, MAX_KB_SELECTION);
}

export function knowledgeForm(file, categoryId, kbId) {
  const data = new FormData();
  data.append('file', file);
  if (categoryId != null && categoryId !== '') data.append('categoryId', categoryId);
  if (kbId != null) data.append('kbId', kbId);
  return data;
}

export function downloadBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = String(name || 'document').replace(/[\\/:*?"<>|\x00-\x1f]/g, '_');
  document.body.appendChild(link);
  try { link.click(); } finally {
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
}

export function sourceLibraryLabel(source) {
  const name = source.kbName || source.kb_name;
  return name ? ` · ${name}` : '';
}

// Auto is explicit on the new frontend. The server, not this UI, determines authorized candidates.
export function scopeRequest(mode, ids = []) {
  if (mode !== 'manual') return { kbMode: 'auto' };
  if (!ids.length || ids.length > MAX_KB_SELECTION) throw new Error('请指定 1–5 个知识库');
  return { kbMode: 'manual', kbIds: [...ids] };
}

// Normal owner/shared-management actions cannot bypass the governance lifecycle.
export function ordinaryDocumentStatus(status) {
  const labels = {
    PENDING: ['待处理', 'pending'], PROCESSING: ['处理中', 'processing'],
    COMPLETED: ['已完成', 'completed'], FAILED: ['失败', 'failed'],
    ARCHIVED: ['已归档（仅治理台恢复）', 'archived'],
    DELETING: ['删除处理中／需治理处理', 'deleting'],
  };
  const [text, className] = labels[status] || [String(status ?? '未知'), ''];
  return { text, className };
}
export function canDeleteOrdinaryDocument(doc) {
  return ['COMPLETED', 'FAILED'].includes(doc?.status);
}

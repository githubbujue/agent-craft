import './KnowledgeScope.css';
import { useEffect, useState } from 'react';
import { availableLibraries, scopedSelection, libraryLabel, MAX_KB_SELECTION, scopeRequest } from '../utils/knowledgeLibraries.js';

// Scope lives only in the mounted chat; never persist personal KB choices in storage.
export function useKnowledgeScope(api, actorId, conversationId, admin = false) {
  const identity = `${admin ? 'admin' : 'user'}:${actorId}`;
  const contextKey = `${identity}:${conversationId ?? 'draft'}`;
  const [catalog, setCatalog] = useState(null);
  const [scope, setScope] = useState(null);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let active = true;
    setCatalog(null);
    setError('');
    if (!actorId) return undefined;
    api.bases().then(result => {
      if (active) setCatalog({ identity, items: availableLibraries(result.data, admin) });
    }).catch(() => { if (active) setError('知识库列表加载失败，请重试。'); });
    return () => { active = false; };
  }, [api, identity, admin, actorId, reload]);

  // A different conversation must not revive the previous conversation's personal scope.
  useEffect(() => {
    setScope(previous => previous?.contextKey === contextKey ? previous : null);
  }, [contextKey]);

  const ready = catalog?.identity === identity;
  const libraries = ready ? catalog.items : [];
  const mode = scope?.contextKey === contextKey && scope.mode === 'manual' ? 'manual' : 'auto';
  const ids = scopedSelection(mode === 'manual' ? scope : null, contextKey, libraries);
  const setIds = next => setScope({ contextKey, mode: 'manual', ids: next });
  const setMode = next => setScope({ contextKey, mode: next, ids: mode === 'manual' ? ids : [1] });
  const preserveDraft = (newConversationId, request) => {
    if (request.kbMode === 'manual') setScope({ contextKey: `${identity}:${newConversationId}`, mode: 'manual', ids: request.kbIds });
  };
  return { ids, mode, libraries, ready, error, setIds, setMode, preserveDraft,
    canSend: mode === 'auto' || (ready && ids.length > 0), request: () => scopeRequest(mode, ids), retry: () => setReload(n => n + 1) };
}

export default function KnowledgeScope({ scope, disabled }) {
  const { ids, mode, libraries, ready, error, setIds, setMode, retry } = scope;
  return <div className="kb-chat-scope" aria-label="知识库检索范围">
    <div className="kb-chat-label kb-mode-row">
      <span>{mode === 'auto' ? '自动检索有权限的知识库' : `指定知识库（最多 ${MAX_KB_SELECTION} 个）`}</span>
      <button type="button" disabled={disabled} aria-expanded={mode === 'manual'} onClick={() => setMode(mode === 'auto' ? 'manual' : 'auto')}>
        {mode === 'auto' ? '指定知识库' : '恢复自动'}
      </button>
    </div>
    {mode === 'manual' && <>
      {!ready ? <span>{error || '加载知识库…'} {error && <button type="button" onClick={retry}>重试</button>}</span> : (
        <div className="kb-chat-options">
          {libraries.map(kb => {
            const id = Number(kb.id);
            const checked = ids.includes(id);
            return <label key={id}>
              <input type="checkbox" checked={checked} disabled={disabled || (!checked && ids.length >= MAX_KB_SELECTION)}
                onChange={() => setIds(checked ? ids.filter(value => value !== id) : [...ids, id])} />
              {libraryLabel(kb)}
            </label>;
          })}
          {ids.length === 0 && <span role="status">请至少选择一个知识库。</span>}
        </div>
      )}
      <div className="kb-chat-hint">当前对话使用指定范围；切换对话后恢复自动检索。</div>
    </>}
  </div>;
}

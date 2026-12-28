import { useEffect, useRef, useState } from 'react';
import { availableLibraries, canManageLibrary, DEFAULT_KB_ID, downloadBlob, libraryLabel } from '../utils/knowledgeLibraries.js';
import { KNOWLEDGE_UPLOAD_ACCEPT, uploadErrorMessage } from '../utils/knowledgeUpload.js';
import './KnowledgeScope.css';

const statusText = { PENDING: '待处理', PROCESSING: '处理中', COMPLETED: '已完成', FAILED: '失败' };
const statusClass = { PENDING: 'pending', PROCESSING: 'processing', COMPLETED: 'completed', FAILED: 'failed' };
const emptyForm = { name: '', description: '' };

function friendlyError(error, fallback) {
  const status = error?.response?.status;
  if (status === 401 || status === 403) return '没有访问权限，请确认登录身份和知识库权限。';
  if (status === 404) return '知识库或文档不存在，或已不能访问。';
  return fallback;
}

export default function KnowledgeLibraryManager({ api, actorId, admin = false, docId }) {
  const [libraries, setLibraries] = useState([]);
  const [selectedId, setSelectedId] = useState(DEFAULT_KB_ID);
  const [documentResult, setDocumentResult] = useState(null);
  const documents = documentResult?.kbId === selectedId ? documentResult.items : [];
  const [viewedDoc, setViewedDoc] = useState(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [reloadLibraries, setReloadLibraries] = useState(0);
  const [reloadDocs, setReloadDocs] = useState(0);
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState(emptyForm);
  const [file, setFile] = useState(null);
  const fileInput = useRef(null);
  const selected = libraries.find(kb => Number(kb.id) === Number(selectedId));
  const writable = canManageLibrary(selected, actorId, admin);
  const card = admin ? 'admin-card' : 'card';
  const table = admin ? 'admin-table' : 'document-table';

  useEffect(() => {
    let active = true;
    setLibraries([]);
    setError('');
    if (actorId) api.bases().then(res => {
      if (!active) return;
      setLibraries(availableLibraries(res.data, admin));
    }).catch(e => { if (active) setError(friendlyError(e, '知识库列表加载失败。')); });
    return () => { active = false; };
  }, [api, actorId, admin, reloadLibraries]);

  useEffect(() => {
    let active = true;
    setViewedDoc(null);
    if (!docId || !actorId || !/^\d+$/.test(String(docId))) return undefined;
    api.view(docId, actorId).then(res => {
      if (!active) return;
      const doc = res.data;
      if (doc?.id) {
        setViewedDoc(doc);
        setSelectedId(Number(doc.kbId ?? DEFAULT_KB_ID));
      }
    }).catch(e => { if (active) setError(friendlyError(e, '无法打开引用文档。')); });
    return () => { active = false; };
  }, [api, actorId, docId]);

  useEffect(() => {
    let active = true;
    setDocumentResult(null);
    if (!selected) { setLoading(false); return undefined; }
    setLoading(true);
    api.list(undefined, Number(selected.id)).then(res => {
      if (active) setDocumentResult({ kbId: Number(selected.id), items: res.data || [] });
    }).catch(e => { if (active) setError(friendlyError(e, '文档列表加载失败。')); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [api, selected, reloadDocs]);

  function selectLibrary(value) {
    setSelectedId(Number(value));
    setViewedDoc(null);
    setEditing(null);
    setFile(null);
    setError('');
    setNotice('');
    if (fileInput.current) fileInput.current.value = '';
  }

  function startCreate() {
    setEditing('create');
    setForm(emptyForm);
  }

  function startRename() {
    if (!writable || selectedId === DEFAULT_KB_ID) return;
    setEditing('rename');
    setForm({ name: selected.name, description: selected.description || '' });
  }

  async function saveLibrary(e) {
    e.preventDefault();
    if (!form.name.trim() || busy) return;
    setBusy(true); setError(''); setNotice('');
    try {
      const data = { name: form.name.trim(), description: form.description.trim() };
      if (editing === 'create') {
        const res = await api.createBase({ ...data, visibility: admin ? 'SHARED' : 'PERSONAL' });
        if (res.data?.id) selectLibrary(res.data.id);
        setNotice('知识库已创建。');
      } else if (editing === 'rename' && writable && selectedId !== DEFAULT_KB_ID) {
        await api.renameBase(selectedId, data);
        setNotice('知识库名称已更新。');
      }
      setEditing(null);
      setReloadLibraries(n => n + 1);
    } catch (e) { setError(friendlyError(e, '保存知识库失败，请检查名称或重试。')); }
    finally { setBusy(false); }
  }

  async function upload() {
    if (!writable || !file || busy) return;
    setBusy(true); setError(''); setNotice('');
    try {
      await api.upload(file, undefined, selectedId);
      setFile(null);
      if (fileInput.current) fileInput.current.value = '';
      setNotice('文件上传已接收，请刷新列表查看解析状态。');
      setReloadDocs(n => n + 1);
    } catch (e) { setError(friendlyError(e, uploadErrorMessage(e))); }
    finally { setBusy(false); }
  }

  async function remove(doc) {
    if (!writable || busy || !window.confirm(`确定删除「${doc.docName}」？`)) return;
    setBusy(true); setError(''); setNotice('');
    try {
      await api.delete(doc.id);
      setNotice('文档已删除。');
      setReloadDocs(n => n + 1);
      if (viewedDoc?.id === doc.id) setViewedDoc(null);
    } catch (e) { setError(friendlyError(e, '删除失败：文档可能正在处理，请稍后重试。')); }
    finally { setBusy(false); }
  }

  async function retry(doc) {
    if (!writable || busy || !api.retryParse) return;
    setBusy(true); setError(''); setNotice('');
    try {
      await api.retryParse(doc.id);
      setNotice('已提交重试，请刷新列表查看状态。');
      setReloadDocs(n => n + 1);
    } catch (e) { setError(friendlyError(e, '重试解析失败。')); }
    finally { setBusy(false); }
  }

  async function download(doc) {
    if (!doc?.id || busy) return;
    setBusy(true); setError('');
    try { downloadBlob(await api.download(doc.id), doc.docName); }
    catch (e) { setError(friendlyError(e, '文档下载失败。')); }
    finally { setBusy(false); }
  }

  return <>
    <section className={`${card} kb-library-card`}>
      <h3>知识库管理</h3>
      <div className="kb-controls">
        <label>当前知识库
          <select value={selected ? selectedId : ''} disabled={busy} onChange={e => selectLibrary(e.target.value)}>
            {!selected && <option value="">请选择知识库</option>}
            {libraries.map(kb => <option key={kb.id} value={kb.id}>{libraryLabel(kb)}</option>)}
          </select>
        </label>
        <button className="btn btn-primary" disabled={busy} onClick={startCreate}>新建{admin ? '共享' : '个人'}知识库</button>
        {writable && selectedId !== DEFAULT_KB_ID && <button className="btn btn-default" disabled={busy} onClick={startRename}>修改名称</button>}
        <button className="btn btn-default" disabled={busy} onClick={() => setReloadLibraries(n => n + 1)}>刷新知识库</button>
      </div>
      <p className="kb-info">{selected?.description || (admin ? '共享知识库由管理员管理，可供登录用户检索。' : '个人知识库只对本人开放；共享知识库只读。知识库由你选择，不会自动分类。')}</p>
      {editing && <form className="kb-controls" onSubmit={saveLibrary}>
        <label>名称<input required maxLength={100} value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} /></label>
        <label>描述（选填）<input maxLength={500} value={form.description} onChange={e => setForm({ ...form, description: e.target.value })} /></label>
        <button className="btn btn-primary" disabled={busy || !form.name.trim()}>保存</button>
        <button className="btn btn-default" type="button" disabled={busy} onClick={() => setEditing(null)}>取消</button>
      </form>}
      {error && <div className="kb-error" role="alert">{error}</div>}
      {notice && <div className="kb-info" role="status">{notice}</div>}
    </section>

    {writable && <section className={`${card} upload-section`}>
      <h3>上传到：{selected.name}</h3>
      <div className="upload-area">
        <input id={admin ? 'admin-file-input' : 'knowledge-file-input'} ref={fileInput} type="file" accept={KNOWLEDGE_UPLOAD_ACCEPT} disabled={busy} onChange={e => setFile(e.target.files[0] || null)} />
        <button className="btn btn-primary" disabled={busy || !file} onClick={upload}>上传</button>
      </div>
      <p className="upload-hint">支持 TXT、MD、PDF、DOCX、CSV（UTF-8）、PNG、JPG、JPEG。默认上限 50 MB（以服务端为准）。文档文字会参与配置的向量化及问答模型处理。</p>
    </section>}

    {viewedDoc && Number(viewedDoc.kbId ?? DEFAULT_KB_ID) === selectedId && <section className={card}>
      <h3>引用文档：{viewedDoc.docName}</h3>
      <button className="btn btn-default" disabled={busy} onClick={() => download(viewedDoc)}>下载原文</button>
    </section>}

    <section className={`${card} document-section`}>
      <div className="knowledge-header"><h3>{selected?.name || '请选择知识库'} · 文档列表 ({documents.length})</h3>
        <button className="btn btn-default" disabled={busy || !selected} onClick={() => setReloadDocs(n => n + 1)}>刷新列表</button></div>
      {loading ? <div className="loading">加载中…</div> : documents.length === 0 ? <div className="empty-list">暂无文档</div> : (
        <div className="kb-document-table-wrap"><table className={table}>
          <thead><tr><th>文档名称</th><th>状态</th><th>上传时间</th><th>操作</th></tr></thead>
          <tbody>{documents.map(doc => <tr key={doc.id}>
            <td className="doc-name" title={doc.docName}>{doc.docName}</td>
            <td><span className={`status-badge ${statusClass[doc.status] || ''}`}>{statusText[doc.status] || doc.status}</span></td>
            <td>{doc.createTime ? new Date(doc.createTime).toLocaleString('zh-CN') : '-'}</td>
            <td><div className="kb-document-actions">
              <button className="btn btn-default btn-sm" disabled={busy} onClick={() => download(doc)}>下载</button>
              {writable && <button className="btn btn-default btn-sm" disabled={busy || ['PENDING', 'PROCESSING'].includes(doc.status)} onClick={() => remove(doc)}>删除</button>}
              {writable && doc.status === 'FAILED' && api.retryParse && <button className="btn btn-default btn-sm" disabled={busy} onClick={() => retry(doc)}>重试</button>}
            </div></td>
          </tr>)}</tbody>
        </table></div>
      )}
    </section>
  </>;
}

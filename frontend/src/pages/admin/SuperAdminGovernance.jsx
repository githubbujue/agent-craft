import { useEffect, useRef, useState } from 'react';
import { governanceAPI } from '../../api/admin';
import { downloadBlob } from '../../utils/knowledgeLibraries';
import { GOVERNANCE_REASONS, isSuperAdmin, governanceDenied, renameDocument, splitDocumentName, supportsPreview, previewKind, isArchived, canArchive, canRemove } from '../../utils/governance';
import './SuperAdminGovernance.css';

const SIZE = 20;
const EMPTY = { items: [], total: 0, page: 1, size: SIZE };
const ACTION_NAMES = { preview: '预览原文', download: '下载原文', rename: '重命名', archive: '归档', restore: '恢复', delete: '永久删除' };
function pageData(result) {
  const data = result?.data;
  return data && Array.isArray(data.items) ? { ...EMPTY, ...data } : EMPTY;
}
function scopeText(item) { return item.visibility === 'PERSONAL' ? `个人 · 所有者 #${item.ownerId ?? '—'}` : '共享'; }
function dateText(value) { return value ? new Date(value).toLocaleString('zh-CN') : '—'; }
function Pager({ value, onChange, busy }) {
  const max = Math.max(1, Math.ceil(Number(value.total || 0) / SIZE));
  return <div className="governance-pager">
    <span>共 {value.total} 条 · 第 {value.page}/{max} 页</span>
    <button type="button" className="btn btn-default" disabled={busy || value.page <= 1} onClick={() => onChange(value.page - 1)}>上一页</button>
    <button type="button" className="btn btn-default" disabled={busy || value.page >= max} onClick={() => onChange(value.page + 1)}>下一页</button>
  </div>;
}

export default function SuperAdminGovernance() {
  // null = not yet authorized; false = denied or check failed. No sensitive fetch or rendering until true.
  const [permitted, setPermitted] = useState(null);
  const [tab, setTab] = useState('libraries');
  const [libraries, setLibraries] = useState(EMPTY);
  const [selected, setSelected] = useState(null);
  const [documents, setDocuments] = useState(EMPTY);
  const [audit, setAudit] = useState(EMPTY);
  const [libPage, setLibPage] = useState(1);
  const [docPage, setDocPage] = useState(1);
  const [auditPage, setAuditPage] = useState(1);
  const [reload, setReload] = useState(0);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [dialog, setDialog] = useState(null);
  const [reason, setReason] = useState('');
  const [stem, setStem] = useState('');
  const [confirm, setConfirm] = useState(false);
  const [preview, setPreview] = useState(null);
  const mounted = useRef(false);
  const allowed = useRef(false);
  const operation = useRef(false);
  const urlRef = useRef(null);
  const identity = useRef(localStorage.getItem('adminId'));
  const generation = useRef(0);

  function closePreview() {
    if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    urlRef.current = null;
    setPreview(null);
  }
  function resetDialog() { setDialog(null); setReason(''); setStem(''); setConfirm(false); }
  function deny() {
    allowed.current = false;
    ++generation.current;
    if (!mounted.current) return;
    setPermitted(false); setLoading(false); setLibraries(EMPTY); setSelected(null); setDocuments(EMPTY); setAudit(EMPTY);
    closePreview(); resetDialog(); setNotice(''); setError('');
    window.dispatchEvent(new Event('governance-access-revoked'));
  }
  async function checkAccess(reveal = true) {
    if (!localStorage.getItem('adminToken') || identity.current !== localStorage.getItem('adminId')) { deny(); return false; }
    const ticket = generation.current;
    try {
      const result = await governanceAPI.capability();
      if (!mounted.current || ticket !== generation.current) return false;
      if (!isSuperAdmin(result)) { deny(); return false; }
      if (reveal) { allowed.current = true; setPermitted(true); }
      return true;
    } catch { if (mounted.current && ticket === generation.current) deny(); return false; }
  }
  useEffect(() => {
    mounted.current = true;
    checkAccess();
    const focus = () => checkAccess();
    const changed = e => { if (e.key === null || ['adminToken','adminId'].includes(e.key)) deny(); };
    window.addEventListener('focus', focus);
    window.addEventListener('storage', changed);
    return () => {
      mounted.current = false; allowed.current = false; ++generation.current;
      window.removeEventListener('focus', focus); window.removeEventListener('storage', changed);
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
      urlRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (permitted !== true) return undefined;
    let active = true;
    const ticket = generation.current;
    const stillCurrent = () => active && mounted.current && allowed.current && ticket === generation.current;
    setLoading(true); setError('');
    async function load() {
      if (!(await checkAccess()) || !stillCurrent()) return;
      try {
        if (tab === 'audit') {
          const value = pageData(await governanceAPI.audit(auditPage, SIZE));
          if (stillCurrent()) setAudit(value);
        } else if (selected) {
          const value = pageData(await governanceAPI.documents(selected.id, docPage, SIZE));
          if (stillCurrent()) setDocuments(value);
        } else {
          const value = pageData(await governanceAPI.libraries(libPage, SIZE));
          if (stillCurrent()) setLibraries(value);
        }
      } catch (e) {
        if (governanceDenied(e)) { deny(); await checkAccess(false); }
        else if (stillCurrent()) setError('读取治理数据失败，请稍后重试。');
      } finally { if (stillCurrent()) setLoading(false); }
    }
    load();
    return () => { active = false; };
  }, [permitted, tab, selected, libPage, docPage, auditPage, reload]);

  function switchTab(next) {
    closePreview(); resetDialog(); setError(''); setNotice('');
    setSelected(null); setDocuments(EMPTY); setTab(next);
  }
  function openLibrary(item) {
    closePreview(); setSelected(item); setDocuments(EMPTY); setDocPage(1); setError(''); setNotice('');
  }
  function leaveLibrary() { closePreview(); setSelected(null); setDocuments(EMPTY); }
  function showAction(action, doc) {
    if (!allowed.current || operation.current) return;
    closePreview(); setError(''); setNotice(''); setReason(''); setConfirm(false);
    setStem(splitDocumentName(doc.docName).stem);
    setDialog({ action, doc });
  }
  async function execute(e) {
    e.preventDefault();
    if (!dialog || !reason || operation.current || !allowed.current || (dialog.action === 'delete' && !confirm)) return;
    const { action, doc } = dialog;
    let name;
    if (action === 'rename') {
      try { name = renameDocument(stem, doc.docName); }
      catch { setError('文档名称无效。禁止路径字符、空名称及改变原文件扩展名。'); return; }
    }
    operation.current = true; setBusy(true); setError(''); setNotice('');
    const ticket = generation.current;
    const valid = () => mounted.current && allowed.current && ticket === generation.current;
    try {
      if (!(await checkAccess()) || !valid()) return;
      if (action === 'preview') {
        const blob = await governanceAPI.preview(doc.id, reason);
        if (!valid()) return;
        const kind = previewKind(blob, doc.docName);
        if (!kind) {
          setNotice('该文件无法安全预览，请通过独立的下载原文操作获取（需重新选择治理原因）。');
        } else if (kind === 'text') {
          const text = await blob.text();
          if (valid()) setPreview({ kind, name: doc.docName, text });
        } else {
          const url = URL.createObjectURL(blob);
          urlRef.current = url;
          setPreview({ kind, name: doc.docName, url });
        }
      } else if (action === 'download') {
        const blob = await governanceAPI.download(doc.id, reason);
        if (valid()) { downloadBlob(blob, doc.docName); setNotice('已发起下载。'); }
      } else {
        if (action === 'rename') await governanceAPI.rename(doc.id, name, reason);
        else if (action === 'archive') await governanceAPI.archive(doc.id, reason);
        else if (action === 'restore') await governanceAPI.restore(doc.id, reason);
        else if (action === 'delete') await governanceAPI.delete(doc.id, reason, confirm);
        if (valid()) {
          setNotice(`${ACTION_NAMES[action]}操作已完成。`);
          if (action === 'delete' && documents.items.length === 1 && docPage > 1) setDocPage(p => p - 1);
          setReload(n => n + 1);
        }
      }
      if (valid()) resetDialog();
    } catch (err) {
      if (governanceDenied(err)) { deny(); await checkAccess(false); }
      else if (valid()) setError('治理操作失败。请检查文档状态和权限；未确认完成时不要重复操作。');
    } finally {
      operation.current = false;
      if (mounted.current) setBusy(false);
    }
  }

  if (permitted === null) return <div className="admin-card" role="status">正在核验超级管理员权限…</div>;
  if (permitted !== true) return <div className="admin-card" role="alert"><h2>无法访问超级管理员治理</h2><p>该功能仅对服务器实时确认具有治理权限的超级管理员开放。</p><button className="btn btn-default" onClick={() => checkAccess()}>重新核验权限</button></div>;
  return <main className="governance-page">
    <header className="page-header"><h1>超级管理员治理</h1><p>独立于常规知识库管理，仅用于经授权的原文治理和审计。每次操作均需选择治理原因并记录审计。</p></header>
    <div className="governance-warning" role="note">⚠ 个人知识库含私密资料。仅在合法、必要的治理情形操作，不得将原文用于普通聊天或公开传播。</div>
    <nav className="governance-tabs" aria-label="治理栏目">
      <button type="button" className={`btn ${tab === 'libraries' ? 'btn-primary' : 'btn-default'}`} disabled={busy} onClick={() => switchTab('libraries')}>知识库与文档</button>
      <button type="button" className={`btn ${tab === 'audit' ? 'btn-primary' : 'btn-default'}`} disabled={busy} onClick={() => switchTab('audit')}>治理审计</button>
      <button type="button" className="btn btn-default" disabled={busy || loading} onClick={() => setReload(n => n + 1)}>刷新</button>
    </nav>
    {notice && <p className="governance-notice" role="status">{notice}</p>}
    {error && <p className="governance-error" role="alert">{error}</p>}
    {tab === 'audit' ? <section className="admin-card"><h2>治理审计</h2><p>仅展示治理元数据，不包含原文或私人说明。ATTEMPT 为尝试记录，RESULT 为结果记录；尝试不等于操作已完成。</p>
      <div className="governance-table"><table className="admin-table"><thead><tr>{['记录 ID','请求 ID','管理员 ID','操作','所有者 ID','库 ID','文档 ID','阶段','结果','原因','结果码','时间'].map(t => <th key={t}>{t}</th>)}</tr></thead><tbody>
        {!loading && audit.items.map(row => <tr key={row.id}>{['id','requestId','actorAdminId','action','targetOwnerId','targetKbId','targetDocId','phase','outcome','reasonCode','resultCode'].map(key => <td key={key}>{row[key] ?? '—'}</td>)}<td>{dateText(row.createdAt)}</td></tr>)}
      </tbody></table></div>{loading && <p role="status">加载中…</p>}{!loading && !audit.items.length && <p>暂无治理审计记录。</p>}<Pager value={audit} onChange={setAuditPage} busy={busy || loading} />
    </section> : !selected ? <section className="admin-card"><h2>知识库列表</h2><div className="governance-table"><table className="admin-table"><thead><tr><th>库 ID</th><th>名称</th><th>范围</th><th>状态</th><th>操作</th></tr></thead><tbody>
      {!loading && libraries.items.map(item => <tr key={item.id}><td>{item.id}</td><td>{item.name}</td><td><span className={item.visibility === 'PERSONAL' ? 'governance-private' : ''}>{scopeText(item)}</span></td><td>{item.status}</td><td><button type="button" className="btn btn-default" disabled={busy} onClick={() => openLibrary(item)}>查看文档</button></td></tr>)}
    </tbody></table></div>{loading && <p role="status">加载中…</p>}{!loading && !libraries.items.length && <p>暂无知识库。</p>}<Pager value={libraries} onChange={setLibPage} busy={busy || loading} /></section> : <section className="admin-card">
      <button type="button" className="btn btn-default" disabled={busy} onClick={leaveLibrary}>返回知识库</button><h2>{selected.name} · 知识库 #{selected.id}</h2><p className={selected.visibility === 'PERSONAL' ? 'governance-private' : ''}>{scopeText(selected)}</p>
      <div className="governance-table"><table className="admin-table"><thead><tr><th>文档 ID</th><th>名称</th><th>所属范围</th><th>状态</th><th>上传时间</th><th>治理操作</th></tr></thead><tbody>
        {!loading && documents.items.map(doc => <tr key={doc.id}><td>{doc.id}</td><td>{doc.docName}</td><td><span className={doc.visibility === 'PERSONAL' ? 'governance-private' : ''}>{scopeText(doc)}</span></td>
          <td>{doc.status}{isArchived(doc) && doc.archiveFromStatus && <small>（原 {doc.archiveFromStatus}）</small>}</td><td>{dateText(doc.createTime)}</td><td><div className="governance-actions">
            {supportsPreview(doc.docName) && <button type="button" className="btn btn-default" disabled={busy} onClick={() => showAction('preview',doc)}>预览</button>}
            <button type="button" className="btn btn-default" disabled={busy} onClick={() => showAction('download',doc)}>下载</button>
            <button type="button" className="btn btn-default" disabled={busy || !canRemove(doc)} onClick={() => showAction('rename',doc)}>重命名</button>
            {isArchived(doc) ? <button type="button" className="btn btn-default" disabled={busy} onClick={() => showAction('restore',doc)}>恢复</button> : <button type="button" className="btn btn-default" disabled={busy || !canArchive(doc)} onClick={() => showAction('archive',doc)}>归档</button>}
            <button type="button" className="btn btn-danger" disabled={busy || !canRemove(doc)} onClick={() => showAction('delete',doc)}>永久删除</button>
          </div></td></tr>)}
      </tbody></table></div>{loading && <p role="status">加载中…</p>}{!loading && !documents.items.length && <p>暂无文档。</p>}<Pager value={documents} onChange={setDocPage} busy={busy || loading} />
    </section>}
    {dialog && <div className="modal-overlay"><form className="modal-content governance-dialog" role="dialog" aria-modal="true" aria-labelledby="governance-dialog-title" onSubmit={execute}>
      <div className="modal-header"><h3 id="governance-dialog-title">{ACTION_NAMES[dialog.action]} · 文档 #{dialog.doc.id}</h3></div><div className="modal-body">
        <p>{dialog.doc.docName}</p><p className={dialog.doc.visibility === 'PERSONAL' ? 'governance-private' : ''}>{scopeText(dialog.doc)}，库 #{dialog.doc.kbId}</p>
        <p>操作尝试及结果会记录管理者身份、目标和原因。</p>
        <label>治理原因（必选）<select required disabled={busy} value={reason} onChange={e => setReason(e.target.value)}><option value="">请选择合适的原因</option>{GOVERNANCE_REASONS.map(([key,label]) => <option value={key} key={key}>{label}</option>)}</select></label>
        {dialog.action === 'rename' && <label>新名称（扩展名保留 {splitDocumentName(dialog.doc.docName).extension || '无'}）<input required maxLength={200} disabled={busy} value={stem} onChange={e => setStem(e.target.value)} /></label>}
        {dialog.action === 'archive' && <p>归档后文档不参与普通检索，可在治理页面恢复。</p>}
        {dialog.action === 'delete' && <label className="governance-private"><input type="checkbox" checked={confirm} disabled={busy} onChange={e => setConfirm(e.target.checked)} />我确认永久删除此文档及其索引，操作不可恢复。</label>}
        {error && <p className="governance-error" role="alert">{error}</p>}
      </div><div className="modal-footer"><button type="button" className="modal-btn cancel" disabled={busy} onClick={() => { resetDialog(); setError(''); }}>取消</button><button type="submit" className={`modal-btn ${dialog.action === 'delete' ? 'danger' : 'confirm'}`} disabled={busy || !reason || (dialog.action === 'delete' && !confirm)}>{busy ? '处理中…' : `确认${ACTION_NAMES[dialog.action]}`}</button></div>
    </form></div>}
    {preview && <div className="modal-overlay"><section className="modal-content governance-preview" role="dialog" aria-modal="true" aria-label="原文预览"><div className="modal-header"><h3>{preview.name}</h3><button className="btn btn-default" onClick={closePreview}>关闭并清除预览</button></div><div className="modal-body">
      {preview.kind === 'text' ? <pre>{preview.text}</pre> : preview.kind === 'image' ? <img src={preview.url} alt="文档原图" /> : <><iframe src={preview.url} sandbox="" referrerPolicy="no-referrer" title="隔离 PDF 预览" /><p>若浏览器无法显示沙箱 PDF，请关闭后使用独立的下载原文操作。</p></>}
    </div></section></div>}
  </main>;
}

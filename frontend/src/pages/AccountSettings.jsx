import { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { authAPI } from '../api';
import { adminAuthAPI } from '../api/admin';
import { adminPasswordBody, ordinaryPasswordBody, ordinaryProfileBody, validatePasswordChange, clearAdminSession, clearOrdinarySession } from '../utils/accountSecurity';
import './AccountSettings.css';

const readUser = () => {
  try { return JSON.parse(localStorage.getItem('user') || '{}') || {}; }
  catch { return {}; }
};
export default function AccountSettings({ admin = false }) {
  const navigate = useNavigate();
  const [username, setUsername] = useState(() => readUser().username || '');
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const [profileMessage, setProfileMessage] = useState('');
  const [passwordError, setPasswordError] = useState('');
  const loginRoute = admin ? '/admin/login' : '/login';
  useEffect(() => {
    if (admin ? !localStorage.getItem('adminToken') : !readUser().id) navigate(loginRoute, { replace: true });
  }, [admin, loginRoute, navigate]);
  const saveProfile = async event => {
    event.preventDefault();
    if (pending.current) return;
    const body = ordinaryProfileBody(username);
    if (!body.username || Array.from(body.username).length > 50) {
      setProfileMessage('请输入 1–50 个字符的用户名'); return;
    }
    pending.current = true; setBusy(true); setProfileMessage('');
    try {
      const response = await authAPI.updateUser(body);
      const saved = response.data?.username ?? body.username;
      localStorage.setItem('user', JSON.stringify({ ...readUser(), username: saved }));
      setUsername(saved); setProfileMessage('用户名已保存');
    } catch { setProfileMessage('保存失败，请确认已登录后重试'); }
    finally { pending.current = false; setBusy(false); }
  };
  const changePassword = async event => {
    event.preventDefault();
    if (pending.current) return;
    const validation = validatePasswordChange(current, next, confirm);
    if (validation) { setPasswordError(validation); return; }
    pending.current = true; setBusy(true); setPasswordError('');
    try {
      if (admin) {
        await adminAuthAPI.changePassword(adminPasswordBody(current, next));
        clearAdminSession();
      } else {
        await authAPI.updateUser(ordinaryPasswordBody(current, next));
        clearOrdinarySession();
      }
      navigate(loginRoute, { replace: true, state: { passwordChanged: true } });
    } catch { setPasswordError('修改失败，请核对当前密码和登录状态后重试'); }
    finally { setCurrent(''); setNext(''); setConfirm(''); pending.current = false; setBusy(false); }
  };
  return <main className="account-settings">
    <div className="account-heading">
      <div><h1>账号设置</h1><p>{admin ? '管理员账户安全' : '个人资料与账户安全'}</p></div>
      {!admin && <button className="btn" type="button" onClick={() => navigate('/chat')}>返回对话</button>}
    </div>
    {!admin && <section className="account-panel">
      <h2>个人资料</h2>
      <form onSubmit={saveProfile}>
        <label htmlFor="account-username">用户名</label>
        <input id="account-username" value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" required disabled={busy} />
        {profileMessage && <p role="status" className="account-message">{profileMessage}</p>}
        <button type="submit" className="btn btn-primary" disabled={busy}>保存资料</button>
      </form>
    </section>}
    <section className="account-panel">
      <h2>修改密码</h2>
      <p>请输入当前密码。新密码至少 8 个字符，最多 72 个 UTF-8 字节。修改成功后需要重新登录。</p>
      <form onSubmit={changePassword}>
        <label htmlFor="account-current">当前密码</label>
        <input id="account-current" type="password" autoComplete="current-password" value={current} onChange={e => setCurrent(e.target.value)} required disabled={busy} />
        <label htmlFor="account-new">新密码</label>
        <input id="account-new" type="password" autoComplete="new-password" value={next} onChange={e => setNext(e.target.value)} required disabled={busy} />
        <label htmlFor="account-confirm">确认新密码</label>
        <input id="account-confirm" type="password" autoComplete="new-password" value={confirm} onChange={e => setConfirm(e.target.value)} required disabled={busy} />
        {passwordError && <p role="alert" className="account-error">{passwordError}</p>}
        <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? '处理中…' : '修改密码'}</button>
      </form>
    </section>
  </main>;
}

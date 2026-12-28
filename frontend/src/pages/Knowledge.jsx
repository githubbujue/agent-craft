import { useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { knowledgeAPI } from '../api/index';
import KnowledgeLibraryManager from '../components/KnowledgeLibraryManager';
import './Knowledge.css';

export default function Knowledge() {
  const navigate = useNavigate();
  const location = useLocation();
  const userId = localStorage.getItem('userId');
  useEffect(() => {
    if (!userId) navigate('/login');
  }, [userId, navigate]);
  if (!userId) return null;
  const docId = new URLSearchParams(location.search).get('docId');
  return <div className="knowledge-container">
    <div className="knowledge-header"><h1>知识库</h1><button className="btn btn-default" onClick={() => navigate('/chat')}>返回聊天</button></div>
    <KnowledgeLibraryManager key={userId} api={knowledgeAPI} actorId={userId} docId={docId} />
  </div>;
}

import { useLocation } from 'react-router-dom';
import { knowledgeManagementAPI } from '../../api/admin';
import KnowledgeLibraryManager from '../../components/KnowledgeLibraryManager';
import '../Knowledge.css';
import './AdminDashboard.css';

export default function KnowledgeManagement() {
  const adminId = localStorage.getItem('adminId');
  const docId = new URLSearchParams(useLocation().search).get('docId');
  return <div>
    <div className="page-header"><h1>知识库管理</h1><p>管理共享知识库与文档。其他用户的个人知识库不在管理范围内。</p></div>
    <KnowledgeLibraryManager key={adminId} api={knowledgeManagementAPI} actorId={adminId} admin docId={docId} />
  </div>;
}

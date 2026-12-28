import KnowledgeScope, { useKnowledgeScope } from '../components/KnowledgeScope';
import { sourceLibraryLabel } from '../utils/knowledgeLibraries.js';
import { useState, useEffect, useRef } from 'react';
import Markdown from '../components/Markdown';
import { useNavigate } from 'react-router-dom';
import { chatAPI, knowledgeAPI } from '../api';
import { TASK_TYPE_COLORS } from '../styles/palette';
import { idFromHistory, idFromSaved, canSubmitFeedback } from '../utils/persistedMessageId';
import './Chat.css';

const TASK_TYPE_INFO = {
  chitchat: { icon: '💬', label: '闲聊', color: TASK_TYPE_COLORS.chitchat },
  knowledge_qa: { icon: '📚', label: '知识问答', color: TASK_TYPE_COLORS.knowledge_qa },
  admin_copilot: { icon: '⚙️', label: '管理助手', color: TASK_TYPE_COLORS.admin_copilot },
  knowledge_inspection: { icon: '🔍', label: '知识巡检', color: TASK_TYPE_COLORS.knowledge_inspection },
  reasoning: { icon: '🧠', label: '深度推理', color: TASK_TYPE_COLORS.reasoning },
  unknown: { icon: '🤖', label: 'AI助手', color: TASK_TYPE_COLORS.unknown }
};

// 欢迎区的示例问题: 点一下直接提问, 省去"想开场白"的成本
const EXAMPLE_QUESTIONS = [
  '知识库里有哪几份文档？',
  '什么是数据库索引？',
  '帮我看看最近的知识巡检结果',
  '最近的运营数据怎么样？',
];

// 会话按时间分组(参照主流对话产品的做法): 置顶 / 昨天 / 7 天内 / 30 天内 / 更早
// 时间轴是"找回上次对话"的主要线索, 比一长串平铺更容易扫读
const DAY_MS = 86400000;
const buildConversationGroups = (list) => {
  const now = new Date();
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const buckets = [['置顶', []], ['昨天', []], ['7 天内', []], ['30 天内', []], ['更早', []]];
  const map = Object.fromEntries(buckets);
  (list || []).forEach((conv) => {
    if (conv.isPinned) {
      map['置顶'].push(conv);
      return;
    }
    const t = conv.createTime ? new Date(conv.createTime).getTime() : 0;
    const diff = todayStart - t;
    if (diff < DAY_MS) map['昨天'].push(conv);
    else if (diff < 7 * DAY_MS) map['7 天内'].push(conv);
    else if (diff < 30 * DAY_MS) map['30 天内'].push(conv);
    else map['更早'].push(conv);
  });
  return buckets.filter(([, items]) => items.length > 0);
};

// 账号菜单的副标题: 手机号是最能说明"这是谁"的信息, 但原样显示没必要 —— 脱敏成 138****8000。
// 没有手机号时退回用户 ID; 两者都没有就返回空串(调用处据此不渲染这一行)。
const formatUserMeta = (user) => {
  const phone = user?.phone;
  if (phone && /^1\d{10}$/.test(phone)) {
    return `${phone.slice(0, 3)}****${phone.slice(7)}`;
  }
  if (user?.id) {
    return `ID: ${user.id}`;
  }
  return '';
};

export default function Chat() {
  const navigate = useNavigate();
  const userId = parseInt(localStorage.getItem('userId'));
  const [conversations, setConversations] = useState([]);
  const [currentConversation, setCurrentConversation] = useState(null);
  const kbScope = useKnowledgeScope(knowledgeAPI, userId, currentConversation?.id, false);
  const [messages, setMessages] = useState([]);
  const [inputMessage, setInputMessage] = useState('');
  const [loading, setLoading] = useState(false);
  const [processingStep, setProcessingStep] = useState(null);
  const [currentTaskType, setCurrentTaskType] = useState(null);
  const [menuOpenId, setMenuOpenId] = useState(null);
  const [editingId, setEditingId] = useState(null);
  const [editTitle, setEditTitle] = useState('');
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [deleteConversationId, setDeleteConversationId] = useState(null);
  const [abortController, setAbortController] = useState(null);
  const [abortedRequests, setAbortedRequests] = useState(new Set());
  const [uploadedImage, setUploadedImage] = useState(null);
  const [uploadedImageId, setUploadedImageId] = useState(null);
  const [uploadingImage, setUploadingImage] = useState(false);
  const [previewImage, setPreviewImage] = useState(null);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [displayName, setDisplayName] = useState('用户');
  const [userMeta, setUserMeta] = useState('');
  const messagesEndRef = useRef(null);
  const menuRef = useRef(null);
  const userMenuRef = useRef(null);
  const fileInputRef = useRef(null);

  // 读取登录时写入的用户信息(Login.jsx 存入 localStorage.user)
  useEffect(() => {
    try {
      const u = JSON.parse(localStorage.getItem('user') || '{}');
      setDisplayName(u.username || u.nickname || '用户');
      setUserMeta(formatUserMeta(u));
    } catch {
      // localStorage 内容异常时保持默认值, 不阻断页面渲染
    }
  }, []);

  useEffect(() => {
    document.title = 'AI 知识系统-智能对话';
    return () => {
      document.title = 'AI 知识系统';
    };
  }, []);

  useEffect(() => {
    if (!userId) {
      navigate('/login');
      return;
    }
    loadConversations();
  }, [userId, navigate]);

  useEffect(() => {
    if (currentConversation) {
      loadMessages(currentConversation.id);
    }
  }, [currentConversation]);

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  const getFileInfo = (fullName) => {
    if (!fullName) return { icon: '📄', name: '相关文档' };

    const uuidRegex = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_/i;
    const cleanName = fullName.replace(uuidRegex, '');

    const ext = cleanName.split('.').pop().toLowerCase();
    let icon = '📄';
    switch (ext) {
      case 'pdf': icon = '📕'; break;
      case 'doc':
      case 'docx': icon = '📘'; break;
      case 'txt': icon = '📄'; break;
      case 'md': icon = '📝'; break;
      case 'xlsx':
      case 'xls': icon = '📗'; break;
      case 'ppt':
      case 'pptx': icon = '📙'; break;
      case 'zip':
      case 'rar': icon = '📦'; break;
      default: icon = '📄';
    }

    return { icon, name: cleanName };
  };

  const renderSources = (sourcesJson) => {
    if (!sourcesJson) return null;
    try {
      const sources = JSON.parse(sourcesJson);
      if (!Array.isArray(sources) || sources.length === 0) return null;
      return (
        <div className="message-sources">
          <h4>参考来源:</h4>
          <ul>
            {sources.map((s, i) => {
              const { icon, name } = getFileInfo(s.doc || s.doc_name || s.docName);
              const chunkLabel = s.chunk_count > 1 ? `（${s.chunk_count} 段）` : '';
              const docId = s.doc_id || s.docId;
              const isDocument = /^\d+$/.test(String(docId || ''));
              const label = sourceLibraryLabel(s);
              return (
                <li key={i}>
                  {!isDocument && s.source && (s.source.startsWith('http://') || s.source.startsWith('https://')) ? (
                      <span className="source-link" onClick={() => window.open(s.source, '_blank', 'noopener,noreferrer')}>
                        {icon} {name}{chunkLabel}{label}
                      </span>
                  ) : (
                      <span className="source-link" onClick={() => isDocument && window.open(`/knowledge?docId=${encodeURIComponent(docId)}`, '_blank', 'noopener,noreferrer')}>
                        {icon} {name}{chunkLabel}{label}
                      </span>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      );
    } catch (e) {
      console.error("Parse sources failed", e);
      return null;
    }
  };

  const getTaskTypeBadge = (taskType) => {
    const info = TASK_TYPE_INFO[taskType] || TASK_TYPE_INFO.unknown;
    return (
      <span
        className="task-type-badge"
        style={{ backgroundColor: info.color + '20', color: info.color }}
        title={`任务类型: ${info.label}`}
      >
        {info.icon} {info.label}
      </span>
    );
  };

  useEffect(() => {
    const handleClickOutside = (event) => {
      if (menuRef.current && !menuRef.current.contains(event.target)) {
        setMenuOpenId(null);
      }
      // 账号菜单同理: 点到外面就收起
      if (userMenuRef.current && !userMenuRef.current.contains(event.target)) {
        setUserMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, []);

  const handleMenuClick = (id, e) => {
    e.stopPropagation();
    setMenuOpenId(menuOpenId === id ? null : id);
  };

  const handlePin = async (conv, e) => {
    e.stopPropagation();
    setMenuOpenId(null);
    try {
      await chatAPI.updateConversation(conv.id, { isPinned: !conv.isPinned });
      loadConversations();
    } catch (err) {
      console.error('更新置顶失败', err);
    }
  };

  const handleRenameStart = (conv, e) => {
    e.stopPropagation();
    setMenuOpenId(null);
    setEditingId(conv.id);
    setEditTitle(conv.title);
  };

  const handleRenameSave = async (id) => {
    try {
      await chatAPI.updateConversation(id, { title: editTitle });
      setEditingId(null);
      loadConversations();
    } catch (err) {
      console.error('重命名失败', err);
    }
  };

  const handleRenameKeyDown = (e, id) => {
    if (e.key === 'Enter') {
      handleRenameSave(id);
    } else if (e.key === 'Escape') {
      setEditingId(null);
    }
  };

  const handleDelete = (id, e) => {
    e.stopPropagation();
    setMenuOpenId(null);
    setDeleteConversationId(id);
    setShowDeleteConfirm(true);
  };

  const handleDeleteConfirm = async () => {
    if (!deleteConversationId) return;

    try {
      await chatAPI.deleteConversation(deleteConversationId);
      setConversations(conversations.filter(c => c.id !== deleteConversationId));
      if (currentConversation?.id === deleteConversationId) {
        setCurrentConversation(null);
        setMessages([]);
      }
    } catch (err) {
      console.error('删除会话失败:', err);
    } finally {
      setShowDeleteConfirm(false);
      setDeleteConversationId(null);
    }
  };

  const handleDeleteCancel = () => {
    setShowDeleteConfirm(false);
    setDeleteConversationId(null);
  };

  const loadConversations = async () => {
    try {
      const response = await chatAPI.getConversations(userId);
      setConversations(response.data || []);
    } catch (err) {
      console.error('加载会话失败:', err);
    }
  };

  const loadMessages = async (conversationId) => {
    try {
      const response = await chatAPI.getMessages(conversationId);
      const messages = response.data || [];
      const messagesWithFeedback = messages.map(msg => {
        const persistedMessageId = idFromHistory(msg);
        return {
          ...msg,
          id: persistedMessageId || msg.id,
          persistedMessageId,
          feedbackType: msg.feedbackType || msg.feedback || null
        };
      });
      messagesWithFeedback.sort((a, b) => new Date(a.createTime) - new Date(b.createTime));
      setMessages(messagesWithFeedback);
    } catch (err) {
      console.error('加载消息失败:', err);
    }
  };

  const handleCreateConversation = async () => {
    try {
      const response = await chatAPI.createConversation(userId, '新对话');
      setConversations([response.data, ...conversations]);
      setCurrentConversation(response.data);
      // 返回新会话对象: 调用方(如"进来即可提问")需要立刻拿到 id 继续后续流程
      return response.data;
    } catch (err) {
      console.error('创建会话失败:', err);
      return null;
    }
  };

  const handleDeleteConversation = (id, e) => {
    e.stopPropagation();
    setDeleteConversationId(id);
    setShowDeleteConfirm(true);
  };

  // overrideText: 由"示例问题"卡片传入 —— 点击即发送, 不必等用户手动回车
  const handleSendMessage = async (e, overrideText) => {
    e.preventDefault();
    const text = overrideText !== undefined ? overrideText : inputMessage;
    if ((!text.trim() && !uploadedImage) || !kbScope.canSend || loading) return;
    const selectedKbScope = kbScope.request();

    // 允许"进来就能提问": 还没有会话时静默创建一个, 不必先点"开始新对话"
    let conv = currentConversation;
    if (!conv) {
      conv = await handleCreateConversation();
      if (!conv) return;
      kbScope.preserveDraft(conv.id, selectedKbScope);
    }

    let messageContent = text;
    if (uploadedImage) {
      messageContent = `[图片: ${uploadedImage.name}]\n${inputMessage}`;
    }

    const userMessage = {
      id: Date.now(),
      conversationId: conv.id,
      role: 'user',
      content: messageContent,
      imageUrl: uploadedImage?.url,
      createTime: new Date().toISOString()
    };

    const thinkingMessageId = Date.now() + 1;
    const thinkingMessage = {
      id: thinkingMessageId,
      conversationId: conv.id,
      role: 'assistant',
      content: '',
      isStreaming: true,
      persistedMessageId: null,
      processingStep: null,
      taskType: null,
      createTime: new Date().toISOString()
    };

    const requestId = Date.now() + Math.random();

    setMessages(prev => [...prev, userMessage, thinkingMessage]);
    setInputMessage('');
    setUploadedImage(null);
    setUploadedImageId(null);
    setLoading(true);
    setProcessingStep('understanding');
    setCurrentTaskType(null);

    const controller = new AbortController();
    setAbortController(controller);

    try {
      let aiRequestContent = text;
      if (uploadedImage && uploadedImageId) {
        aiRequestContent = `请根据图片内容回答问题。图片ID: ${uploadedImageId}\n图片名称: ${uploadedImage.name}\n图片URL: ${uploadedImage.url}\n问题: ${text}`;
      }

      // 流式接收: 逐 token 实时更新最后一条 assistant 消息（先挂临时 id, 落库后替换为真实 id）
      let liveMessageId = thinkingMessageId;
      // 已接收的正文（用于判断"是否已经出现可见内容"）
      let streamedText = '';
      await chatAPI.sendMessageStream(
        {
          userId,
          conversationId: conv.id,
          content: aiRequestContent,
          ...selectedKbScope
        },
        {
          onEvent: (evt) => {
            if (abortedRequests.has(requestId)) return;
            const eventMessageId = liveMessageId;
            switch (evt.type) {
              case 'routed':
                // 路由确定 → "理解中" 切 "生成中"
                setProcessingStep('generating');
                if (evt.task_type) setCurrentTaskType(evt.task_type);
                break;
              case 'token': {
                const delta = evt.content || '';
                // 空 token 不改变 UI：模型流开头常吐若干空块,
                // 若此时就关闭思考动画, 会露出一段空白气泡
                if (!delta) break;
                streamedText += delta;
                // 只有真正出现可见字符（非空白/换行）才隐藏思考动画, 保证动画无缝衔接到正文
                if (streamedText.trim().length > 0) {
                  setProcessingStep(null);
                }
                setMessages(prev => prev.map(m => m.id === eventMessageId
                  ? { ...m, content: (m.content || '') + delta, isStreaming: true }
                  : m));
                break;
              }
              case 'end': {
                // end 携带完整回答, 以其为准（比逐 token 拼接更可靠）。
                // content 有两种形态: 字符串 或 对象 {answer, sources, task_type}（闲聊等链路）
                const ec = evt.content;
                const endText = typeof ec === 'string'
                  ? ec
                  : (ec && typeof ec === 'object' ? (ec.answer || '') : '');
                if (endText && endText.trim().length > 0) {
                  setProcessingStep(null);
                  setMessages(prev => prev.map(m => m.id === eventMessageId
                    ? {
                        ...m,
                        content: endText,
                        taskType: (ec && typeof ec === 'object' && ec.task_type) || m.taskType
                      }
                    : m));
                }
                if (ec && typeof ec === 'object' && Array.isArray(ec.sources)) {
                  setMessages(prev => prev.map(m => m.id === eventMessageId
                    ? { ...m, sources: JSON.stringify(ec.sources) } : m));
                }
                break;
              }
              case 'sources':
                setMessages(prev => prev.map(m => m.id === eventMessageId
                  ? {
                      ...m,
                      sources: JSON.stringify(evt.sources || []),
                      taskType: evt.task_type || m.taskType
                    }
                  : m));
                break;
              case 'saved': {
                // Only this event proves a database commit. Keep the exact decimal id.
                const persistedMessageId = idFromSaved(evt);
                if (persistedMessageId) {
                  const previousId = liveMessageId;
                  setMessages(prev => prev.map(m => m.id === previousId
                    ? { ...m, id: persistedMessageId, persistedMessageId } : m));
                  liveMessageId = persistedMessageId;
                }
                break;
              }
              case 'error':
                setMessages(prev => prev.map(m => m.id === eventMessageId
                  ? { ...m, content: evt.content || '抱歉，服务暂时不可用。' } : m));
                break;
              default:
                break;
            }
          },
          onComplete: () => {
            // 流结束（正常结束 / 用户中止 都会走这里）: 统一收尾
            setMessages(prev => prev.map(m => (m.id === liveMessageId || m.isStreaming)
              ? {
                  ...m,
                  // 边界保护: 流结束了却没有任何内容时, 不留空白气泡
                  content: (m.content && m.content.trim()) ? m.content : '（本次未生成内容，请重试）',
                  isStreaming: false,
                  processingStep: null
                }
              : m));
            setLoading(false);
            setProcessingStep(null);
            setAbortController(null);
            loadConversations();
          },
          onError: (err) => {
            console.error('发送消息失败:', err);
            setMessages(prev => prev.map(m => m.id === liveMessageId
              ? { ...m, content: '抱歉，我暂时无法回答这个问题，请稍后再试。', isStreaming: false }
              : m));
            setLoading(false);
            setProcessingStep(null);
            setAbortController(null);
          }
        },
        { signal: controller.signal }
      );
    } catch (err) {
      // 兜底（正常情况下错误已在 onError 中处理）
      console.error('发送消息异常:', err);
      setMessages(prev => prev.map(m => m.id === thinkingMessageId
        ? { ...m, content: '抱歉，我暂时无法回答这个问题，请稍后再试。', isStreaming: false }
        : m));
      setLoading(false);
      setProcessingStep(null);
      setAbortController(null);
    }
  };

  // 示例问题卡片: 点击即发送(复用主发送链路, 无会话时会自动创建)
  const handleExampleClick = (question) => {
    handleSendMessage({ preventDefault: () => {} }, question);
  };

  const handleStopGeneration = () => {
    if (abortController) {
      abortController.abort();
      setMessages(prev => {
        const lastAssistantMessageIndex = prev.findLastIndex(
          msg => msg.role === 'assistant' && (msg.isStreaming || msg.processingStep)
        );
        if (lastAssistantMessageIndex !== -1) {
          const updatedMessages = [...prev];
          const target = updatedMessages[lastAssistantMessageIndex];
          updatedMessages[lastAssistantMessageIndex] = {
            ...target,
            // 与后端策略一致: 已生成的内容保留（后端也会保存已生成部分）,
            // 仅当一个字都还没生成时才显示"已停止回答"
            content: target.content ? target.content + '\n\n（已停止生成）' : '已停止回答',
            isStreaming: false,
            processingStep: null
          };
          return updatedMessages;
        }
        return prev;
      });
      setLoading(false);
      setProcessingStep(null);
      setAbortController(null);
    }
  };

  const handleFeedback = async (messageId, type) => {
    const target = messages.find(msg => msg.id === messageId);
    if (!canSubmitFeedback(target)) return;
    const persistedMessageId = target.persistedMessageId;
    try {
      await chatAPI.submitFeedback(persistedMessageId, type);

      setMessages(prev => prev.map(msg =>
        msg.persistedMessageId === persistedMessageId
          ? { ...msg, feedbackType: type }
          : msg
      ));
    } catch (err) {
      console.error('提交反馈失败:', err);
    }
  };

  const handleLogout = () => {
    localStorage.removeItem('user');
    localStorage.removeItem('userId');
    navigate('/login');
  };

  const handleImageUploadClick = () => {
    fileInputRef.current?.click();
  };

  const handleFileChange = async (e) => {
    const file = e.target.files[0];
    if (!file || !currentConversation) return;

    if (!file.type.startsWith('image/')) {
      alert('请选择图片文件');
      return;
    }

    setUploadingImage(true);

    try {
      const result = await chatAPI.uploadImage(file);
      const imageData = result.data || result;
      setUploadedImage({
        name: file.name,
        url: `/api/chat/view/image/${imageData.id}`,
        size: file.size
      });
      setUploadedImageId(imageData.id);
      setUploadingImage(false);
    } catch (err) {
      console.error('图片上传失败:', err);
      alert('图片上传失败: ' + (err.message || '未知错误'));
      setUploadingImage(false);
    }
  };

  const handleRemoveImage = () => {
    setUploadedImage(null);
    setUploadedImageId(null);
  };

  const handleImageClick = (imageUrl) => {
    setPreviewImage(imageUrl);
  };

  const handleClosePreview = () => {
    setPreviewImage(null);
  };

  const getProcessingMessage = () => {
    // 文案衔接: 发送后先"思考中"（意图分类 + 检索阶段）, 路由确定后切"生成中",
    // 直到出现第一个可见字符才隐藏动画 —— 中间不出现空白气泡
    const steps = {
      understanding: { icon: '🤔', text: '正在思考...' },
      retrieving: { icon: '🔍', text: '正在检索知识库...' },
      generating: { icon: '✍️', text: '正在生成回答...' }
    };
    return steps[processingStep] || null;
  };

  return (
    <div className="chat-layout">
      <div className="chat-sidebar">
        <div className="sidebar-header">
          <div className="sidebar-logo" onClick={() => navigate('/')}>
            <h2>🤖 AI Knowledge</h2>
          </div>
          <button className="new-chat-btn" onClick={handleCreateConversation}>
            <span className="new-chat-icon">+</span> 开启新对话
          </button>
        </div>

        <div className="conversation-list">
          {buildConversationGroups(conversations).map(([groupLabel, groupItems]) => (
            <div className="conversation-group" key={groupLabel}>
              <div className="conversation-group-title">{groupLabel}</div>
              {groupItems.map(conv => (
            <div
              key={conv.id}
              className={`conversation-item ${currentConversation?.id === conv.id ? 'active' : ''} ${conv.isPinned ? 'pinned' : ''}`}
              onClick={() => setCurrentConversation(conv)}
            >
              {editingId === conv.id ? (
                <input
                  type="text"
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  onBlur={() => handleRenameSave(conv.id)}
                  onKeyDown={(e) => handleRenameKeyDown(e, conv.id)}
                  autoFocus
                  className="rename-input"
                  onClick={(e) => e.stopPropagation()}
                />
              ) : (
                <span className="conversation-title">
                  {conv.title || '新对话'}
                </span>
              )}

              <button
                className="menu-btn"
                onClick={(e) => handleMenuClick(conv.id, e)}
              >
                •••
              </button>

              {menuOpenId === conv.id && (
                <div className="context-menu" ref={menuRef}>
                  <div className="menu-item" onClick={(e) => handleRenameStart(conv, e)}>
                    ✏️ 重命名
                  </div>
                  <div className="menu-item" onClick={(e) => handlePin(conv, e)}>
                    {conv.isPinned ? '🚫 取消置顶' : '📌 置顶'}
                  </div>
                  <div className="menu-item delete" onClick={(e) => handleDelete(conv.id, e)}>
                    🗑️ 删除
                  </div>
                </div>
              )}
            </div>
              ))}
            </div>
          ))}
        </div>

        {/* 侧栏底部: 用户区(头像 + 用户名 + 更多)。原来这里是一个"退出登录"按钮,
            现在把登录信息与退出一起收进账号菜单, 点击才展开 —— 与主流对话产品形态一致 */}
        <div className="sidebar-footer" ref={userMenuRef}>
          <div
            className={`user-profile ${userMenuOpen ? 'open' : ''}`}
            onClick={() => setUserMenuOpen(v => !v)}
            title="账号"
          >
            <div className="user-avatar">👤</div>
            <span className="user-name">{displayName}</span>
            <span className="user-more">•••</span>
          </div>

          {userMenuOpen && (
            <div className="user-menu">
              <div className="user-menu-header">
                <div className="user-menu-avatar">👤</div>
                <div className="user-menu-info">
                  <div className="user-menu-name">{displayName}</div>
                  {/* 副标题用脱敏手机号(或用户 ID), 比无信息量的"已登录"有用 */}
                  {userMeta && <div className="user-menu-sub">{userMeta}</div>}
                </div>
              </div>
              <div className="user-menu-divider" />
              <div
                className="user-menu-item"
                onClick={() => {
                  setUserMenuOpen(false);
                  navigate('/knowledge');
                }}
              >
                <span className="user-menu-icon">📚</span>
                知识库
              </div>
              <div className="user-menu-item" onClick={() => { setUserMenuOpen(false); navigate("/account"); }}>
                <span className="user-menu-icon">⚙️</span>
                账号设置
              </div>
              <div className="user-menu-item" onClick={handleLogout}>
                <span className="user-menu-icon">⏻</span>
                退出登录
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="chat-main">
        <>
            <div className="chat-header">
              <div className="chat-header-left">
                <h3>{currentConversation?.title || '新对话'}</h3>
              </div>
            </div>

            <div className="messages-container">
              {messages.length === 0 ? (
                <div className="welcome-screen">
                  <div className="welcome-avatar">🤖</div>
                  <h1>今天有什么可以帮到你？</h1>
                  <p className="welcome-hint">基于知识库回答，并标注引用来源</p>
                  <div className="example-grid">
                    {EXAMPLE_QUESTIONS.map((q) => (
                      <button
                        key={q}
                        type="button"
                        className="example-card"
                        onClick={() => handleExampleClick(q)}
                      >
                        {q}
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                messages.map((msg, index) => (
                  <div key={msg.id || index} className={`message-row ${msg.role}`}>
                    <div className="message-content-wrapper">
                      <div className="message-avatar">
                        {msg.role === 'user' ? '👤' : '🤖'}
                      </div>
                      <div className="message-body">
                        {msg.role === 'assistant' && msg.isStreaming && processingStep ? (
                          <div className="processing-indicator">
                            <div className="processing-icon">{getProcessingMessage()?.icon}</div>
                            <div className="processing-text">{getProcessingMessage()?.text}</div>
                            <div className="processing-dots">
                              <span className="dot"></span>
                              <span className="dot"></span>
                              <span className="dot"></span>
                            </div>
                          </div>
                        ) : (
                          <>
                            {msg.role === 'assistant' && msg.taskType && (
                              <div className="message-task-type">
                                {getTaskTypeBadge(msg.taskType)}
                              </div>
                            )}
                            {msg.role === 'assistant'
                              ? <Markdown content={msg.content} />
                              : msg.content}
                            {msg.imageUrl && (
                              <div className="message-image">
                                <img
                                  src={msg.imageUrl}
                                  alt="用户上传的图片"
                                  onClick={() => handleImageClick(msg.imageUrl)}
                                />
                              </div>
                            )}
                            {msg.role === 'assistant' && msg.sources && renderSources(msg.sources)}
                          </>
                        )}
                      </div>
                      {canSubmitFeedback(msg) && (
                        <div className="message-feedback">
                          <button
                            className={`feedback-btn like ${msg.feedbackType === 'like' ? 'active' : ''}`}
                            onClick={() => handleFeedback(msg.id, 'like')}
                            title="点赞"
                          >
                            👍
                          </button>
                          <button
                            className={`feedback-btn dislike ${msg.feedbackType === 'dislike' ? 'active' : ''}`}
                            onClick={() => handleFeedback(msg.id, 'dislike')}
                            title="点踩"
                          >
                            👎
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                ))
              )}
              <div ref={messagesEndRef} />
            </div>

            <div className="input-container">
              <div className="input-wrapper">
                {uploadedImage && (
                  <div className="uploaded-image-preview">
                    <div className="image-info">
                      <span className="image-name">{uploadedImage.name}</span>
                      <span className="image-size">{Math.round(uploadedImage.size / 1024)}KB</span>
                    </div>
                    <button
                      type="button"
                      className="remove-image-btn"
                      onClick={handleRemoveImage}
                      title="移除图片"
                    >
                      ✕
                    </button>
                  </div>
                )}

                <KnowledgeScope scope={kbScope} disabled={loading} />
                <form className="chat-input-area" onSubmit={handleSendMessage}>
                  <textarea
                    value={inputMessage}
                    onChange={(e) => setInputMessage(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.shiftKey) {
                        e.preventDefault();
                        handleSendMessage(e);
                      }
                    }}
                    placeholder={uploadedImage ? "输入关于图片的问题..." : "给 AI 发送消息..."}
                    rows={1}
                  />
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept="image/*"
                    onChange={handleFileChange}
                    style={{ display: 'none' }}
                  />
                  <div className="input-buttons">
                    <button
                      type="button"
                      className="upload-btn"
                      onClick={handleImageUploadClick}
                      disabled={uploadingImage || uploadedImage}
                      title="上传图片"
                    >
                      📷
                    </button>
                    {loading && (
                      <button
                        type="button"
                        className="stop-btn"
                        onClick={handleStopGeneration}
                        title="停止生成"
                      >
                        ⏹️
                      </button>
                    )}
                    <button type="submit" className="send-btn" disabled={(!inputMessage.trim() && !uploadedImage) || !kbScope.canSend || loading}>
                      ➤
                    </button>
                  </div>
                </form>
              </div>
            </div>
          </>
      </div>

      {showDeleteConfirm && (
        <div className="modal-overlay">
          <div className="modal-content">
            <div className="modal-header">
              <h3>确认删除</h3>
            </div>
            <div className="modal-body">
              <p>确定删除此对话吗？</p>
            </div>
            <div className="modal-footer">
              <button className="modal-btn cancel" onClick={handleDeleteCancel}>
                取消
              </button>
              <button className="modal-btn confirm" onClick={handleDeleteConfirm}>
                确定
              </button>
            </div>
          </div>
        </div>
      )}

      {previewImage && (
        <div className="image-preview-overlay" onClick={handleClosePreview}>
          <div className="image-preview-content" onClick={(e) => e.stopPropagation()}>
            <img src={previewImage} alt="预览图片" />
          </div>
          <button className="image-preview-close" onClick={handleClosePreview}>
            ×
          </button>
        </div>
      )}
    </div>
  );
}
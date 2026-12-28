from fastapi import APIRouter, Depends, HTTPException, Request
from api.internal_auth import require_internal_token
from fastapi.responses import StreamingResponse
from starlette.concurrency import iterate_in_threadpool
from pydantic import BaseModel, StrictInt
from core.parser import DocumentParser
from core.upload_contract import document_extension, usable_documents, UnsupportedDocument, EmptyDocument, DocumentLimit
from core.vector_store import vector_store
from core.knowledge_scope import authorize_read, use_scope, locked_document, replace_chunks
from core.llm import LLMService
from core.mysql_client import mysql_client
from workflows import RouterAgent
import os
import re
import logging
import json
import time
import uuid
from core.events import EventBus, Event
from core.run_context import set_run_id
from core.provider_telemetry import begin_run, finish_run


# 配置结构化日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(require_internal_token)])

# 初始化 RouterAgent
router_agent = RouterAgent()

# 问题类型判断器 - 判断问题是否应该返回文档引用
def should_return_sources(question: str) -> bool:
    """
    判断用户问题是否应该返回文档引用

    规则：
    1. 技术类、专业类、知识类问题 - 返回文档引用（优先匹配）
    2. 生活类、聊天类、娱乐类问题 - 不返回文档引用
    3. 基于关键词和问题模式判断
    """
    lower_question = question.lower()

    # 1. 技术类、专业类、知识类问题 - 返回文档引用（优先匹配）
    # 这些关键词表示可能需要专业知识
    knowledge_keywords = [
        # 技术相关 - 精确匹配模式
        "什么是", "如何", "怎么", "为什么", "原理", "机制", "工作",
        "定义", "概念", "术语", "解释", "说明",
        "步骤", "流程", "方法", "技巧", "策略",
        "优势", "缺点", "优缺点", "特点", "特性",
        "比较", "对比", "区别", "差异",
        "应用", "用途", "使用场景", "案例",
        "发展", "历史", "趋势", "未来",
        "标准", "规范", "协议", "框架",

        # 专业领域
        "编程", "代码", "算法", "数据结构", "数据库",
        "网络", "安全", "加密", "协议",
        "人工智能", "机器学习", "深度学习", "神经网络",
        "大数据", "云计算", "物联网", "区块链",
        "数学", "物理", "化学", "生物", "医学",
        "经济", "金融", "商业", "管理", "营销",
        "法律", "法规", "政策", "制度",
        "教育", "学习", "培训", "课程",

        # 文档相关
        "文档", "资料", "文件", "报告", "论文", "研究",
        "根据", "参考", "依据", "来源",
    ]

    for keyword in knowledge_keywords:
        # 检查关键词是否在问题中
        if keyword in lower_question:
            # 特殊处理"什么是"和"是什么"的歧义
            if keyword == "什么是":
                # "什么是"应该匹配"什么是一级封锁协议"，但不匹配"是什么地方"
                # 检查"什么是"是否出现在问题开头或前面有边界
                if lower_question.startswith("什么是"):
                    logger.info(f"Question starts with '什么是': {question} - will return sources if found")
                    return True
                # 检查"什么是"是否作为独立词出现
                pattern = r'(^|\s|[,.!?;:])什么是($|\s|[,.!?;:])'
                if re.search(pattern, lower_question):
                    logger.info(f"Question contains '什么是' as separate word: {question} - will return sources if found")
                    return True
            else:
                # 对于其他关键词，简单匹配
                logger.info(f"Question classified as knowledge-related (keyword: '{keyword}'): {question} - will return sources if found")
                return True

    # 2. 生活类、聊天类、娱乐类问题 - 不返回文档引用
    life_chat_keywords = [
        # 问候聊天
        "你好", "您好", "hello", "hi", "早上好", "下午好", "晚上好",
        "最近好吗", "最近怎么样", "在干嘛", "在做什么",
        "谢谢", "感谢", "再见", "拜拜",

        # 知道/了解类闲聊
        "知道", "了解", "认识", "听说过", "听过",
        "你觉得", "你认为", "你怎么看", "你怎么想",

        # 日常生活
        "今天天气", "天气预报", "天气怎么样",
        "现在几点", "现在时间", "今天日期", "今天是",
        "有什么好吃的", "好吃", "美食", "餐厅", "饭店",
        "好玩", "旅游", "景点", "去哪里玩",
        "电影", "电视剧", "音乐", "歌曲", "娱乐",
        "购物", "买什么", "哪里买",
        "健康", "健身", "运动", "减肥",
        "感情", "恋爱", "爱情", "婚姻", "家庭",

        # 个人相关
        "你叫什么", "你是谁", "你是什么", "你的名字",
        "我帅吗", "我漂亮吗", "我聪明吗", "我怎么样",

        # 娱乐闲聊
        "讲个笑话", "说个故事", "唱首歌", "猜谜语",
        "星座", "运势", "算命", "占卜",

        # 询问意见/建议
        "可以吗", "行吗", "好吗", "对不对", "是不是",
        "能不能", "会不会", "要不要", "该不该",

        # 简单事实查询（可能不需要文档引用）
        "在哪里", "是什么地方", "哪个城市", "哪个国家",
        "多少钱", "价格", "贵不贵",
        "怎么去", "路线", "交通",
    ]

    for keyword in life_chat_keywords:
        if keyword in lower_question:
            # 特殊处理"是什么地方"的歧义
            if keyword == "是什么地方":
                # "是什么地方"应该匹配"北京是什么地方"，但不匹配"什么是一级封锁协议"
                # 检查"是什么地方"是否出现在问题中
                if "是什么地方" in lower_question:
                    logger.info(f"Question contains '是什么地方': {question} - will not return sources")
                    return False
            else:
                # 对于其他生活类关键词，简单匹配
                logger.info(f"Question classified as life/chat (keyword: '{keyword}'): {question} - will not return sources")
                return False

    # 3. 默认：对于不确定的问题，保守起见不返回文档引用
    # 只有明确的技术问题才返回引用，闲聊问题不返回
    logger.info(f"Question classification uncertain: {question} - will NOT return sources by default")
    return False

# 初始化核心服务
try:
    logger.info("Initializing DocumentParser...")
    parser = DocumentParser()
    logger.info("Using shared VectorStoreManager singleton...")
    logger.info("Initializing LLMService...")
    llm_service = LLMService()
    logger.info("Services initialized successfully.")
except Exception as e:
    logger.error(f"Error initializing services: {e}")
    # Consider whether to exit or just log, depending on whether the app can run partially.
    # For now, we'll let it run, but requests might fail.

class ParseRequest(BaseModel):
    file_path: str
    doc_id: int
    kb_id: StrictInt = 1
    user_id: str | None = None
    is_admin: bool = False

class ChatRequest(BaseModel):
    kb_ids: list[StrictInt] | None = None
    kb_mode: str = "manual"
    private_context: bool = False
    question: str
    context: str = "" # Optional, if context is passed directly (not used here)
    conversation_id: str = None # Optional, for conversation memory
    username: str = None # Optional, if username is provided
    is_admin: bool = False # Optional, whether user is admin
    user_id: str = None # Optional, 用户ID, 用于 Agent 执行留痕(agent_run.user_id)

class SummaryRequest(BaseModel):
    question: str

# 移除中间件，改用在每个路由中记录请求时间
# APIRouter 不支持 middleware 方法，中间件只能添加到 FastAPI 应用实例

@router.post("/parse")
async def parse_document(request: ParseRequest):
    """
    解析文档并存入向量库
    """
    start_time = time.time()
    try:
        document_extension(request.file_path)
        with locked_document(request.doc_id, request.kb_id, request.user_id, request.is_admin,
                             parse_path=request.file_path) as (connection, kb, row):
            path = row["file_path"]
            is_url = path.startswith("http://") or path.startswith("https://")
            if kb.visibility == "PERSONAL" and is_url:
                raise HTTPException(status_code=403, detail="Private document storage must be local")
            if not is_url and not os.path.exists(path):
                raise HTTPException(status_code=404, detail="Document file unavailable")
            chunks = usable_documents(parser.parse(path))
            for chunk in chunks:
                chunk.metadata.update(doc_id=request.doc_id, kb_id=kb.id,
                                      kb_name=kb.name, source=row["doc_name"])
            vector_store.replace_document(kb.id, request.doc_id, chunks)
            replace_chunks(connection, request.doc_id, chunks)

        process_time = time.time() - start_time
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/parse",
                "status_code": 200,
                "process_time": process_time
            })
        )
        return {"status": "success", "chunks_count": len(chunks)}
    except UnsupportedDocument:
        raise HTTPException(status_code=415, detail="不支持的文档格式") from None
    except DocumentLimit:
        raise HTTPException(status_code=413, detail="Document resource limit exceeded") from None
    except EmptyDocument:
        raise HTTPException(status_code=422, detail="文件无可索引文本或 OCR 失败") from None
    except HTTPException as e:
        process_time = time.time() - start_time
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/parse",
                "status_code": e.status_code,
                "process_time": process_time
            })
        )
        raise
    except Exception as e:
        process_time = time.time() - start_time
        logger.error(f"Error parsing document: {type(e).__name__}: {str(e)}", exc_info=True)
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/parse",
                "status_code": 500,
                "process_time": process_time
            })
        )
        # 不返回具体错误信息，避免泄露内部实现细节
        raise HTTPException(status_code=500, detail="文档解析失败")

@router.post("/ask")
async def ask_question(request: ChatRequest):
    """
    问答接口 - 使用 RouterAgent 进行任务路由
    """
    scope = authorize_read(request.kb_ids, request.user_id, request.is_admin,
                           request.conversation_id, request.private_context, request.kb_mode)
    run_id = str(uuid.uuid4())
    # 请求级 run_id：链路深处的评估器等遥测点经此获取，事件才能关联到同一次运行
    set_run_id(run_id)
    event_bus = EventBus()

    start_time = time.time()
    metrics_started = time.perf_counter()
    metrics_route, metrics_status = "unknown", "FAILED"
    begin_run(run_id)
    scope_context = use_scope(scope)
    scope_context.__enter__()
    try:
        logger.info("Received question (%d chars), is_admin=%s", len(request.question), request.is_admin)
        event_bus.publish(Event(
            event_type="run_started", run_id=run_id,
            data={
                # 留痕可读性: 管理端(is_admin)走的是管理助手链路, 与用户端问答区分开
                "goal": f"{'管理助手请求' if request.is_admin else '回答用户问题'}: {request.question[:50]}",
                "input_data": request.question,
                "conversation_id": request.conversation_id,
                "user_id": request.user_id,
                "trace_id": run_id,
                "private_context": scope.private_context,
                    "is_admin": request.is_admin,
            },
        ))

        # 处理身份相关问题
        lower_question = request.question.lower()
        identity_keywords = ["我是谁", "我叫什么", "我的名字", "我的身份"]
        if any(keyword in lower_question for keyword in identity_keywords) and request.username:
            logger.info("Answering identity question")
            answer = f"你是 {request.username}，是本系统的注册用户。"
            response = {"answer": answer, "sources": [], "task_type": "chitchat"}
            metrics_status = "COMPLETED"
        else:
            # 使用 RouterAgent 进行任务路由
            result = router_agent.route(
                input_text=request.question,
                conversation_id=request.conversation_id,
                # 与流式链路同理: 漏传 user_id 会让长期偏好写入对着 None 静默跳过
                user_id=request.user_id,
                context=request.context,
                username=request.username,
                is_admin=request.is_admin
            )
            
            metrics_status = "FAILED" if result.get("error") else "COMPLETED"
            # 构建响应
            response = {
                "answer": result.get("answer", ""),
                "sources": result.get("sources", []),
                "task_type": result.get("task_type", "unknown")
            }
            # 透传评估层元数据（检索充分性 + 答案质量）
            if result.get("evaluation"):
                response["evaluation"] = result["evaluation"]
        
        logger.info(f"Response generated successfully, task_type: {response.get('task_type')}")
        
        process_time = time.time() - start_time
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/ask",
                "status_code": 200,
                "process_time": process_time
            })
        )

        if metrics_status == "COMPLETED":
            event_bus.publish(Event(
                event_type="run_completed", run_id=run_id,
                data={"is_admin": request.is_admin, "output": response.get("answer", ""),
                      "task_type": response.get("task_type", "unknown"),
                      "total_ms": process_time},
            ))
        else:
            event_bus.publish(Event(event_type="run_failed", run_id=run_id,
                                    data={"is_admin": request.is_admin, "error": "问答未成功完成", "total_ms": process_time}))

        metrics_route = response.get('task_type', 'unknown')
        return response
    except HTTPException as e:
        metrics_status = "FAILED"
        process_time = time.time() - start_time
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/ask",
                "status_code": e.status_code,
                "process_time": process_time
            })
        )
        event_bus.publish(Event(
            event_type="run_failed", run_id=run_id,
            data={"is_admin": request.is_admin, "error": str(e)},
        ))
        raise
    except Exception as e:
        metrics_status = "FAILED"
        process_time = time.time() - start_time
        logger.error(f"Error processing question: {str(e)}")
        event_bus.publish(Event(
            event_type="run_failed", run_id=run_id,
            data={"is_admin": request.is_admin, "error": str(e)},
        ))
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/ask",
                "status_code": 500,
                "process_time": process_time
            })
        )
        # 不返回具体错误信息，避免泄露内部实现细节
        raise HTTPException(status_code=500, detail="问答处理失败")
    finally:
        try:
            finish_run(run_id, metrics_route, False, metrics_status, metrics_started)
        finally:
            scope_context.__exit__(None, None, None)

@router.post("/ask/stream")
async def ask_question_stream(request: ChatRequest):
    """
    流式问答接口 (Server-Sent Events) - 使用 RouterAgent
    """
    scope = authorize_read(request.kb_ids, request.user_id, request.is_admin,
                           request.conversation_id, request.private_context, request.kb_mode)
    start_time = time.time()
    metrics_started = time.perf_counter()
    run_id = str(uuid.uuid4())
    set_run_id(run_id)  # 流式链路同样绑定 run_id，评估事件才能落到本次运行
    event_bus = EventBus()

    async def event_generator():
        metrics_route, metrics_status = "unknown", "CANCELLED"
        first_token_at, end_count = None, 0
        begin_run(run_id)
        scope_context = use_scope(scope)
        scope_context.__enter__()
        try:
            logger.info("Streaming question (%d chars), is_admin=%s", len(request.question), request.is_admin)

            event_bus.publish(Event(
                event_type="run_started", run_id=run_id,
                data={
                    # 留痕可读性: 管理端(is_admin)走的是管理助手链路, 与用户端问答区分开
                    "goal": f"{'流式管理助手请求' if request.is_admin else '流式回答用户问题'}: {request.question[:50]}",
                    "input_data": request.question,
                    "conversation_id": request.conversation_id,
                    "user_id": request.user_id,
                    "trace_id": run_id,
                "private_context": scope.private_context,
                    "is_admin": request.is_admin,
                },
            ))

            # 处理身份相关问题
            lower_question = request.question.lower()
            identity_keywords = ["我是谁", "我叫什么", "我的名字", "我的身份"]
            if any(keyword in lower_question for keyword in identity_keywords) and request.username:
                logger.info("Streaming identity answer")
                answer = f"你是 {request.username}，是本系统的注册用户。"
                # 流式返回身份回答
                metrics_route = "chitchat"
                for char in answer:
                    if first_token_at is None and char.strip(): first_token_at = time.perf_counter()
                    yield f"data: {json.dumps({'type': 'token', 'content': char})}\n\n"
                yield f"data: {json.dumps({'type': 'end', 'content': answer, 'task_type': 'chitchat'})}\n\n"
                end_count = 1
                metrics_status = "COMPLETED"
                # 补 run_completed: 该分支此前直接 return, 会让 agent_run 永远停在 RUNNING
                event_bus.publish(Event(
                    event_type="run_completed", run_id=run_id,
                    data={"is_admin": request.is_admin, "output": answer, "task_type": "chitchat",
                          "total_ms": time.time() - start_time},
                ))
                return

            # 使用 RouterAgent 进行流式任务路由
            #
            # 关键: 同步生成器必须放到工作线程迭代(iterate_in_threadpool), 不能用普通 for。
            # 原因: route_stream 内部是阻塞式网络 I/O（逐 token 读 LLM 流），
            # 直接在事件循环里迭代会把循环占满, uvicorn 无法及时把已产生的事件写回客户端,
            # 表现为"响应头很快返回, 但所有内容直到生成结束才一次性到达"（假流式）。
            # 累积回答内容: 供 run.output 留痕(此前恒为空字符串, 管理端"输出"栏一直是空白)
            answer_parts = []
            stream_error = None
            async for event_data in iterate_in_threadpool(
                router_agent.route_stream(
                    input_text=request.question,
                    # conversation_id / user_id 必须透传: 漏掉时 route_stream 拿到的都是默认 None,
                    # 表现为流式链路读不到 Redis 会话记忆(只有 Java 摘要)、也写不了用户偏好,
                    # 且全程静默 —— 聊天页走的正是这条链路。
                    conversation_id=request.conversation_id,
                    user_id=request.user_id,
                    context=request.context,
                    username=request.username,
                    is_admin=request.is_admin
                )
            ):
                try:
                    _evt = json.loads(event_data)
                    _type = _evt.get("type")
                    if _type == "routed":
                        metrics_route = _evt.get("task_type", "unknown")
                    if _type == "token":
                        if first_token_at is None and str(_evt.get("content") or "").strip(): first_token_at = time.perf_counter()
                        answer_parts.append(_evt.get("content") or "")
                    elif _type == "error":
                        stream_error = str(_evt.get("content") or "流式问答失败")[:500]
                    elif _type == "end":
                        end_count += 1
                        # end 携带完整回答(可能是字符串或 {answer, sources, task_type}), 以其为准
                        _c = _evt.get("content")
                        if isinstance(_c, str):
                            answer_parts = [_c]
                        elif isinstance(_c, dict) and _c.get("answer"):
                            answer_parts = [str(_c["answer"])]
                except Exception:
                    pass  # 留痕解析失败不影响事件转发
                yield f"data: {event_data}\n\n"

            process_time = time.time() - start_time
            logger.info(
                json.dumps({
                    "method": "POST",
                    "path": "/api/ask/stream",
                    "status_code": 200,
                    "process_time": process_time
                })
            )
            metrics_status = "COMPLETED" if stream_error is None and end_count == 1 else "FAILED"
            if metrics_status != "COMPLETED":
                # SSE 已发出 error，HTTP 状态无法再改；运行记录不能误标 COMPLETED。
                event_bus.publish(Event(
                    event_type="run_failed", run_id=run_id,
                    data={"is_admin": request.is_admin, "error": stream_error or "流式问答未完整结束", "total_ms": process_time},
                ))
            else:
                event_bus.publish(Event(
                    event_type="run_completed", run_id=run_id,
                    data={"is_admin": request.is_admin, "output": "".join(answer_parts)[:2000], "task_type": "stream",
                          "total_ms": process_time},
                ))

        except Exception as e:
            metrics_status = "FAILED"
            process_time = time.time() - start_time
            logger.error(f"Error in streaming question: {str(e)}")
            event_bus.publish(Event(
                event_type="run_failed", run_id=run_id,
                data={"is_admin": request.is_admin, "error": str(e)},
            ))
            logger.info(
                json.dumps({
                    "method": "POST",
                    "path": "/api/ask/stream",
                    "status_code": 500,
                    "process_time": process_time
                })
            )
            yield f"data: {json.dumps({'type': 'error', 'content': '流式问答处理失败'})}\n\n"

        finally:
            if metrics_status == "CANCELLED":
                event_bus.publish(Event(event_type="run_failed", run_id=run_id,
                                        data={"is_admin": request.is_admin, "error": "流式问答已中断"}))
            try:
                finish_run(run_id, metrics_route, True, metrics_status, metrics_started, first_token_at, end_count == 1)
            finally:
                scope_context.__exit__(None, None, None)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"  # 禁用Nginx缓冲
        }
    )

@router.post("/delete")
async def delete_document(request: ParseRequest):
    """
    删除文档的向量索引
    """
    start_time = time.time()
    try:
        if request.doc_id:
            logger.info(f"Deleting document with doc_id: {request.doc_id}")
            with locked_document(request.doc_id, request.kb_id, request.user_id, request.is_admin) as (connection, kb, row):
                vector_store.delete_scoped_document(kb.id, request.doc_id)
                replace_chunks(connection, request.doc_id, [])
            
            process_time = time.time() - start_time
            logger.info(
                json.dumps({
                    "method": "POST",
                    "path": "/api/delete",
                    "status_code": 200,
                    "process_time": process_time
                })
            )
            return {"status": "success", "message": f"Document {request.doc_id} deleted"}
        else:
             logger.warning("doc_id is required")
             raise HTTPException(status_code=400, detail="doc_id is required")
    except HTTPException as e:
        process_time = time.time() - start_time
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/delete",
                "status_code": e.status_code,
                "process_time": process_time
            })
        )
        raise
    except Exception as e:
        process_time = time.time() - start_time
        logger.error(f"Error deleting document: {str(e)}")
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/delete",
                "status_code": 500,
                "process_time": process_time
            })
        )
        # 不返回具体错误信息，避免泄露内部实现细节
        raise HTTPException(status_code=500, detail="文档删除失败")

@router.post("/summary")
async def generate_summary(request: SummaryRequest):
    """
    生成会话标题
    """
    start_time = time.time()
    try:
        title = llm_service.generate_title(request.question)
        logger.info(f"Generated summary: {title}")

        process_time = time.time() - start_time
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/summary",
                "status_code": 200,
                "process_time": process_time
            })
        )
        return {"title": title}
    except HTTPException as e:
        process_time = time.time() - start_time
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/summary",
                "status_code": e.status_code,
                "process_time": process_time
            })
        )
        raise
    except Exception as e:
        process_time = time.time() - start_time
        logger.error(f"Error generating summary: {str(e)}")
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/summary",
                "status_code": 500,
                "process_time": process_time
            })
        )
        # 不返回具体错误信息，避免泄露内部实现细节
        raise HTTPException(status_code=500, detail="标题生成失败")

@router.get("/vector-store/stats")
async def get_vector_store_stats():
    """
    获取向量库统计信息
    """
    start_time = time.time()
    try:
        stats = vector_store.get_stats()

        process_time = time.time() - start_time
        logger.info(
            json.dumps({
                "method": "GET",
                "path": "/api/vector-store/stats",
                "status_code": 200,
                "process_time": process_time
            })
        )
        return stats
    except Exception as e:
        process_time = time.time() - start_time
        logger.error(f"Error getting vector store stats: {str(e)}")
        logger.info(
            json.dumps({
                "method": "GET",
                "path": "/api/vector-store/stats",
                "status_code": 500,
                "process_time": process_time
            })
        )
        raise HTTPException(status_code=500, detail="获取向量库统计信息失败")

@router.post("/vector-store/migrate")
async def migrate_to_milvus():
    """
    将FAISS数据迁移到Milvus
    """
    start_time = time.time()
    try:
        if not vector_store.use_milvus:
            raise HTTPException(status_code=400, detail="当前未使用Milvus，无法迁移")

        success = vector_store.migrate_faiss_to_milvus()

        process_time = time.time() - start_time
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/vector-store/migrate",
                "status_code": 200,
                "process_time": process_time
            })
        )

        if success:
            return {"status": "success", "message": "数据迁移成功"}
        else:
            return {"status": "partial", "message": "迁移完成但可能有部分数据未迁移"}

    except HTTPException as e:
        process_time = time.time() - start_time
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/vector-store/migrate",
                "status_code": e.status_code,
                "process_time": process_time
            })
        )
        raise
    except Exception as e:
        process_time = time.time() - start_time
        logger.error(f"Error migrating to Milvus: {str(e)}")
        logger.info(
            json.dumps({
                "method": "POST",
                "path": "/api/vector-store/migrate",
                "status_code": 500,
                "process_time": process_time
            })
        )
        raise HTTPException(status_code=500, detail="数据迁移失败")

@router.delete("/vector-store/collection")
async def delete_vector_collection():
    """
    删除整个向量库（慎用）
    """
    start_time = time.time()
    try:
        # 添加确认机制（实际生产环境需要更严格的权限控制）
        vector_store.delete_collection()

        process_time = time.time() - start_time
        logger.info(
            json.dumps({
                "method": "DELETE",
                "path": "/api/vector-store/collection",
                "status_code": 200,
                "process_time": process_time
            })
        )
        return {"status": "success", "message": "向量库已删除"}
    except Exception as e:
        process_time = time.time() - start_time
        logger.error(f"Error deleting vector collection: {str(e)}")
        logger.info(
            json.dumps({
                "method": "DELETE",
                "path": "/api/vector-store/collection",
                "status_code": 500,
                "process_time": process_time
            })
        )
        raise HTTPException(status_code=500, detail="删除向量库失败")

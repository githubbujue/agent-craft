from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import uvicorn
from pathlib import Path
from dotenv import load_dotenv
from core.jwt_secret import initialize_jwt_secret

# Validate shared JWT credential before Python-only .env or model initialization.
initialize_jwt_secret()

# 加载环境变量 (确保加载当前目录下的 .env 文件)
env_path = Path(__file__).parent / '.env'
load_dotenv(dotenv_path=env_path)

from api.routes import router
from api.agent_routes import router as agent_router
from api.memory_routes import router as memory_router
from api.internal_routes import router as internal_router
from api.governance_routes import router as governance_router
import tools

# Agent 执行留痕: 订阅事件总线, 将执行事件落库 agent_run / agent_step
from core.run_recorder import run_recorder
run_recorder.start()

app = FastAPI(title="AI Knowledge System - Python Service")

# 配置 CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8080", "http://127.0.0.1:8080"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


# 注册路由
app.include_router(router, prefix="/api")
app.include_router(agent_router, prefix="/api")
app.include_router(memory_router, prefix="/api")
app.include_router(internal_router, prefix="/api")
app.include_router(governance_router, prefix="/api")

@app.get("/")
async def root():
    return {"message": "AI Knowledge System Python Service is running"}

# 健康检查端点
@app.get("/health")
async def health_check():
    # Public container liveness probe; diagnostic/private APIs require authentication.
    return {"status": "healthy", "service": "python-service"}


if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)

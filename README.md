# AgentWebApp

内部大模型测试平台，前后端分离架构。

## 项目结构

```
AgentWebApp/
├── frontend/          # Vue 3 + Vite 前端
└── backend/           # Python FastAPI 后端
```

## 快速启动

### 后端

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

API 文档：http://127.0.0.1:8000/docs

### 前端

```bash
cd frontend
npm install
npm run dev
```

访问：http://127.0.0.1:5173

## 技术栈

| 层级 | 技术 |
|------|------|
| 前端 | Vue 3、TypeScript、Vite、Vue Router、Pinia、Element Plus、Axios |
| 后端 | Python、FastAPI、Pydantic、Uvicorn |

## API 说明

- `GET /api/v1/health` — 健康检查
- `POST /api/v1/llm/test` — 大模型测试（当前为 Mock，后续可接入真实 API）

开发环境下，前端通过 Vite 代理将 `/api` 请求转发到 `http://127.0.0.1:8000`。

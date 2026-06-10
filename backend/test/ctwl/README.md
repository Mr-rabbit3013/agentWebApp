# CTWL 发牌配置接口测试

本目录用于调用外部**发牌配置服务** `POST /api/makedeal/start` 的联调与校验。

## 文件说明

| 文件 | 说明 |
|------|------|
| `testStart.js` | 原始 Node 脚本（浏览器/Node `fetch`） |
| `test_start.py` | Python 等价实现（`httpx`，与 JS 用例一致） |

## 请求体字段

| 字段 | 含义 |
|------|------|
| `Chair0` / `Chair1` / `Chair2` | 三家手牌，`|` 分隔的内部牌号 |
| `Bottom` | 底牌 |
| `Total` | 全桌 54 张牌并集，须与 Chair + Bottom 一致 |
| `RazzValue` | 癞子/级牌等业务参数 |
| `Banker` | 庄家座位 |

## 运行 Python 版

在 `backend` 目录下：

```bash
# 使用默认地址（192.168.102.53:5000）
python3 test/ctwl/test_start.py

# 指定服务地址
python3 test/ctwl/test_start.py --url http://127.0.0.1:5000/api/makedeal/start

# 环境变量
export MAKE_DEAL_API_URL=http://127.0.0.1:5000/api/makedeal/start
python3 test/ctwl/test_start.py

# 只查看示例 payload，不发请求
python3 test/ctwl/test_start.py --dry-run
```

## 测试用例（共 5 组）

1. **正常场景** — 合法 payload，`success: true`
2. **缺少 Chair0** — `success: false`，提示缺少必填字段
3. **牌号越界** — Chair0 首张改为 `54`
4. **Chair 内重复牌** — Chair0 含两个 `1`
5. **Total 不一致** — Total 少一张牌

## 依赖

- Python 3.10+
- 项目已安装 `httpx`（见 `backend/requirements.txt`）
- 发牌服务需已启动且网络可达

## 运行 Node 版

```bash
node test/ctwl/testStart.js
```

需 Node 18+（内置 `fetch`）。

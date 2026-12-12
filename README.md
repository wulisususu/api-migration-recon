# 接口迁移验收对账助手

对照接口迁移清单，逐项采集清单状态、代码证据和运行证据，借助开放盐城 OPC 社区平台的模型判断差异，人工确认后生成带证据链的验收报告。迁移不管是人做的，还是 Claude Code、Codex 这类 AI 编程工具做的，都可以用它做独立验收；它只负责验收，不替人迁移。

产品形态：本机运行的命令行工具，自带网页确认界面；在线 Demo 是同一套程序跑内置的示例系统。

> 开发中，当前进度见 `test-records/`。

## 快速开始

```bash
uv sync
uv run recon demo selfcheck      # 测试记录 T0：示例系统零差异自检
uv run recon demo run            # 对带问题的示例系统跑一次，结果在 runs/
uv run recon serve               # 打开本地确认页面（原型），默认用最近一次运行：http://127.0.0.1:8000
uv run recon demo serve          # 在 5001（旧）/ 5002（新）端口启动示例服务
```

确认页面目前是原型：模型还没接入，页面里标着“示例判断”的内容是手写的演示数据（`recon/web/samples.py`），只覆盖开发集 A1–A8。确认记录写在运行目录下的 `review.json`。

平台连通测试：

```bash
cp .env.example .env             # 填好 OPC_API_KEY（地址已预填）
uv run python scripts/smoke_test.py
```

## 目录

| 目录 | 内容 |
| --- | --- |
| `recon/` | 工具本体：清单导入、运行器、比较器、命令行 |
| `demo/old_service/` | 示例旧服务（Flask） |
| `demo/new_service/` | 示例新服务（FastAPI），迁移完、带着问题的版本 |
| `demo/clean/` | 新服务有问题文件的正常版，只在自检时覆盖到临时副本上 |
| `demo/checklist.csv`、`demo/registry.csv` | 示例迁移清单和预期变更登记表 |
| `eval/` | 开发集标准答案（保留集答案不在仓库里） |
| `test-records/` | 测试记录 |

## 数据、第三方资源和 AI 使用说明

- 示例系统的数据全部由 `demo/seed.py` 用固定随机种子生成，是合成数据；手机号、邮箱都是虚构格式（邮箱用保留域名 example.com）。
- 旧接口调两次、把不一致的字段当噪声的思路借鉴自 Twitter 开源的 Diffy。
- 开源依赖：FastAPI、Flask、httpx、uvicorn、PyYAML、openai（Python SDK，用来调用平台的 OpenAI 兼容接口）。
- 作品的模型判断调用开放盐城 OPC 社区平台的 deepseek-v4.1-flash-1017。
- 开发过程使用了 AI 编程助手（Claude Code）辅助编写代码和文档。

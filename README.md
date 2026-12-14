# Video Provenance Workbench

一个面向短视频创意流程的本地证据工作台。项目重点不是“让 AI 直接给结论”，而是把素材事实、人工确认、创意方案和生成状态组织成可追溯链路。

## 工作流

```text
本地视频
  -> SHA256 与可选 ffprobe 媒体事实
  -> 人工复核
  -> 创意方向与提示词
  -> 生成请求及来源记录
```

## 已实现能力

- FastAPI 后端与原生 HTML/CSS/JavaScript 工作台
- 视频上传、格式与大小校验、随机文件名存储
- SHA256 和真实字节数计算
- 可选 ffprobe 媒体事实提取；工具缺失时明确标记 unavailable
- 素材、分析、复核、创意和生成请求的 SQLite 持久化
- 人工复核版本与唯一性约束
- 创意方案绑定素材、分析、复核和素材哈希
- 未配置视频 Provider 时返回 `provider_not_configured`，不伪造生成结果
- 自动化测试覆盖完整 API 工作流、错误边界和可选 ffprobe 路径

## 架构

```text
Browser
  -> FastAPI
  -> local uploads + SQLite
  -> evidence-only analysis
  -> human review
  -> creative prompt with provenance
  -> optional generation provider boundary
```

更详细的数据模型和安全边界见 [架构说明](docs/ARCHITECTURE.md)、[数据模型](docs/DATA_MODEL.md) 与 [功能状态](docs/FEATURE_STATUS.md)。

## 本地运行

要求 Python 3.11+，ffprobe 为可选项。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-lock.txt
$env:THESIS_DATA_DIR = (Join-Path $PWD 'data')
python -m uvicorn app.main:app --host 127.0.0.1 --port 7810
```

打开 `http://127.0.0.1:7810`。

## 测试

```powershell
python -m pytest -q
python -m compileall -q app tests
```

## 能力边界

当前分析路径返回 `evidence_only`，不包含真实多模态语义分析；视频生成 Provider 也未接入。这是一个强调来源链和人工确认边界的工程原型，不宣称已经具备完整广告投放评估能力。

公开版本只包含通用实现、测试和架构文档，不包含个人论文材料、企业源码、业务数据或真实媒体样本。

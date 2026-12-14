# 数据模型

SQLite 使用五张表表达原型主链：

| 表 | 主键 | 关键字段 | 用途 |
| --- | --- | --- | --- |
| `materials` | `id` | `filename`, `stored_name`, `sha256`, `size_bytes`, `media_json`, `created_at` | 上传文件和可验证媒体事实 |
| `analyses` | `id` | `material_id`, `status`, `evidence_json`, `created_at` | 证据-only 分析，外键关联素材 |
| `reviews` | `id` | `analysis_id`, `status`, `labels_json`, `note`, `published_at` | 人工确认版本；同一分析最多发布一次 |
| `creatives` | `id` | `review_id`, `direction`, `hook`, `message`, `cta`, `prompt`, `provenance_json` | 创意字段和复核来源 |
| `generations` | `id` | `creative_id`, `status`, `provider`, `output_url`, `created_at` | 生成任务状态与产物引用 |

上传视频正文不放 SQLite BLOB，而保存在本机数据目录。数据库和上传目录都在 `.gitignore` 中排除。真实 Provider 接入后，需要保存服务端任务 ID、模型版本、实际提示词、结果哈希和授权来源，不能只依赖客户端提交字段。

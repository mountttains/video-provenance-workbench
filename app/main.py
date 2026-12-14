from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


APP_ROOT = Path(__file__).resolve().parent
WEB_ROOT = APP_ROOT / "web"


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def row_dict(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    for key in ("media_json", "evidence_json", "labels_json", "provenance_json"):
        if key in value and value[key]:
            value[key.removesuffix("_json")] = json.loads(value.pop(key))
    return value


@contextmanager
def connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize(db_path: Path) -> None:
    with connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS materials (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                media_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS analyses (
                id TEXT PRIMARY KEY,
                material_id TEXT NOT NULL REFERENCES materials(id),
                status TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reviews (
                id TEXT PRIMARY KEY,
                analysis_id TEXT NOT NULL UNIQUE REFERENCES analyses(id),
                status TEXT NOT NULL,
                labels_json TEXT NOT NULL,
                note TEXT NOT NULL,
                published_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS creatives (
                id TEXT PRIMARY KEY,
                review_id TEXT NOT NULL REFERENCES reviews(id),
                direction TEXT NOT NULL,
                hook TEXT NOT NULL,
                message TEXT NOT NULL,
                cta TEXT NOT NULL,
                prompt TEXT NOT NULL,
                provenance_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS generations (
                id TEXT PRIMARY KEY,
                creative_id TEXT NOT NULL REFERENCES creatives(id),
                status TEXT NOT NULL,
                provider TEXT,
                output_url TEXT,
                created_at TEXT NOT NULL
            );
            """
        )


def probe_media(path: Path) -> dict[str, Any]:
    executable = shutil.which("ffprobe")
    if not executable:
        return {"status": "unavailable", "reason": "ffprobe_not_installed"}
    command = [
        executable,
        "-v",
        "error",
        "-show_entries",
        "format=duration,format_name:stream=index,codec_type,codec_name,width,height",
        "-of",
        "json",
        str(path),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
        payload = json.loads(result.stdout)
    except (subprocess.SubprocessError, json.JSONDecodeError):
        return {"status": "unavailable", "reason": "ffprobe_failed"}
    return {"status": "verified", "ffprobe": payload}


class ReviewInput(BaseModel):
    labels: dict[str, str] = Field(default_factory=dict)
    note: str = ""


class CreativeInput(BaseModel):
    direction: str = Field(min_length=1, max_length=200)
    hook: str = Field(min_length=1, max_length=300)
    message: str = Field(min_length=1, max_length=500)
    cta: str = Field(min_length=1, max_length=200)


def create_app(data_dir: Path | None = None) -> FastAPI:
    root = data_dir or Path(os.getenv("THESIS_DATA_DIR", APP_ROOT.parent / "data"))
    root = root.resolve()
    upload_dir = root / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    db_path = root / "workbench.sqlite3"
    initialize(db_path)

    app = FastAPI(title="广告视频 Agent 工作台", version="0.1.0")
    app.state.db_path = db_path
    app.state.upload_dir = upload_dir
    app.mount("/static", StaticFiles(directory=WEB_ROOT), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(WEB_ROOT / "index.html")

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "mode": "local-clean-room"}

    @app.get("/api/workflow")
    def workflow(request: Request) -> dict[str, list[dict[str, Any]]]:
        with connect(request.app.state.db_path) as conn:
            result: dict[str, list[dict[str, Any]]] = {}
            order_columns = {"reviews": "published_at"}
            for table in ("materials", "analyses", "reviews", "creatives", "generations"):
                order_column = order_columns.get(table, "created_at")
                rows = conn.execute(
                    f"SELECT * FROM {table} ORDER BY {order_column} DESC"
                ).fetchall()
                result[table] = [row_dict(row) for row in rows]
            return result

    @app.post("/api/materials", status_code=201)
    async def create_material(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
        max_bytes = int(os.getenv("THESIS_MAX_UPLOAD_MB", "100")) * 1024 * 1024
        material_id = uuid.uuid4().hex
        suffix = Path(file.filename or "").suffix.lower()[:12]
        if suffix not in {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"}:
            raise HTTPException(415, "仅接受常见视频文件格式")
        stored_name = f"{material_id}{suffix}"
        target = request.app.state.upload_dir / stored_name
        digest = hashlib.sha256()
        size = 0
        try:
            with target.open("wb") as output:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > max_bytes:
                        raise HTTPException(413, "文件超过本地演示上限")
                    digest.update(chunk)
                    output.write(chunk)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        if size == 0:
            target.unlink(missing_ok=True)
            raise HTTPException(400, "视频文件不能为空")
        media = probe_media(target)
        record = {
            "id": material_id,
            "filename": Path(file.filename or "material.bin").name,
            "stored_name": stored_name,
            "sha256": digest.hexdigest(),
            "size_bytes": size,
            "media": media,
            "created_at": utc_now(),
        }
        with connect(request.app.state.db_path) as conn:
            conn.execute(
                "INSERT INTO materials VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    record["id"], record["filename"], record["stored_name"], record["sha256"],
                    record["size_bytes"], json.dumps(record["media"], ensure_ascii=False), record["created_at"],
                ),
            )
        return record

    @app.post("/api/materials/{material_id}/analysis", status_code=201)
    def create_analysis(material_id: str, request: Request) -> dict[str, Any]:
        with connect(request.app.state.db_path) as conn:
            material = conn.execute("SELECT * FROM materials WHERE id = ?", (material_id,)).fetchone()
            if not material:
                raise HTTPException(404, "素材不存在")
            material_value = row_dict(material)
            analysis = {
                "id": uuid.uuid4().hex,
                "material_id": material_id,
                "status": "evidence_only",
                "evidence": {
                    "sha256": material_value["sha256"],
                    "size_bytes": material_value["size_bytes"],
                    "media": material_value["media"],
                    "semantic_claims": [],
                    "notice": "未配置获准模型，仅保存本机可验证的媒体事实。",
                },
                "created_at": utc_now(),
            }
            conn.execute(
                "INSERT INTO analyses VALUES (?, ?, ?, ?, ?)",
                (analysis["id"], material_id, analysis["status"], json.dumps(analysis["evidence"], ensure_ascii=False), analysis["created_at"]),
            )
        return analysis

    @app.post("/api/analyses/{analysis_id}/review", status_code=201)
    def publish_review(analysis_id: str, body: ReviewInput, request: Request) -> dict[str, Any]:
        with connect(request.app.state.db_path) as conn:
            analysis = conn.execute("SELECT id FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
            if not analysis:
                raise HTTPException(404, "分析不存在")
            existing = conn.execute("SELECT id FROM reviews WHERE analysis_id = ?", (analysis_id,)).fetchone()
            if existing:
                raise HTTPException(409, "该分析已发布复核版本")
            review = {
                "id": uuid.uuid4().hex,
                "analysis_id": analysis_id,
                "status": "published",
                "labels": body.labels,
                "note": body.note,
                "published_at": utc_now(),
            }
            conn.execute(
                "INSERT INTO reviews VALUES (?, ?, ?, ?, ?, ?)",
                (review["id"], analysis_id, review["status"], json.dumps(review["labels"], ensure_ascii=False), review["note"], review["published_at"]),
            )
        return review

    @app.post("/api/reviews/{review_id}/creative", status_code=201)
    def create_creative(review_id: str, body: CreativeInput, request: Request) -> dict[str, Any]:
        with connect(request.app.state.db_path) as conn:
            review = conn.execute(
                """
                SELECT reviews.id AS review_id, analyses.id AS analysis_id,
                       materials.id AS material_id, materials.sha256 AS material_sha256
                FROM reviews
                JOIN analyses ON analyses.id = reviews.analysis_id
                JOIN materials ON materials.id = analyses.material_id
                WHERE reviews.id = ? AND reviews.status = 'published'
                """,
                (review_id,),
            ).fetchone()
            if not review:
                raise HTTPException(404, "已发布复核版本不存在")
            prompt = (
                f"广告方向：{body.direction}\n开场钩子：{body.hook}\n"
                f"核心信息：{body.message}\n行动引导：{body.cta}\n"
                "要求：保持信息真实，不虚构投放效果；生成前由使用者确认品牌和素材授权。"
            )
            creative = {
                "id": uuid.uuid4().hex,
                "review_id": review_id,
                "direction": body.direction,
                "hook": body.hook,
                "message": body.message,
                "cta": body.cta,
                "prompt": prompt,
                "provenance": {
                    "material_id": review["material_id"],
                    "material_sha256": review["material_sha256"],
                    "analysis_id": review["analysis_id"],
                    "review_id": review["review_id"],
                    "source": "human_confirmed_fields",
                },
                "created_at": utc_now(),
            }
            conn.execute(
                "INSERT INTO creatives VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    creative["id"], review_id, body.direction, body.hook, body.message, body.cta,
                    prompt, json.dumps(creative["provenance"], ensure_ascii=False), creative["created_at"],
                ),
            )
        return creative

    @app.post("/api/creatives/{creative_id}/generate", status_code=201)
    def request_generation(creative_id: str, request: Request) -> dict[str, Any]:
        with connect(request.app.state.db_path) as conn:
            creative = conn.execute("SELECT id FROM creatives WHERE id = ?", (creative_id,)).fetchone()
            if not creative:
                raise HTTPException(404, "创意方案不存在")
            generation = {
                "id": uuid.uuid4().hex,
                "creative_id": creative_id,
                "status": "provider_not_configured",
                "provider": None,
                "output_url": None,
                "created_at": utc_now(),
            }
            conn.execute(
                "INSERT INTO generations VALUES (?, ?, ?, ?, ?, ?)",
                tuple(generation.values()),
            )
        return generation

    return app


app = create_app()

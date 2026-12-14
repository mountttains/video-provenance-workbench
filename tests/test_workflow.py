import asyncio
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

from app.main import create_app


class ApiClient:
    def __init__(self, app) -> None:
        self.app = app

    def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        async def send() -> httpx.Response:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app), base_url="http://test"
            ) as client:
                return await client.request(method, path, **kwargs)

        return asyncio.run(send())

    def get(self, path: str, **kwargs) -> httpx.Response:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs) -> httpx.Response:
        return self.request("POST", path, **kwargs)


def test_clean_room_workflow(tmp_path: Path) -> None:
    client = ApiClient(create_app(tmp_path))

    index = client.get("/")
    assert index.status_code == 200
    assert "证据工作台" in index.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["mode"] == "local-clean-room"

    material = client.post(
        "/api/materials",
        files={"file": ("student-fixture.mp4", b"not-a-real-video", "video/mp4")},
    )
    assert material.status_code == 201
    material_body = material.json()
    assert len(material_body["sha256"]) == 64
    assert material_body["media"]["status"] == "unavailable"

    analysis = client.post(f"/api/materials/{material_body['id']}/analysis")
    assert analysis.status_code == 201
    analysis_body = analysis.json()
    assert analysis_body["status"] == "evidence_only"
    assert analysis_body["evidence"]["semantic_claims"] == []

    review = client.post(
        f"/api/analyses/{analysis_body['id']}/review",
        json={"labels": {"video_type": "product_demo"}, "note": "人工确认测试"},
    )
    assert review.status_code == 201
    review_body = review.json()
    assert review_body["status"] == "published"

    creative = client.post(
        f"/api/reviews/{review_body['id']}/creative",
        json={
            "direction": "清晰展示产品使用步骤",
            "hook": "前三秒展示使用前后的差异",
            "message": "说明核心功能，不承诺未经验证的效果",
            "cta": "查看产品详情",
        },
    )
    assert creative.status_code == 201
    creative_body = creative.json()
    assert creative_body["provenance"]["review_id"] == review_body["id"]
    assert creative_body["provenance"]["analysis_id"] == analysis_body["id"]
    assert creative_body["provenance"]["material_id"] == material_body["id"]
    assert creative_body["provenance"]["material_sha256"] == material_body["sha256"]

    generation = client.post(f"/api/creatives/{creative_body['id']}/generate")
    assert generation.status_code == 201
    assert generation.json()["status"] == "provider_not_configured"

    snapshot = client.get("/api/workflow").json()
    assert all(len(snapshot[name]) == 1 for name in snapshot)


def test_workflow_rejects_missing_or_repeated_sources(tmp_path: Path) -> None:
    client = ApiClient(create_app(tmp_path))

    assert client.post(
        "/api/materials", files={"file": ("notes.txt", b"not a video", "text/plain")}
    ).status_code == 415
    assert client.post("/api/materials/missing/analysis").status_code == 404
    assert client.post(
        "/api/analyses/missing/review", json={"labels": {}, "note": ""}
    ).status_code == 404
    assert client.post(
        "/api/reviews/missing/creative",
        json={"direction": "d", "hook": "h", "message": "m", "cta": "c"},
    ).status_code == 404
    assert client.post("/api/creatives/missing/generate").status_code == 404

    material = client.post(
        "/api/materials", files={"file": ("fixture.mp4", b"fixture", "video/mp4")}
    ).json()
    analysis = client.post(f"/api/materials/{material['id']}/analysis").json()
    first = client.post(
        f"/api/analyses/{analysis['id']}/review",
        json={"labels": {"video_type": "demo"}, "note": "first"},
    )
    second = client.post(
        f"/api/analyses/{analysis['id']}/review",
        json={"labels": {"video_type": "demo"}, "note": "second"},
    )
    assert first.status_code == 201
    assert second.status_code == 409


def test_ffprobe_records_generated_video_facts(tmp_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg and ffprobe are optional local tools")

    sample = tmp_path / "synthetic.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=160x120:d=1",
            "-frames:v",
            "24",
            "-c:v",
            "mpeg4",
            str(sample),
        ],
        check=True,
        capture_output=True,
    )
    client = ApiClient(create_app(tmp_path / "workbench"))
    material = client.post(
        "/api/materials",
        files={"file": (sample.name, sample.read_bytes(), "video/mp4")},
    ).json()

    assert material["media"]["status"] == "verified"
    assert material["media"]["ffprobe"]["streams"][0]["width"] == 160

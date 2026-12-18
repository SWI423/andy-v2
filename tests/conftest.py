from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "test_andy.db"


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, Path]]:
    """独立临时库的测试客户端：返回 (client, 库文件路径)。"""
    db_file = tmp_path / "api.db"
    monkeypatch.setenv("ANDY_DB_PATH", str(db_file))
    with TestClient(create_app()) as client:
        yield client, db_file

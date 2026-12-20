"""G4 / T08 设置与偏好：AC-72、74、75、87 与 P3 §2.8 契约。"""

from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.api.deps import get_gateway
from app.core.model_gateway import GatewayResult, ModelUnavailable, TokenBudgetExceeded
from app.db.session import make_engine, make_session_factory
from app.main import create_app
from app.schemas.settings import SettingsUpdate
from app.services.settings import update_settings


class FakeGateway:
    """测试用网关：实现 Kernel 需要的 call/primary_model，不联网。"""

    primary_model = "fake-primary"
    fallback_model = "fake-fallback"

    def __init__(self, text: str = "", exc: Exception | None = None) -> None:
        self.text = text
        self.exc = exc
        self.calls: list[tuple[str, str]] = []

    async def call(self, *, instructions: str, input_text: str) -> GatewayResult:
        self.calls.append((instructions, input_text))
        if self.exc is not None:
            raise self.exc
        return GatewayResult(
            text=self.text,
            model=self.primary_model,
            is_fallback=False,
            tokens_in=10,
            tokens_out=5,
            tokens_total=15,
            duration_ms=1,
        )


def _use_gateway(client: TestClient, gateway: FakeGateway) -> None:
    client.app.dependency_overrides[get_gateway] = lambda: gateway  # type: ignore[attr-defined]


def _query(db_file: Path, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(db_file)
    try:
        return list(conn.execute(sql, params).fetchall())
    finally:
        conn.close()


def _execute(db_file: Path, sql: str, params: tuple[Any, ...] = ()) -> None:
    conn = sqlite3.connect(db_file)
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def test_get_settings_default__AC_87(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    resp = client.get("/api/settings")
    assert resp.status_code == 200
    assert resp.json() == {
        "remind_lead_minutes": [1440, 60],
        "remind_sound_default": "默认",
    }


def test_put_settings_persists__AC_87(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    resp = client.put(
        "/api/settings",
        json={"remind_lead_minutes": [120], "remind_sound_default": "静音"},
    )
    assert resp.status_code == 200
    assert resp.json() == {"remind_lead_minutes": [120], "remind_sound_default": "静音"}
    assert client.get("/api/settings").json() == resp.json()

    rows = _query(db_file, "SELECT id, updated_at FROM setting")
    assert len(rows) == 1
    assert rows[0][0] == 1
    assert isinstance(rows[0][1], str) and rows[0][1]

    with TestClient(create_app()) as second:
        again = second.get("/api/settings")
        assert again.status_code == 200
        assert again.json() == {"remind_lead_minutes": [120], "remind_sound_default": "静音"}


def test_put_settings_boundaries__C_S1(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    for leads in ([1], list(range(1, 21)), [43200]):
        resp = client.put(
            "/api/settings",
            json={"remind_lead_minutes": leads, "remind_sound_default": "默认"},
        )
        assert resp.status_code == 200
        assert resp.json()["remind_lead_minutes"] == leads
        assert client.get("/api/settings").json()["remind_lead_minutes"] == leads
    rows = _query(db_file, "SELECT updated_at FROM setting WHERE id = 1")
    assert rows and rows[0][0]


def test_put_settings_invalid_leads__C_S2(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    ok = client.put(
        "/api/settings",
        json={"remind_lead_minutes": [120], "remind_sound_default": "默认"},
    )
    assert ok.status_code == 200

    invalid_leads: list[list[Any]] = [
        [],
        list(range(1, 22)),
        [0],
        [43201],
        [60, 60],
    ]
    for leads in invalid_leads:
        resp = client.put(
            "/api/settings",
            json={"remind_lead_minutes": leads, "remind_sound_default": "默认"},
        )
        assert resp.status_code == 400, leads
        assert resp.json()["code"] == "REMIND_LEADS_INVALID"
        assert resp.json()["field"] == "remind_lead_minutes"

    for bad_value in (["60"], [True]):
        resp = client.put(
            "/api/settings",
            json={"remind_lead_minutes": bad_value, "remind_sound_default": "默认"},
        )
        assert resp.status_code == 400
        assert resp.json()["code"] == "VALIDATION_ERROR"
        assert resp.json()["field"].startswith("remind_lead_minutes")

    assert client.get("/api/settings").json() == {
        "remind_lead_minutes": [120],
        "remind_sound_default": "默认",
    }


def test_put_settings_invalid_sound_and_missing__C_S3(
    api: tuple[TestClient, Path],
) -> None:
    client, _ = api
    cases = [
        ({"remind_lead_minutes": [60], "remind_sound_default": "大声"}, "remind_sound_default"),
        ({"remind_lead_minutes": [60]}, "remind_sound_default"),
        ({"remind_sound_default": "默认"}, "remind_lead_minutes"),
        ({}, None),
    ]
    for body, expected_field in cases:
        resp = client.put("/api/settings", json=body)
        assert resp.status_code == 400
        assert resp.json()["code"] == "VALIDATION_ERROR"
        if expected_field is not None:
            assert resp.json()["field"] == expected_field

    bad_json = client.put(
        "/api/settings",
        content="not json",
        headers={"Content-Type": "application/json"},
    )
    assert bad_json.status_code == 400
    assert bad_json.json()["code"] == "VALIDATION_ERROR"

    assert client.get("/api/settings").json() == {
        "remind_lead_minutes": [1440, 60],
        "remind_sound_default": "默认",
    }


def test_settings_seed_row_and_recovery__C_S4(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    resp = client.put(
        "/api/settings",
        json={"remind_lead_minutes": [90], "remind_sound_default": "静音"},
    )
    assert resp.status_code == 200
    assert _query(db_file, "SELECT COUNT(*), MIN(id), MAX(id) FROM setting") == [(1, 1, 1)]

    _execute(db_file, "DELETE FROM setting WHERE id = 1")
    recovered = client.get("/api/settings")
    assert recovered.status_code == 200
    assert recovered.json() == {
        "remind_lead_minutes": [1440, 60],
        "remind_sound_default": "默认",
    }
    assert _query(db_file, "SELECT id FROM setting") == [(1,)]

    updated = client.put(
        "/api/settings",
        json={"remind_lead_minutes": [120], "remind_sound_default": "默认"},
    )
    assert updated.status_code == 200
    assert _query(db_file, "SELECT COUNT(*), MIN(id), MAX(id) FROM setting") == [(1, 1, 1)]


def test_settings_concurrent_put_atomic__C_S5(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    barrier = threading.Barrier(2)

    def worker(leads: list[int], sound: str) -> tuple[str, dict[str, Any] | str]:
        engine = make_engine(db_file)
        factory = make_session_factory(engine)
        session = factory()
        try:
            barrier.wait(timeout=5)
            result = update_settings(
                session,
                SettingsUpdate(remind_lead_minutes=leads, remind_sound_default=sound),
            )
            return ("ok", result)
        except Exception as exc:  # 允许 SQLite 锁冲突时一方明确失败，但不得半写
            return ("error", f"{type(exc).__name__}: {exc}")
        finally:
            session.close()
            engine.dispose()

    payload_a: tuple[list[int], str] = ([60], "默认")
    payload_b: tuple[list[int], str] = ([120], "静音")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda args: worker(*args),
                [payload_a, payload_b],
            )
        )

    assert any(status == "ok" for status, _ in results)
    final = client.get("/api/settings").json()
    expected_a = {"remind_lead_minutes": [60], "remind_sound_default": "默认"}
    expected_b = {"remind_lead_minutes": [120], "remind_sound_default": "静音"}
    assert final in (expected_a, expected_b)


def test_preferences_empty_and_lifecycle__AC_74_75(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    empty = client.get("/api/preferences")
    assert empty.status_code == 200
    assert empty.json() == {"items": []}

    first = client.post(
        "/api/preferences",
        json={"kind": "作息", "content": "晚上 11 点后别提醒我"},
    )
    assert first.status_code == 201
    first_body = first.json()
    assert first_body["id"] > 0
    assert first_body["kind"] == "作息"
    assert first_body["content"] == "晚上 11 点后别提醒我"
    assert first_body["created_at"].endswith("+08:00")

    second = client.post(
        "/api/preferences",
        json={"kind": "提醒偏好", "content": "重要任务提前一天提醒"},
    )
    assert second.status_code == 201
    second_body = second.json()

    listed = client.get("/api/preferences")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [
        second_body["id"],
        first_body["id"],
    ]

    with TestClient(create_app()) as reopened:
        still = reopened.get("/api/preferences")
        assert still.status_code == 200
        assert [item["id"] for item in still.json()["items"]] == [
            second_body["id"],
            first_body["id"],
        ]

    deleted = client.delete(f"/api/preferences/{first_body['id']}")
    assert deleted.status_code == 204
    assert deleted.content == b""
    after_delete = client.get("/api/preferences").json()["items"]
    assert [item["id"] for item in after_delete] == [second_body["id"]]

    with TestClient(create_app()) as reopened:
        assert [item["id"] for item in reopened.get("/api/preferences").json()["items"]] == [
            second_body["id"]
        ]

    missing = client.delete(f"/api/preferences/{first_body['id']}")
    assert missing.status_code == 404
    assert missing.json()["code"] == "PREFERENCE_NOT_FOUND"


def test_preference_create_validation__C_P1(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    invalid = [
        ({"kind": "随便", "content": "内容"}, "kind"),
        ({"kind": "作息", "content": ""}, "content"),
        ({"kind": "作息", "content": "   "}, "content"),
        ({"kind": "作息", "content": "a" * 201}, "content"),
    ]
    for body, field in invalid:
        resp = client.post("/api/preferences", json=body)
        assert resp.status_code == 400
        assert resp.json()["code"] == "PREFERENCE_INVALID"
        assert resp.json()["field"] == field
    assert client.get("/api/preferences").json() == {"items": []}

    trimmed = client.post("/api/preferences", json={"kind": "作息", "content": "  正常内容  "})
    assert trimmed.status_code == 201
    assert trimmed.json()["content"] == "正常内容"

    boundary = client.post("/api/preferences", json={"kind": "其他", "content": "a" * 200})
    assert boundary.status_code == 201
    assert len(boundary.json()["content"]) == 200

    for body in ({"kind": "作息"}, {"content": "缺少类型"}, {}):
        resp = client.post("/api/preferences", json=body)
        assert resp.status_code == 400
        assert resp.json()["code"] == "VALIDATION_ERROR"


def test_preference_extract_candidate_not_saved__AC_72(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    gateway = FakeGateway(
        text=('{"is_preference": true, "kind": "提醒偏好", "content": "晚上 11 点后别提醒我"}')
    )
    _use_gateway(client, gateway)
    sentence = "晚上 11 点后别提醒我"

    resp = client.post("/api/preferences/extract", json={"text": sentence})
    assert resp.status_code == 200
    body = resp.json()
    assert body["candidate"] == {"kind": "提醒偏好", "content": sentence}
    assert body["message"]
    assert len(gateway.calls) == 1
    assert gateway.calls[0][1] == sentence
    assert "长期偏好" in gateway.calls[0][0]

    assert client.get("/api/preferences").json() == {"items": []}
    logs = _query(
        db_file,
        "SELECT run_type, input_summary, result FROM run_log ORDER BY id DESC",
    )
    assert len(logs) == 1
    assert logs[0][0] == "抽取"
    assert logs[0][1] == sentence
    assert logs[0][2] == "成功"

    confirmed = client.post("/api/preferences", json=body["candidate"])
    assert confirmed.status_code == 201
    items = client.get("/api/preferences").json()["items"]
    assert [item["content"] for item in items] == [sentence]


def test_preference_extract_fenced_json__C_P2(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    gateway = FakeGateway(
        text=(
            "好的，结果如下：\n```json\n"
            '{"is_preference": true, "kind": "作息", "content": "晚上 11 点后别提醒我"}'
            "\n```\n请查收"
        )
    )
    _use_gateway(client, gateway)
    resp = client.post("/api/preferences/extract", json={"text": "我晚上十一点后不想被打扰"})
    assert resp.status_code == 200
    assert resp.json()["candidate"] == {"kind": "作息", "content": "晚上 11 点后别提醒我"}
    assert client.get("/api/preferences").json() == {"items": []}


def test_preference_extract_no_preference__C_P3(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    outputs = [
        '{"is_preference": false}',
        "不是 JSON",
        '{"is_preference": true, "kind": "乱写", "content": "x"}',
        '{"is_preference": true, "kind": "作息", "content": "' + "a" * 201 + '"}',
        '{"is_preference": false, "kind": "作息", "content": "x"}',
        '{"is_preference": "yes", "kind": "作息", "content": "x"}',
    ]
    for output in outputs:
        gateway = FakeGateway(text=output)
        _use_gateway(client, gateway)
        resp = client.post("/api/preferences/extract", json={"text": "随便说一句话"})
        assert resp.status_code == 200, output
        assert resp.json() == {"candidate": None, "message": "没有识别到偏好"}
    assert client.get("/api/preferences").json() == {"items": []}


def test_preference_extract_text_validation__C_P4(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    gateway = FakeGateway(text='{"is_preference": false}')
    _use_gateway(client, gateway)

    for text in ("", "   ", "\n\t "):
        resp = client.post("/api/preferences/extract", json={"text": text})
        assert resp.status_code == 400
        assert resp.json()["code"] == "TEXT_EMPTY"
        assert resp.json()["field"] == "text"

    too_long = client.post("/api/preferences/extract", json={"text": "a" * 501})
    assert too_long.status_code == 400
    assert too_long.json()["code"] == "TEXT_TOO_LONG"
    assert too_long.json()["field"] == "text"

    assert gateway.calls == []
    assert _query(db_file, "SELECT COUNT(*) FROM run_log") == [(0,)]

    boundary = client.post("/api/preferences/extract", json={"text": "a" * 500})
    assert boundary.status_code == 200
    assert boundary.json()["candidate"] is None
    assert len(gateway.calls) == 1
    assert _query(db_file, "SELECT COUNT(*) FROM run_log") == [(1,)]


def test_preference_extract_model_unavailable__C_P5(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    failed = FakeGateway(exc=ModelUnavailable("主模型与备用模型均失败 sk-secret12345"))
    _use_gateway(client, failed)
    resp = client.post("/api/preferences/extract", json={"text": "晚上别提醒我"})
    assert resp.status_code == 503
    assert resp.json()["code"] == "MODEL_UNAVAILABLE"

    logs = _query(
        db_file,
        "SELECT result, error_summary, tokens_total FROM run_log ORDER BY id DESC",
    )
    assert len(logs) == 1
    assert logs[0][0] == "失败"
    assert "sk-secret12345" not in (logs[0][1] or "")
    assert logs[0][2] == 0

    budget = FakeGateway(exc=TokenBudgetExceeded(tokens_total=9000, budget_tokens=8000))
    _use_gateway(client, budget)
    resp2 = client.post("/api/preferences/extract", json={"text": "晚上别提醒我"})
    assert resp2.status_code == 400
    assert resp2.json()["code"] == "TOKEN_BUDGET_EXCEEDED"

    logs = _query(
        db_file,
        "SELECT result, error_summary, tokens_total FROM run_log ORDER BY id DESC",
    )
    assert len(logs) == 2
    assert logs[0][0] == "失败"
    assert logs[0][2] == 9000
    assert logs[0][1] and "TokenBudgetExceeded" in logs[0][1]
    assert client.get("/api/preferences").json() == {"items": []}


def test_settings_prefs_frontend_assets__C_UI3(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    html = client.get("/").text
    for snippet in (
        'data-tab="settings"',
        'id="tab-settings"',
        "/static/settings.js",
        "默认提前量",
        "默认提示音",
        "长期记忆偏好",
        "一句话记偏好",
    ):
        assert snippet in html

    settings_js = client.get("/static/settings.js")
    assert settings_js.status_code == 200
    for snippet in (
        "/api/settings",
        "/api/preferences",
        "/api/preferences/extract",
        "PUT",
        "DELETE",
        "识别偏好",
        "确认添加",
        "手动添加",
        "textContent",
    ):
        assert snippet in settings_js.text

    styles = client.get("/static/styles.css")
    assert styles.status_code == 200
    for snippet in (".settings-grid", ".lead-row", ".pref-item", ".candidate-card"):
        assert snippet in styles.text

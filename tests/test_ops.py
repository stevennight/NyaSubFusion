"""交互式耗时操作进度、取消、超时与统一错误返回的单元测试。"""
import threading
import time

import pytest
from fastapi.testclient import TestClient

from nyasub import env
from nyasub.core.config import Config
from nyasub.llm.client import LLM
from nyasub.server.app import create_app


def test_env_op_context_stage_and_cancel():
    events = []
    env.on_event(events.append)
    ev = threading.Event()
    tok = env.push_op("op-test-1", cancel=ev, pid="p1")
    try:
        env.op_stage("截取原声…", done=1, total=3)
        env.check_cancel()  # 未取消不抛错
        ev.set()
        with pytest.raises(env.Cancelled):
            env.check_cancel()
    finally:
        env.pop_op(tok)
        env.off_event(events.append)

    assert len(events) == 1
    assert events[0] == {"type": "op", "id": "op-test-1", "pid": "p1", "detail": "截取原声…", "done": 1.0, "total": 3.0}


def test_llm_disables_sdk_internal_retries_and_allows_overrides(monkeypatch):
    captured = {}

    class FakeOpenAI:
        def __init__(self, **kw):
            captured.update(kw)

    monkeypatch.setattr("openai.OpenAI", FakeOpenAI)
    cfg = Config.model_validate({
        "llm": {
            "base_url": "https://example.invalid/v1",
            "api_key": "sk-test",
            "model": "demo-model",
            "timeout": 180,
            "max_retries": 3,
        }
    })
    llm = LLM(cfg, timeout=60.0, max_retries=1)
    assert llm.timeout == 60.0
    assert llm.max_retries == 1
    assert captured["max_retries"] == 0
    assert captured["timeout"] == 60.0


def test_server_op_cancel_and_runtime_error_json():
    app = create_app()
    # create_app() 末尾挂载了 StaticFiles("/")，测试临时路由需插到它前面
    static_mount = app.router.routes.pop() if getattr(app.router.routes[-1], "path", None) == "" else None
    started = threading.Event()

    @app.get("/api/_test_slow_op")
    def _slow():
        env.op_stage("开始慢操作…")
        started.set()
        for _ in range(80):
            env.check_cancel()
            time.sleep(0.05)
        return {"ok": True}

    @app.get("/api/_test_runtime_err")
    def _err():
        raise RuntimeError("测试明确中文错误")

    if static_mount is not None:
        app.router.routes.append(static_mount)

    with TestClient(app) as client:
        # 1. RuntimeError 返回清晰 JSON 400 而非纯文本 500
        r_err = client.get("/api/_test_runtime_err")
        assert r_err.status_code == 400
        assert r_err.json()["detail"] == "测试明确中文错误"

        # 2. x-nyasub-op 透传到同步线程，并可被 /api/ops/{id}/cancel 中断返回 499
        res_holder = {}

        def _req():
            res_holder["resp"] = client.get("/api/_test_slow_op", headers={"x-nyasub-op": "op-cancel-1"})

        t = threading.Thread(target=_req)
        t.start()
        assert started.wait(timeout=3.0)
        rc = client.post("/api/ops/op-cancel-1/cancel")
        assert rc.status_code == 200
        assert rc.json()["cancelled"] is True
        t.join(timeout=5.0)
        assert not t.is_alive()
        assert res_holder["resp"].status_code == 499
        assert res_holder["resp"].json()["detail"] == "已取消"

"""Token 用量统计测试：按步骤 / 按接口与模型累计、缓存命中统计、重置与服务端接口。"""
from nyasub.core import usage as usage_mod

from .test_server import client, opened  # noqa: F401


def test_usage_record_load_and_reset(tmp_path):
    assert usage_mod.load(tmp_path)["total"]["total"] == 0

    usage_mod.record(
        tmp_path, purpose="vision", kind="agy", provider="Antigravity", model="gemini-2.5-pro",
        usage={"prompt_tokens": 12000, "completion_tokens": 800, "total_tokens": 12800}, images=4,
    )
    usage_mod.record(
        tmp_path, purpose="translate", kind="openai", provider="luna", model="gemini-2.5-flash",
        usage={"inputTokens": 3000, "outputTokens": 1200}, images=2,
    )
    # 缓存命中不增加 token，只增加 cached 计数
    usage_mod.record(
        tmp_path, purpose="translate", kind="openai", provider="luna", model="gemini-2.5-flash",
        usage=None, cached=True, images=2,
    )

    doc = usage_mod.load(tmp_path)
    assert doc["total"]["calls"] == 2 and doc["total"]["cached"] == 1
    assert doc["total"]["input"] == 15000 and doc["total"]["output"] == 2000 and doc["total"]["total"] == 17000
    assert doc["total"]["images"] == 6
    assert doc["by_purpose"]["vision"]["total"] == 12800
    assert doc["by_purpose"]["translate"]["cached"] == 1
    assert doc["by_model"]["agy:Antigravity:gemini-2.5-pro"]["total"] == 12800
    assert doc["by_model"]["openai:luna:gemini-2.5-flash"]["total"] == 4200

    cleared = usage_mod.reset(tmp_path)
    assert cleared["total"]["total"] == 0 and usage_mod.load(tmp_path)["total"]["calls"] == 0


def test_server_usage_endpoints(client, sample):
    pid, _ = opened(client, sample)
    workdir = client.get(f"/api/projects/{pid}").json()["workdir"]
    usage_mod.record(
        workdir, purpose="translate", kind="agy", provider="Antigravity", model="gemini-2.5-pro",
        usage={"prompt_tokens": 5000, "completion_tokens": 1000, "total_tokens": 6000},
    )
    r = client.get(f"/api/projects/{pid}").json()
    assert r["usage"]["total"]["total"] == 6000
    assert client.get(f"/api/projects/{pid}/usage").json()["total"]["total"] == 6000
    assert client.delete(f"/api/projects/{pid}/usage").json()["total"]["total"] == 0

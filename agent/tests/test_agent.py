"""Tests for the webhook and the two-node graph, with every external system
(Loki, Prometheus, the Kubernetes API, the LLM) replaced by fakes. They run
without a cluster or a model: `pip install -r requirements-dev.txt && pytest`.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from app import main
from app.nodes import investigator, reporter

POD = "crashy-demo-7f8b9c-x2k4q"


def alert(pod: str = POD, status: str = "firing", alertname: str = "PodCrashLoopBackOff",
          namespace: str = "httpbin") -> dict:
    return {"alerts": [{
        "status": status,
        "labels": {"alertname": alertname, "namespace": namespace, "pod": pod, "container": "crashy"},
        "annotations": {"summary": "s", "description": "d"},
        "startsAt": "2026-01-01T00:00:00Z",
    }]}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(investigator, "query_recent_pod_logs",
                        lambda ns, pod: "simulated fatal error: config file not found")
    monkeypatch.setattr(investigator, "query_restart_count",
                        lambda ns, pod: "container=crashy restarts_total=6")
    monkeypatch.setattr(investigator, "describe_pod",
                        lambda ns, pod: "last_terminated: reason=Error exit_code=1")
    monkeypatch.setattr(reporter, "get_llm",
                        lambda: FakeListChatModel(responses=["## Likely cause\nMissing config file."]))
    monkeypatch.setattr(reporter, "_REPORT_DIR", str(tmp_path))
    return TestClient(main.app)


def test_crashloop_alert_produces_report(client, tmp_path):
    resp = client.post("/webhook/alertmanager", json=alert())
    assert resp.status_code == 200
    [result] = resp.json()["processed"]
    assert result["pod"] == POD

    [report_file] = tmp_path.glob("*.md")
    text = report_file.read_text()
    assert text.startswith("# Incident report: PodCrashLoopBackOff")
    assert f"Pod: `{POD}`" in text
    assert "Missing config file." in text


def test_evidence_reaches_the_llm_prompt(client, monkeypatch):
    seen = {}

    class RecordingLLM(FakeListChatModel):
        def invoke(self, messages, config=None, **kwargs):
            seen["prompt"] = messages[1][1]
            return super().invoke(messages, config=config, **kwargs)

    monkeypatch.setattr(reporter, "get_llm", lambda: RecordingLLM(responses=["ok"]))
    client.post("/webhook/alertmanager", json=alert())
    assert "config file not found" in seen["prompt"]
    assert "restarts_total=6" in seen["prompt"]
    assert "exit_code=1" in seen["prompt"]


@pytest.mark.parametrize("payload", [
    alert(alertname="HighMemory"),        # outside the agent's scope
    alert(namespace="kube-system"),       # outside TARGET_NAMESPACE
    alert(status="resolved"),             # resolved alerts are not investigated
    alert(pod="../../etc/passwd"),        # path traversal via the report filename
    alert(pod='x"} or vector(1) #'),      # query injection via LogQL/PromQL
])
def test_out_of_scope_or_unsafe_alerts_are_skipped(client, tmp_path, payload):
    resp = client.post("/webhook/alertmanager", json=payload)
    assert resp.status_code == 200
    assert resp.json() == {"processed": []}
    assert not list(tmp_path.glob("*.md"))


def test_llm_failure_is_reported_not_raised(client, monkeypatch):
    def broken_llm():
        raise RuntimeError("ollama unreachable")

    monkeypatch.setattr(reporter, "get_llm", broken_llm)
    resp = client.post("/webhook/alertmanager", json=alert())
    assert resp.status_code == 200
    assert resp.json()["processed"] == [{"pod": POD, "error": "ollama unreachable"}]


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}

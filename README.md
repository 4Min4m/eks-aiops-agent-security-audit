# AIOps: LangGraph Incident-Investigation Agent & K8s Security Audit Pipeline

[![ci](https://github.com/4Min4m/eks-aiops-agent-security-audit/actions/workflows/ci.yml/badge.svg)](https://github.com/4Min4m/eks-aiops-agent-security-audit/actions/workflows/ci.yml)

Two things running on one EKS cluster:

1. **An incident-investigation agent.** When a pod goes into
   CrashLoopBackOff, Alertmanager calls a small LangGraph agent. It gathers
   the evidence an on-call engineer would check first (logs, restart count,
   pod state) and writes a Markdown report: likely cause, cited evidence, and
   one *read-only* next diagnostic step. It never takes an action.
2. **A Kubernetes security-audit pipeline.** EKS audit events are filtered
   down to the two signals that matter most (RBAC changes and
   `kubectl exec`/`attach`), shipped through Grafana Alloy into Loki, and
   alerted on.

The agent is deliberately **one small, two-node graph**, not a multi-agent
"SRE war room". I'd rather have a graph I can explain line by line than an
elaborate one I can't. See [Explicit non-goals](#explicit-non-goals).

It runs on my existing EKS cluster (`eks-httpbin-alb`) and reuses its
kube-prometheus-stack: Prometheus, Alertmanager, kube-state-metrics and
Grafana are not duplicated.

## What this demonstrates

| Area | What's here |
| --- | --- |
| Agentic application development | LangGraph, 2-node graph (Investigator → Reporter), read-only tools, local LLM via Ollama |
| Alert-driven automation | Alertmanager webhook triggers the agent; no polling, no chat UI |
| Safety by design | No write-capable tool code **and** get/list/watch-only RBAC — two independent layers |
| K8s security observability | Scoped audit filtering → Grafana Alloy → Loki, RBAC-change and exec alerts, dashboard |
| AI observability | `agento11y` (Grafana Agent Observability SDK) records each tool call and LLM generation |
| GitOps | Everything deployed by Argo CD Applications; Alloy config generated from one source file |

## Architecture

```mermaid
flowchart LR
    subgraph existing["Existing cluster stack"]
        prom["Prometheus"]
        am["Alertmanager"]
        graf["Grafana"]
        ksm["kube-state-metrics"]
    end

    subgraph audit["Security audit pipeline"]
        cw["EKS audit logs<br/>(CloudWatch → Firehose)"]
        alloy["Grafana Alloy"]
        loki["Loki"]
    end

    subgraph agentbox["Incident agent"]
        agent["aiops-agent<br/>(LangGraph, FastAPI)"]
        ollama["Ollama<br/>(local LLM)"]
        report["Markdown report"]
    end

    pods["httpbin pod logs"] --> alloy
    cw --> alloy --> loki --> graf
    ksm --> prom
    prom -->|PodCrashLoopBackOff| am
    loki -->|RBAC / exec alerts| am
    am -->|webhook| agent
    agent -->|query logs| loki
    agent -->|query metrics| prom
    agent -->|describe pod| k8s["K8s API<br/>(read-only)"]
    agent <--> ollama
    agent --> report
    agent -.instrumented by.-> ao11y["agento11y"]
```

## How an investigation runs

1. `incident-scenario/broken-deployment.yaml` deploys a pod that exits
   immediately, so the incident can be triggered on demand.
2. The `PodCrashLoopBackOff` PrometheusRule fires after one minute;
   Alertmanager routes it to the agent's webhook.
3. **Investigator node:** pulls recent pod logs from Loki, the restart count
   from Prometheus, and a condensed `kubectl describe pod` (container states,
   last exit code, events) from the Kubernetes API. No LLM involved.
4. **Reporter node:** sends that evidence to a local model and writes
   `incident-reports/<timestamp>_<alert>_<pod>.md` with three sections:
   *Likely cause*, *Evidence*, *Suggested next diagnostic step*.

The output is a file rather than a chat message, so every run leaves an
artifact you can read later or attach to a ticket.

## Read-only, enforced twice

A prompt that says "don't take actions" is advisory, so it isn't the safety
mechanism here:

- **Code:** the tool clients only call `read_namespaced_pod`,
  `list_namespaced_event` and HTTP query APIs. There is no write method for a
  bug or a misbehaving model to reach.
- **RBAC:** the agent's ServiceAccount gets `get`/`list`/`watch` on pods and
  events in one namespace. No `pods/exec`, no writes. The API server would
  reject anything else.

Alert labels are treated as untrusted input: pod and container names are
validated before they go into LogQL, PromQL or a filename.

## Repository layout

```
agent/              The LangGraph agent, its tests, Dockerfile, k8s manifests (incl. Ollama), Argo CD app
incident-scenario/  The CrashLoopBackOff demo workload + its PrometheusRule
alertmanager/       Routes the alert to the agent's webhook (AlertmanagerConfig)
security-audit/     Audit policy, Alloy pipeline, Loki, ruler alerts, dashboard, Argo CD apps
```

## Running it

- **Locally, no cluster or model needed:** `cd agent && pip install -r requirements-dev.txt && pytest`
  runs the webhook and the full graph with Loki, Prometheus, the Kubernetes
  API and the LLM replaced by fakes.
- **Against a real cluster:** see [`agent/README.md`](agent/README.md) (kind or EKS) and
  [`security-audit/README.md`](security-audit/README.md) (audit pipeline, including the AWS side).

## Status

| Piece | State |
| --- | --- |
| Agent code, webhook, graph | Done; covered by tests in CI |
| Container image | Builds in CI |
| Kubernetes / Argo CD manifests | Done; rendered in CI |
| End-to-end run on EKS | Next step — real captures will replace the illustrative images on the project page |

## Naming note: Grafana Sigil SDK → agento11y

Grafana's agent-observability SDK was renamed from `sigil-sdk` to
**`agento11y`** (Grafana Agent Observability). This repo uses the current
package, `agento11y` plus `agento11y-langchain`; see
`agent/app/observability.py`.

## Explicit non-goals

- No multi-agent "war room" with specialized roles for every alert type.
- No autonomous remediation: investigation only, a human decides and acts.
- No parallel cluster or second Grafana: this runs on existing infrastructure.

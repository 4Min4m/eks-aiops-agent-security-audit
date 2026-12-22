# The LangGraph agent

Two nodes. `investigator` gathers evidence (Loki logs, Prometheus restart
count, pod describe). `reporter` turns that into a Markdown report with a
likely cause, cited evidence, and one read-only next diagnostic step —
never an automatic fix. `app/graph.py` is the whole graph.

```
app/
  main.py              FastAPI webhook receiver (Alertmanager → graph)
  graph.py             investigator → reporter → END
  nodes/               the two nodes
  tools/               read-only Loki, Prometheus and Kubernetes API clients
  observability.py     agento11y instrumentation (no-op when not configured)
tests/                 webhook + graph tests with all external systems faked
k8s/                   Deployment, read-only RBAC, Service, Ollama
gitops/                Argo CD Application
```

## Tests

No cluster, no model:

```bash
pip install -r requirements-dev.txt
pytest
```

The tests cover the full alert → report path, that the gathered evidence
actually reaches the prompt, that out-of-scope, resolved and malformed alerts
(path traversal, query injection) are skipped, and that an LLM failure is
reported instead of crashing the webhook.

## Running it against a local cluster

1. **Ollama:** `docker run -d -p 11434:11434 --name ollama ollama/ollama`,
   then `docker exec ollama ollama pull llama3.1:8b`.
2. **A throwaway cluster:** `kind create cluster`, create the `httpbin`
   namespace, and apply `../incident-scenario/broken-deployment.yaml` to get
   a real CrashLoopBackOff pod.
3. **The agent:** `cp .env.example .env`, adjust it, then
   `pip install -r requirements.txt && uvicorn app.main:app --reload --port 8080`.
4. **Trigger a run** with a synthetic Alertmanager payload (use the real pod
   name from `kubectl get pods -n httpbin`):

```bash
curl -X POST localhost:8080/webhook/alertmanager \
  -H 'Content-Type: application/json' \
  -d '{
    "alerts": [{
      "status": "firing",
      "labels": {"alertname": "PodCrashLoopBackOff", "namespace": "httpbin", "pod": "crashy-demo-xxxxx", "container": "crashy"},
      "annotations": {"summary": "test", "description": "test alert"},
      "startsAt": "2026-01-01T00:00:00Z"
    }]
  }'
```

Without Loki and Prometheus running locally, those two evidence sources
return a clear "[query failed]" marker and the report is built from the pod
describe alone. In-cluster, the same image works unchanged: only the env vars
in `k8s/deployment.yaml` differ.

## Deploying to EKS

```bash
docker build -t <registry>/aiops-agent:<tag> .
docker push <registry>/aiops-agent:<tag>
```

Set that image in `k8s/deployment.yaml`, then let Argo CD sync
`gitops/aiops-agent.yaml`. `k8s/ollama.yaml` runs the model in-cluster
(needs a node with ~6 GiB free memory for `llama3.1:8b`).

# K8s Security Audit Pipeline (Alloy + Loki)

Runs in the existing `monitoring` namespace next to kube-prometheus-stack,
so the existing Grafana and Alertmanager are reused. The same Alloy also
ships `httpbin` pod logs, which the incident agent reads.

## What's here

| File | Purpose |
| --- | --- |
| `audit-policy.yaml` | Intent-level audit policy: RBAC writes + `pods/exec`/`attach` at full detail, everything else dropped or thin. See in-file comment on the EKS control-plane caveat. |
| `alloy-config.alloy` | Alloy pipeline: receive EKS audit events via Firehose and filter them to the two categories; tail `httpbin` pod logs; push both to Loki. |
| `kustomization.yaml` | Renders `alloy-config.alloy` into the `alloy-audit-config` ConfigMap and ships the ruler alert rules. |
| `gitops/security-audit-config.yaml` | Argo CD Application for the kustomization above. |
| `gitops/loki.yaml` | Argo CD Application — Loki, single-binary, filesystem-backed, into `monitoring`, ruler wired to Alertmanager. |
| `gitops/alloy.yaml` | Argo CD Application — Alloy, one replica, loads the `alloy-audit-config` ConfigMap. |
| `alerts/security-audit-rules.yaml` | Loki ruler alerts: `RBACRoleOrBindingChanged`, `PodExecOrAttach`. Fire to the existing Alertmanager. |
| `dashboards/k8s-security-audit-dashboard.json` | Two log panels + two rate panels, import into the existing Grafana. |

## EKS-specific setup

EKS doesn't let you pass `--audit-policy-file` to a self-managed
`kube-apiserver` — the control plane is managed. Audit logging is a
cluster-level API/console toggle instead:

```bash
aws eks update-cluster-config \
  --name <your-cluster-name> \
  --logging '{"clusterLogging":[{"types":["audit"],"enabled":true}]}'
```

This ships **all** audit events to a CloudWatch Logs group
(`/aws/eks/<cluster-name>/cluster`, stream prefix `kube-apiserver-audit-`).
`audit-policy.yaml` in this folder describes the filtering you want; on EKS
that filtering happens client-side, in Alloy, not server-side via the policy
file. That's why `alloy-config.alloy` has an explicit `loki.process` stage
that drops everything except RBAC writes and pod exec/attach — treat the
policy YAML as the spec Alloy's filter stage implements, not something you
hand to the apiserver directly.

### Getting events from CloudWatch to Alloy (Firehose)

Alloy's `loki.source.awsfirehose` receiver is push-based, so the AWS side is:

1. A Kinesis Data Firehose stream with an **HTTP endpoint** destination
   pointing at Alloy's port 9880 (exposed over HTTPS, e.g. via an ALB
   Ingress — Firehose requires HTTPS) and an **access key**.
2. A CloudWatch Logs **subscription filter** on `/aws/eks/<cluster>/cluster`
   (filter pattern can pre-filter to `kube-apiserver-audit` streams) that
   targets that Firehose stream.
3. The same access key stored in the cluster, never in git:

```bash
kubectl -n monitoring create secret generic alloy-firehose-access-key \
  --from-literal=access-key='<the Firehose access key>'
```

Alloy itself makes no AWS API calls, so it needs no IRSA role; the
Firehose → Alloy hop is authenticated by that access key.

## Verification checkpoint

1. `kubectl create rolebinding test-rb --clusterrole=view --user=test-user -n httpbin`
   → confirm it shows up in the RBAC panel within ~1 minute.
2. `kubectl exec -it -n httpbin <any-httpbin-pod> -- /bin/sh`
   → confirm it shows up in the exec panel within seconds.
3. Both should also fire their Loki ruler alert
   (`RBACRoleOrBindingChanged`, `PodExecOrAttach`) in Alertmanager.
4. Clean up: `kubectl delete rolebinding test-rb -n httpbin`.

## Status

The manifests render in CI; the live EKS run, including the Firehose
endpoint and TLS wiring, is the next step. Chart versions in `gitops/` are
pinned and should be checked against `helm search repo grafana/<chart>
--versions` before deploying.

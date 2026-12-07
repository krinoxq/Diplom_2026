#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Генератор ДС-1 «Инвентаризация кластера» по модели стенд-объекта.

Происхождение данных: модельные. Структура выгрузок соответствует формату
`kubectl get <объект> -o json`; отчёт kube-bench воспроизводит формат
aquasecurity/kube-bench (job.yaml). Стенд описан манифестами scripts/stand/.
"""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "datasets" / "DS1"
OUT.mkdir(parents=True, exist_ok=True)

K8S_VERSION = "v1.37.0"
NODE_NAME = "minikube"
NOW = "2026-12-07T21:30:00Z"


def meta(name, ns=None, labels=None, extra=None):
    m = {"name": name, "uid": f"model-{name}", "resourceVersion": "1",
         "creationTimestamp": NOW}
    if ns:
        m["namespace"] = ns
    if labels:
        m["labels"] = labels
    if extra:
        m.update(extra)
    return m


def list_kind(kind, api, items):
    return {"apiVersion": api, "kind": kind,
            "metadata": {"resourceVersion": "1"},
            "items": items}


# ---------------------------------------------------------------- nodes
nodes = [{
    "apiVersion": "v1", "kind": "Node",
    "metadata": meta(NODE_NAME, labels={
        "kubernetes.io/hostname": NODE_NAME,
        "node-role.kubernetes.io/control-plane": "",
        "minikube.k8s.io/name": NODE_NAME}),
    "status": {"nodeInfo": {
        "kubeletVersion": K8S_VERSION, "containerRuntimeVersion": "containerd://2.1.4",
        "osImage": "Ubuntu 24.04 LTS", "kernelVersion": "6.8.0-60-generic",
        "architecture": "amd64"}, "conditions": []}
}]

# ---------------------------------------------------------------- workloads
deployments = [
    {"ns": "portal", "name": "web-frontend", "replicas": 2,
     "image": "nginx:1.27-alpine", "sa": "web-frontend"},
    {"ns": "portal", "name": "portal-db", "replicas": 1,
     "image": "postgres:16-alpine", "sa": "portal-db"},
    {"ns": "legacy", "name": "legacy-batch", "replicas": 1,
     "image": "busybox:1.36", "sa": "legacy-batch"},
]

dep_items, pod_items = [], []
for d in deployments:
    pod_name = f"{d['name']}-model"
    dep_items.append({
        "apiVersion": "apps/v1", "kind": "Deployment",
        "metadata": meta(d["name"], d["ns"], {"app": d["name"]}),
        "spec": {"replicas": d["replicas"],
                 "selector": {"matchLabels": {"app": d["name"]}},
                 "template": {"metadata": {"labels": {"app": d["name"]}},
                              "spec": {"serviceAccountName": d["sa"],
                                       "containers": [{"name": d["name"].split("-")[0],
                                                       "image": d["image"]}]}}},
        "status": {"readyReplicas": d["replicas"], "replicas": d["replicas"]}})
    for i in range(d["replicas"]):
        pod_items.append({
            "apiVersion": "v1", "kind": "Pod",
            "metadata": meta(f"{pod_name}-{i+1}", d["ns"], {"app": d["name"]}),
            "spec": {"nodeName": NODE_NAME, "serviceAccountName": d["sa"],
                     "containers": [{"name": d["name"], "image": d["image"]}]},
            "status": {"phase": "Running"}})

services = [
    {"apiVersion": "v1", "kind": "Service",
     "metadata": meta("web-frontend", "portal"),
     "spec": {"selector": {"app": "web-frontend"},
              "ports": [{"port": 80, "targetPort": 80}]}},
    {"apiVersion": "v1", "kind": "Service",
     "metadata": meta("portal-db", "portal"),
     "spec": {"selector": {"app": "portal-db"},
              "ports": [{"port": 5432, "targetPort": 5432}]}},
]

sa_names = [("portal", "web-frontend"), ("portal", "portal-db"),
            ("legacy", "legacy-batch"), ("portal", "default"),
            ("legacy", "default"), ("default", "default"),
            ("kube-system", "default")]
serviceaccounts = [{"apiVersion": "v1", "kind": "ServiceAccount",
                    "metadata": meta(n, ns)} for ns, n in sa_names]

rolebindings = [{
    "apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding",
    "metadata": meta("legacy-batch-secrets-reader", "portal"),
    "subjects": [{"kind": "ServiceAccount", "name": "legacy-batch",
                  "namespace": "legacy"}],
    "roleRef": {"kind": "ClusterRole", "name": "view",
                "apiGroup": "rbac.authorization.k8s.io"}}]

crb = [
    ("cluster-admin", "system:masters"),
    ("cluster-admin", "minikube"),
    ("system:basic-user", "system:authenticated"),
    ("system:discovery", "system:authenticated"),
    ("system:public-info-viewer", "system:authenticated"),
]
clusterrolebindings = [{
    "apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRoleBinding",
    "metadata": meta(f"{role}-{group.replace(':','-').replace(',','')}"),
    "subjects": [{"kind": "Group", "name": group,
                  "apiGroup": "rbac.authorization.k8s.io"}],
    "roleRef": {"kind": "ClusterRole", "name": role,
                "apiGroup": "rbac.authorization.k8s.io"}}
    for role, group in crb]

clusterroles = [{"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole",
                 "metadata": meta(n)} for n in ("cluster-admin", "view", "edit",
                                                "admin", "system:basic-user")]

files = {
    "nodes.json": list_kind("NodeList", "v1", nodes),
    "pods.json": list_kind("PodList", "v1", pod_items),
    "deployments.json": list_kind("DeploymentList", "apps/v1", dep_items),
    "services.json": list_kind("ServiceList", "v1", services),
    "serviceaccounts.json": list_kind("ServiceAccountList", "v1", serviceaccounts),
    "rolebindings.json": list_kind("RoleBindingList",
                                   "rbac.authorization.k8s.io/v1", rolebindings),
    "clusterrolebindings.json": list_kind("ClusterRoleBindingList",
                                          "rbac.authorization.k8s.io/v1",
                                          clusterrolebindings),
    "clusterroles.json": list_kind("ClusterRoleList",
                                   "rbac.authorization.k8s.io/v1", clusterroles),
    "version.json": {
        "clientVersion": {"gitVersion": "v1.37.3"},
        "serverVersion": {"gitVersion": K8S_VERSION,
                          "platform": "linux/amd64"}},
}
for fn, data in files.items():
    (OUT / fn).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                          encoding="utf-8")

# ---------------------------------------------------------------- kube-bench
# Формат вывода aquasecurity/kube-bench: [PASS]/[FAIL]/[WARN]/[INFO] + текст.
CHECKS = {
    "1 Master Node Security Configuration": {
        "1.1 API Server": [
            ("1.1.1", "Ensure that the API server pod specification file permissions are set to 600 or more restrictive", "PASS"),
            ("1.1.2", "Ensure that the API server pod specification file ownership is set to root:root", "PASS"),
            ("1.1.4", "Ensure that the --kubelet-client-certificate and --kubelet-client-key arguments are set as appropriate", "PASS"),
            ("1.1.6", "Ensure that the --service-account-key-file argument is set as appropriate", "PASS"),
            ("1.1.7", "Ensure that the --etcd-certfile and --etcd-keyfile arguments are set as appropriate", "PASS"),
        ],
        "1.2 Scheduler": [
            ("1.2.1", "Ensure that the --profiling argument is set to false", "PASS"),
        ],
        "1.3 Controller Manager": [
            ("1.3.1", "Ensure that the --terminated-pod-gc-threshold argument is set as appropriate", "PASS"),
            ("1.3.2", "Ensure that the --profiling argument is set to false", "PASS"),
        ],
        "1.4 Configuration Files": [
            ("1.4.1", "Ensure that the API server pod specification file permissions are set to 600 or more restrictive", "PASS"),
        ],
    },
    "2 Etcd Node Configuration": {
        "2 Etcd Node Configuration Checks": [
            ("2.1", "Ensure that the --cert-file and --key-file arguments are set as appropriate", "PASS"),
            ("2.2", "Ensure that the --client-cert-auth argument is set to true", "PASS"),
            ("2.3", "Ensure that the --auto-tls argument is not set to true", "PASS"),
            ("2.4", "Ensure that the --peer-cert-file and --peer-key-file arguments are set as appropriate", "WARN"),
            ("2.5", "Ensure that the --peer-client-cert-auth argument is set to true", "WARN"),
        ],
    },
    "3 Control Plane Configuration": {
        "3.1 Authentication and Authorization": [
            ("3.1.1", "Client certificate authentication should not be used for users", "PASS"),
        ],
        "3.2 Logging": [
            ("3.2.1", "Ensure that a minimal audit policy is created", "WARN"),
            ("3.2.2", "Ensure that the audit policy covers key security concerns", "WARN"),
        ],
    },
    "4 Worker Node Security Configuration": {
        "4.1 Worker Node Configuration Files": [
            ("4.1.1", "Ensure that the kubelet service file permissions are set to 600 or more restrictive", "PASS"),
            ("4.1.2", "Ensure that the kubelet service file ownership is set to root:root", "PASS"),
            ("4.1.5", "Ensure that the --client-ca-file argument is set as appropriate", "PASS"),
            ("4.1.9", "Ensure that the kubelet --config configuration file has permissions set to 600 or more restrictive", "PASS"),
        ],
        "4.2 Kubelet": [
            ("4.2.1", "Ensure that the --anonymous-auth argument is set to false", "FAIL"),
            ("4.2.2", "Ensure that the --authorization-mode argument is set to Webhook", "FAIL"),
            ("4.2.6", "Ensure that the --protect-kernel-defaults argument is set to true", "WARN"),
            ("4.2.9", "Ensure that the --event-qps argument is set to 0 or a level which ensures appropriate event capture", "WARN"),
        ],
    },
    "5 Kubernetes Policies": {
        "5.1 RBAC and Service Accounts": [
            ("5.1.1", "Ensure that the cluster-admin role is only used where required", "WARN"),
            ("5.1.3", "Ensure that users are not using the default service account", "WARN"),
            ("5.1.5", "Ensure that default service accounts are not actively used", "WARN"),
            ("5.1.6", "Ensure that Service Account Tokens are only mounted where necessary", "WARN"),
        ],
        "5.2 Pod Security Standards": [
            ("5.2.2", "Minimize the admission of privileged containers", "FAIL"),
            ("5.2.3", "Minimize the admission of containers wishing to share the host process ID namespace", "FAIL"),
            ("5.2.4", "Minimize the admission of containers wishing to share the host network namespace", "FAIL"),
            ("5.2.5", "Minimize the admission of containers with allowPrivilegeEscalation", "FAIL"),
            ("5.2.6", "Minimize the admission of root containers", "FAIL"),
            ("5.2.7", "Minimize the admission of containers with the NET_RAW capability", "WARN"),
            ("5.2.8", "Minimize the admission of containers with added capabilities", "WARN"),
            ("5.2.10", "Minimize the admission of containers with hostPath volumes", "FAIL"),
        ],
        "5.4 Secrets Management": [
            ("5.4.1", "Prefer using secrets as files over secrets as environment variables", "WARN"),
            ("5.4.2", "Consider external secret storage", "INFO"),
        ],
    },
}

lines, counts = [], {"PASS": 0, "FAIL": 0, "WARN": 0, "INFO": 0}
for section, groups in CHECKS.items():
    lines.append(f"[INFO] {section}")
    for group, checks in groups.items():
        lines.append(f"[INFO] {group}")
        for num, text, status in checks:
            lines.append(f"[{status}] {num} {text}")
            counts[status] += 1
    lines.append("")
lines.append("== Summary ==")
for status in ("PASS", "FAIL", "WARN", "INFO"):
    lines.append(f"{counts[status]} checks {status}")
(OUT / "kube-bench.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

# ---------------------------------------------------------------- сводка
with open(OUT / "inventory-summary.csv", "w", newline="",
          encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["namespace", "kind", "name", "replicas", "image",
                "service_account", "node"])
    for d in deployments:
        w.writerow([d["ns"], "Deployment", d["name"], d["replicas"],
                    d["image"], d["sa"], NODE_NAME])
    for ns, n in sa_names:
        w.writerow([ns, "ServiceAccount", n, "", "", "", ""])

print(f"ДС-1 сгенерирован: {OUT}")
print(f"checks: {counts}")

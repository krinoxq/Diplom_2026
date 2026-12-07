#!/usr/bin/env python3
"""Извлекает признаки рабочих нагрузок стенда и формирует выборку ДС-5."""

import csv
import json
import posixpath
import re
from collections import Counter
from copy import deepcopy
from pathlib import Path

try:
    import yaml
except ModuleNotFoundError as error:
    if error.name != "yaml":
        raise
    yaml = None


MATERIALS = Path(__file__).resolve().parents[1]
STAND = MATERIALS / "scripts" / "stand"
OUTPUT = MATERIALS / "datasets" / "DS5" / "manifest-features.csv"
WORKLOAD_KINDS = {"Pod", "Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Job", "CronJob"}
FEATURES = (
    "namespace", "privileged", "run_as_root", "run_as_non_root", "allow_privilege_escalation",
    "read_only_rootfs", "host_pid", "host_network", "host_ipc", "host_path_volumes", "docker_sock",
    "capabilities_add", "capabilities_drop_all", "automount_token", "service_account",
    "has_rbac_binding", "resources_limits_cpu", "resources_limits_memory", "image_tag_latest",
    "image_registry", "env_secrets",
)
FIELDS = ("workload_id", "namespace", "workload", *FEATURES[1:], "label", "source")
VIOLATION = "нарушение"
CLEAN = "нет"
FORBIDDEN_FLAGS = (
    "privileged", "run_as_root", "allow_privilege_escalation", "host_pid", "host_network",
    "host_ipc", "host_path_volumes", "docker_sock", "automount_token", "image_tag_latest",
)
REQUIRED_FLAGS = ("run_as_non_root", "capabilities_drop_all")
PORTAL_CLEAN_VARIANTS = ("rootfs", "no-cpu-limit", "no-memory-limit", "registry", "env-secrets")
PORTAL_VIOLATION_VARIANTS = {
    "web-frontend": ("privileged", "root", "host-pid", "latest"),
    "portal-db": ("escalation", "host-network", "token", "capabilities"),
}
LEGACY_HOST_PATH_VARIANTS = {"host-path": "host-root", "docker-sock": "docker-sock"}
QUOTED = r'"(?:\\.|[^"\\])*"' r"|'(?:''|[^'])*'"
COMMENT = re.compile(rf"({QUOTED})|(?:^|(?<=\s))#.*$")
FLOW_ITEM = re.compile(rf'''(?:{QUOTED}|[^,"']+)+''')
MAPPING_ENTRY = re.compile(r"([^:]+):(?:\s+(.*)|$)")


def scalar(value):
    """Разбирает скаляры и простые списки YAML без внешних библиотек."""
    value = value.strip()
    if value.startswith('"'):
        return json.loads(value)
    if value.startswith("'"):
        return value[1:-1].replace("''", "'")
    if value.startswith("[") and value.endswith("]"):
        return [scalar(item.group()) for item in FLOW_ITEM.finditer(value[1:-1]) if item.group().strip()]
    if value == "{}":
        return {}
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    if value.lower() in {"", "null", "~"}:
        return None
    if re.fullmatch(r"[+-]?\d+", value):
        return int(value)
    return value


def parse_block(lines, index):
    indent, first = lines[index]
    if first == "-":
        items = []
        while index < len(lines) and lines[index] == (indent, "-"):
            item, index = parse_value(lines, index + 1, indent, "")
            items.append(item)
        return items, index

    mapping = {}
    while index < len(lines) and lines[index][0] == indent and lines[index][1] != "-":
        line = lines[index][1]
        entry = MAPPING_ENTRY.fullmatch(line)
        if not entry:
            if mapping:
                raise ValueError(f"Ожидалось поле YAML: {line}")
            return scalar(line), index + 1
        key, value = entry.groups()
        value, index = parse_value(lines, index + 1, indent, value or "", allow_indentless=True)
        mapping[key.strip()] = value
    return mapping, index


def parse_value(lines, index, indent, value, *, allow_indentless=False):
    if not value and index < len(lines):
        next_indent, next_line = lines[index]
        if next_indent > indent or (allow_indentless and (next_indent, next_line) == (indent, "-")):
            return parse_block(lines, index)
    return scalar(value), index


def simple_yaml_documents(content):
    """Поддерживает блочные словари и списки, используемые в stand/."""
    for document in re.split(r"(?m)^---[ \t]*(?:#.*)?$", content):
        lines = []
        for raw in document.splitlines():
            line = COMMENT.sub(lambda match: match.group(1) or "", raw).rstrip()
            if not line.strip():
                continue
            indent = len(line) - len(line.lstrip(" "))
            body = line[indent:]
            item = re.fullmatch(r"-( +)(.+)", body)
            if item:
                lines.append((indent, "-"))
                lines.append((indent + 1 + len(item[1]), item[2]))
            else:
                lines.append((indent, body))
        if lines:
            parsed, end = parse_block(lines, 0)
            if end != len(lines):
                raise ValueError("Не удалось полностью разобрать YAML-документ")
            yield parsed


def load_manifests():
    for path in sorted(STAND.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".yml", ".yaml"}:
            continue
        content = path.read_text(encoding="utf-8-sig")
        documents = yaml.safe_load_all(content) if yaml else simple_yaml_documents(content)
        for document in documents:
            if isinstance(document, dict) and document.get("kind"):
                yield document


def namespace_of(document):
    return document["metadata"].get("namespace") or "default"


def pod_spec(workload):
    kind = workload["kind"]
    spec = workload["spec"]
    if kind == "Pod":
        return spec
    if kind == "CronJob":
        spec = spec["jobTemplate"]["spec"]
    return spec["template"]["spec"]


def container_list(pod):
    return [container for key in ("containers", "initContainers", "ephemeralContainers")
            for container in pod.get(key, [])]


def service_account_bindings(documents):
    accounts = set()
    for document in documents:
        if document["kind"] not in {"RoleBinding", "ClusterRoleBinding"}:
            continue
        for subject in document.get("subjects", []):
            if subject.get("kind") == "ServiceAccount":
                namespace = subject.get("namespace")
                if not namespace and document["kind"] == "RoleBinding":
                    namespace = namespace_of(document)
                if namespace:
                    accounts.add((namespace, subject["name"]))
    return accounts


def image_reference(image):
    name, separator, _ = image.partition("@")
    registry, slash, _ = name.partition("/")
    if not slash or not ("." in registry or ":" in registry or registry == "localhost"):
        registry = "docker.io"
    _, tag_separator, tag = name.rsplit("/", 1)[-1].partition(":")
    return registry, not separator and (not tag_separator or tag == "latest")


def has_secret_env(container):
    return any(env.get("valueFrom", {}).get("secretKeyRef") is not None
               for env in container.get("env", [])) or any(
        env.get("secretRef") is not None for env in container.get("envFrom", [])
    )


def extract_features(workload, accounts, bindings):
    namespace = namespace_of(workload)
    pod = pod_spec(workload)
    containers = container_list(pod)
    if not containers:
        raise ValueError(f"Нет контейнеров в {namespace}/{workload['metadata']['name']}")
    pod_security = pod.get("securityContext", {})
    contexts = [container.get("securityContext", {}) for container in containers]
    capabilities = [context.get("capabilities", {}) for context in contexts]
    limits = [container.get("resources", {}).get("limits", {}) for container in containers]
    host_paths = [volume["hostPath"]["path"] for volume in pod.get("volumes", []) if "hostPath" in volume]
    service_account = pod.get("serviceAccountName") or pod.get("serviceAccount") or "default"
    automount = pod.get("automountServiceAccountToken")
    if automount is None:
        automount = accounts.get((namespace, service_account)) is not False
    images = [image_reference(container["image"]) for container in containers]

    return {
        "namespace": namespace,
        "privileged": any(context.get("privileged") is True for context in contexts),
        "run_as_root": any(context.get("runAsUser") == 0 for context in [pod_security, *contexts]),
        "run_as_non_root": pod_security.get("runAsNonRoot") is not False and all(
            context.get("runAsNonRoot", pod_security.get("runAsNonRoot")) is True for context in contexts
        ),
        "allow_privilege_escalation": any(context.get("allowPrivilegeEscalation") is not False
                                          for context in contexts),
        "read_only_rootfs": all(context.get("readOnlyRootFilesystem") is True for context in contexts),
        "host_pid": pod.get("hostPID") is True,
        "host_network": pod.get("hostNetwork") is True,
        "host_ipc": pod.get("hostIPC") is True,
        "host_path_volumes": len(host_paths),
        "docker_sock": any(posixpath.basename(posixpath.normpath(path)) == "docker.sock" for path in host_paths),
        "capabilities_add": sorted({name for group in capabilities for name in group.get("add", [])}),
        "capabilities_drop_all": all("ALL" in group.get("drop", []) for group in capabilities),
        "automount_token": automount,
        "service_account": service_account,
        "has_rbac_binding": (namespace, service_account) in bindings,
        "resources_limits_cpu": all(limit.get("cpu") is not None for limit in limits),
        "resources_limits_memory": all(limit.get("memory") is not None for limit in limits),
        "image_tag_latest": any(latest for _, latest in images),
        "image_registry": "|".join(sorted({registry for registry, _ in images})),
        "env_secrets": any(has_secret_env(container) for container in containers),
    }


def violation_features(features):
    violations = [key for key in FORBIDDEN_FLAGS if features[key]]
    violations.extend(key for key in REQUIRED_FLAGS if not features[key])
    if set(features["capabilities_add"]) - {"NET_BIND_SERVICE"}:
        violations.append("capabilities_add")
    return violations


def label_for(features):
    return VIOLATION if violation_features(features) else CLEAN


def copy_variant(workload, name):
    variant = deepcopy(workload)
    variant["metadata"]["name"] += f"-model-{name}"
    return variant


def portal_variants(workload):
    workload_name = workload["metadata"]["name"]
    names = (*PORTAL_CLEAN_VARIANTS, *PORTAL_VIOLATION_VARIANTS.get(workload_name, ()))
    for name in names:
        variant = copy_variant(workload, name)
        pod = pod_spec(variant)
        if name == "root":
            pod["securityContext"].update(runAsUser=0, runAsNonRoot=False)
        if name == "host-pid":
            pod["hostPID"] = True
        if name == "host-network":
            pod["hostNetwork"] = True
        if name == "token":
            pod["automountServiceAccountToken"] = True
        for container in container_list(pod):
            security = container["securityContext"]
            if name == "rootfs":
                security["readOnlyRootFilesystem"] = not security.get("readOnlyRootFilesystem", False)
            elif name == "no-cpu-limit":
                container["resources"]["limits"].pop("cpu", None)
            elif name == "no-memory-limit":
                container["resources"]["limits"].pop("memory", None)
            elif name == "privileged":
                security.update(privileged=True, allowPrivilegeEscalation=True)
            elif name == "escalation":
                security.pop("allowPrivilegeEscalation", None)
            elif name == "capabilities":
                security["capabilities"]["add"] = ["NET_ADMIN"]
            elif name == "latest":
                image, _, _ = container["image"].partition("@")
                registry_path, slash, image_name = image.rpartition("/")
                repository, _, _ = image_name.partition(":")
                container["image"] = f"{registry_path}{slash}{repository}:latest"
            elif name == "registry":
                container["image"] = f"registry.example.invalid/{container['image']}"
            elif name == "env-secrets":
                if has_secret_env(container):
                    container["env"] = [env for env in container.get("env", [])
                                        if env.get("valueFrom", {}).get("secretKeyRef") is None]
                    container["envFrom"] = [env for env in container.get("envFrom", [])
                                            if env.get("secretRef") is None]
                else:
                    container.setdefault("envFrom", []).append({"secretRef": {"name": "portal-db-credentials"}})
        yield variant


def legacy_variants(workload):
    """Исправляет манифест legacy полностью или оставляет отдельные нарушения."""
    for name in ("hardened", *LEGACY_HOST_PATH_VARIANTS, "host-namespaces", "root-token"):
        variant = copy_variant(workload, name)
        pod = pod_spec(variant)
        if name != "host-namespaces":
            pod.pop("hostPID", None)
            pod.pop("hostNetwork", None)
        if name != "root-token":
            pod.setdefault("securityContext", {}).update(runAsUser=1000, runAsNonRoot=True)
        pod["automountServiceAccountToken"] = name == "root-token"

        retained_host_path = LEGACY_HOST_PATH_VARIANTS.get(name)
        removed = {volume["name"] for volume in pod.get("volumes", [])
                   if "hostPath" in volume and volume["name"] != retained_host_path}
        pod["volumes"] = [volume for volume in pod.get("volumes", []) if volume["name"] not in removed]
        for container in container_list(pod):
            container.setdefault("securityContext", {}).update(
                privileged=False, allowPrivilegeEscalation=False, capabilities={"drop": ["ALL"]}
            )
            container["volumeMounts"] = [mount for mount in container.get("volumeMounts", [])
                                         if mount["name"] not in removed]
        yield variant


def make_row(workload, source, accounts, bindings):
    features = extract_features(workload, accounts, bindings)
    name = workload["metadata"]["name"]
    return {
        "workload_id": f"{features['namespace']}/{workload['kind']}/{name}",
        "workload": name,
        **features,
        "label": label_for(features),
        "source": source,
    }


def validate_rows(rows):
    if not 24 <= len(rows) <= 28 or not 18 <= len(FEATURES) <= 22:
        raise ValueError("Размер выборки или число признаков вне диапазона брифа")
    if len({row["workload_id"] for row in rows}) != len(rows):
        raise ValueError("В выборке есть повторяющиеся workload_id")

    def signature(row):
        return tuple(json.dumps(row[key], ensure_ascii=False) for key in FEATURES)

    existing = {signature(row) for row in rows if row["source"] == "manifest"}
    for row in rows:
        violations = violation_features(row)
        if row["label"] == VIOLATION:
            if not 1 <= len(violations) <= 3:
                raise ValueError(f"Ожидалось от 1 до 3 признаков-нарушений: {row['workload_id']}: {violations}")
        elif row["label"] != CLEAN or violations:
            raise ValueError(f"Несогласованная метка: {row['workload_id']}: {violations}")
        if row["source"] == "generated":
            features = signature(row)
            if features in existing:
                raise ValueError(f"Повторяющийся набор признаков: {row['workload_id']}")
            existing.add(features)

    labels = Counter(row["label"] for row in rows)
    if not 10 <= labels[VIOLATION] <= 13:
        raise ValueError(f"Ожидалось от 10 до 13 строк с нарушениями, получено {labels[VIOLATION]}")

    # Проверяем каждое условие разметки отдельно.
    baseline = {**dict.fromkeys(FORBIDDEN_FLAGS, False), **dict.fromkeys(REQUIRED_FLAGS, True),
                "capabilities_add": ["NET_BIND_SERVICE"]}
    cases = [(key, True, VIOLATION) for key in FORBIDDEN_FLAGS]
    cases.extend((key, False, VIOLATION) for key in REQUIRED_FLAGS)
    cases.extend([("capabilities_add", ["NET_ADMIN"], VIOLATION), ("capabilities_add", [], CLEAN),
                  ("capabilities_add", ["NET_BIND_SERVICE"], CLEAN)])
    for key, value, expected in cases:
        if label_for({**baseline, key: value}) != expected:
            raise ValueError(f"Ошибка правила метки: {key}={value}")


def csv_value(value):
    if isinstance(value, (bool, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def main():
    documents = list(load_manifests())
    workloads = [document for document in documents if document["kind"] in WORKLOAD_KINDS]
    accounts = {(namespace_of(document), document["metadata"]["name"]):
                document.get("automountServiceAccountToken")
                for document in documents if document["kind"] == "ServiceAccount"}
    bindings = service_account_bindings(documents)
    originals = [make_row(workload, "manifest", accounts, bindings) for workload in workloads]
    rows = [row for row in originals if len(violation_features(row)) <= 3]
    model_generators = {"portal": portal_variants, "legacy": legacy_variants}
    rows.extend(make_row(variant, "generated", accounts, bindings)
                for workload in workloads if namespace_of(workload) in model_generators
                for variant in model_generators[namespace_of(workload)](workload))
    validate_rows(rows)

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows({key: csv_value(value) for key, value in row.items()} for row in rows)

    sources = Counter(row["source"] for row in rows)
    labels = Counter(row["label"] for row in rows)
    print(f"Строк ДС-5: {len(rows)} (manifest={sources['manifest']}, generated={sources['generated']})")
    print(f"Метки: {VIOLATION}={labels[VIOLATION]}, {CLEAN}={labels[CLEAN]}")
    print(f"Число признаков: {len(FEATURES)}")
    print("Признаки: " + ", ".join(FEATURES))
    print("Проверка label пройдена")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Формирует модельный журнал аудита Kubernetes и паспорт ДС-4."""

import json
import random
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID


OUTPUT = Path(__file__).resolve().parents[1] / "datasets" / "DS4"
SEED = 4
MSK = timezone(timedelta(hours=3))
START = datetime(2026, 11, 23, tzinfo=MSK)
END = START + timedelta(days=14)
SIZE = 5000
NORMAL = "норма"
SUSPICIOUS = "подозрительно"
RBAC = "rbac.authorization.k8s.io"

SERVICES = ("web-frontend", "portal-db")
PODS = {
    "web-frontend-64dfb54cf7-b2qh8": "nginx",
    "web-frontend-64dfb54cf7-k5tm9": "nginx",
    "portal-db-7cf8fc5cdd-n8wt6": "postgres",
}
CLIENTS = {
    "ci-bot": ("192.0.2.10", "ci-runner/v1"),
    "developer": ("192.0.2.21", "kubectl/v1.32.0"),
    "platform-admin": ("192.0.2.30", "kubectl/v1.32.0"),
    "system:serviceaccount:kube-system:deployment-controller": (
        "198.51.100.11", "kube-controller-manager/v1.32.0",
    ),
    "system:serviceaccount:legacy:legacy-batch": (
        "203.0.113.14", "legacy-batch/v1",
    ),
}


def in_work_hours(when):
    return when.weekday() < 5 and 9 <= when.hour < 18


def timestamp(when):
    return when.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def event(rng, when, username, verb, resource, namespace, name="", *,
          api_group="", subresource="", code=200, reason="RBAC: allowed by a model role",
          decision="allow", request_object=None):
    ip, agent = CLIENTS[username]
    groups = ["system:authenticated"]
    if username.startswith("system:serviceaccount:"):
        account_namespace = username.split(":")[2]
        groups.extend(("system:serviceaccounts", f"system:serviceaccounts:{account_namespace}"))

    version = "v1"
    prefix = f"/apis/{api_group}/{version}" if api_group else f"/api/{version}"
    if namespace:
        prefix += f"/namespaces/{namespace}"
    uri = f"{prefix}/{resource}"
    if name and (verb != "create" or subresource):
        uri += f"/{name}"
    object_ref = {
        "resource": resource, "namespace": namespace, "name": name,
        "apiGroup": api_group, "apiVersion": version,
    }
    if subresource:
        uri += f"/{subresource}"
        object_ref["subresource"] = subresource

    received_at = timestamp(when)
    completed_at = timestamp(when + timedelta(milliseconds=rng.randint(2, 95)))
    record = {
        "kind": "Event",
        "apiVersion": "audit.k8s.io/v1",
        "level": "Request" if request_object is not None else "Metadata",
        "auditID": str(UUID(int=rng.getrandbits(128), version=4)),
        "stage": "ResponseComplete",
        "verb": verb,
        "requestURI": uri,
        "user": {"username": username, "groups": groups},
        "sourceIPs": [ip],
        "userAgent": agent,
        "objectRef": object_ref,
        "responseStatus": {"code": code},
        "annotations": {
            "authorization.k8s.io/decision": decision,
            "authorization.k8s.io/reason": reason,
        },
        "requestReceivedTimestamp": received_at,
        "stageTimestamp": completed_at,
        "timestamp": completed_at,
        "label": NORMAL,
    }
    if request_object is not None:
        record["requestObject"] = request_object
    return record


def build_events(rng):
    hours = [START + timedelta(hours=offset) for offset in range((END - START).days * 24)]
    weights = [12 if in_work_hours(hour) else 2 if 9 <= hour.hour < 18 else 1
               for hour in hours]
    off_hours = [hour for hour in hours if not in_work_hours(hour)]
    rows = []

    def request_times(count, *, off_hours_only=False):
        if off_hours_only:
            selected = rng.choices(off_hours, k=count)
        else:
            selected = rng.choices(hours, weights, k=count)
        for hour in selected:
            yield hour + timedelta(seconds=rng.randrange(3600), microseconds=rng.randrange(900000))

    for resource, names, get_count, list_count in (
        ("pods", tuple(PODS), 1100, 950),
        ("services", SERVICES, 650, 750),
    ):
        for when in request_times(get_count):
            rows.append((f"get {resource}", event(
                rng, when, rng.choice(("ci-bot", "developer")), "get",
                resource, "portal", rng.choice(names),
            )))
        for when in request_times(list_count):
            rows.append((f"list {resource}", event(
                rng, when, rng.choice(("ci-bot", "developer")), "list", resource, "portal",
            )))

    for when in request_times(1150):
        namespace, deployment = rng.choice((
            ("portal", "web-frontend"), ("portal", "portal-db"), ("legacy", "legacy-batch"),
        ))
        rows.append(("Обновление статуса Deployment", event(
            rng, when, "system:serviceaccount:kube-system:deployment-controller",
            "update", "deployments", namespace, deployment, api_group="apps", subresource="status",
        )))

    normal_count = len(rows)
    for when in request_times(120, off_hours_only=True):
        pod = rng.choice(tuple(PODS))
        record = event(
            rng, when, "ci-bot", "create", "pods", "portal", pod, subresource="exec",
            code=403, decision="forbid", reason="RBAC: model role does not allow pods/exec",
        )
        record["requestURI"] += f"?container={PODS[pod]}"
        rows.append(("Попытка exec от ci-bot вне рабочего окна", record))

    for number, when in enumerate(request_times(110), 1):
        name = f"legacy-batch-ds4-{number:03d}"
        body = {
            "metadata": {"name": name},
            "spec": {"containers": [{"name": "batch", "securityContext": {"privileged": True}}]},
        }
        rows.append(("Создание привилегированного пода в legacy", event(
            rng, when, "system:serviceaccount:kube-system:deployment-controller",
            "create", "pods", "legacy", name, code=201, request_object=body,
        )))

    for number, when in enumerate(request_times(70), 1):
        name = f"ds4-admin-binding-{number:03d}"
        body = {
            "metadata": {"name": name},
            "roleRef": {"apiGroup": RBAC, "kind": "ClusterRole", "name": "cluster-admin"},
            "subjects": [{"apiGroup": RBAC, "kind": "User", "name": f"ds4-new-user-{number:03d}"}],
        }
        rows.append(("Привязка cluster-admin к новому субъекту", event(
            rng, when, "platform-admin", "create", "clusterrolebindings", "", name,
            api_group=RBAC, code=201, request_object=body,
        )))

    for when in request_times(100):
        rows.append(("Попытка чтения Secret в portal от legacy-batch", event(
            rng, when, "system:serviceaccount:legacy:legacy-batch",
            "get", "secrets", "portal", "portal-db-credentials", code=403, decision="forbid",
            reason="RBAC: role view does not grant access to secrets",
        )))

    for _, record in rows[normal_count:]:
        record["label"] = SUSPICIOUS
    rows.sort(key=lambda row: row[1]["timestamp"])
    return rows


def passport(rows, labels):
    table = Counter((record["label"], category, record["responseStatus"]["code"])
                    for category, record in rows)
    table_rows = "\n".join(
        f"| {label} | {category} | {code} | {count} |"
        for (label, category, code), count in sorted(table.items())
    )
    dates = Counter()
    business_count = 0
    for _, record in rows:
        when = datetime.fromisoformat(record["timestamp"].replace("Z", "+00:00")).astimezone(MSK)
        dates[when.date()] += 1
        business_count += in_work_hours(when)
    suspicious_share = f"{labels[SUSPICIOUS] / len(rows):.2%}".replace(".", ",")
    business_share = f"{business_count / len(rows):.1%}".replace(".", ",")
    start = START.strftime("%d.%m.%Y")
    last_day = (END - timedelta(days=1)).strftime("%d.%m.%Y")
    return f"""# Паспорт ДС-4 «Журнал аудита API-сервера»

**Объект.** Модельный аудит запросов к API-серверу стенда Kubernetes.
В пространство имён `portal` входят рабочие нагрузки и сервисы `web-frontend`
и `portal-db`. В пространстве имён `legacy` работает `legacy-batch`.
В выборку также входят операции с `ClusterRoleBinding` уровня кластера.
Объекты стенда заданы по [манифестам](../../scripts/stand/).

**Период.** С {start} по {last_day} включительно, 14 суток по московскому времени.
Рабочее окно задано с 09:00 включительно до 18:00 по будням. На него приходится
{business_count} событий ({business_share}). Суточное число событий составляет от
{min(dates.values())} до {max(dates.values())}. В журнале время хранится в UTC.

**Правило отбора.** Для каждого типа заранее задано число событий. Часы
выбираются с весами 12 для рабочего окна, 2 для дневных часов выходных
и 1 для остальных часов. Все запросы `exec` размещены вне рабочего окна.
Каждая строка представляет один запрос на стадии `ResponseComplete`.
Строки отсортированы по `stageTimestamp`. Поле `timestamp` повторяет это значение.
Для операций `list` ссылка `objectRef` описывает коллекцию из URI с пустым именем.

**Учёт исходов.** Код `200` обозначает успешное чтение коллекции или объекта
либо обновление статуса. Код `201` фиксирует модельное создание объекта.
Код `403` обозначает отказ RBAC. Отказы входят в общий объём выборки.
Типовая роль `view` не разрешает `legacy-batch` читать Secret в `portal`.
[Документация Kubernetes по ролям RBAC](https://kubernetes.io/docs/reference/access-authn-authz/rbac/)

**Разметка.** Метка `подозрительно` присваивается по четырём заданным
шаблонам независимо от кода ответа. Остальные строки имеют метку `норма`.
В выборке {len(rows)} событий, включая {labels[NORMAL]} нормальных и
{labels[SUSPICIOUS]} подозрительных ({suspicious_share}).

| Метка | Тип события | Код ответа | Число |
| --- | --- | ---: | ---: |
{table_rows}

**Модельность.** События сгенерированы для анализа журнала. Имена подов,
IP-адреса, клиенты, распределение по времени и исходы заданы в модели.
Содержимое Secret и команды `exec` в журнале отсутствуют. Для двух типов
создания в `requestObject` включены только поля, описывающие шаблон.
Поля `timestamp` и `label` добавлены для анализа.
[Схема событий аудита Kubernetes](https://kubernetes.io/docs/reference/config-api/apiserver-audit.v1/)

**Воспроизведение.** Запустить [gen-ds4-audit.py](../../scripts/gen-ds4-audit.py)
с Python 3. Генератор использует фиксированное начальное значение {SEED}.
Журнал [audit-log.jsonl](audit-log.jsonl) и паспорт записываются в UTF-8.
"""


def main():
    rows = build_events(random.Random(SEED))
    labels = Counter(record["label"] for _, record in rows)
    suspicious_types = {category for category, record in rows if record["label"] == SUSPICIOUS}
    if (len(rows) != SIZE or set(labels) != {NORMAL, SUSPICIOUS}
            or not 0.05 <= labels[SUSPICIOUS] / SIZE <= 0.10 or len(suspicious_types) < 4):
        raise ValueError("Выборка не соответствует требованиям ДС-4")

    OUTPUT.mkdir(parents=True, exist_ok=True)
    with (OUTPUT / "audit-log.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
        for _, record in rows:
            stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    with (OUTPUT / "PASSPORT.md").open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(passport(rows, labels))

    print(f"Число событий = {len(rows)}")
    print(f"Доля подозрительных = {labels[SUSPICIOUS] / len(rows):.2%}")
    print(f"Число типов подозрительных шаблонов = {len(suspicious_types)}")


if __name__ == "__main__":
    main()

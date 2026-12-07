# Бриф: ДС-4 «Журнал аудита API-сервера»

Инженерная задача, не текст главы.

## Что сделать
1. Напиши скрипт `materials/ВКР-Полыга/scripts/gen-ds4-audit.py` (Python 3,
   стандартная библиотека), генерирующий модельный журнал аудита Kubernetes
   (формат audit.k8s.io/v1, kind Event) для стенд-объекта из
   `materials/ВКР-Полыга/scripts/stand/` (прочитай манифесты: namespace portal
   с web-frontend и portal-db, namespace legacy с legacy-batch).
2. Объём: 5000 событий в `materials/ВКР-Полыга/datasets/DS4/audit-log.jsonl`
   (JSON Lines, одно событие — строка). Поля события: kind, apiVersion,
   level, stage, verb, requestURI, user (username, groups), sourceIPs,
   userAgent, objectRef (resource, namespace, name, apiGroup), responseStatus
   (code), annotations (authorization.k8s.io/decision, reason), timestamp.
3. Модель поведения: 90–95 % событий — нормальная работа (get/list на pods,
   services в portal от пользователей ci-bot и developer; controller activity
   от system:serviceaccount:kube-system). 5–10 % — подозрительные шаблоны,
   минимум 4 типа:
   - exec в контейнеры подов portal от учётки ci-bot вне рабочего окна;
   - создание привилегированных подов в namespace legacy;
   - привязка ClusterRole cluster-admin новым субъектом;
   - доступ к secrets в namespace portal от учётки legacy-batch.
   Для каждой строки добавь поле label: "норма" | "подозрительно".
4. Временной диапазон: 14 суток, метки времени корректные, распределение
   событий по суткам неравномерное (больше в рабочие часы).
5. Статистику сохрани в `datasets/DS4/PASSPORT.md` (паспорт выборки: объект,
   период, правило отбора, учёт исходов, разметка, модельность) + краткую
   разбивку по типам событий и долю подозрительных.
6. Запусти скрипт, проверь: валидный JSON каждой строки, 5000 строк, доля
   подозрительных в заданном диапазоне.

## Ограничения
- Не менять файлы вне указанных путей.
- stdout: число событий, доля подозрительных, число типов подозрительных шаблонов.

# Бриф: ДС-5 «Признаки манифестов рабочих нагрузок» + ДС-6 «Формат риск-ландшафта»

Инженерная задача, не текст главы.

## ДС-5
1. Прочитай манифесты `materials/ВКР-Полыга/scripts/stand/` (portal — чистые,
   legacy — с нарушениями).
2. Напиши скрипт `materials/ВКР-Полыга/scripts/gen-ds5-features.py`:
   - выделяет из YAML-манифестов 18–22 признака на рабочую нагрузку:
     privileged, run_as_root, allow_privilege_escalation, read_only_rootfs,
     host_pid, host_network, host_ipc, host_path_volumes, docker_sock,
     capabilities_add (список), automount_token, service_account,
     has_rbac_binding, resources_limits_cpu/memory, image_tag_latest,
     image_registry, namespace, env_secrets (bool) и др.;
   - формирует `materials/ВКР-Полыга/datasets/DS5/manifest-features.csv`
     (workload_id, namespace, workload, 18–22 признака, label: нарушение/нет);
   - добавляет модельные «чистые» нагрузки, чтобы выборка была 20–30 строк
     (генерация вариаций манифестов portal: снятие/добавление отдельных
     мер; пометить в CSV source: manifest|generated);
3. `datasets/DS5/PASSPORT.md` — паспорт: объект, правило отбора, признаки,
   разметка (label по правилам CIS PSS, например privileged=true → нарушение),
   модельность генерации вариаций.
4. Запусти, проверь согласованность label с признаками (нарушение при
   privileged=true и т.п. — проверка в скрипте).

## ДС-6
Создай `materials/ВКР-Полыга/datasets/DS6/risk-landscape-template.csv` —
шаблон риск-ландшафта главы 3. Столбцы: node_id, component, scenario_id,
p_scenario, u_c, u_i, u_a, damage_u, mitig_p, mitig_u, risk_primary,
measures, risk_residual, status (не заполнено — шаблон, 0 строк данных,
только заголовок). Значения заполняются в главе 3.

## Ограничения
- Не менять файлы вне указанных путей. PyYAML может отсутствовать — если его
  нет, парси манифесты регулярными выражениями/простым разбором (манифесты
  простые), pip не использовать.
- stdout: число строк DS5, число признаков, список признаков, подтверждение
  проверки label.

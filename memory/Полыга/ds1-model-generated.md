# ДС-1 «Инвентаризация кластера» сгенерирован по модели (07.12.2026)

## Контекст
Попытка поднять реальный minikube (virtualbox) провалилась: Hyper-V занимает VT-X,
control-plane не поднялся. Пользователь решил не тратить время (до 14.12 осталось
~5 дней) — по CONFIG.md раздел 8 разрешён fallback: «реальный minikube/kind, если
поднимем, иначе скрипт по модели кластера». Модельность данных фиксируем честно.

## Что сделано
- Структура главы 2 утверждена пользователем: 2.1 Описание стенд-объекта и инвентаризация;
  2.2 Построение дерева угроз и индуцированных рисков; 2.3 Формирование базы соответствий
  (заголовок с запятыми, без цепочки тире); 2.4 Сбор и обработка исходных данных
  (ДС-3, ДС-4 + кратко ДС-5); 2.5 Построение графа сценариев (+ ДС-6 как формат-задел).
- Манифесты стенда: `materials/ВКР-Полыга/scripts/stand/` — namespace portal
  (web-frontend nginx ×2, portal-db postgres + PVC + secret) и namespace legacy
  с «грязной» нагрузкой legacy-batch (privileged, hostPID/hostNetwork, hostPath / и
  docker.sock, capabilities SYS_ADMIN/NET_ADMIN/DAC_READ_SEARCH, RoleBinding на view).
- Генератор: `scripts/gen-ds1-model.py` → `datasets/DS1/`: JSON-выгрузки в формате
  kubectl -o json (nodes, pods, deployments, services, serviceaccounts, rolebindings,
  clusterrolebindings, clusterroles, version) + kube-bench.txt в формате
  aquasecurity/kube-bench (17 PASS / 8 FAIL / 13 WARN / 1 INFO; FAIL сосредоточены
  в 4.2 kubelet anonymous-auth/authorization-mode и 5.2 Pod Security Standards —
  соответствуют нарушениям legacy-batch) + inventory-summary.csv.
- kube-bench: реальный job.yaml остался в scripts/collect-ds1.sh — если стенд
  когда-нибудь поднимется, соберём честные данные тем же составом.

## Следующие блоки
- ДС-2: выгрузка реальных CVE через NVD API (kube-apiserver, etcd, containerd, runc,
  ingress-nginx) — CSV: CVE, CWE, CVSS 4.0, EPSS → подраздел 2.3.
- ДС-3: частоты F (Mitig_p, Mitig_U, F_Ц/F_Д/F_К) — таблицы 7 и 8 методики консультантов.
- ДС-4: журнал аудита N тысяч событий с разметкой «норма/подозрительно».
- ДС-5: признаки манифестов (грязная/чистая части), ДС-6: формат риск-ландшафта.

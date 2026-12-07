#!/usr/bin/env python3
"""Формирует модельную выборку ДС-3 «Частоты F»."""

import csv
from pathlib import Path


OUTPUT = Path(__file__).resolve().parents[1] / "datasets" / "DS3" / "frequencies-f.csv"
FIELDS = ("id", "component", "measure_class", "measure", "freq_p", "freq_u",
          "f_c", "f_d", "f_k")

# В каждой строке заданы класс, мера, F меры, контрольный Mitig и F_Ц, F_Д, F_К.
# Частоты и контрольные коэффициенты записаны в целых сотых долях единицы.
MEASURES = {
    "kube-apiserver": (
        ("Mjp", "Отключение анонимного доступа к Kubernetes API",
         78, 22, 38, 17, 45),
        ("Mjp", "Сетевое ограничение доступа к Kubernetes API",
         64, 36, 36, 29, 35),
        ("MjU", "Ограничение прав сервисных аккаунтов пределами пространства имён",
         57, 43, 42, 16, 42),
        ("MjU", "Отзыв скомпрометированных учётных данных по журналу аудита",
         46, 54, 35, 18, 47),
    ),
    "etcd": (
        ("Mjp", "Взаимная TLS-аутентификация клиентов etcd",
         83, 17, 39, 19, 42),
        ("Mjp", "Ограничение сетевого доступа к клиентскому порту etcd",
         71, 29, 33, 25, 42),
        ("MjU", "Восстановление данных из проверенных снимков etcd",
         68, 32, 46, 44, 10),
        ("MjU", "Размещение участников etcd в разных зонах отказа",
         56, 44, 22, 69, 9),
    ),
    "containerd": (
        ("Mjp", "Ограничение прав доступа к сокету containerd",
         76, 24, 43, 22, 35),
        ("Mjp", "Проверка подписей образов до допуска к запуску",
         63, 37, 51, 18, 31),
        ("MjU", "Размещение рабочих нагрузок разных классов доверия на отдельных узлах",
         59, 41, 37, 25, 38),
        ("MjU", "Ограничение ресурсов CPU и памяти контейнеров",
         52, 48, 15, 75, 10),
    ),
    "runc": (
        ("Mjp", "Обновление runc до версии с исправлением уязвимости",
         88, 12, 46, 21, 33),
        ("Mjp", "Проверка допустимости параметров запуска OCI",
         61, 39, 45, 23, 32),
        ("MjU", "Изоляция контейнеров в пространствах имён пользователей",
         67, 33, 48, 17, 35),
        ("MjU", "Ограничение доступа контейнеров к файлам узла профилем AppArmor",
         54, 46, 39, 15, 46),
    ),
    "ingress-nginx": (
        ("Mjp", "Запрет аннотаций со вставками конфигурации NGINX",
         81, 19, 47, 21, 32),
        ("Mjp", "Сетевое ограничение доступа к вебхуку допуска ingress-nginx",
         73, 27, 38, 20, 42),
        ("MjU", "Ограничение доступа сервисного аккаунта контроллера к секретам",
         65, 35, 26, 13, 61),
        ("MjU", "Восстановление конфигурации Ingress из версионируемых манифестов",
         49, 51, 44, 49, 7),
    ),
}


def build_rows():
    rows = []
    for component, measures in MEASURES.items():
        for measure_class, measure, freq, mitig, f_c, f_d, f_k in measures:
            row_id = f"DS3-{len(rows) + 1:02d}"
            # Для канала вне класса меры F = 0 и Mitig = 1.
            channels = {"Mjp": (0, 100), "MjU": (0, 100)}
            if measure_class not in channels:
                raise ValueError(f"{row_id}: недопустимый класс меры {measure_class}")
            channels[measure_class] = (freq, mitig)
            for channel, (channel_freq, coefficient) in channels.items():
                if not all(0 <= value <= 100 for value in (channel_freq, coefficient)):
                    raise ValueError(f"{row_id}: {channel}, F или Mitig вне [0, 1]")
                if abs(coefficient - (100 - channel_freq)) > 1:
                    raise ValueError(f"{row_id}: {channel}, нарушено Mitig = 1 − F")

            outcomes = (f_c, f_d, f_k)
            if not all(0 <= value <= 100 for value in outcomes) or sum(outcomes) != 100:
                raise ValueError(f"{row_id}: частоты Ц/Д/К должны лежать в [0, 1] и давать сумму 1")

            values = (channels["Mjp"][1], channels["MjU"][1], *outcomes)
            rows.append((row_id, component, measure_class, measure, *values))
    return rows


def main():
    rows = build_rows()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(FIELDS)
        for row in rows:
            writer.writerow((*row[:4], *(f"{value / 100:.2f}" for value in row[4:])))

    values = [value for row in rows for value in row[4:]]
    print(f"Data rows = {len(rows)}")
    print(f"CSV value range = {min(values) / 100:.2f} to {max(values) / 100:.2f}")
    print("Verified Mitig = 1 - F for both coefficients in every row (tolerance 0.01)")


if __name__ == "__main__":
    main()

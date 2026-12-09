param(
    [string]$SourceRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$OutputRoot = $SourceRoot
)

$ErrorActionPreference = 'Stop'
$source = Join-Path $SourceRoot 'datasets/DS2'
$output = Join-Path $OutputRoot 'datasets/DS2'
$utf8 = [Text.UTF8Encoding]::new($false)

$types = @{}
foreach ($group in (Import-Csv -Encoding UTF8 (Join-Path $source 'scenarii-zvenya.csv') | Group-Object -Property ребро)) {
    $values = @($group.Group.тип | Sort-Object -Unique)
    if ($values.Count -ne 1) { throw "Несогласованные типы для $($group.Name)" }
    $types[$group.Name] = $values[0]
}

$missing = @()
$edges = Import-Csv -Encoding UTF8 (Join-Path $source 'graph-edges.csv')
foreach ($edge in $edges) {
    $value = $types[$edge.edge_id]
    if ($null -eq $value) {
        $missing += $edge.edge_id
    } elseif ($value -eq 'следствие') {
        # В трёхзначной схеме следствия E08 и E09 учитываются после выполнения условий.
        $value = 'условие'
    } elseif ($value -notin @('действие', 'зависимость', 'условие')) {
        throw "Неизвестный тип ребра $($edge.edge_id): $value"
    }
    $edge | Add-Member -NotePropertyName edge_type -NotePropertyValue $value -Force
}

$applicability = @{
    'CVE-2018-1002105' = 'неприменимо – версия Kubernetes вне затронутых ветвей'
    'CVE-2019-11247' = 'неприменимо – версия Kubernetes вне затронутых ветвей'
    'CVE-2023-1260' = 'неприменимо – SCC отсутствует'
    'CVE-2021-28235' = 'неизвестно – версия и доступность диагностического интерфейса etcd не установлены'
    'CVE-2026-33413' = 'неизвестно – версия и режим доступа к etcd не установлены'
    'CVE-2026-73500' = 'неизвестно – версия и достижимость TLS-интерфейса etcd не установлены'
    'CVE-2026-53488' = 'условно – containerd 2.1.4 входит в затронутую ветвь, предпосылки не проверены'
    'CVE-2021-43816' = 'неприменимо – версия containerd вне затронутой ветви'
    'CVE-2026-53489' = 'условно – containerd 2.1.4 входит в затронутую ветвь, восстановление из контрольной точки не показано'
    'CVE-2024-21626' = 'неизвестно – версия runc не установлена'
    'CVE-2021-30465' = 'неизвестно – версия runc не установлена'
    'CVE-2025-52565' = 'неизвестно – версия runc не установлена'
    'CVE-2025-1974' = 'неприменимо – ingress-nginx вне стенда'
    'CVE-2026-4342' = 'неприменимо – ingress-nginx вне стенда'
    'CVE-2021-25742' = 'неприменимо – ingress-nginx вне стенда'
}
$registry = Import-Csv -Encoding UTF8 -Delimiter ';' (Join-Path $source 'base-sootvetstviy.csv')
foreach ($record in $registry) {
    $id = ($record.CVE -split ',', 2)[0]
    if (!$applicability.ContainsKey($id)) { throw "Нет оценки применимости для $id" }
    $record | Add-Member -NotePropertyName 'Применимость к стенду' -NotePropertyValue $applicability[$id] -Force
}

[IO.Directory]::CreateDirectory($output) | Out-Null
[IO.File]::WriteAllLines((Join-Path $output 'graph-edges.csv'), [string[]]($edges | ConvertTo-Csv -NoTypeInformation), $utf8)
[IO.File]::WriteAllLines((Join-Path $output 'base-sootvetstviy.csv'), [string[]]($registry | ConvertTo-Csv -Delimiter ';' -NoTypeInformation), $utf8)
if ($missing.Count) { Write-Output ("Рёбра без записи в scenarii-zvenya.csv: " + ($missing -join ', ')) }
else { Write-Output 'Все рёбра найдены в scenarii-zvenya.csv.' }

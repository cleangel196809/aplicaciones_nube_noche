#requires -Version 7.2
[CmdletBinding()]
param(
    [switch] $ProbarRecuperacion,
    [switch] $ProbarBase,
    [switch] $ProbarRollout,
    [string] $EvidenceDirectory = (Join-Path (Split-Path -Parent $PSScriptRoot) 'evidencias/p3')
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$context = 'kind-andino'
$namespace = 'mercadoandino'
$selector = 'app=ms-catalogo'
$repo = Split-Path -Parent $PSScriptRoot
New-Item -ItemType Directory -Path $EvidenceDirectory -Force | Out-Null

function Invoke-Kube {
    & kubectl --context $context --namespace $namespace @args
    if ($LASTEXITCODE -ne 0) {
        throw "kubectl terminó con código $LASTEXITCODE."
    }
}

function Get-CatalogPods {
    (Invoke-Kube get pods -l $selector -o json | ConvertFrom-Json).items |
        Where-Object { -not $_.metadata.deletionTimestamp }
}

function Get-PodRestarts {
    param([object[]] $Pods)
    $counts = @{}
    foreach ($pod in $Pods) {
        $counts[$pod.metadata.uid] = $pod.status.containerStatuses[0].restartCount
    }
    return $counts
}

function Wait-Catalog {
    Invoke-Kube rollout status deployment/ms-catalogo --timeout=240s
}

function Get-CatalogImage {
    $deployment = Invoke-Kube get deployment ms-catalogo -o json | ConvertFrom-Json
    return ($deployment.spec.template.spec.containers | Where-Object name -eq api).image
}

function Start-ReadTraffic {
    $sampler = @'
import datetime as dt
import http.client
import json
import pathlib
import time

end = time.monotonic() + 300
while time.monotonic() < end and not pathlib.Path("/tmp/p3-stop").exists():
    start = time.perf_counter()
    status, replica, error = None, None, None
    conn = http.client.HTTPConnection("ms-catalogo", timeout=4)
    try:
        conn.request("GET", "/api/v1/productos", headers={"Connection": "close"})
        response = conn.getresponse()
        response.read()
        status = response.status
        replica = response.getheader("X-Replica")
    except (OSError, http.client.HTTPException) as exc:
        error = type(exc).__name__
    finally:
        conn.close()
    print(json.dumps({
        "utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "estado": status,
        "latencia_ms": round((time.perf_counter() - start) * 1000, 3),
        "replica": replica,
        "error": error,
    }), flush=True)
    time.sleep(0.2)
'@
    $name = 'p3-lecturas-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
    $job = @{
        apiVersion = 'batch/v1'
        kind = 'Job'
        metadata = @{ name = $name; namespace = $namespace }
        spec = @{
            backoffLimit = 0
            activeDeadlineSeconds = 330
            ttlSecondsAfterFinished = 600
            template = @{
                spec = @{
                    restartPolicy = 'Never'
                    automountServiceAccountToken = $false
                    securityContext = @{ runAsNonRoot = $true; runAsUser = 10001; runAsGroup = 10001 }
                    containers = @(@{
                        name = 'sampler'
                        image = Get-CatalogImage
                        imagePullPolicy = 'IfNotPresent'
                        command = @('python', '-u', '-c', $sampler)
                        resources = @{
                            requests = @{ cpu = '25m'; memory = '32Mi' }
                            limits = @{ cpu = '250m'; memory = '64Mi' }
                        }
                    })
                }
            }
        }
    }
    $job | ConvertTo-Json -Depth 12 -Compress |
        kubectl --context $context --namespace $namespace create -f - | Out-Host
    if ($LASTEXITCODE -ne 0) {
        throw 'No arrancó la carga de lecturas.'
    }
    Invoke-Kube wait --for=create --for=condition=Ready pod -l "batch.kubernetes.io/job-name=$name" --timeout=60s | Out-Host
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        if (Invoke-Kube logs "job/$name" --tail=1) {
            return $name
        }
        Start-Sleep -Milliseconds 250
    }
    throw 'El muestreador inició, pero todavía no emitió lecturas.'
}

function Stop-ReadTraffic {
    param([string] $Name, [string] $Scenario)
    Invoke-Kube exec "job/$Name" '--' python -c 'from pathlib import Path; Path("/tmp/p3-stop").touch()'
    Invoke-Kube wait --for=condition=Complete "job/$Name" --timeout=60s
    $rows = @(Invoke-Kube logs "job/$Name" | ForEach-Object { $_ | ConvertFrom-Json })
    if ($rows.Count -eq 0) {
        throw 'El muestreador terminó sin peticiones.'
    }
    $rows | ConvertTo-Json -Depth 5 -AsArray | Set-Content -LiteralPath (Join-Path $EvidenceDirectory "$Scenario-peticiones.json") -Encoding utf8
    $failures = @($rows | Where-Object { $_.estado -ne 200 })
    $ordered = @($rows.latencia_ms | Sort-Object)
    $summary = [ordered]@{
        peticiones = $rows.Count
        fallos = $failures.Count
        p95_ms = $ordered[[math]::Ceiling($rows.Count * 0.95) - 1]
        replicas_observadas = @($rows.replica | Where-Object { $_ } | Sort-Object -Unique)
    }
    $summary | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $EvidenceDirectory "$Scenario-resumen.json") -Encoding utf8
    if ($failures.Count -ne 0) {
        throw "$Scenario registró $($failures.Count) lecturas sin respuesta 200."
    }
}

Wait-Catalog
$pods = @(Get-CatalogPods)
if ($pods.Count -ne 3) {
    throw 'La prueba debe comenzar con las tres réplicas de catálogo.'
}
Invoke-Kube get nodes | Tee-Object -FilePath (Join-Path $EvidenceDirectory 'nodos.txt')
Invoke-Kube get 'deploy,pods,svc,endpointslice,pvc' -o wide |
    Tee-Object -FilePath (Join-Path $EvidenceDirectory 'kubectl.txt')

$checks = @'
from http.client import HTTPConnection
import json
import sys
import time
import uuid

def request(path, method="GET"):
    connection = HTTPConnection("ms-catalogo", timeout=4)
    try:
        connection.request(method, path, headers={"Connection": "close"})
        response = connection.getresponse()
        headers = {name.lower(): value for name, value in response.getheaders()}
        return response.status, headers, response.read()
    finally:
        connection.close()

expected = set(sys.argv[1:])
replicas = set()
for _ in range(45):
    status, headers, body = request("/api/v1/productos")
    assert status == 200, status
    products = json.loads(body)
    assert isinstance(products, list) and int(headers["x-total-count"]) >= len(products), headers
    replicas.add(headers.get("x-replica"))
    if replicas == expected:
        break
    time.sleep(0.1)
assert replicas == expected, replicas
for path in ("/health/live", "/health/ready"):
    assert request(path)[0] == 200, path
assert b"catalogo_consulta_duracion_segundos_count" in request("/metrics")[2]
status, headers, _ = request(f"/api/v1/productos/P3-{uuid.uuid4().hex}", "DELETE")
assert status == 401 and headers.get("www-authenticate") == "Bearer", status
print(json.dumps({"replicas": sorted(replicas), "lectura": 200, "escritura_sin_token": status}))
'@
$podNames = @($pods.metadata.name)
Invoke-Kube exec $podNames[0] -c api '--' python -c $checks @podNames |
    Tee-Object -FilePath (Join-Path $EvidenceDirectory 'smoke-a01.json')
Invoke-Kube logs -l $selector -c api --tail=20 --prefix |
    Set-Content -LiteralPath (Join-Path $EvidenceDirectory 'catalogo-registros.txt') -Encoding utf8

if ($ProbarRecuperacion) {
    $target = $podNames[0]
    $probe = Start-ReadTraffic
    $timer = [Diagnostics.Stopwatch]::StartNew()
    try {
        Invoke-Kube delete pod $target --wait=false
        Invoke-Kube wait --for=delete "pod/$target" --timeout=120s
        Invoke-Kube wait --for=condition=Ready pod -l $selector --timeout=120s
        Wait-Catalog
        $replaced = @((Get-CatalogPods).metadata.name)
        if ($replaced.Count -ne 3 -or $target -in $replaced) {
            throw 'La réplica reemplazada no quedó lista.'
        }
        [ordered]@{
            eliminado = $target
            despues = $replaced
            segundos = [Math]::Round($timer.Elapsed.TotalSeconds, 2)
        } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $EvidenceDirectory 'pod-reemplazo.json') -Encoding utf8
    } finally {
        Stop-ReadTraffic -Name $probe -Scenario 'pod-reemplazo'
    }
}

if ($ProbarBase) {
    $before = Get-PodRestarts @(Get-CatalogPods)
    $db = Invoke-Kube get deployment catalogo-db -o json | ConvertFrom-Json
    if ($db.spec.replicas -ne 1) {
        throw 'La prueba de base requiere una réplica de PostgreSQL activa.'
    }

    try {
        Invoke-Kube scale deployment/catalogo-db --replicas=0
        Invoke-Kube wait --for=condition=Ready=false pod -l $selector --timeout=90s
        Start-Sleep -Seconds 32
        $dbChecks = @'
import http.client
import json

results = {}
for path in ("/health/live", "/health/ready"):
    connection = http.client.HTTPConnection("127.0.0.1", 8001, timeout=5)
    try:
        connection.request("GET", path)
        results[path] = connection.getresponse().status
    finally:
        connection.close()
assert results == {"/health/live": 200, "/health/ready": 503}, results
print(json.dumps(results))
'@
        $during = @(Get-CatalogPods)
        $restarts = Get-PodRestarts $during
        if ($restarts.Count -ne $before.Count) {
            throw 'Cambió la cantidad de réplicas durante la caída de PostgreSQL.'
        }
        foreach ($uid in $before.Keys) {
            if (-not $restarts.ContainsKey($uid) -or $restarts[$uid] -ne $before[$uid]) {
                throw 'Una réplica se reemplazó o reinició durante la caída de PostgreSQL.'
            }
        }
        $results = foreach ($pod in $during) {
            $status = Invoke-Kube exec $pod.metadata.name -c api '--' python -c $dbChecks | ConvertFrom-Json
            [ordered]@{
                pod = $pod.metadata.name
                sondas = $status
                reinicios = $restarts[$pod.metadata.uid]
            }
        }
        $results | ConvertTo-Json -Depth 6 -AsArray |
            Set-Content -LiteralPath (Join-Path $EvidenceDirectory 'base-no-disponible.json') -Encoding utf8
    } finally {
        Invoke-Kube scale deployment/catalogo-db --replicas=1
        Invoke-Kube rollout status deployment/catalogo-db --timeout=240s
        Invoke-Kube wait --for=condition=Ready pod -l $selector --timeout=120s
    }
}

if ($ProbarRollout) {
    $base = Get-CatalogImage
    $candidate = 'mercadoandino/ms-catalogo:1.0.1'
    if ($base -eq $candidate) {
        throw 'Despliega una versión base distinta a 1.0.1 antes de probar el rollout.'
    }
    docker build --label org.opencontainers.image.version=1.0.1 --tag $candidate (Join-Path $repo 'servicios/ms-catalogo')
    if ($LASTEXITCODE -ne 0) {
        throw 'No se pudo construir la revisión 1.0.1.'
    }
    kind load docker-image $candidate --name andino
    if ($LASTEXITCODE -ne 0) {
        throw 'No se pudo cargar la revisión 1.0.1 en kind.'
    }
    $probe = Start-ReadTraffic
    try {
        Invoke-Kube set image deployment/ms-catalogo "api=$candidate"
        Wait-Catalog | Tee-Object -FilePath (Join-Path $EvidenceDirectory 'rollout-status.txt')
        if ((Get-CatalogImage) -ne $candidate) {
            throw 'La revisión 1.0.1 no quedó desplegada.'
        }
    } finally {
        try {
            if ((Get-CatalogImage) -eq $candidate) {
                Invoke-Kube rollout undo deployment/ms-catalogo |
                    Tee-Object -FilePath (Join-Path $EvidenceDirectory 'rollout-undo.txt')
                Wait-Catalog | Tee-Object -FilePath (Join-Path $EvidenceDirectory 'rollout-undo.txt') -Append
            }
        } finally {
            Stop-ReadTraffic -Name $probe -Scenario 'rollout'
        }
    }
    if ((Get-CatalogImage) -ne $base) {
        throw "La reversión no regresó a $base."
    }
}

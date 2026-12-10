#requires -Version 7.2
[CmdletBinding()]
param(
    [ValidateSet('Image', 'Cluster', 'Deploy', 'All')]
    [string] $Action = 'All',
    [ValidatePattern('^[a-z0-9][a-z0-9./:_-]*:[A-Za-z0-9_][A-Za-z0-9_.-]*$')]
    [string] $Image = 'mercadoandino/ms-catalogo:1.0.0'
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$cluster = 'andino'
$context = 'kind-andino'
$namespace = 'mercadoandino'
$repo = Split-Path -Parent $PSScriptRoot
$manifests = Join-Path $repo 'k8s'

function Invoke-Checked {
    param([string] $Program, [string[]] $Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Program terminó con código $LASTEXITCODE."
    }
}

function Invoke-Kube {
    Invoke-Checked kubectl (@('--context', $context, '--namespace', $namespace) + $args)
}

if ($Image -match ':latest$') {
    throw 'Indica una etiqueta de versión o de commit para la imagen.'
}

if ($Action -in @('Image', 'All')) {
    Get-Command docker -ErrorAction Stop | Out-Null
    $service = Join-Path $repo 'servicios/ms-catalogo'
    Invoke-Checked docker @('build', '--tag', $Image, $service)
    Invoke-Checked docker @('image', 'inspect', '--format', '{{.Id}} {{.Size}} bytes', $Image)
}

if ($Action -in @('Cluster', 'Deploy', 'All')) {
    Get-Command kind, kubectl -ErrorAction Stop | Out-Null
    $kindVersion = Invoke-Checked kind @('version')
    if ($kindVersion -notmatch 'kind v(\d+\.\d+\.\d+)' -or [version]$Matches[1] -lt [version]'0.32.0') {
        throw 'Se requiere kind v0.32.0 o posterior para Kubernetes 1.36.'
    }
}

if ($Action -in @('Cluster', 'All')) {
    $clusters = Invoke-Checked kind @('get', 'clusters')
    if ($clusters -notcontains $cluster) {
        $previousContext = kubectl config current-context 2>$null
        try {
            Invoke-Checked kind @('create', 'cluster', '--name', $cluster, '--config', (Join-Path $manifests 'kind.yaml'), '--wait', '180s')
        } finally {
            if ($previousContext -and $previousContext -ne $context) {
                Invoke-Checked kubectl @('config', 'use-context', $previousContext)
            }
        }
    }
    Invoke-Kube get nodes
}

if ($Action -in @('Deploy', 'All')) {
    Get-Command docker -ErrorAction Stop | Out-Null
    if ((Invoke-Checked kind @('get', 'clusters')) -notcontains $cluster) {
        throw 'Crea el clúster de laboratorio con -Action Cluster.'
    }
    $serverVersion = (Invoke-Kube version -o json | ConvertFrom-Json).serverVersion.gitVersion
    if ($serverVersion -notmatch '^v1\.36\.') {
        throw "El clúster andino usa $serverVersion. Se requiere Kubernetes 1.36."
    }

    $imageId = Invoke-Checked docker @('image', 'inspect', '--format', '{{.Id}}', $Image)
    Invoke-Checked kind @('load', 'docker-image', $Image, '--name', $cluster)
    Invoke-Kube apply -f (Join-Path $manifests 'namespace.yaml')
    $secretoExistente = Invoke-Kube get secret ms-catalogo-secret --ignore-not-found -o name
    if (-not $secretoExistente) {
        $password = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24))
        $manifest = @{
            apiVersion = 'v1'
            kind = 'Secret'
            metadata = @{ name = 'ms-catalogo-secret'; namespace = $namespace }
            type = 'Opaque'
            stringData = @{
                POSTGRES_PASSWORD = $password
                CATALOGO_URL_BD = "postgresql+psycopg://catalogo:${password}@catalogo-db:5432/catalogo"
            }
        }
        $manifest | ConvertTo-Json -Depth 5 -Compress | kubectl --context $context --namespace $namespace create -f -
        if ($LASTEXITCODE -ne 0) {
            throw 'No se pudo crear el Secret de PostgreSQL.'
        }
    }
    Invoke-Kube apply -f (Join-Path $manifests 'postgres.yaml')
    Invoke-Kube rollout status deployment/catalogo-db --timeout=240s
    Invoke-Kube apply -f (Join-Path $manifests 'configmap.yaml') -f (Join-Path $manifests 'service.yaml')

    $deployment = Get-Content -LiteralPath (Join-Path $manifests 'deployment.yaml') -Raw
    $deployment = $deployment.Replace('image: mercadoandino/ms-catalogo:1.0.0', "image: $Image")
    $deployment.Replace('registro-local', $imageId) | kubectl --context $context --namespace $namespace apply -f -
    if ($LASTEXITCODE -ne 0) {
        throw 'No se pudo aplicar el Deployment de catálogo.'
    }
    Invoke-Kube rollout status deployment/ms-catalogo --timeout=240s
    Invoke-Kube get 'deploy,pods,svc,endpointslice,pvc'
}

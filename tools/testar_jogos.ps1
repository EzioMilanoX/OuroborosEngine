# Roda os testes de todos os jogos que consomem a engine (repos irmaos em PersonalProjects).
# Use antes de commitar mudanca de comportamento compartilhado: a engine muda e os jogos antigos
# quebram sem ninguem perceber (foi assim com o Hertz & Beats em 2026-08).
#
#   powershell -File tools/testar_jogos.ps1                       # todos
#   powershell -File tools/testar_jogos.ps1 -Jogos Ryoiki,Penumbra
#   powershell -File tools/testar_jogos.ps1 -Pular Karmabound     # o mais lento (~10 min)
#   powershell -File tools/testar_jogos.ps1 -SoVersoes            # so a tag da engine de cada jogo
#
# Cada jogo fixa a engine por tag (`ouroboros-engine @ git+...@vX.Y.Z` no pyproject.toml ou no
# requirements-engine.txt). O script mostra a tag de cada um e avisa quem esta atras da versao
# atual da engine -- os testes rodam contra a engine instalada (a pasta irma, editavel).
param(
    [string[]]$Jogos = @('BulletHell', 'Penumbra', 'ImpureBloodline', 'Hertz & Beats', 'Karmabound', 'Ryoiki', 'TerrorPS1', 'Biogenia'),
    [string[]]$Pular = @(),
    [switch]$SoVersoes
)

# Com `powershell -File`, "A,B" chega como um texto so: separa aqui.
$Jogos = @($Jogos | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$Pular = @($Pular | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })

$irmaos = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$env:SDL_VIDEODRIVER = 'dummy'
$env:SDL_AUDIODRIVER = 'dummy'
$falhas = @()
$atrasados = @()

$versaoEngine = ''
$pyEngine = Get-Content (Join-Path (Split-Path -Parent $PSScriptRoot) 'pyproject.toml') -Raw
if ($pyEngine -match '(?m)^version\s*=\s*"([^"]+)"') { $versaoEngine = $Matches[1] }

# A tag com que o jogo fixa a engine: 'v0.5.0', 'sem tag' ou 'nao fixada'.
function Get-PinEngine([string]$pasta) {
    $tags = @()
    $semTag = $false
    foreach ($nome in @('pyproject.toml', 'requirements-engine.txt')) {
        $arq = Join-Path $pasta $nome
        if (-not (Test-Path $arq)) { continue }
        foreach ($linha in (Get-Content $arq)) {
            if ($linha -match '^\s*#') { continue }
            if ($linha -match 'OuroborosEngine\.git@(v[0-9][0-9A-Za-z.\-]*)') { $tags += $Matches[1] }
            elseif ($linha -match 'ouroboros-engine') { $semTag = $true }
        }
    }
    $tags = @($tags | Select-Object -Unique)
    if ($tags.Count -gt 1) { return "duas tags: $($tags -join ', ')" }
    if ($tags.Count -eq 1) { return $tags[0] }
    if ($semTag) { return 'sem tag' }
    return 'nao fixada'
}

foreach ($jogo in $Jogos) {
    if ($Pular -contains $jogo) { continue }
    $pasta = Join-Path $irmaos $jogo
    $pin = Get-PinEngine $pasta
    $emDia = ($pin -eq "v$versaoEngine")
    if (-not $emDia) { $atrasados += "$jogo ($pin)" }
    if ($SoVersoes) {
        $cor = 'Green'; if (-not $emDia) { $cor = 'Yellow' }
        Write-Host ("{0,-16} engine {1}" -f $jogo, $pin) -ForegroundColor $cor
        continue
    }
    if (-not (Test-Path (Join-Path $pasta 'tests'))) {
        Write-Host "== $jogo : sem pasta tests, pulado" -ForegroundColor Yellow
        continue
    }
    $txtPin = "engine $pin"; if (-not $emDia) { $txtPin += " -- atras da $versaoEngine" }
    Write-Host "== $jogo ($txtPin)" -ForegroundColor Cyan
    Push-Location $pasta
    $saida = & python -m pytest -q -p no:cacheprovider 2>&1 | Out-String
    $codigo = $LASTEXITCODE
    Pop-Location
    $resumo = ($saida -split "`n" | Where-Object { $_ -match 'passed|failed|error' } | Select-Object -Last 1)
    if ($codigo -eq 0) {
        Write-Host "   ok: $resumo" -ForegroundColor Green
    } else {
        Write-Host "   QUEBROU: $resumo" -ForegroundColor Red
        $saida -split "`n" | Where-Object { $_ -match '^(FAILED|ERROR)' } | Select-Object -First 10 | ForEach-Object { Write-Host "   $_" }
        $falhas += $jogo
    }
}

if ($atrasados.Count -gt 0) {
    Write-Host "`nFora da tag v$versaoEngine`: $($atrasados -join ', ')" -ForegroundColor Yellow
} elseif ($SoVersoes) {
    Write-Host "`nTodos na v$versaoEngine." -ForegroundColor Green
}
if ($SoVersoes) { exit 0 }

if ($falhas.Count -gt 0) {
    Write-Host "`nQuebrados: $($falhas -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host "`nTodos os jogos passaram." -ForegroundColor Green

$ErrorActionPreference = 'Stop'

$ProjectRoot = 'C:\Users\Wallace\Downloads\bot kwai'
$ServerUrl = 'http://127.0.0.1:8765'
$Cloudflared = 'C:\Users\Wallace\Downloads\cloudflared-windows-amd64.exe'
$LogPath = Join-Path $PSScriptRoot 'cloudflared.log'
$UrlPath = Join-Path $PSScriptRoot 'tunnel_url.txt'

function Test-Site {
    try {
        $runtimeFile = Join-Path $ProjectRoot 'wallace_runtime.json'
        if (-not (Test-Path $runtimeFile)) { return $false }
        $runtime = Get-Content $runtimeFile -Raw | ConvertFrom-Json
        $response = Invoke-WebRequest -Uri "$ServerUrl/?launch=$($runtime.token)" -TimeoutSec 3 -SkipHttpErrorCheck
        return ($response.StatusCode -eq 200 -and $response.Content -match 'Wallace Studio')
    } catch { return $false }
}

if (-not (Test-Site)) {
    $launcher = Join-Path $ProjectRoot 'desktop.py'
    if (-not (Test-Path $launcher)) { throw "Site não respondeu e não encontrei o comando de início: $launcher" }
    $python = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (-not $python) { $python = (Get-Command py -ErrorAction Stop).Source }
    Start-Process -FilePath $python -ArgumentList @($launcher, '--data-dir', $ProjectRoot, '--port', '8765', '--reuse-session', '--no-browser') -WorkingDirectory $ProjectRoot -WindowStyle Hidden
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) { Start-Sleep -Seconds 1; if (Test-Site) { $ready = $true; break } }
    if (-not $ready) { throw 'O site não iniciou em 127.0.0.1:8765; consulte wallace_web.log.' }
}

if (-not (Test-Path $Cloudflared)) { throw "cloudflared não encontrado: $Cloudflared" }
$existing = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'cloudflared-windows-amd64.exe' -and $_.CommandLine -match '127\.0\.0\.1:8765' }
if ($existing) {
    Write-Host 'Já existe um cloudflared apontando para 127.0.0.1:8765. Encerrando-o para iniciar um túnel com o Host correto.'
    $existing | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
    Start-Sleep -Seconds 2
}
Remove-Item $LogPath -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path $PSScriptRoot 'cloudflared_error.log') -Force -ErrorAction SilentlyContinue
Remove-Item $UrlPath -Force -ErrorAction SilentlyContinue
$process = Start-Process -FilePath $Cloudflared -ArgumentList @('tunnel', '--url', $ServerUrl, '--http-host-header', '127.0.0.1:8765', '--no-autoupdate') -RedirectStandardOutput $LogPath -RedirectStandardError (Join-Path $PSScriptRoot 'cloudflared_error.log') -PassThru -WindowStyle Hidden

$publicUrl = $null
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Seconds 1
    if ($process.HasExited) { throw "cloudflared encerrou. Consulte $LogPath" }
    if (Test-Path $LogPath) {
        $errorLog = Join-Path $PSScriptRoot 'cloudflared_error.log'
        $match = Select-String -Path @($LogPath, $errorLog) -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' | Select-Object -First 1
        if ($match) { $publicUrl = $match.Matches[0].Value; break }
    }
}
if (-not $publicUrl) { throw "Não encontrei URL trycloudflare no log. Consulte $LogPath" }
Set-Content -Path $UrlPath -Value $publicUrl -Encoding ascii
Write-Host "URL do túnel: $publicUrl"
Write-Host "cloudflared PID: $($process.Id) (permanece rodando)"





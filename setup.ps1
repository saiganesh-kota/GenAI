# ProcurePrice one-click launcher (Windows PowerShell 5.1+). Double-click START-WINDOWS.bat to run it.
# Creates .env (asks for your keys), starts Docker, waits for the app, runs the live check, opens the page,
# and can create a public https link. Your keys only go into your own .env file.
$ErrorActionPreference = 'Continue'

function Read-Secret([string]$label) {
    $s = Read-Host $label -AsSecureString
    $b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
    try { return ([Runtime.InteropServices.Marshal]::PtrToStringBSTR($b)).Trim() }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }
}
function Test-FirecrawlKey([string]$k) { return ($k -match '^fc-[A-Za-z0-9]{20,}$') }
function Test-OpenAIKey([string]$k) { return ($k -match '^sk-[A-Za-z0-9_-]{20,}$') }
function New-Password([int]$n = 20) {
    $chars = 'abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'.ToCharArray()
    $bytes = New-Object byte[] $n
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create(); $rng.GetBytes($bytes)
    return (-join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] }))
}
function Get-EnvValue([string]$path, [string]$name) {
    if (-not (Test-Path $path)) { return '' }
    foreach ($line in Get-Content $path) {
        if ($line -match ('^' + [regex]::Escape($name) + '=(.*)$')) { return $Matches[1].Trim() }
    }
    return ''
}
function Build-EnvLines($fc, $oa, $pw) {
    return @("FIRECRAWL_API_KEY=$fc", "OPENAI_API_KEY=$oa", 'APP_USERNAME=admin', "APP_PASSWORD=$pw")
}
function Get-TunnelUrl([string]$text) {
    $m = [regex]::Match($text, 'https://[a-z0-9-]+\.trycloudflare\.com')
    if ($m.Success) { return $m.Value } else { return '' }
}
function Ask-Key([string]$label, [scriptblock]$valid, [string]$hint) {
    while ($true) {
        $v = Read-Secret "$label (Enter to skip)"
        if (-not $v) { return '' }
        if (& $valid $v) { return $v }
        Write-Host "  That does not look right ($hint; you pasted $($v.Length) characters). Copy it again with the site's Copy button, or press Enter to skip." -ForegroundColor Yellow
    }
}

function Main {
    Set-Location -Path $PSScriptRoot
    Write-Host '=== ProcurePrice AI launcher ===' -ForegroundColor Cyan
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Write-Host 'Docker is not installed. Install Docker Desktop, start it, then run this again.' -ForegroundColor Red; return
    }
    docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'Docker Desktop is not running. Start it, wait until it says it is running, then run this again.' -ForegroundColor Red; return
    }

    $make = $true
    if ((Test-Path .env) -and ((Get-Item -Force .env).Length -gt 0)) {
        Write-Host 'Found an existing .env:'
        foreach ($n in 'FIRECRAWL_API_KEY', 'OPENAI_API_KEY', 'APP_PASSWORD') {
            $s = 'MISSING'; if (Get-EnvValue .env $n) { $s = 'set' }
            Write-Host "  $n : $s"
        }
        $a = Read-Host 'Keep it? (Y/n)'
        if ($a -notmatch '^[nN]') { $make = $false }
    }
    if ($make) {
        Write-Host 'Paste each key when asked (nothing shows as you paste). Skipping a key just turns that feature off.'
        $fc = Ask-Key 'Firecrawl API key (fc-...)' { param($k) Test-FirecrawlKey $k } 'it starts with fc-'
        $oa = Ask-Key 'OpenAI API key (sk-...)' { param($k) Test-OpenAIKey $k } 'it starts with sk- and contains only key characters'
        $pw = New-Password
        Set-Content -Path .env -Value (Build-EnvLines $fc $oa $pw) -Encoding ASCII
        Write-Host ''
        Write-Host "Saved .env. YOUR APP LOGIN:  admin  /  $pw" -ForegroundColor Green
        Write-Host 'Write the password down now (it is also inside .env). Do not paste it into chat.'
        Write-Host ''
    } elseif (-not (Get-EnvValue .env 'APP_PASSWORD')) {
        $pw = New-Password
        Add-Content -Path .env -Value @('', 'APP_USERNAME=admin', "APP_PASSWORD=$pw") -Encoding ASCII
        Write-Host "Your .env had no login, so I added one. YOUR APP LOGIN:  admin  /  $pw" -ForegroundColor Green
    }

    Write-Host 'Building and starting (the first time takes a few minutes)...'
    docker compose up -d --build
    if ($LASTEXITCODE -ne 0) { Write-Host 'docker compose failed. Scroll up for the error message.' -ForegroundColor Red; return }
    Write-Host 'Waiting for the app...'
    $up = $false
    for ($i = 0; $i -lt 60; $i++) {
        try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://localhost:8000/healthz' -TimeoutSec 3; if ($r.StatusCode -eq 200) { $up = $true; break } } catch { }
        Start-Sleep -Seconds 3
    }
    if (-not $up) { Write-Host 'The app did not answer in 3 minutes. Run:  docker compose logs app' -ForegroundColor Red; return }
    Write-Host 'The app is running at http://localhost:8000' -ForegroundColor Green

    $a = Read-Host 'Run the live check of Memento, Firecrawl and OpenAI now? (Y/n)'
    if ($a -notmatch '^[nN]') { docker compose exec -T app python smoke_test.py }
    Start-Process 'http://localhost:8000'

    $a = Read-Host 'Create a public https link so other people can open it? (y/N)'
    if ($a -match '^[yY]') {
        if (-not (Get-Command cloudflared -ErrorAction SilentlyContinue)) {
            Write-Host 'cloudflared is not installed. Run:  winget install --id Cloudflare.cloudflared   then close this window and run START-WINDOWS.bat again.' -ForegroundColor Yellow
        } else {
            Remove-Item tunnel.log -ErrorAction SilentlyContinue
            Start-Process -FilePath cloudflared -ArgumentList 'tunnel', '--protocol', 'http2', '--url', 'http://localhost:8000' -RedirectStandardError (Join-Path $PSScriptRoot 'tunnel.log') -WindowStyle Hidden
            $url = ''
            for ($i = 0; $i -lt 30 -and -not $url; $i++) {
                Start-Sleep -Seconds 2
                try { if (Test-Path tunnel.log) { $url = Get-TunnelUrl (Get-Content tunnel.log -Raw) } } catch { }
            }
            if ($url) {
                Write-Host "PUBLIC LINK: $url   (login: admin / the password shown above or in .env)" -ForegroundColor Green
                Write-Host 'It works while this PC is on and awake. Run STOP-WINDOWS.bat to close it.'
            } else {
                Write-Host 'No link yet. Open tunnel.log and look for a line with trycloudflare.com.' -ForegroundColor Yellow
            }
        }
    }
    Write-Host 'Done. Run STOP-WINDOWS.bat to shut everything down.'
}

if ($env:PP_SETUP_NOMAIN -ne '1') { Main }

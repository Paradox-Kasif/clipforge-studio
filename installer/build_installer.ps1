<#
.SYNOPSIS
    Build ClipForge Studio standalone Windows desktop app (PyInstaller) and
    all-in-one Windows Installer (Inno Setup 6) with bundled FFmpeg, FFprobe,
    Cloudflared, React UI, built-in SFX/BGM, and all 2,170 cat meme stickers.
#>
param(
    [switch]$SkipFrontendBuild,
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VenvPy = Join-Path $Root "backend\.venv\Scripts\python.exe"
$DistApp = Join-Path $Root "dist_app"
$AppDir = Join-Path $DistApp "ClipForgeStudio"
$BuildDir = Join-Path $Root "build_pyinstaller"
$DistInstaller = Join-Path $Root "dist_installer"

if (-not (Test-Path $VenvPy)) {
    throw "Backend virtual environment not found at $VenvPy"
}

if (-not $SkipFrontendBuild) {
    Write-Host "[1/5] Building production React frontend..." -ForegroundColor Cyan
    Push-Location (Join-Path $Root "frontend")
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" }
    } finally {
        Pop-Location
    }
}

Write-Host "[2/5] Packaging standalone ClipForgeStudio.exe with PyInstaller..." -ForegroundColor Cyan
Remove-Item $AppDir -Recurse -Force -ErrorAction SilentlyContinue
& $VenvPy -m PyInstaller --noconfirm --clean --distpath $DistApp --workpath $BuildDir (Join-Path $Root "installer\ClipForgeStudio.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller packaging failed" }

Write-Host "[3/5] Bundling UI, icon, SFX/BGM, and all 2,170 cat meme stickers..." -ForegroundColor Cyan
$AppFrontendDist = Join-Path $AppDir "frontend\dist"
New-Item -ItemType Directory -Force -Path $AppFrontendDist | Out-Null
Copy-Item (Join-Path $Root "frontend\dist\*") $AppFrontendDist -Recurse -Force

$AppAssets = Join-Path $AppDir "assets"
New-Item -ItemType Directory -Force -Path $AppAssets | Out-Null
Copy-Item (Join-Path $Root "assets\clipforge.ico") $AppAssets -Force

$AppDataAssets = Join-Path $AppDir "data\assets"
New-Item -ItemType Directory -Force -Path $AppDataAssets | Out-Null
# Bundle ONLY clean stock assets (2,170 cat memes + built-in BGM/Intro/Outro SFX); never bundle user logos or custom audio
Copy-Item (Join-Path $Root "data\assets\cat_memes") (Join-Path $AppDataAssets "cat_memes") -Recurse -Force
$AppBgmDir = Join-Path $AppDataAssets "bgm"
New-Item -ItemType Directory -Force -Path $AppBgmDir | Out-Null
Get-ChildItem (Join-Path $Root "data\assets\bgm") -Filter "builtin_*.wav" -ErrorAction SilentlyContinue |
    Copy-Item -Destination $AppBgmDir -Force
$AppOutroDir = Join-Path $AppDataAssets "outro"
New-Item -ItemType Directory -Force -Path $AppOutroDir | Out-Null
Get-ChildItem (Join-Path $Root "data\assets\outro") -Filter "builtin_*.wav" -ErrorAction SilentlyContinue |
    Copy-Item -Destination $AppOutroDir -Force
Get-ChildItem (Join-Path $Root "data\assets") -Filter "intro_sfx_*.wav" -ErrorAction SilentlyContinue |
    Copy-Item -Destination $AppDataAssets -Force

Write-Host "[4/5] Bundling prerequisite binaries (FFmpeg, FFprobe, Cloudflared)..." -ForegroundColor Cyan
$AppBin = Join-Path $AppDir "bin"
New-Item -ItemType Directory -Force -Path $AppBin | Out-Null

function Resolve-Binary([string]$Name, [string[]]$ExtraSearchDirs) {
    foreach ($d in $ExtraSearchDirs) {
        if ($d -and (Test-Path $d)) {
            $hit = Get-ChildItem -Path $d -Recurse -Filter "$Name.exe" -ErrorAction SilentlyContinue |
                Where-Object { $_.Length -gt 100000 } |
                Select-Object -First 1
            if ($hit) { return $hit.FullName }
        }
    }
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($cmd -and (Test-Path $cmd.Source)) {
        $fi = Get-Item $cmd.Source
        if ($fi.Length -gt 100000) { return $fi.FullName }
    }
    return $null
}

$wingetPkgs = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
$ffmpegExe = Resolve-Binary "ffmpeg" @($wingetPkgs, "C:\ffmpeg\bin", "C:\Program Files\ffmpeg\bin")
$ffprobeExe = Resolve-Binary "ffprobe" @($wingetPkgs, "C:\ffmpeg\bin", "C:\Program Files\ffmpeg\bin")
$cloudflaredExe = Resolve-Binary "cloudflared" @("C:\Program Files (x86)\cloudflared", "C:\Program Files\cloudflared", $wingetPkgs)

if (-not $ffmpegExe -or -not $ffprobeExe) {
    throw "Could not locate real ffmpeg.exe / ffprobe.exe binaries to bundle."
}
Copy-Item $ffmpegExe (Join-Path $AppBin "ffmpeg.exe") -Force
Copy-Item $ffprobeExe (Join-Path $AppBin "ffprobe.exe") -Force
Write-Host "  Bundled ffmpeg.exe & ffprobe.exe from $(Split-Path $ffmpegExe -Parent)" -ForegroundColor Green

if ($cloudflaredExe) {
    Copy-Item $cloudflaredExe (Join-Path $AppBin "cloudflared.exe") -Force
    Write-Host "  Bundled cloudflared.exe from $cloudflaredExe" -ForegroundColor Green
} else {
    Write-Warning "cloudflared.exe not found; Instagram quick-tunnel users will need cloudflared installed separately."
}

if (-not $SkipInstaller) {
    Write-Host "[5/5] Compiling Windows Installer with Inno Setup 6..." -ForegroundColor Cyan
    $iscc = @(
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe",
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1

    if (-not $iscc) {
        throw "Inno Setup 6 (ISCC.exe) not found. Install via: winget install JRSoftware.InnoSetup"
    }
    New-Item -ItemType Directory -Force -Path $DistInstaller | Out-Null
    & $iscc (Join-Path $Root "installer\ClipForgeStudio.iss")
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed" }
    $setupExe = Get-ChildItem $DistInstaller -Filter "ClipForgeStudio-Setup-*.exe" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    Write-Host "SUCCESS! Installer ready: $($setupExe.FullName) ($([math]::Round($setupExe.Length / 1MB, 1)) MB)" -ForegroundColor Green
}

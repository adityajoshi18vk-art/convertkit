<#
.SYNOPSIS
    Tests, builds ConvertKit.exe, compiles the Inno Setup installer, computes SHA-256,
    and generates latest.json for automatic in-app updates.
#>
param(
    [string]$RepoSlug = "lavjeetrai/convertkit",
    [string]$ReleaseNotes = "Bug fixes and improvements."
)

$ErrorActionPreference = "Stop"

$Version = (python -c "import convertkit; print(convertkit.__version__)").Trim()
Write-Host "==> Building ConvertKit v$Version" -ForegroundColor Cyan

Write-Host "==> Running pytest..." -ForegroundColor Cyan
pytest -q

Write-Host "==> Running PyInstaller..." -ForegroundColor Cyan
pyinstaller `
  --noconfirm `
  --clean `
  --windowed `
  --onedir `
  --name ConvertKit `
  --collect-all pillow_heif `
  --collect-all pdf2docx `
  --collect-data pptx `
  --hidden-import PySide6.QtSvg `
  --hidden-import fitz `
  --hidden-import pptx `
  convertkit\cli.py

$Iscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $Iscc)) {
    throw "Inno Setup 6 not found at '$Iscc'. Install it from https://jrsoftware.org/isinfo.php"
}

Write-Host "==> Compiling Inno Setup installer..." -ForegroundColor Cyan
& $Iscc "/DMyAppVersion=$Version" "installer.iss"

$InstallerFile = "dist_installer\ConvertKit-Setup-$Version.exe"
if (-not (Test-Path $InstallerFile)) {
    throw "Expected installer not found at $InstallerFile"
}

$Hash = (Get-FileHash -Path $InstallerFile -Algorithm SHA256).Hash.ToLower()
$Manifest = @{
    version       = $Version
    installer_url = "https://github.com/$RepoSlug/releases/download/v$Version/ConvertKit-Setup-$Version.exe"
    sha256        = $Hash
    release_notes = $ReleaseNotes
} | ConvertTo-Json -Depth 3

$ManifestPath = Join-Path (Resolve-Path "dist_installer").Path "latest.json"
[System.IO.File]::WriteAllText($ManifestPath, $Manifest, [System.Text.UTF8Encoding]::new($false))

Write-Host ""
Write-Host "Build complete!" -ForegroundColor Green
Write-Host "  Installer : $InstallerFile"
Write-Host "  SHA-256   : $Hash"
Write-Host "  Manifest  : $ManifestPath"
Write-Host ""
Write-Host "Upload BOTH '$InstallerFile' and '$ManifestPath' to GitHub Release tag 'v$Version'." -ForegroundColor Yellow

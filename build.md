# Building ConvertKit for Windows (PyInstaller + Inno Setup)

## Prerequisites
- Windows 10 or Windows 11 (64-bit)
- Python 3.11+ installed and on `PATH`
- [Inno Setup 6](https://jrsoftware.org/isinfo.php)

## 1. Set Up Virtual Environment & Dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## 2. Run the Test Suite

```powershell
pytest -v
```

## 3. Build `ConvertKit.exe` with PyInstaller

```powershell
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
```

## 4. Build Installer & Update Manifest in One Command

```powershell
.\scripts\build_release.ps1 -RepoSlug "lavjeetrai/convertkit" -ReleaseNotes "Initial v1.0.0 release"
```

Upload both `dist_installer\ConvertKit-Setup-<version>.exe` and `dist_installer\latest.json` to your GitHub Release.

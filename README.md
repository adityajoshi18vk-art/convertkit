# ConvertKit

**ConvertKit** is a free, 100% offline Windows 10/11 desktop utility that converts, resizes, and compresses images and PDFs—directly from a drag-and-drop GUI or the Windows File Explorer right-click menu.

---

## Features

### Images (`.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tiff`, `.tif`, `.heic`, `.heif`)
- **Format Conversion:** Convert between PNG, JPEG, WebP, BMP, and TIFF (transparent PNG → JPEG/BMP uses a clean white background).
- **Resize & Presets:** Resize by exact pixels (with optional aspect-ratio lock), percentage, or built-in presets:
  - Instagram Post (`1080×1080`)
  - WhatsApp DP (`500×500`)
  - Passport Photo (`413×531`)
  - HD (`1280×720`)
  - Full HD (`1920×1080`)
- **Target-Size Compression:** Iteratively compress images under a target file size in KB (e.g., `< 200 KB`).
- **Strip EXIF Metadata:** Remove camera, GPS, and EXIF metadata while preserving visual orientation.
- **Images to PDF:** Combine multiple selected images into a single PDF in selection order.

### PDFs (`.pdf`)
- **PDF → Images:** Export pages as PNG or JPEG at selectable DPI.
- **Merge PDFs:** Combine multiple PDFs into one file.
- **Split PDF:** Split every page or extract custom page ranges (e.g., `1-3,5`).
- **Compress PDF:** Reduce PDF file size locally.
- **PDF → Word (`.docx`):** Convert PDFs into editable Word documents.
- **PDF → PowerPoint (`.pptx`):** Export in **Image mode** (high-DPI slide images) or **Text mode** (editable text & images).

### Windows File Explorer Integration
- Registers per-user context-menu entries under `HKCU\Software\Classes\SystemFileAssociations\<ext>\shell\ConvertKit` (**no Administrator rights required**).
- Never overwrites original files—automatically creates renamed outputs (`name_converted.jpg`, `name_1.jpg`, etc.).
- **Windows 11 Note:** Right-click a supported file and choose **"Show more options"** (or press `Shift + F10`) to view the **ConvertKit** submenu.

---

## Option 1: Download & Run (No Python Required)

Download the standalone Windows executable from [**GitHub Releases**](https://github.com/lavjeetrai/convertkit/releases) (`ConvertKit-1.0.0-win64.exe`) and double-click to run.

> **SmartScreen Note:** On first launch, Windows SmartScreen may show *"Windows protected your PC"* because the binary is not yet code-signed. Click **More info → Run anyway**.

---

## Option 2: Local Setup (From Source)

### Prerequisites
- Windows 10 or Windows 11 (64-bit)
- [Python 3.11+](https://www.python.org/downloads/) installed and added to `PATH`

### 1. Clone & One-Click Setup
```powershell
git clone https://github.com/lavjeetrai/convertkit.git
cd convertkit
.\setup.bat
```
`setup.bat` creates `.venv`, installs all packages from `requirements.txt`, and runs the `pytest` suite.

<details>
<summary>Manual setup commands (if you prefer PowerShell)</summary>

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
pytest -v
```
</details>

### 2. Launch the App
Double-click **`Run ConvertKit.bat`** or run:
```powershell
.\.venv\Scripts\python.exe -m convertkit
```

### 3. Install / Uninstall File Explorer Context Menu
You can toggle this inside the app (**Install Context Menu** / **Uninstall Context Menu**) or via CLI:
```powershell
# Install per-user right-click menu
.\.venv\Scripts\python.exe -m convertkit.shell.install_menu install

# Check status
.\.venv\Scripts\python.exe -m convertkit.shell.install_menu status

# Remove right-click menu
.\.venv\Scripts\python.exe -m convertkit.shell.install_menu uninstall
```

### 4. CLI Usage Examples
```powershell
# Convert PNG to JPEG
.\.venv\Scripts\python.exe -m convertkit --action img-convert --to jpg "C:\pics\photo.png"

# Compress image under 200 KB
.\.venv\Scripts\python.exe -m convertkit --action img-compress --target-kb 200 "C:\pics\photo.jpg"

# Merge multiple PDFs
.\.venv\Scripts\python.exe -m convertkit --action pdf-merge "C:\docs\a.pdf" "C:\docs\b.pdf"
```

---

## Project Structure

```text
convertkit/
├── convertkit/
│   ├── core/
│   │   ├── images.py          # Image convert, resize, presets, compress, EXIF strip
│   │   ├── pdf.py             # PDF <-> images, merge, split, compress, DOCX, PPTX
│   │   ├── registry.py        # Extension -> action mapping
│   │   ├── updater.py         # SHA-256 verified release update checker
│   │   └── utils.py           # Errors, path helpers, formatting
│   ├── gui/
│   │   ├── dialogs.py         # Parameter & progress dialogs
│   │   ├── main_window.py     # Drag-and-drop main window
│   │   └── styles.py          # Qt stylesheet
│   ├── shell/
│   │   └── install_menu.py    # HKCU File Explorer context menu installer
│   ├── __init__.py
│   ├── __main__.py
│   ├── cli.py                 # CLI & context-menu entry point
│   └── config.py              # Persistent JSON config (%APPDATA%\ConvertKit)
├── tests/
│   ├── test_images.py
│   └── test_pdf.py
├── scripts/
│   └── build_release.ps1      # Test + PyInstaller + Inno Setup + latest.json
├── setup.bat                  # One-click local environment setup
├── Run ConvertKit.bat         # One-click app launcher
├── installer.iss              # Inno Setup 6 installer script
├── requirements.txt
├── build.md                   # Packaging & release build guide
└── README.md
```

---

## Building `.exe` & Windows Installer

See [build.md](build.md) for instructions on packaging `ConvertKit.exe` with PyInstaller and creating `ConvertKit-Setup-<version>.exe` with Inno Setup 6.

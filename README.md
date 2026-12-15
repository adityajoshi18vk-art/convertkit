<div align="center">

# ConvertKit

Convert, resize and compress images and PDFs from the Windows right-click menu.
Free, offline, no admin rights needed.

[![Release](https://img.shields.io/github/v/release/lavjeetrai/convertkit?include_prereleases&style=flat-square&color=8b5cf6)](https://github.com/lavjeetrai/convertkit/releases)
![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D4?style=flat-square)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?style=flat-square)

<br>

<img src="public/img1.png" alt="ConvertKit screenshot 1" width="23%">
<img src="public/img2.png" alt="ConvertKit screenshot 2" width="23%">
<img src="public/img3.png" alt="ConvertKit screenshot 3" width="23%">
<img src="public/img4.png" alt="ConvertKit screenshot 4" width="23%">

</div>

## Features

**Images** (`.png` `.jpg` `.jpeg` `.webp` `.bmp` `.tiff` `.tif` `.heic` `.heif`)

- Convert between PNG, JPEG, WebP, BMP and TIFF. Transparent PNG to JPEG/BMP gets a white background.
- Resize by pixels (optional aspect-ratio lock), by percentage, or with a preset: Instagram Post `1080×1080`, WhatsApp DP `500×500`, Passport Photo `413×531`, HD `1280×720`, Full HD `1920×1080`.
- Compress under a target size in KB (e.g. `< 200 KB`).
- Strip EXIF, GPS and camera metadata while keeping orientation.
- Combine multiple images into one PDF, in selection order.

**PDFs** (`.pdf`)

- PDF to images (PNG or JPEG, selectable DPI).
- Merge PDFs, or split every page or custom ranges (e.g. `1-3,5`).
- Compress PDFs locally.
- PDF to Word (`.docx`).
- PDF to PowerPoint (`.pptx`), as high-DPI slide images or editable text.

**Explorer integration**

- Per-user context-menu entries under `HKCU\Software\Classes\SystemFileAssociations\<ext>\shell\ConvertKit`. No Administrator rights required.
- Never overwrites originals. Outputs are renamed automatically (`name_converted.jpg`, `name_1.jpg`).

> [!NOTE]
> On Windows 11, right-click a file and choose **Show more options** (or press `Shift + F10`) to see the ConvertKit submenu.

## Download

Get `ConvertKit-1.0.0-win64.exe` from [GitHub Releases](https://github.com/lavjeetrai/convertkit/releases) and run it. No Python needed.

> [!IMPORTANT]
> The binary is not code-signed yet, so Windows SmartScreen may warn on first launch. Click **More info**, then **Run anyway**.

## Run from source

Requires Windows 10/11 (64-bit) and [Python 3.11+](https://www.python.org/downloads/) on `PATH`.

```powershell
git clone https://github.com/lavjeetrai/convertkit.git
cd convertkit
.\setup.bat
```

`setup.bat` creates `.venv`, installs `requirements.txt` and runs the tests.

<details>
<summary>Manual setup</summary>

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
pytest -v
```

</details>

Launch with `Run ConvertKit.bat`, or:

```powershell
.\.venv\Scripts\python.exe -m convertkit
```

Install or remove the right-click menu from inside the app, or from the CLI:

```powershell
.\.venv\Scripts\python.exe -m convertkit.shell.install_menu install
.\.venv\Scripts\python.exe -m convertkit.shell.install_menu status
.\.venv\Scripts\python.exe -m convertkit.shell.install_menu uninstall
```

## CLI

```powershell
# PNG to JPEG
.\.venv\Scripts\python.exe -m convertkit --action img-convert --to jpg "C:\pics\photo.png"

# Compress under 200 KB
.\.venv\Scripts\python.exe -m convertkit --action img-compress --target-kb 200 "C:\pics\photo.jpg"

# Merge PDFs
.\.venv\Scripts\python.exe -m convertkit --action pdf-merge "C:\docs\a.pdf" "C:\docs\b.pdf"
```

## Project structure

<details>
<summary>Show tree</summary>

```text
convertkit/
├── convertkit/
│   ├── core/
│   │   ├── images.py          # Convert, resize, presets, compress, EXIF strip
│   │   ├── pdf.py             # PDF <-> images, merge, split, compress, DOCX, PPTX
│   │   ├── registry.py        # Extension -> action mapping
│   │   ├── updater.py         # SHA-256 verified release update checker
│   │   └── utils.py           # Errors, path helpers, formatting
│   ├── gui/
│   │   ├── dialogs.py         # Parameter & progress dialogs
│   │   ├── main_window.py     # Drag-and-drop main window
│   │   └── styles.py          # Qt stylesheet
│   ├── shell/
│   │   └── install_menu.py    # HKCU context menu installer
│   ├── __main__.py
│   ├── cli.py                 # CLI & context-menu entry point
│   └── config.py              # JSON config (%APPDATA%\ConvertKit)
├── public/                    # App screenshots (img1.png - img4.png)
├── tests/
├── scripts/build_release.ps1  # Test + PyInstaller + Inno Setup + latest.json
├── setup.bat
├── Run ConvertKit.bat
├── installer.iss              # Inno Setup 6 script
├── requirements.txt
└── build.md
```

</details>

## Build

See [build.md](build.md) to package `ConvertKit.exe` with PyInstaller and create `ConvertKit-Setup-<version>.exe` with Inno Setup 6.

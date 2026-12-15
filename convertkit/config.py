"""Persistent application configuration stored in the user's profile directory."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

OutputMode = Literal["same_as_source", "custom"]


@dataclass
class AppConfig:
    """User preferences for ConvertKit."""

    schema_version: int = 1
    output_mode: OutputMode = "same_as_source"
    custom_output_dir: str = ""
    default_jpeg_quality: int = 92
    default_pdf_dpi: int = 150
    default_compress_kb: int = 200
    show_notifications: bool = True


def get_config_path() -> Path:
    """Return the platform-appropriate path to ConvertKit's JSON config file."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        base_dir = Path(appdata) / "ConvertKit"
    else:
        base_dir = Path.home() / ".config" / "convertkit"
    return base_dir / "config.json"


def load_config() -> AppConfig:
    """Load configuration from disk, falling back to defaults on missing or invalid JSON."""
    path = get_config_path()
    if not path.exists():
        return AppConfig()

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return AppConfig()

        output_mode: OutputMode = (
            "custom" if raw.get("output_mode") == "custom" else "same_as_source"
        )
        return AppConfig(
            schema_version=1,
            output_mode=output_mode,
            custom_output_dir=str(raw.get("custom_output_dir", "")),
            default_jpeg_quality=_clamp_int(raw.get("default_jpeg_quality", 92), 10, 100),
            default_pdf_dpi=_clamp_int(raw.get("default_pdf_dpi", 150), 72, 600),
            default_compress_kb=_clamp_int(raw.get("default_compress_kb", 200), 10, 50000),
            show_notifications=bool(raw.get("show_notifications", True)),
        )
    except (OSError, ValueError, TypeError):
        return AppConfig()


def save_config(config: AppConfig) -> Path:
    """Persist configuration to disk using UTF-8 encoding."""
    path = get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(asdict(config), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def resolve_output_dir(source_path: Path, config: AppConfig | None = None) -> Path:
    """Resolve the destination directory for an output file based on user settings."""
    cfg = config or load_config()
    if cfg.output_mode == "custom" and cfg.custom_output_dir.strip():
        custom = Path(cfg.custom_output_dir.strip()).expanduser()
        custom.mkdir(parents=True, exist_ok=True)
        return custom
    return source_path.resolve().parent


def _clamp_int(value: object, low: int, high: int) -> int:
    try:
        num = int(value)  # type: ignore[arg-type]
    except (ValueError, TypeError):
        return low
    return max(low, min(high, num))

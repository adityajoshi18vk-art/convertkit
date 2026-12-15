"""Install and remove Windows File Explorer context-menu entries under HKCU."""

from __future__ import annotations

import argparse
import ctypes
import sys
from pathlib import Path

from convertkit.core.registry import (
    get_actions_for_extension,
    get_supported_extensions,
)

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # type: ignore[assignment]

_MENU_KEY_PREFIX = "ConvertKit.Menus."
_SHELL_VERB_NAME = "ConvertKit"


def _require_windows() -> None:
    if sys.platform != "win32" or winreg is None:
        raise RuntimeError(
            "Windows File Explorer context-menu registration is only supported on Windows."
        )


def _resolve_command_prefix(exe_path: str | Path | None = None) -> tuple[str, str]:
    """Return (command_prefix, icon_spec) for either frozen .exe or Python venv."""
    if exe_path is not None:
        resolved = Path(exe_path).resolve()
        return (f'"{resolved}"', f"{resolved},0")

    if getattr(sys, "frozen", False):
        resolved = Path(sys.executable).resolve()
        return (f'"{resolved}"', f"{resolved},0")

    py_exe = Path(sys.executable).resolve()
    pythonw = py_exe.with_name("pythonw.exe")
    runner = pythonw if pythonw.exists() else py_exe
    cli_script = Path(__file__).resolve().parent.parent / "cli.py"
    return (f'"{runner}" "{cli_script}"', f"{runner},0")


def _delete_tree(root_key: object, subkey_path: str) -> None:
    """Recursively delete a registry key and all of its subkeys if present."""
    assert winreg is not None
    try:
        with winreg.OpenKey(root_key, subkey_path, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            subkeys: list[str] = []
            index = 0
            while True:
                try:
                    subkeys.append(winreg.EnumKey(key, index))
                    index += 1
                except OSError:
                    break
            for child in subkeys:
                _delete_tree(root_key, f"{subkey_path}\\{child}")
    except FileNotFoundError:
        return

    try:
        winreg.DeleteKey(root_key, subkey_path)
    except FileNotFoundError:
        pass


def _notify_shell_change() -> None:
    """Notify Windows Explorer that file association context menus changed."""
    if sys.platform != "win32":
        return
    try:
        shcne_assocchanged = 0x08000000
        shcnf_idlist = 0x0000
        ctypes.windll.shell32.SHChangeNotify(shcne_assocchanged, shcnf_idlist, None, None)
    except Exception:
        pass


def install_context_menu(exe_path: str | Path | None = None) -> int:
    """Write cascading ConvertKit submenus into HKCU for every supported file extension."""
    _require_windows()
    assert winreg is not None

    cmd_prefix, icon_spec = _resolve_command_prefix(exe_path)
    extensions = get_supported_extensions()

    for ext in extensions:
        ext_clean = ext.lstrip(".").lower()
        menu_class_name = f"{_MENU_KEY_PREFIX}{ext_clean}"
        menu_class_path = f"Software\\Classes\\{menu_class_name}"
        assoc_verb_path = f"Software\\Classes\\SystemFileAssociations\\{ext}\\shell\\{_SHELL_VERB_NAME}"

        _delete_tree(winreg.HKEY_CURRENT_USER, menu_class_path)
        _delete_tree(winreg.HKEY_CURRENT_USER, assoc_verb_path)

        actions = get_actions_for_extension(ext, context_menu_only=True)
        if not actions:
            continue

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, assoc_verb_path) as parent_key:
            winreg.SetValueEx(parent_key, "MUIVerb", 0, winreg.REG_SZ, "ConvertKit")
            winreg.SetValueEx(parent_key, "Icon", 0, winreg.REG_SZ, icon_spec)
            winreg.SetValueEx(
                parent_key,
                "ExtendedSubCommandsKey",
                0,
                winreg.REG_SZ,
                menu_class_name,
            )
            winreg.SetValueEx(parent_key, "MultiSelectModel", 0, winreg.REG_SZ, "Player")

        for idx, action in enumerate(actions, start=1):
            verb_key_name = f"{idx:02d}_{action.id}"
            verb_path = f"{menu_class_path}\\shell\\{verb_key_name}"
            cmd_path = f"{verb_path}\\command"

            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, verb_path) as verb_key:
                winreg.SetValueEx(verb_key, "MUIVerb", 0, winreg.REG_SZ, action.label)
                winreg.SetValueEx(verb_key, "MultiSelectModel", 0, winreg.REG_SZ, "Player")

            command_line = f'{cmd_prefix} --from-context-menu --action {action.id} "%1"'
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, cmd_path) as cmd_key:
                winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, command_line)

    _notify_shell_change()
    return len(extensions)


def uninstall_context_menu() -> None:
    """Remove all ConvertKit context-menu registry keys from HKCU."""
    _require_windows()
    assert winreg is not None

    for ext in get_supported_extensions():
        ext_clean = ext.lstrip(".").lower()
        _delete_tree(
            winreg.HKEY_CURRENT_USER,
            f"Software\\Classes\\SystemFileAssociations\\{ext}\\shell\\{_SHELL_VERB_NAME}",
        )
        _delete_tree(
            winreg.HKEY_CURRENT_USER,
            f"Software\\Classes\\{_MENU_KEY_PREFIX}{ext_clean}",
        )

    _notify_shell_change()


def is_context_menu_installed() -> bool:
    """Return True if ConvertKit registry entries are currently present in HKCU."""
    if sys.platform != "win32" or winreg is None:
        return False
    test_path = f"Software\\Classes\\SystemFileAssociations\\.png\\shell\\{_SHELL_VERB_NAME}"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, test_path, 0, winreg.KEY_READ):
            return True
    except FileNotFoundError:
        return False


def main(argv: list[str] | None = None) -> int:
    """Standalone CLI for managing ConvertKit's Windows context menu."""
    parser = argparse.ArgumentParser(
        description="Install or uninstall ConvertKit's Windows File Explorer right-click menu."
    )
    parser.add_argument(
        "command",
        choices=("install", "uninstall", "status"),
        help="Operation to perform.",
    )
    parser.add_argument(
        "--exe",
        type=str,
        default=None,
        help="Optional explicit path to ConvertKit.exe.",
    )
    args = parser.parse_args(argv)

    try:
        if args.command == "install":
            count = install_context_menu(exe_path=args.exe)
            print(f"Installed ConvertKit context menu for {count} file type(s) under HKCU.")
            print("Note: On Windows 11, entries appear under 'Show more options'.")
        elif args.command == "uninstall":
            uninstall_context_menu()
            print("Removed ConvertKit context menu entries from HKCU.")
        elif args.command == "status":
            installed = is_context_menu_installed()
            print("Status: Installed" if installed else "Status: Not installed")
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

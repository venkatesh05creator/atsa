"""Read-only Windows Start Menu app discovery for safe launching of installed apps."""

from __future__ import annotations

import os
from pathlib import Path

SKIP_KEYWORDS: tuple[str, ...] = (
    "uninstall",
    "unins",
    "readme",
    "help",
    "documentation",
    "manual",
    "license",
    "release notes",
    "website",
    "update",
)

BLOCKED_APP_NAMES: frozenset[str] = frozenset({
    "powershell",
    "windows powershell",
    "pwsh",
    "cmd",
    "command prompt",
    "bash",
    "git bash",
    "wsl",
    "regedit",
    "registry editor",
    "diskpart",
    "task manager",
    "control panel",
})


def _start_menu_dirs() -> list[Path]:
    dirs: list[Path] = []
    for env_key in ("APPDATA", "PROGRAMDATA"):
        base = os.environ.get(env_key, "").strip()
        if base:
            candidate = Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            try:
                if candidate.exists() and candidate.is_dir():
                    dirs.append(candidate)
            except OSError:
                continue
    return dirs


def discover_installed_apps(
    search_dirs: list[Path] | None = None,
    *,
    max_apps: int = 250,
) -> dict[str, Path]:
    """Discover installed Windows desktop apps from Start Menu .lnk shortcuts.

    Never executes or modifies files; skips uninstallers and blocked admin shells.
    """
    roots = search_dirs if search_dirs is not None else _start_menu_dirs()
    apps: dict[str, Path] = {}
    for root in roots:
        try:
            if not root.exists():
                continue
            entries = list(root.rglob("*.lnk"))
        except OSError:
            continue
        for lnk in entries:
            name = lnk.stem.strip().lower()
            if not name or len(name) < 2:
                continue
            if any(bad in name for bad in SKIP_KEYWORDS):
                continue
            if name in BLOCKED_APP_NAMES:
                continue
            if name not in apps:
                apps[name] = lnk
            if len(apps) >= max_apps:
                return apps
    return apps


def launch_discovered_app(path: Path) -> None:
    """Safely launch a discovered .lnk shortcut via os.startfile (no shell strings)."""
    if path.suffix.lower() != ".lnk" or not path.exists():
        raise ValueError(f"Refusing to launch invalid shortcut path: {path}")
    startfile = getattr(os, "startfile", None)
    if startfile is None:
        raise OSError("os.startfile is only available on Windows.")
    startfile(str(path))


_UWP_CACHE: dict[str, str] | None = None


def discover_uwp_apps(*, max_apps: int = 200) -> dict[str, str]:
    """Read-only discovery of Microsoft Store / UWP apps via fixed Get-StartApps command."""
    global _UWP_CACHE
    if _UWP_CACHE is not None:
        return _UWP_CACHE
    if os.name != "nt":
        _UWP_CACHE = {}
        return _UWP_CACHE
    import json
    import subprocess

    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-StartApps | ConvertTo-Json -Compress"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode != 0 or not res.stdout.strip():
            _UWP_CACHE = {}
            return _UWP_CACHE
        data = json.loads(res.stdout)
        items = data if isinstance(data, list) else [data]
    except Exception:  # noqa: BLE001
        _UWP_CACHE = {}
        return _UWP_CACHE

    apps: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("Name", "")).strip().lower()
        app_id = str(item.get("AppID", "")).strip()
        if not name or not app_id or name in BLOCKED_APP_NAMES:
            continue
        if any(bad in name for bad in SKIP_KEYWORDS):
            continue
        apps[name] = app_id
        if len(apps) >= max_apps:
            break
    _UWP_CACHE = apps
    return apps


def launch_uwp_app(app_id: str) -> None:
    """Safely launch a discovered UWP/Store app via explorer.exe shell:AppsFolder."""
    import subprocess

    clean = app_id.strip()
    if not clean or any(ch in clean for ch in (";", "&", "|", "`", "\n", "\r")):
        raise ValueError(f"Refusing to launch invalid AppID: {app_id!r}")
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{clean}"], close_fds=True)

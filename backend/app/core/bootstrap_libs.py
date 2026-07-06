"""
启动时检查 Python 3.9，并从 backend/libs 安装本地 wheel 依赖（engine_*）。

Linux / macOS 仅安装跨平台 engine 包；bee_uiautomation、auto_engine_desktop 等
依赖 pywin32 的 wheel 仅在 Windows 上安装。
"""
from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Optional

# backend/ 根目录
BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
LIBS_DIR = BACKEND_ROOT / "libs"

REQUIRED_PYTHON = (3, 9)

# 所有平台均安装（服务端 / Linux 部署必需）
CROSS_PLATFORM_WHEEL_PREFIXES = frozenset({
    "engine_core",
    "engine_api",
    "enginebridge",
})

# 仅 Windows 桌面自动化相关（依赖 pywin32 / comtypes 等）
WINDOWS_ONLY_WHEEL_PREFIXES = frozenset({
    "bee_uiautomation",
    "auto_engine_desktop",
})

# wheel 文件名前缀 -> (Python import 名, pip 发行版名)
ENGINE_WHEEL_SPECS: tuple[tuple[str, str, str], ...] = (
    ("engine_core", "engine_core", "engine_core"),
    ("engine_api", "engine_api", "engine_api"),
    ("enginebridge", "engine_bridge", "engineBridge"),
)


def is_windows_platform() -> bool:
    return sys.platform == "win32"


def check_python_version() -> None:
    major, minor = sys.version_info[:2]
    if (major, minor) != REQUIRED_PYTHON:
        raise SystemExit(
            f"[bootstrap] 需要 Python {REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]}，"
            f"当前为 Python {major}.{minor} ({sys.executable})"
        )


def _is_importable(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _installed_version(dist_name: str) -> Optional[str]:
    try:
        from importlib.metadata import version

        return version(dist_name)
    except Exception:
        return None


def _wheel_version(wheel_path: Path) -> Optional[str]:
    # e.g. engine_core-0.0.34-py3-none-any.whl
    m = re.match(r"^[a-zA-Z0-9_.]+-([0-9][^-]*)-", wheel_path.name)
    return m.group(1) if m else None


def _wheel_prefix(wheel_path: Path) -> str:
    return wheel_path.name.split("-", 1)[0]


def _spec_for_wheel(wheel_path: Path) -> Optional[tuple[str, str, str]]:
    prefix = _wheel_prefix(wheel_path)
    for spec in ENGINE_WHEEL_SPECS:
        if spec[0] == prefix:
            return spec
    return None


def list_lib_wheels() -> list[Path]:
    if not LIBS_DIR.is_dir():
        return []
    return sorted(LIBS_DIR.glob("*.whl"))


def wheels_for_current_platform(
    wheels: Optional[Iterable[Path]] = None,
) -> tuple[list[Path], list[str]]:
    """
    按当前操作系统筛选可安装的 wheel。

    - Linux / macOS：仅 engine_core / engine_api / enginebridge
    - Windows：上述 + bee_uiautomation / auto_engine_desktop 等 Windows 专用包
  """
    all_wheels = list(wheels) if wheels is not None else list_lib_wheels()
    install: list[Path] = []
    skipped: list[str] = []

    for whl in all_wheels:
        prefix = _wheel_prefix(whl)
        if prefix in WINDOWS_ONLY_WHEEL_PREFIXES:
            if is_windows_platform():
                install.append(whl)
            else:
                skipped.append(whl.name)
            continue
        if prefix in CROSS_PLATFORM_WHEEL_PREFIXES:
            install.append(whl)
            continue
        if is_windows_platform():
            install.append(whl)
        else:
            skipped.append(whl.name)

    return install, skipped


def _needs_install(wheels: Iterable[Path]) -> bool:
    for whl in wheels:
        spec = _spec_for_wheel(whl)
        if not spec:
            continue
        _prefix, import_name, dist_name = spec
        if not _is_importable(import_name):
            return True
        expected = _wheel_version(whl)
        installed = _installed_version(dist_name)
        if expected and installed and installed != expected:
            return True
    return False


def install_libs_from_dir(wheels: Optional[list[Path]] = None, quiet: bool = True) -> None:
    """从 backend/libs 安装当前平台适用的 wheel。"""
    all_wheels = wheels if wheels is not None else list_lib_wheels()
    to_install, skipped = wheels_for_current_platform(all_wheels)

    if skipped:
        platform_label = "Windows" if is_windows_platform() else sys.platform
        print(
            f"[bootstrap] 当前平台 ({platform_label}) 跳过 Windows 专用 / 非 engine wheel: "
            + ", ".join(skipped)
        )

    if not to_install:
        if all_wheels:
            print(f"[bootstrap] {LIBS_DIR} 无适用于当前平台的 wheel，跳过安装")
        else:
            print(f"[bootstrap] {LIBS_DIR} 无 wheel 文件，跳过 engine 依赖安装")
        return

    args = [sys.executable, "-m", "pip", "install"]
    if quiet:
        args.append("--quiet")
    # 非 Windows 仅装本地 engine wheel，避免 METADATA 拉起 pywin32 等 Windows 依赖
    if not is_windows_platform():
        args.append("--no-deps")
    args.extend(str(w) for w in to_install)

    print(f"[bootstrap] 正在安装 backend/libs 依赖 ({len(to_install)} 个 wheel)...")
    subprocess.run(args, check=True, cwd=str(BACKEND_ROOT))
    print("[bootstrap] backend/libs 依赖安装完成")


def ensure_libs_installed(*, force: bool = False) -> None:
    """
    启动入口：校验 Python 3.9，检查 engine_* 是否可用，必要时从 libs 安装。
    """
    check_python_version()
    all_wheels = list_lib_wheels()
    wheels, _skipped = wheels_for_current_platform(all_wheels)
    if not wheels:
        return

    import_names = [spec[1] for spec in ENGINE_WHEEL_SPECS]
    missing = [name for name in import_names if not _is_importable(name)]
    if missing:
        print(f"[bootstrap] 未检测到本地包: {', '.join(missing)}")

    if force or _needs_install(wheels):
        install_libs_from_dir(wheels)
    else:
        versions = []
        for _prefix, import_name, dist_name in ENGINE_WHEEL_SPECS:
            if _is_importable(import_name):
                v = _installed_version(dist_name)
                if v:
                    versions.append(f"{import_name}=={v}")
        if versions:
            print(f"[bootstrap] engine 依赖已就绪: {', '.join(versions)}")


if __name__ == "__main__":
    ensure_libs_installed()

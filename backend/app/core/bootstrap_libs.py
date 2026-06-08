"""
启动时检查 Python 3.9，并从 backend/libs 安装本地 wheel 依赖（engine_*）。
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

# wheel 文件名前缀 -> (Python import 名, pip 发行版名)
ENGINE_WHEEL_SPECS: tuple[tuple[str, str, str], ...] = (
    ("engine_core", "engine_core", "engine_core"),
    ("engine_api", "engine_api", "engine_api"),
    ("enginebridge", "engine_bridge", "engineBridge"),
)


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


def _spec_for_wheel(wheel_path: Path) -> Optional[tuple[str, str, str]]:
    prefix = wheel_path.name.split("-")[0]
    for spec in ENGINE_WHEEL_SPECS:
        if spec[0] == prefix:
            return spec
    return None


def list_lib_wheels() -> list[Path]:
    if not LIBS_DIR.is_dir():
        return []
    return sorted(LIBS_DIR.glob("*.whl"))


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
    """从 backend/libs 安装全部 wheel。"""
    wheels = wheels if wheels is not None else list_lib_wheels()
    if not wheels:
        print(f"[bootstrap] {LIBS_DIR} 无 wheel 文件，跳过 engine 依赖安装")
        return

    args = [sys.executable, "-m", "pip", "install"]
    if quiet:
        args.append("--quiet")
    args.extend(str(w) for w in wheels)

    print(f"[bootstrap] 正在安装 backend/libs 依赖 ({len(wheels)} 个 wheel)...")
    subprocess.run(args, check=True, cwd=str(BACKEND_ROOT))
    print("[bootstrap] backend/libs 依赖安装完成")


def ensure_libs_installed(*, force: bool = False) -> None:
    """
    启动入口：校验 Python 3.9，检查 engine_* 是否可用，必要时从 libs 安装。
    """
    check_python_version()
    wheels = list_lib_wheels()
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

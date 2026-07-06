"""bootstrap_libs 平台 wheel 筛选测试。"""

from pathlib import Path

from app.core import bootstrap_libs as bl


def _whl(name: str) -> Path:
    return Path(name)


def test_linux_only_installs_engine_wheels(monkeypatch):
    monkeypatch.setattr(bl, "is_windows_platform", lambda: False)
    wheels = [
        _whl("engine_core-0.0.34-py3-none-any.whl"),
        _whl("engine_api-0.0.34-py3-none-any.whl"),
        _whl("enginebridge-0.0.34-py3-none-any.whl"),
        _whl("bee_uiautomation-1.1.0-py3-none-any.whl"),
        _whl("auto_engine_desktop-1.0.0-py3-none-any.whl"),
    ]
    install, skipped = bl.wheels_for_current_platform(wheels)
    assert [w.name for w in install] == [
        "engine_core-0.0.34-py3-none-any.whl",
        "engine_api-0.0.34-py3-none-any.whl",
        "enginebridge-0.0.34-py3-none-any.whl",
    ]
    assert "bee_uiautomation-1.1.0-py3-none-any.whl" in skipped
    assert "auto_engine_desktop-1.0.0-py3-none-any.whl" in skipped


def test_windows_installs_all_known_wheels(monkeypatch):
    monkeypatch.setattr(bl, "is_windows_platform", lambda: True)
    wheels = [
        _whl("engine_core-0.0.34-py3-none-any.whl"),
        _whl("bee_uiautomation-1.1.0-py3-none-any.whl"),
    ]
    install, skipped = bl.wheels_for_current_platform(wheels)
    assert len(install) == 2
    assert skipped == []

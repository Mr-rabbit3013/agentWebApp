"""Robot → Worker 回调：拉取 init_command。"""

from __future__ import annotations

from typing import Any

from engine_api.remote.remote_controller import called_remote_function
from engine_api.remote.remote_object import RemoteObject


class SessionRemoteBridge(RemoteObject):
    """注册 get_init_command 供 Robot 回调（对齐 robot-rpc-session-README §7.2.2）。"""

    def __init__(self) -> None:
        self.cls_name = "SessionRemoteBridge"
        self.package_name = "game_hall.session_module"
        super().__init__(self.package_name, self.cls_name)
        self._init_commands: dict[str, dict[str, Any]] = {}

    def set_init_command(self, session_id: str, init_command: dict[str, Any]) -> None:
        self._init_commands[str(session_id)] = dict(init_command)

    def clear_init_command(self, session_id: str) -> None:
        self._init_commands.pop(str(session_id), None)

    @called_remote_function
    def get_init_command(self, session_id: str, robot_role_id: str) -> dict[str, Any]:
        _ = robot_role_id
        cmd = self._init_commands.get(str(session_id))
        if not cmd:
            return {"code": 2002, "message": "init command not cached", "data": None}
        return {"code": 0, "message": "ok", "data": {"init_command": cmd}}

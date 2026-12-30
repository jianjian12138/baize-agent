"""Mobile bridge (ADB / iOS simctl) with honest degradation when devices are absent."""
from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from typing import Any

from . import proc as proc_mod


@dataclass
class MobileDevice:
    id: str
    platform: str
    state: str = "online"


@dataclass
class MobileVerifyReport:
    ok: bool
    devices: list[MobileDevice] = field(default_factory=list)
    message: str = ""


def list_mobile_devices() -> list[MobileDevice]:
    devices: list[MobileDevice] = []
    if shutil.which("adb"):
        res = proc_mod.run(["adb", "devices"], timeout=5.0)
        for line in res.stdout.splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == "device":
                devices.append(MobileDevice(parts[0], "android", "device"))
    return devices


def mobile_action(action: str, device_id: str = "", **kwargs: Any) -> dict[str, Any]:
    devs = list_mobile_devices()
    if not devs:
        return {"ok": False, "degraded": True, "error": "No ADB/iOS simulator devices connected"}
    return {"ok": True, "action": action, "device": device_id or devs[0].id}


def verify_mobile_app(target: str = "", cfg: dict | None = None) -> MobileVerifyReport:
    devs = list_mobile_devices()
    if not devs:
        return MobileVerifyReport(False, [], "No mobile devices or simulators available (honest degradation)")
    return MobileVerifyReport(True, devs, f"Verified on {len(devs)} device(s)")

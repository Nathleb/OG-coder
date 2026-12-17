"""Machine profiles (MAC-3): editable, saved, several can coexist."""

from __future__ import annotations

import json
import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class MachineProfile(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    id: str = "cdlc-1035"
    name: str = "CDLC 1035 (Grbl 1.1f, servo)"
    width: float = Field(300.0, gt=0, description="Work area X in mm ($130)")
    height: float = Field(210.0, gt=0, description="Work area Y in mm ($131)")
    pen_down: str = "M3 S1000"
    pen_up: str = "M5"
    servo_max: int = Field(1000, gt=0, description="Highest S of M3 ($30); a layer's S stays below")
    servo_dwell: float = Field(0.2, ge=0, description="G4 P after each M3 and M5, in s")
    feed: float = Field(1500.0, gt=0, description="Drawing speed, mm/min")
    travel_speed: float = Field(3000.0, gt=0, description="G0 speed ($110), mm/min, for estimates")


DEFAULT_PROFILE = MachineProfile()


def config_dir() -> Path:
    base = os.environ.get("OG_CODER_CONFIG_DIR")
    if base:
        return Path(base)
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else Path.home() / ".config") / "og-coder"


class ProfileStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config_dir() / "profiles.json"

    def all(self) -> list[MachineProfile]:
        if not self.path.exists():
            return [DEFAULT_PROFILE]
        data = json.loads(self.path.read_text(encoding="utf-8"))
        profiles = [MachineProfile.model_validate(p) for p in data]
        return profiles or [DEFAULT_PROFILE]

    def get(self, profile_id: str | None) -> MachineProfile:
        profiles = self.all()
        for p in profiles:
            if p.id == profile_id:
                return p
        return profiles[0]

    def save(self, profile: MachineProfile) -> list[MachineProfile]:
        profiles = [p for p in self.all() if p.id != profile.id] + [profile]
        self._write(profiles)
        return profiles

    def delete(self, profile_id: str) -> list[MachineProfile]:
        profiles = [p for p in self.all() if p.id != profile_id]
        self._write(profiles)
        return profiles or [DEFAULT_PROFILE]

    def _write(self, profiles: list[MachineProfile]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = [p.model_dump() for p in profiles]
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

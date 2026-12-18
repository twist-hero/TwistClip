"""Plan limits as data.

Services read an ``Entitlements`` instance; the UI renders from the same object.
A limit therefore cannot be displayed in one place and enforced in another, which
is exactly the failure mode the reference has (a selector list in the client, a
constant in the server, a third copy in the preset catalogue).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Entitlements:
    plan: str
    max_input_seconds: int
    max_output_height: int
    watermark: bool
    dubbing: bool
    batch_size: int
    seats: int
    monthly_render_minutes: int | None
    max_clips_per_project: int

    def allows_height(self, height: int) -> bool:
        return height <= self.max_output_height

    def allows_duration(self, seconds: float) -> bool:
        return seconds <= self.max_input_seconds

    def as_dict(self) -> dict[str, object]:
        return {
            "plan": self.plan,
            "max_input_seconds": self.max_input_seconds,
            "max_output_height": self.max_output_height,
            "watermark": self.watermark,
            "dubbing": self.dubbing,
            "batch_size": self.batch_size,
            "seats": self.seats,
            "monthly_render_minutes": self.monthly_render_minutes,
            "max_clips_per_project": self.max_clips_per_project,
        }


ENTITLEMENTS: dict[str, Entitlements] = {
    "free": Entitlements(
        plan="free",
        max_input_seconds=1800,
        max_output_height=720,
        watermark=True,
        dubbing=False,
        batch_size=1,
        seats=1,
        monthly_render_minutes=30,
        max_clips_per_project=3,
    ),
    "creator": Entitlements(
        plan="creator",
        max_input_seconds=7200,
        max_output_height=1080,
        watermark=False,
        dubbing=False,
        batch_size=10,
        seats=1,
        monthly_render_minutes=600,
        max_clips_per_project=12,
    ),
    "studio": Entitlements(
        plan="studio",
        max_input_seconds=21600,
        max_output_height=2160,
        watermark=False,
        dubbing=True,
        batch_size=100,
        seats=10,
        monthly_render_minutes=None,
        max_clips_per_project=24,
    ),
    "enterprise": Entitlements(
        plan="enterprise",
        max_input_seconds=43200,
        max_output_height=2160,
        watermark=False,
        dubbing=True,
        batch_size=1000,
        seats=500,
        monthly_render_minutes=None,
        max_clips_per_project=40,
    ),
}


def for_plan(plan: str | None) -> Entitlements:
    return ENTITLEMENTS.get((plan or "free").lower(), ENTITLEMENTS["free"])

"""TWISTCLIP — long video to captioned short clips.

Public surface of the domain package is re-exported here so callers never reach
into submodules for the types they need.
"""

from twistclip import net
from twistclip.domain.models import (
    AudioPlan,
    AudioSettings,
    BrandKit,
    Canvas,
    CaptionCue,
    CaptionPlan,
    CaptionSettings,
    Clip,
    ClipState,
    CropPlan,
    CropPoint,
    CropSettings,
    Job,
    JobStatus,
    OutputPlan,
    OverlaySpec,
    Project,
    ProjectStatus,
    Render,
    RenderPlan,
    Segment,
    Source,
    SourceRef,
    Speaker,
    Transcript,
    Word,
)
from twistclip.domain.errors import (
    Conflict,
    EntitlementError,
    MediaError,
    NotFound,
    TwistclipError,
    ValidationError,
)
from twistclip.domain.entitlements import ENTITLEMENTS, Entitlements, for_plan

# Before anything goes online: keys must not follow a redirect to another server.
net.install()

__all__ = [
    "AudioPlan",
    "AudioSettings",
    "BrandKit",
    "Canvas",
    "CaptionCue",
    "CaptionPlan",
    "CaptionSettings",
    "Clip",
    "ClipState",
    "CropPlan",
    "CropPoint",
    "CropSettings",
    "Job",
    "JobStatus",
    "OutputPlan",
    "OverlaySpec",
    "Project",
    "ProjectStatus",
    "Render",
    "RenderPlan",
    "Segment",
    "Source",
    "SourceRef",
    "Speaker",
    "Transcript",
    "Word",
    "Conflict",
    "EntitlementError",
    "MediaError",
    "NotFound",
    "TwistclipError",
    "ValidationError",
    "ENTITLEMENTS",
    "Entitlements",
    "for_plan",
]

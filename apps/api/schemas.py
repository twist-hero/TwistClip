"""Request and response models for the HTTP surface.

Kept separate from ``twistclip.domain.models`` on purpose: the domain describes
what a clip *is*, these describe what a client may *send*. Conflating the two is
how an API ends up letting a client set ``idx`` or ``created_at``.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from twistclip.domain.models import ClipState, ProjectOptions


class CaptionCueIn(BaseModel):
    """One hand-edited caption cue, in milliseconds from the clip start."""

    model_config = ConfigDict(extra="ignore")

    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=300)

    @model_validator(mode="after")
    def _ordered(self) -> "CaptionCueIn":
        if self.end_ms <= self.start_ms:
            raise ValueError("caption cue end_ms must be greater than start_ms")
        return self


class CaptionCuesPut(BaseModel):
    """Replace a clip's caption cues; ``cues: null`` resets to the transcript."""

    model_config = ConfigDict(extra="ignore")

    cues: list[CaptionCueIn] | None = Field(default=None, max_length=2000)


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str | None = None
    url: str | None = None
    path: str | None = None
    source_id: str | None = None
    options: ProjectOptions | None = None
    analyse: bool = True
    live_seconds: int | None = Field(default=None, ge=10, le=3600)


class ProjectBatchItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str | None = None
    url: str | None = None
    path: str | None = None
    source_id: str | None = None
    live_seconds: int | None = Field(default=None, ge=10, le=3600)


class ProjectBatchCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    items: list[ProjectBatchItem] | None = None
    urls: list[str] | None = None
    paths: list[str] | None = None
    options: ProjectOptions | None = None
    analyse: bool = True


class ProjectPatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str | None = None
    options: ProjectOptions | None = None


class AnalyseRequest(BaseModel):
    """Re-run analysis, optionally supplying the link or file again."""

    model_config = ConfigDict(extra="ignore")

    url: str | None = None
    path: str | None = None
    live_seconds: int | None = Field(default=None, ge=10, le=3600)
    scoring_only: bool = False


class LookRequest(BaseModel):
    """The choices on the Make clips screen, before a project exists."""

    options: ProjectOptions = Field(default_factory=ProjectOptions)
    mode: Literal["clips", "shorten", "split"] = "clips"
    source_id: str | None = None
    # Brand style that is being edited and is not saved yet.
    brand: BrandPatch | None = None


class CaptionDraft(BaseModel):
    """The editor's unsaved state, to see its captions before saving."""

    model_config = ConfigDict(extra="ignore")

    state: ClipState
    headline: str | None = None


class ClipPatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str | None = None
    headline: str | None = None
    state: ClipState | None = None


class RenderRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    clip_ids: list[str] | None = None
    short_side: int = Field(default=1080, ge=360, le=2160)
    preview: bool = False


class PackageRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    mode: Literal["zip", "join"] = "zip"
    clip_ids: list[str] | None = None
    short_side: int | None = Field(default=None, ge=360, le=2160)
    name: str | None = None


class ClipPostWrite(BaseModel):
    fresh: bool = False


class ClipPostPut(BaseModel):
    description: str = Field(default="", max_length=5000)
    hashtags: list[str] | str = Field(default_factory=list)


class BrandPatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    logo_path: str | None = None
    logo_position: Literal["top-left", "top-right", "bottom-left", "bottom-right", "center"] | None = None
    logo_scale: float | None = Field(default=None, gt=0.0, le=1.0)
    primary: str | None = None
    accent: str | None = None
    background: str | None = None
    caption_font: str | None = None
    watermark_text: str | None = None
    extras: dict[str, Any] | None = None


class ErrorBody(BaseModel):
    code: str
    message: str
    retryable: bool = False
    detail: Any | None = None
    request_id: str | None = None

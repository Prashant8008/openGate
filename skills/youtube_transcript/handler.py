"""youtube_transcript: fetch a YouTube video's captions as text.

Only youtube.com is contacted (the video ID is validated), so no SSRF guard is
needed. The transcript library is synchronous, so it runs in a worker thread.
Note: YouTube blocks many cloud-provider IPs; this works from home/office IPs,
and on a server may need a proxy (see youtube-transcript-api docs).
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import parse_qs, urlsplit

import anyio.to_thread
from mcp.server.mcpserver.exceptions import ToolError
from youtube_transcript_api import (
    AgeRestricted,
    CouldNotRetrieveTranscript,
    InvalidVideoId,
    IpBlocked,
    NoTranscriptFound,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
    YouTubeTranscriptApi,
)

from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

MAX_OUTPUT_CHARS = 80_000
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com", "www.youtube-nocookie.com"}


def parse_video_id(video: str) -> str:
    video = video.strip()
    if _VIDEO_ID.match(video):
        return video
    if "://" not in video:
        video = "https://" + video
    parts = urlsplit(video)
    host = (parts.hostname or "").lower()
    candidate = ""
    if host in ("youtu.be", "www.youtu.be"):
        candidate = parts.path.lstrip("/").split("/", 1)[0]
    elif host in _YOUTUBE_HOSTS:
        if parts.path == "/watch":
            candidate = parse_qs(parts.query).get("v", [""])[0]
        else:
            segments = [s for s in parts.path.split("/") if s]
            if len(segments) >= 2 and segments[0] in ("shorts", "embed", "live", "v"):
                candidate = segments[1]
    if not _VIDEO_ID.match(candidate):
        raise ToolError("Give a YouTube video URL (youtube.com/watch?v=..., youtu.be/..., /shorts/...) or an 11-character video ID.")
    return candidate


def _format_time(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _fetch_transcript(video_id: str, languages: list[str]) -> tuple[Any, list[str]]:
    """Return (fetched transcript, available language codes)."""
    api = YouTubeTranscriptApi()
    transcripts = api.list(video_id)
    available = [f"{t.language_code}{' (auto)' if t.is_generated else ''}" for t in transcripts]
    try:
        chosen = transcripts.find_transcript(languages)
    except NoTranscriptFound:
        chosen = next(iter(transcripts), None)
        if chosen is None:
            raise
    return chosen.fetch(), available


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="get_youtube_transcript",
        description=(
            "Get the transcript (captions) of a YouTube video from its URL or video ID. "
            "languages is a comma-separated preference list such as 'en' or 'hi,en'; if none match, "
            "the first available transcript is returned. Set timestamps=true to prefix lines with times. "
            f"{SKILL.cost_text}"
        ),
    )
    async def get_youtube_transcript(video: str, languages: str = "en", timestamps: bool = False) -> str:
        user = SKILL.require_user(get_current_user)
        video_id = parse_video_id(video)
        wanted = [code.strip() for code in languages.split(",") if code.strip()] or ["en"]

        try:
            fetched, available = await anyio.to_thread.run_sync(
                _fetch_transcript, video_id, wanted, abandon_on_cancel=True
            )
        except (TranscriptsDisabled, NoTranscriptFound) as exc:
            raise ToolError("This video has no transcripts or captions available.") from exc
        except (VideoUnavailable, InvalidVideoId) as exc:
            raise ToolError("That video is unavailable or the ID is wrong.") from exc
        except AgeRestricted as exc:
            raise ToolError("That video is age-restricted, so its transcript can't be read.") from exc
        except (RequestBlocked, IpBlocked) as exc:
            raise ToolError("YouTube is blocking requests from this server right now. Try again later.") from exc
        except CouldNotRetrieveTranscript as exc:
            raise ToolError(f"Could not retrieve the transcript ({exc.__class__.__name__}).") from exc

        if timestamps:
            lines = [f"[{_format_time(s.start)}] {s.text}" for s in fetched.snippets]
            text = "\n".join(lines)
        else:
            text = " ".join(s.text.replace("\n", " ") for s in fetched.snippets)
            text = re.sub(r"\s+", " ", text).strip()
        if not text:
            raise ToolError("The transcript is empty.")

        truncated = len(text) > MAX_OUTPUT_CHARS
        if truncated:
            text = text[:MAX_OUTPUT_CHARS].rsplit(" ", 1)[0] + "\n\n_[Transcript truncated]_"

        kind = "auto-generated" if fetched.is_generated else "manual"
        header = (
            f"# YouTube transcript\n\nVideo: https://www.youtube.com/watch?v={video_id}\n"
            f"Language: {fetched.language} ({fetched.language_code}, {kind}). "
            f"Available: {', '.join(available)}.\n\n"
        )
        footer = await SKILL.charge(deduct_credits, user)
        return header + text + footer

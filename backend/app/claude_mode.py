"""Optional: let Claude Haiku decide votes and levels instead of the free rules.

Off by default. Turn it on in .env with both:
    AI_MODE=claude
    ANTHROPIC_API_KEY=...

One request per search (up to MAX_MENTIONS mentions and MAX_VIDEOS videos),
with a JSON schema so the answer always parses. If anything goes wrong (no
key, SDK not installed, network error, rate limit, a refusal, a cut-off
answer), it returns None and the search uses the free rules instead, so
Claude mode can never break a search.
"""

import json
import logging
from dataclasses import dataclass, field

from app.config import Settings

log = logging.getLogger(__name__)

MODEL = "claude-haiku-5-5"
MAX_MENTIONS = 60
MAX_VIDEOS = 30
SNIPPET_CHARS = 300
VOTES = ("for", "against", "none")
LEVELS = ("beginner", "intermediate", "advanced", "unclear")

SYSTEM = (
    "You help rank YouTube tutorials by what real people said about them. "
    "For each mention, decide if the person recommends the video (for), warns against it "
    "(against: outdated, wrong, confusing, avoid), or neither (none). Someone promoting "
    "their own video counts as none. For each video, decide who it is for from its title "
    "and what people said: beginner, intermediate, advanced, or unclear when it doesn't say "
    "or the topic has no levels (for example fixing one error)."
)

SCHEMA = {
    "type": "object",
    "properties": {
        "mentions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "vote": {"type": "string", "enum": list(VOTES)}},
                "required": ["id", "vote"],
                "additionalProperties": False,
            },
        },
        "videos": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "level": {"type": "string", "enum": list(LEVELS)}},
                "required": ["id", "level"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["mentions", "videos"],
    "additionalProperties": False,
}


@dataclass
class ClaudeLabels:
    votes: dict[int, str] = field(default_factory=dict)  # position in the mentions list -> vote
    levels: dict[str, str] = field(default_factory=dict)  # video ID -> level
    model: str = MODEL


def is_on(settings: Settings) -> bool:
    return settings.ai_mode.strip().lower() == "claude" and bool(settings.anthropic_api_key)


def make_client(settings: Settings):
    """The async Anthropic client, or None when the SDK isn't installed (pip install -r requirements-ai.txt)."""
    try:
        import anthropic
    except ImportError:
        log.warning("claude mode: the anthropic package isn't installed, using the free rules")
        return None
    return anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)


def _prompt(query: str, mentions: list[str], videos: dict[str, str]) -> str:
    lines = [f"Search: {query}", "", "Mentions:"]
    lines += [f"[{i}] {' '.join(text.split())[:SNIPPET_CHARS]}" for i, text in enumerate(mentions)]
    lines += ["", "Videos:"]
    lines += [f"[{i}] {title}" for i, title in enumerate(videos.values())]
    return "\n".join(lines)


async def label(
    query: str, mentions: list[str], videos: dict[str, str], *, settings: Settings, client=None
) -> ClaudeLabels | None:
    """Votes for mentions (by position) and levels for videos (by ID). None means: use the rules."""
    if not is_on(settings) or not (mentions or videos):
        return None
    client = client or make_client(settings)
    if client is None:
        return None
    mentions = mentions[:MAX_MENTIONS]
    video_ids = list(videos)[:MAX_VIDEOS]
    videos = {i: videos[i] or "(no title)" for i in video_ids}

    try:
        import anthropic

        api_errors: tuple[type[BaseException], ...] = (anthropic.APIError,)
    except ImportError:  # a test's fake client
        api_errors = ()
    try:
        response = await client.messages.create(
            model=MODEL,
            max_tokens=4000,
            system=SYSTEM,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": _prompt(query, mentions, videos)}],
        )
    except api_errors as error:  # rate limit, network, bad key... the SDK already retried twice
        log.warning("claude mode: %s, using the free rules", type(error).__name__)
        return None

    if response.stop_reason != "end_turn":  # refusal or cut off: don't trust a partial answer
        log.warning("claude mode: stopped with %s, using the free rules", response.stop_reason)
        return None
    try:
        text = next(block.text for block in response.content if block.type == "text")
        data = json.loads(text)
    except (StopIteration, ValueError):
        log.warning("claude mode: answer wasn't JSON, using the free rules")
        return None

    labels = ClaudeLabels()
    for item in data.get("mentions", []):
        if isinstance(item.get("id"), int) and 0 <= item["id"] < len(mentions) and item.get("vote") in VOTES:
            labels.votes[item["id"]] = item["vote"]
    for item in data.get("videos", []):
        if isinstance(item.get("id"), int) and 0 <= item["id"] < len(video_ids) and item.get("level") in LEVELS:
            labels.levels[video_ids[item["id"]]] = item["level"]
    return labels

"""Load topics.yaml and pick the topic a query belongs to."""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

TOPICS_FILE = Path(__file__).with_name("topics.yaml")
DEFAULT = "default"
_LISTS = ("stackexchange_sites", "subreddits", "discourse_forums", "awesome_lists")


@dataclass(frozen=True)
class Topic:
    name: str
    keywords: tuple[str, ...] = ()
    stackexchange_sites: tuple[str, ...] = ()
    subreddits: tuple[str, ...] = ()
    discourse_forums: tuple[str, ...] = ()
    awesome_lists: tuple[str, ...] = ()


@dataclass(frozen=True)
class TopicMap:
    topics: dict[str, Topic] = field(default_factory=dict)
    default: Topic = Topic(DEFAULT)

    def get(self, name: str | None) -> Topic:
        """The named topic, or the default one if the name isn't in the map."""
        return self.topics.get(name or "", self.default)

    def detect(self, query: str) -> Topic:
        """The topic whose keywords appear most often in the query, else the default.

        Keywords match whole words, so "ui" matches "ui design" but not "build".
        """
        text = query.lower()
        best, best_hits = self.default, 0
        for topic in self.topics.values():
            hits = sum(1 for k in topic.keywords if re.search(rf"(?<!\w){re.escape(k)}(?!\w)", text))
            if hits > best_hits:
                best, best_hits = topic, hits
        return best


def parse_topics(data: dict) -> TopicMap:
    """Build a TopicMap from the YAML data. A list a topic leaves out comes from default."""
    raw_default = data.get(DEFAULT) or {}
    default = Topic(DEFAULT, **{k: tuple(raw_default.get(k) or ()) for k in _LISTS})

    topics = {}
    for name, raw in (data.get("topics") or {}).items():
        raw = raw or {}
        lists = {k: tuple(raw[k]) if raw.get(k) is not None else getattr(default, k) for k in _LISTS}
        keywords = tuple(k.lower() for k in raw.get("keywords") or ())
        topics[name] = Topic(name, keywords=keywords, **lists)
    return TopicMap(topics=topics, default=default)


@lru_cache
def load_topics(path: Path = TOPICS_FILE) -> TopicMap:
    return parse_topics(yaml.safe_load(path.read_text(encoding="utf-8")) or {})

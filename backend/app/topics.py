"""Load topics.yaml and pick the topic a query belongs to."""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

TOPICS_FILE = Path(__file__).with_name("topics.yaml")
TECH_WORDS_FILE = Path(__file__).with_name("tech_words.txt")
DEFAULT = "default"
PROGRAMMING = "programming"  # where a query with a tech word ("regex", "nginx") goes when no topic matched
_LISTS = ("stackexchange_sites", "subreddits", "discourse_forums", "awesome_lists")


@dataclass(frozen=True)
class Topic:
    name: str
    keywords: tuple[str, ...] = ()
    stackexchange_sites: tuple[str, ...] = ()
    subreddits: tuple[str, ...] = ()
    discourse_forums: tuple[str, ...] = ()
    awesome_lists: tuple[str, ...] = ()
    tech: bool = False  # programming communities (Hacker News, dev.to) only search tech topics
    changes_fast: bool = False  # old videos go out of date (software, games, taxes); see ranker.age_factor


@dataclass(frozen=True)
class TopicMap:
    topics: dict[str, Topic] = field(default_factory=dict)
    default: Topic = Topic(DEFAULT)
    tech_words: frozenset[str] = frozenset()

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
        if best is self.default and PROGRAMMING in self.topics and set(re.findall(r"[a-z0-9+#.]+", text)) & self.tech_words:
            return self.topics[PROGRAMMING]
        return best


def parse_topics(data: dict, tech_words: frozenset[str] = frozenset()) -> TopicMap:
    """Build a TopicMap from the YAML data. A list a topic leaves out comes from default."""
    raw_default = data.get(DEFAULT) or {}
    default = Topic(DEFAULT, **{k: tuple(raw_default.get(k) or ()) for k in _LISTS}, tech=bool(raw_default.get("tech")),
                    changes_fast=bool(raw_default.get("changes_fast")))

    topics = {}
    for name, raw in (data.get("topics") or {}).items():
        raw = raw or {}
        lists = {k: tuple(raw[k]) if raw.get(k) is not None else getattr(default, k) for k in _LISTS}
        keywords = tuple(k.lower() for k in raw.get("keywords") or ())
        topics[name] = Topic(name, keywords=keywords, **lists, tech=bool(raw.get("tech")),
                             changes_fast=bool(raw.get("changes_fast")))
    return TopicMap(topics=topics, default=default, tech_words=frozenset(tech_words))


@lru_cache
def load_topics(path: Path = TOPICS_FILE) -> TopicMap:
    words = frozenset(
        line.strip().lower() for line in TECH_WORDS_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    )
    return parse_topics(yaml.safe_load(path.read_text(encoding="utf-8")) or {}, words)

"""
rss_monitor.py — Real-time RSS News Feed Monitor
Streams live news headlines into the feed. Does NOT auto-fact-check.
Users click "Fact-Check This" on individual articles to trigger Gemini.
"""

import asyncio
import datetime
import feedparser
import hashlib

RSS_FEEDS = [
    {"name": "BBC News",       "url": "http://feeds.bbci.co.uk/news/rss.xml"},
    {"name": "Reuters",        "url": "https://feeds.reuters.com/reuters/topNews"},
    {"name": "AP News",        "url": "https://feeds.apnews.com/rss/apf-topnews"},
    {"name": "Science Daily",  "url": "https://www.sciencedaily.com/rss/all.xml"},
    {"name": "Al Jazeera",     "url": "https://www.aljazeera.com/xml/rss/all.xml"},
    {"name": "NPR News",       "url": "https://feeds.npr.org/1001/rss.xml"},
]

POLL_INTERVAL_SECONDS = 60
MAX_FEED_SIZE = 60

seen_ids = set()


def _article_id(entry, feed_name):
    raw = entry.get("id") or entry.get("link") or (feed_name + entry.get("title", ""))
    return hashlib.md5(raw.encode()).hexdigest()


def _parse_date(entry):
    for field in ("published_parsed", "updated_parsed"):
        t = entry.get(field)
        if t:
            try:
                return datetime.datetime(t[0], t[1], t[2], t[3], t[4], t[5]).isoformat()
            except Exception:
                pass
    return datetime.datetime.utcnow().isoformat()


async def stream_rss_feeds(posts_db: list, post_id_ref: list):
    """
    Polls all RSS feeds every POLL_INTERVAL_SECONDS.
    Articles appear in the feed immediately — Gemini is NOT called automatically.
    """
    print(f"[RSS Monitor] Starting — polling {len(RSS_FEEDS)} feeds every {POLL_INTERVAL_SECONDS}s (no auto-fact-check)")

    while True:
        for feed_info in RSS_FEEDS:
            try:
                await _poll_feed(feed_info, posts_db, post_id_ref)
            except Exception as e:
                print(f"[RSS Monitor] Error polling {feed_info['name']}: {e}")
            await asyncio.sleep(1)

        print(f"[RSS Monitor] Cycle done. {len(posts_db)} articles in feed. Next in {POLL_INTERVAL_SECONDS}s...")
        await asyncio.sleep(POLL_INTERVAL_SECONDS)


async def _poll_feed(feed_info: dict, posts_db: list, post_id_ref: list):
    loop = asyncio.get_event_loop()
    parsed = await loop.run_in_executor(None, feedparser.parse, feed_info["url"])

    new_entries = []
    for entry in parsed.entries[:10]:
        art_id = _article_id(entry, feed_info["name"])
        if art_id in seen_ids:
            continue
        seen_ids.add(art_id)

        title = entry.get("title", "").strip()
        link  = entry.get("link", "")
        if not title:
            continue

        new_entries.append({"title": title, "link": link, "date": _parse_date(entry)})

    for article in reversed(new_entries):
        if len(posts_db) >= MAX_FEED_SIZE:
            posts_db.pop()

        posts_db.insert(0, {
            "id":        post_id_ref[0],
            "content":   article["title"],
            "username":  feed_info["name"],
            "timestamp": article["date"],
            "source":    "rss",
            "url":       article["link"],
            "feed_name": feed_info["name"],
            "bot_reply": None,   # populated only when user clicks Fact-Check
        })
        post_id_ref[0] += 1

    if new_entries:
        print(f"[RSS Monitor] {feed_info['name']}: +{len(new_entries)} articles")

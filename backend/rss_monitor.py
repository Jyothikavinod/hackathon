import asyncio
import feedparser
import datetime
from . import bot  # Bot analysis logic

FEEDS = {
    "BBC News": "http://feeds.bbci.co.uk/news/rss.xml",
    "Reuters": "https://www.reutersagency.com/feed/",
    "AP News": "https://apnews.com/rss/all",
    "Science Daily": "https://www.sciencedaily.com/rss/all.xml",
    "Al Jazeera": "https://www.aljazeera.com/xml/rss/all.xml",
    "NPR": "https://feeds.npr.org/1001/rss.xml"
}

# "High Importance" keywords that trigger AUTOMATIC fact-checking
# to provide immediate True/False verdicts for the user
AUTO_CHECK_KEYWORDS = [
    "crisis", "illegal", "breaking", "proven", "hoax", "scam", 
    "verified", "flee", "attack", "death", "official", "confirmed",
    "discovery", "breakthrough", "scandal", "exposed", "warning",
    "arrested", "emergency", "treat", "cure", "prevent"
]


async def stream_rss_feeds(posts_db: list, post_id_ref: list):
    """
    Background task to poll RSS feeds and ingest them.
    Implements Automated Decisive Fact-Checking for 'High Importance' claims.
    """
    print("[RSS Monitor] Starting — polling 6 feeds every 60s")
    
    seen_links = set()

    while True:
        for name, url in FEEDS.items():
            try:
                # Use asyncio.to_thread for blocking feedparsing
                feed = await asyncio.to_thread(feedparser.parse, url)
                
                # Check if parsing succeeded
                if not hasattr(feed, 'entries'):
                    continue

                new_count = 0
                for entry in feed.entries[:10]: # Check last 10
                    link = getattr(entry, 'link', None)
                    if not link or link in seen_links:
                        continue
                    
                    seen_links.add(link)
                    title = getattr(entry, 'title', "Untitled Article")
                    
                    # Create the post
                    new_post = {
                        "id": post_id_ref[0],
                        "content": title,
                        "username": name,
                        "timestamp": datetime.datetime.now().isoformat(),
                        "source": "rss",
                        "url": link,
                        "feed_name": name,
                        "bot_reply": None,
                    }
                    
                    posts_db.insert(0, new_post)
                    post_id_ref[0] += 1
                    new_count += 1
                    
                    # --- AUTOMATED DECISIVE CHECKING ---
                    # Only auto-check if title matches "High Importance" keywords
                    content_lower = title.lower()
                    should_auto_check = any(k in content_lower for k in AUTO_CHECK_KEYWORDS)
                    
                    if should_auto_check:
                        # Run analysis in background immediately
                        asyncio.create_task(bot.analyze_and_reply(new_post["id"], posts_db))
                
                if new_count > 0:
                    print(f"[RSS Monitor] {name}: +{new_count} articles")

            except Exception as e:
                print(f"[RSS Monitor Error] {name}: {e}")

        await asyncio.sleep(60)

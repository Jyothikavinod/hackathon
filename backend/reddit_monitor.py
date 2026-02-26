import os
import asyncio
import datetime
import praw
from dotenv import load_dotenv

load_dotenv()

REDDIT_CLIENT_ID = os.environ.get("REDDIT_CLIENT_ID")
REDDIT_CLIENT_SECRET = os.environ.get("REDDIT_CLIENT_SECRET")
REDDIT_USER_AGENT = "TruthStream Bot v1.0 by YourUsername"

# Subreddits to monitor — feel free to change these
SUBREDDITS_TO_MONITOR = "worldnews+science+AskScience+explainlikeimfive+technology"

# Max posts to keep in feed to avoid unbounded growth
MAX_FEED_SIZE = 50

def create_reddit_client():
    """Create and return a Reddit (PRAW) read-only client."""
    if not REDDIT_CLIENT_ID or not REDDIT_CLIENT_SECRET:
        return None
    return praw.Reddit(
        client_id=REDDIT_CLIENT_ID,
        client_secret=REDDIT_CLIENT_SECRET,
        user_agent=REDDIT_USER_AGENT,
    )


async def stream_reddit_posts(posts_db: list, post_id_ref: list, bot_analyze_fn):
    """
    Runs in a background thread/task to stream new Reddit submissions
    and inject them into the shared posts_db list.
    post_id_ref is a mutable list holding [current_id_counter] so we can modify it.
    """
    reddit = create_reddit_client()
    if not reddit:
        print("[Reddit Monitor] Skipped — REDDIT_CLIENT_ID or REDDIT_CLIENT_SECRET not set in .env")
        return

    print(f"[Reddit Monitor] Connected! Streaming posts from r/{SUBREDDITS_TO_MONITOR} ...")
    subreddit = reddit.subreddit(SUBREDDITS_TO_MONITOR)

    loop = asyncio.get_event_loop()

    def _stream():
        for submission in subreddit.stream.submissions(skip_existing=True, pause_after=0):
            if submission is None:
                continue
            if len(posts_db) >= MAX_FEED_SIZE:
                posts_db.pop()  # Remove oldest post to keep the feed fresh

            new_post = {
                "id": post_id_ref[0],
                "content": submission.title,
                "username": f"u/{submission.author.name}" if submission.author else "u/[deleted]",
                "timestamp": datetime.datetime.utcfromtimestamp(submission.created_utc).isoformat(),
                "source": "reddit",
                "subreddit": submission.subreddit.display_name,
                "url": f"https://reddit.com{submission.permalink}",
                "bot_reply": None,
            }
            posts_db.insert(0, new_post)
            post_id_ref[0] += 1

            # Trigger async bot analysis from the sync thread
            asyncio.run_coroutine_threadsafe(
                bot_analyze_fn(new_post["id"], posts_db),
                loop
            )

    # Run the blocking PRAW stream in a thread executor to not block event loop
    await loop.run_in_executor(None, _stream)


async def stream_reddit_comments(posts_db: list, post_id_ref: list, bot_analyze_fn):
    """
    Streams new top-level comments from monitored subreddits.
    """
    reddit = create_reddit_client()
    if not reddit:
        return

    print(f"[Reddit Monitor] Streaming comments from r/{SUBREDDITS_TO_MONITOR} ...")
    subreddit = reddit.subreddit(SUBREDDITS_TO_MONITOR)

    loop = asyncio.get_event_loop()

    def _stream():
        for comment in subreddit.stream.comments(skip_existing=True, pause_after=0):
            if comment is None:
                continue
            # Only fact-check top-level comments that are long enough to be informative
            if comment.parent_id.startswith("t1_"):
                continue  # skip replies (only top-level)
            if len(comment.body) < 30:
                continue  # skip very short comments

            if len(posts_db) >= MAX_FEED_SIZE:
                posts_db.pop()

            new_post = {
                "id": post_id_ref[0],
                "content": comment.body[:500],  # Cap at 500 chars
                "username": f"u/{comment.author.name}" if comment.author else "u/[deleted]",
                "timestamp": datetime.datetime.utcfromtimestamp(comment.created_utc).isoformat(),
                "source": "reddit_comment",
                "subreddit": comment.subreddit.display_name,
                "url": f"https://reddit.com{comment.permalink}",
                "bot_reply": None,
            }
            posts_db.insert(0, new_post)
            post_id_ref[0] += 1

            asyncio.run_coroutine_threadsafe(
                bot_analyze_fn(new_post["id"], posts_db),
                loop
            )

    await loop.run_in_executor(None, _stream)

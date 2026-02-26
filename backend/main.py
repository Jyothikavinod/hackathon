import os
import asyncio
import datetime
from contextlib import asynccontextmanager
from fastapi import FastAPI, BackgroundTasks, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List
from . import bot
from . import rss_monitor

posts_db = []
post_id_ref = [1]


@asynccontextmanager
async def lifespan(app: FastAPI):
    # RSS monitor starts on startup — now with automated "High Importance" checking
    asyncio.create_task(
        rss_monitor.stream_rss_feeds(posts_db, post_id_ref)
    )
    yield


app = FastAPI(title="TruthStream API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class PostCreate(BaseModel):
    content: str
    username: str = "User"


class PostResponse(BaseModel):
    id: int
    content: str
    username: str
    timestamp: str
    source: Optional[str] = "manual"
    url: Optional[str] = None
    feed_name: Optional[str] = None
    bot_reply: Optional[dict] = None


@app.post("/api/posts", response_model=PostResponse)
async def create_post(post: PostCreate, background_tasks: BackgroundTasks):
    """Create a manual post — these ARE auto-fact-checked immediately."""
    new_post = {
        "id": post_id_ref[0],
        "content": post.content,
        "username": post.username,
        "timestamp": datetime.datetime.now().isoformat(),
        "source": "manual",
        "url": None,
        "feed_name": None,
        "bot_reply": None,
    }
    posts_db.insert(0, new_post)
    post_id_ref[0] += 1
    background_tasks.add_task(bot.analyze_and_reply, new_post["id"], posts_db)
    return new_post


@app.post("/api/posts/{post_id}/check")
async def check_post(post_id: int, background_tasks: BackgroundTasks):
    """On-demand fact-check for any post (e.g. an RSS article)."""
    post = next((p for p in posts_db if p["id"] == post_id), None)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    
    # Allow re-checking if it hit quota or failed
    if post.get("bot_reply") and post["bot_reply"].get("status") == "success" and "RESOURCE_EXHAUSTED" not in str(post["bot_reply"].get("summary", "")):
        return {"status": "already_checked"}
        
    background_tasks.add_task(bot.analyze_and_reply, post_id, posts_db)
    return {"status": "checking"}


@app.get("/api/posts")
async def get_posts():
    return posts_db


# Serve frontend static files
frontend_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend")
if os.path.exists(frontend_dir):
    app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="frontend")
else:
    # Fallback/Development case
    @app.get("/")
    async def read_index():
        return {"message": "TruthStream API is running. Frontend directory not found."}

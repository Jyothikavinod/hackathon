import os
import json
import asyncio
from typing import Optional
from dotenv import load_dotenv

load_dotenv()  # Must be called BEFORE reading environment variables

from ddgs import DDGS
from google import genai
from pydantic import BaseModel

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

# Rate limiter: max 3 concurrent Gemini calls, 6s spacing between starts
_rate_semaphore = asyncio.Semaphore(3)
_last_call_time = 0.0


class BotAnalysisResult(BaseModel):
    is_claim_or_question: bool
    summary: str
    verdict: str


async def analyze_and_reply(post_id: int, posts_db: list):
    """
    Background task to analyze a post, perform web search,
    and generate a fact-checked response. Safe against quota exhaustion.
    """
    global _last_call_time

    # Find the post
    post = next((p for p in posts_db if p["id"] == post_id), None)
    if not post:
        return

    content = post["content"]

    async with _rate_semaphore:
        # Space API calls by at least 6 seconds to stay within free-tier RPM
        now = asyncio.get_event_loop().time()
        wait_time = max(0.0, (_last_call_time + 6.0) - now)
        if wait_time > 0:
            await asyncio.sleep(wait_time)
        _last_call_time = asyncio.get_event_loop().time()

        await _do_analyze(post, content)


async def _do_analyze(post: dict, content: str):
    """Optimized analysis logic: uses exactly 1 Gemini call per post with Search Fallback."""

    # 1. Search FIRST (DDG is free and unlimited)
    ddgs = DDGS()
    try:
        results = list(ddgs.text(content, max_results=5))
    except Exception:
        results = []

    search_context = ""
    if results:
        search_context = "\n\n".join([
            f"Source: {r['href']}\nTitle: {r['title']}\nSnippet: {r['body']}"
            for r in results
        ])

    # --- Case A: No API Key ---
    if not GEMINI_API_KEY:
        _apply_search_only_fallback(post, results, "No Gemini API key detected.")
        return

    client = genai.Client(api_key=GEMINI_API_KEY)

    try:
        # Step 2: One prompt to Detect, Verify, and Summarize
        prompt = f"""
        You are TruthBot, a neutral fact-checking assistant.
        Original Post: "{content}"
        
        Web Search Context:
        {search_context if search_context else "No search results found."}
        
        TASK:
        1. Determine if the post contains a factual claim or objective question.
        2. If YES, provide a concise fact-check or answer based ONLY on the context. 
           Determine if the claim is (true, false, partially true, or unverified).
        3. BE DECISIVE: If search results strongly confirm or debunk the claim, use "true" or "false". 
           Avoid "unverified" unless the topic is purely speculative or current events with NO info.
        4. Start your summary with "**VERDICT: [RESULT]**" in bold.
        5. If NO (opinion/greeting), set is_claim_or_question to false.

        Respond ONLY with a JSON object:
        {{
            "is_claim_or_question": boolean,
            "summary": "**VERDICT: [TRUE/FALSE/PARTIALLY TRUE/UNVERIFIED]** followed by your 1-2 sentence check",
            "verdict": "true" | "false" | "partially true" | "unverified" | "answered"
        }}
        """

        # Using gemini-2.0-flash-lite
        response = client.models.generate_content(
            model='gemini-2.0-flash-lite',
            contents=prompt,
            config={'response_mime_type': 'application/json'}
        )

        try:
            data = json.loads(response.text)
        except Exception:
            data = {"is_claim_or_question": True, "summary": response.text, "verdict": "unverified"}

        if not data.get("is_claim_or_question"):
            return 

        post["bot_reply"] = {
            "status": "success",
            "summary": data.get("summary", "Analysis complete."),
            "verdict": data.get("verdict", "unverified"),
            "sources": [{"title": r['title'], "url": r['href']} for r in results],
        }

    except Exception as e:
        # --- Case B: Quota Exhausted or API Error ---
        error_msg = str(e)
        if "429" in error_msg:
            _apply_search_only_fallback(post, results, "Daily AI quota reached. Showing web search results directly.")
        else:
            _apply_search_only_fallback(post, results, f"AI Error: {error_msg}")


def _apply_search_only_fallback(post, results, reason):
    """Utility to show search results even if the LLM fails."""
    if not results:
        post["bot_reply"] = {
            "status": "error",
            "summary": f"{reason} No web results found for this topic.",
            "sources": [],
            "verdict": "unverified",
        }
    else:
        # Show the first snippet as the summary if AI is down
        first_snippet = results[0]['body']
        post["bot_reply"] = {
            "status": "success",
            "summary": f"**VERDICT: UNVERIFIED (AI QUOTA REACHED)**\n\n{reason}\n\nTop Search Result: {first_snippet}",
            "verdict": "unverified",
            "sources": [{"title": r['title'], "url": r['href']} for r in results],
        }

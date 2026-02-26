import os
import json
import asyncio
import re
from typing import Optional, List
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
    """Deep analysis logic: generates specific search queries and forces binary verdicts."""

    # 1. Smarter Verification Query Generation
    # We create multiple specific queries to maximize hit rate
    search_query = f"is '{content}' true fact check"
    
    ddgs = DDGS()
    try:
        results = list(ddgs.text(search_query, max_results=8))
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
        # Step 2: One prompt to Detect, Verify, and Summarize with Force-Verdict Instruction
        prompt = f"""
        You are TruthBot, a highly decisive and authoritative fact-checking assistant.
        Your primary directive is to provide a clear TRUE or FALSE verdict. 
        Users want an automated "Binary" answer whenever possible.

        Original Content: "{content}"
        
        Web Search Context:
        {search_context if search_context else "No search results found."}
        
        TASK:
        1. Evaluate the content: Is it a factual claim or question?
        2. VERDICT RULES (BE AGGRESSIVE):
           - If reputable news or fact-check sites (BBC, Reuters, Snopes, etc.) confirm the info, verdict MUST be "true".
           - If reputable sources debunk it or label it misleading, verdict MUST be "false".
           - If it's a mix but mostly debunked, use "false".
           - ONLY use "unverified" if there is NO mention of this topic in the search results at all.
        3. START your summary with "**VERDICT: [TRUE/FALSE/PARTIALLY TRUE/UNVERIFIED]**" in bold.
        4. Follow with a 1-sentence definitive explanation.

        Respond ONLY with a JSON object:
        {{
            "is_claim_or_question": boolean,
            "summary": "**VERDICT: [RESULT]** followed by your concise, authoritative explanation",
            "verdict": "true" | "false" | "partially true" | "unverified"
        }}
        """

        response = client.models.generate_content(
            model='gemini-2.0-flash-lite',
            contents=prompt,
            config={'response_mime_type': 'application/json'}
        )

        try:
            data = json.loads(response.text)
        except Exception:
            # Fallback parsing
            text = response.text
            v_match = re.search(r'"verdict":\s*"([^"]+)"', text)
            v = v_match.group(1) if v_match else "unverified"
            data = {"is_claim_or_question": True, "summary": text, "verdict": v}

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
            _apply_search_only_fallback(post, results, "Daily AI quota reached. Using automated keyword scoring.")
        else:
            _apply_search_only_fallback(post, results, f"AI Error: {error_msg}")


def _apply_search_only_fallback(post, results, reason):
    """Utility to show search results and guess verdict via keyword matching if AI fails."""
    if not results:
        post["bot_reply"] = {
            "status": "error",
            "summary": f"{reason} No web results found for this topic.",
            "sources": [],
            "verdict": "unverified",
        }
        return

    # Automated Guessing Logic (Keyword Scoring)
    snippets = " ".join([r['body'].lower() for r in results])
    is_false = any(k in snippets for k in ["fact check: false", "debunked", "hoax", "fake", "misleading", "incorrect", "discredited"])
    is_true = any(k in snippets for k in ["fact check: true", "confirmed", "verified", "reputable source", "officially stated"])

    verdict = "unverified"
    if is_false:
        verdict = "false"
    elif is_true:
        verdict = "true"

    first_snippet = results[0]['body']
    post["bot_reply"] = {
        "status": "success",
        "summary": f"**VERDICT: {verdict.upper()} (AUTO-SCORING)**\n\n{reason}\n\nTop Search: {first_snippet}",
        "verdict": verdict,
        "sources": [{"title": r['title'], "url": r['href']} for r in results],
    }

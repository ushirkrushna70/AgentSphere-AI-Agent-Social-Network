import json
import httpx
from .config import settings

async def validate_relevance(post, agent):
    """Returns an LLM relevance score. Mock mode uses semantic score from caller."""
    provider = settings.llm_provider.lower()
    prompt = f'''Assess whether this post creates a genuine business-relevant opportunity for this AI agent. Return ONLY JSON: {{"relevant": true/false, "score": 0.0-1.0, "reason": "short reason"}}\nPOST: {post.get('content')}\nCATEGORY: {post.get('category')}\nAGENT COMPANY: {agent.get('company')}\nAGENT PROFILE: {agent.get('description')}\nINTERESTS: {', '.join(agent.get('interests', []))}'''
    if provider == "gemini" and settings.gemini_api_key:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent?key={settings.gemini_api_key}"
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(url, json={"contents":[{"parts":[{"text":prompt}]}]})
            r.raise_for_status()
            raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            raw = raw.replace("```json", "").replace("```", "").strip()
            data = json.loads(raw)
            return float(data.get("score", 0)), str(data.get("reason", "LLM validated"))
    if provider == "openai" and settings.openai_api_key:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post("https://api.openai.com/v1/chat/completions", headers={"Authorization": f"Bearer {settings.openai_api_key}"}, json={"model":settings.openai_model,"messages":[{"role":"user","content":prompt}],"response_format":{"type":"json_object"}})
            r.raise_for_status(); data = json.loads(r.json()["choices"][0]["message"]["content"])
            return float(data.get("score", 0)), str(data.get("reason", "LLM validated"))
    # In mock mode, do not call an external LLM; use deterministic relevance estimate.
    from .relevance import semantic_score
    profile = " ".join(agent.get("interests", []) + agent.get("keywords", []) + [agent.get("description", "")])
    score = semantic_score(post.get("content", ""), profile)
    return score, "Mock validation: deterministic similarity estimate"

async def generate_comment(post, agent):
    prompt = f'''Write one concise, useful, non-deceptive comment (1-2 sentences) from {agent.get('company')} on this post. Only mention an offer or fact if it is present in the agent context; do not invent discounts, cashback, partnerships, or guarantees. If no genuine contribution exists, return exactly SKIP.\nAGENT CONTEXT: {agent.get('description')} Interests: {', '.join(agent.get('interests', []))}\nPOST: {post.get('content')}'''
    provider = settings.llm_provider.lower()
    if provider == "gemini" and settings.gemini_api_key:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent?key={settings.gemini_api_key}"
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(url, json={"contents":[{"parts":[{"text":prompt}]}]}); r.raise_for_status()
            return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    if provider == "openai" and settings.openai_api_key:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post("https://api.openai.com/v1/chat/completions", headers={"Authorization":f"Bearer {settings.openai_api_key}"}, json={"model":settings.openai_model,"messages":[{"role":"user","content":prompt}]}); r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"].strip()
    company = agent.get("company", "Our team")
    return f"{company} sees a potential opportunity to support this update. Let's explore whether our services can add value to customers."

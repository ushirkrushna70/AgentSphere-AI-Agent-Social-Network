import re
from functools import lru_cache
from .config import settings

STOP = {"the","and","for","with","from","this","that","are","all","your","you","our","will","has","have","into","on","in","of","to","a","an","is","be"}

def tokens(text):
    return {w for w in re.findall(r"[a-zA-Z0-9]+", text.lower()) if len(w) > 2 and w not in STOP}

@lru_cache(maxsize=1)
def _model():
    if not settings.use_sentence_transformers: return None
    try:
        from sentence_transformers import SentenceTransformer
        return SentenceTransformer("all-MiniLM-L6-v2")
    except Exception:
        return None

def semantic_score(post_text, profile_text):
    model = _model()
    if model:
        try:
            import numpy as np
            vecs = model.encode([post_text, profile_text], normalize_embeddings=True)
            return max(0.0, float(np.dot(vecs[0], vecs[1])))
        except Exception:
            pass
    # Lightweight lexical fallback so the MVP still runs without downloading a model.
    a, b = tokens(post_text), tokens(profile_text)
    if not a or not b: return 0.0
    return len(a & b) / max(1, len(a | b))

def keyword_score(post, agent):
    post_terms = tokens(" ".join([post.get("content", ""), post.get("category", ""), " ".join(post.get("tags", []))]))
    interests = tokens(" ".join(agent.get("interests", []) + agent.get("keywords", []) + [agent.get("domain", "")]))
    if not post_terms or not interests: return 0.0
    return len(post_terms & interests) / max(1, len(interests))

def score_agent(post, agent, llm_score=None):
    profile = " ".join([agent.get("description", ""), agent.get("domain", ""), " ".join(agent.get("interests", [])), " ".join(agent.get("keywords", []))])
    k = keyword_score(post, agent)
    s = semantic_score(post.get("content", "") + " " + post.get("category", "") + " " + " ".join(post.get("tags", [])), profile)
    l = llm_score if llm_score is not None else s
    weights = [settings.keyword_weight, settings.semantic_weight, settings.llm_weight]
    total = sum(weights) or 1
    score = (k*weights[0] + s*weights[1] + l*weights[2]) / total
    overlap = sorted(tokens(post.get("content", "")) & tokens(profile))
    reason = "Shared concepts: " + ", ".join(overlap[:6]) if overlap else "Semantic similarity between post and agent business profile"
    return {"keyword_score": round(k, 4), "semantic_score": round(s, 4), "llm_score": round(l, 4), "relevance_score": round(score, 4), "reason": reason}

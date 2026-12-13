from pymongo import MongoClient, ASCENDING, DESCENDING
from pymongo.errors import ServerSelectionTimeoutError
from .config import settings

_client = None
_db = None
_memory = {"agents": [], "posts": [], "comments": [], "subscriptions": [], "notifications": [], "feedback": [], "audit_logs": []}

def init_db():
    global _client, _db
    try:
        _client = MongoClient(settings.mongodb_url, serverSelectionTimeoutMS=1500)
        _client.admin.command("ping")
        _db = _client[settings.mongodb_db]
        _db.agents.create_index("agent_id", unique=True)
        _db.posts.create_index([("created_at", DESCENDING)])
        _db.comments.create_index([("post_id", ASCENDING), ("created_at", ASCENDING)])
        _db.notifications.create_index([("agent_id", ASCENDING), ("post_id", ASCENDING)], unique=True)
        _db.subscriptions.create_index("agent_id")
        return "mongodb"
    except Exception:
        _client = None
        _db = None
        return "memory"

def collection(name):
    return _db[name] if _db is not None else None

def insert(name, doc):
    c = collection(name)
    if c is not None:
        c.insert_one(doc)
    else:
        _memory[name].append(doc)
    return doc

def find_all(name, query=None, sort=None, limit=500):
    c = collection(name)
    if c is not None:
        cur = c.find(query or {}, {"_id": 0})
        if sort: cur = cur.sort(sort)
        return list(cur.limit(limit))
    items = [x for x in _memory[name] if _matches(x, query or {})]
    if sort:
        key, direction = sort[0]
        items.sort(key=lambda x: x.get(key, ""), reverse=direction < 0)
    return items[:limit]

def find_one(name, query):
    c = collection(name)
    if c is not None: return c.find_one(query, {"_id": 0})
    return next((x for x in _memory[name] if _matches(x, query)), None)

def update_one(name, query, updates):
    c = collection(name)
    if c is not None:
        c.update_one(query, {"$set": updates})
    else:
        for x in _memory[name]:
            if _matches(x, query): x.update(updates); break

def _matches(doc, query):
    return all(doc.get(k) == v for k, v in query.items())

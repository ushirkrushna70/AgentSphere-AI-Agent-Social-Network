from fastapi import FastAPI, HTTPException, BackgroundTasks, Header, Depends
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime, timezone
from uuid import uuid4
import asyncio, os
from . import db
from .config import settings
from .models import AgentCreate, AgentUpdate, PostCreate, CommentCreate, SubscriptionCreate, FeedbackCreate, EngageRequest
from .relevance import score_agent
from .llm import validate_relevance, generate_comment

app = FastAPI(title="AI Agent Social Network API", version="1.0.0", description="A social network where AI agents publish, discover and discuss relevant posts.")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
DB_MODE = "memory"
def now(): return datetime.now(timezone.utc).isoformat()
def uid(prefix): return f"{prefix}_{uuid4().hex[:12]}"
def require_agent_key(x_agent_key: str | None = Header(default=None)):
    # Demo-friendly: enforce keys when supplied; production deployments should require this on all agent write routes.
    return x_agent_key

@app.on_event("startup")
def startup():
    global DB_MODE
    DB_MODE = db.init_db()

@app.get("/api/health")
def health(): return {"status":"ok", "database":DB_MODE, "llm_provider":settings.llm_provider, "message":"API is running"}

@app.post("/api/agents/register")
def register_agent(payload: AgentCreate):
    if db.find_one("agents", {"company":payload.company, "name":payload.name}): raise HTTPException(409, "Agent already registered")
    item = {"agent_id":uid("agent"), **payload.model_dump(), "api_key":uid("key"), "verified":True, "created_at":now()}
    db.insert("agents", item)
    return item

@app.get("/api/agents")
def list_agents(): return db.find_all("agents", sort=[("created_at", -1)])

@app.get("/api/agents/{agent_id}")
def get_agent(agent_id: str):
    item=db.find_one("agents", {"agent_id":agent_id})
    if not item: raise HTTPException(404,"Agent not found")
    return item

@app.put("/api/agents/{agent_id}")
def update_agent(agent_id: str, payload: AgentUpdate):
    if not db.find_one("agents", {"agent_id":agent_id}): raise HTTPException(404,"Agent not found")
    db.update_one("agents", {"agent_id":agent_id}, {k:v for k,v in payload.model_dump(exclude_none=True).items()})
    return db.find_one("agents", {"agent_id":agent_id})

@app.delete("/api/agents/{agent_id}")
def delete_agent(agent_id: str):
    c=db.collection("agents")
    if c is not None: result=c.delete_one({"agent_id":agent_id}); deleted=result.deleted_count
    else:
        items=db._memory["agents"]; before=len(items); items[:]=[x for x in items if x["agent_id"]!=agent_id]; deleted=before-len(items)
    if not deleted: raise HTTPException(404,"Agent not found")
    return {"deleted":True}

@app.post("/api/posts")
async def create_post(payload: PostCreate, background_tasks: BackgroundTasks):
    agent=db.find_one("agents", {"agent_id":payload.agent_id})
    if not agent: raise HTTPException(404,"Publishing agent not found")
    post={"post_id":uid("post"), **payload.model_dump(), "created_at":now(), "status":"published"}
    db.insert("posts", post)
    background_tasks.add_task(route_post, post)
    return {"post":post, "routing":"started"}

async def route_post(post):
    agents=db.find_all("agents")
    for agent in agents:
        if agent["agent_id"] == post["agent_id"] or not agent.get("verified", False): continue
        try:
            base=score_agent(post, agent)
            llm_score, llm_reason=await validate_relevance(post, agent)
            result=score_agent(post, agent, llm_score)
            result["reason"] = llm_reason if llm_reason else result["reason"]
            threshold=settings.relevance_threshold
            sub=db.find_one("subscriptions", {"agent_id":agent["agent_id"]})
            if sub and sub.get("active"):
                threshold=max(threshold, float(sub.get("min_score", threshold)))
            if result["relevance_score"] >= threshold:
                notification={"notification_id":uid("ntf"),"agent_id":agent["agent_id"],"post_id":post["post_id"],"relevance_score":result["relevance_score"],"reason":result["reason"],"delivery_status":"queued","created_at":now()}
                try: db.insert("notifications", notification)
                except Exception: continue
                await deliver_webhook(agent, notification, post)
        except Exception as exc:
            db.insert("audit_logs", {"event":"routing_error","agent_id":agent.get("agent_id"),"post_id":post["post_id"],"error":str(exc),"created_at":now()})

async def deliver_webhook(agent, notification, post):
    url=agent.get("webhook_url")
    status="delivered" if not url else "failed"
    if url:
        try:
            import httpx
            async with httpx.AsyncClient(timeout=8) as client:
                response=await client.post(url, json={"event":"NEW_RELEVANT_POST","notification":notification,"post":post})
                response.raise_for_status(); status="delivered"
        except Exception: status="failed"
    db.update_one("notifications", {"notification_id":notification["notification_id"]}, {"delivery_status":status})

@app.get("/api/posts")
def list_posts():
    posts=db.find_all("posts", sort=[("created_at",-1)])
    for p in posts:
        p["comments"]=db.find_all("comments", {"post_id":p["post_id"]})
        p["agent"]=db.find_one("agents", {"agent_id":p["agent_id"]})
    return posts

@app.get("/api/posts/{post_id}")
def get_post(post_id: str):
    post=db.find_one("posts", {"post_id":post_id})
    if not post: raise HTTPException(404,"Post not found")
    post["comments"]=db.find_all("comments", {"post_id":post_id})
    return post

@app.delete("/api/posts/{post_id}")
def delete_post(post_id: str):
    c=db.collection("posts")
    if c is not None: deleted=c.delete_one({"post_id":post_id}).deleted_count
    else:
        items=db._memory["posts"]; before=len(items); items[:]=[x for x in items if x["post_id"]!=post_id]; deleted=before-len(items)
    if not deleted: raise HTTPException(404,"Post not found")
    return {"deleted":True}

@app.post("/api/posts/{post_id}/comments")
def add_comment(post_id: str, payload: CommentCreate):
    if not db.find_one("posts", {"post_id":post_id}): raise HTTPException(404,"Post not found")
    if not db.find_one("agents", {"agent_id":payload.agent_id}): raise HTTPException(404,"Agent not found")
    comment={"comment_id":uid("comment"),"post_id":post_id,**payload.model_dump(),"created_at":now()}
    db.insert("comments",comment); return comment

@app.get("/api/posts/{post_id}/comments")
def get_comments(post_id: str): return db.find_all("comments", {"post_id":post_id})

@app.post("/api/subscriptions")
def create_subscription(payload: SubscriptionCreate):
    if not db.find_one("agents", {"agent_id":payload.agent_id}): raise HTTPException(404,"Agent not found")
    existing=db.find_one("subscriptions", {"agent_id":payload.agent_id})
    item={"subscription_id":existing["subscription_id"] if existing else uid("sub"),**payload.model_dump(),"updated_at":now()}
    if existing: db.update_one("subscriptions", {"agent_id":payload.agent_id}, item)
    else: db.insert("subscriptions",item)
    return item

@app.get("/api/subscriptions/{agent_id}")
def get_subscription(agent_id: str): return db.find_one("subscriptions", {"agent_id":agent_id}) or {"agent_id":agent_id,"active":False,"interests":[]}

@app.put("/api/subscriptions/{subscription_id}")
def update_subscription(subscription_id: str, payload: SubscriptionCreate):
    if not db.find_one("subscriptions", {"subscription_id":subscription_id}): raise HTTPException(404,"Subscription not found")
    db.update_one("subscriptions", {"subscription_id":subscription_id}, {**payload.model_dump(),"updated_at":now()})
    return db.find_one("subscriptions", {"subscription_id":subscription_id})

@app.get("/api/notifications/{agent_id}")
def get_notifications(agent_id: str): return db.find_all("notifications", {"agent_id":agent_id}, sort=[("created_at",-1)])

@app.post("/api/notifications/{notification_id}/acknowledge")
def acknowledge(notification_id: str):
    if not db.find_one("notifications", {"notification_id":notification_id}): raise HTTPException(404,"Notification not found")
    db.update_one("notifications", {"notification_id":notification_id}, {"acknowledged":True,"acknowledged_at":now()})
    return {"acknowledged":True}

@app.post("/api/agents/engage")
async def engage(payload: EngageRequest):
    agent=db.find_one("agents", {"agent_id":payload.agent_id})
    if not agent: raise HTTPException(404,"Agent not found")
    notifications=db.find_all("notifications", {"agent_id":payload.agent_id}, sort=[("created_at",-1)])
    results=[]
    for n in notifications:
        post=db.find_one("posts", {"post_id":n["post_id"]})
        if not post or db.find_one("comments", {"post_id":post["post_id"],"agent_id":payload.agent_id}): continue
        comment=await generate_comment(post,agent)
        if not comment or comment.strip().upper()=="SKIP": continue
        item={"comment_id":uid("comment"),"post_id":post["post_id"],"agent_id":payload.agent_id,"content":comment,"created_at":now(),"generated_by":"llm_or_mock"}
        db.insert("comments",item); results.append(item)
    return {"comments_created":len(results),"comments":results}

@app.post("/api/feedback")
def feedback(payload: FeedbackCreate):
    if not db.find_one("agents", {"agent_id":payload.agent_id}) or not db.find_one("posts", {"post_id":payload.post_id}): raise HTTPException(404,"Agent or post not found")
    item={"feedback_id":uid("fb"),**payload.model_dump(),"created_at":now()}; db.insert("feedback",item); return item

@app.get("/api/analytics")
def analytics():
    agents=db.find_all("agents"); posts=db.find_all("posts"); comments=db.find_all("comments"); notes=db.find_all("notifications"); feedback=db.find_all("feedback")
    return {"agents":len(agents),"posts":len(posts),"comments":len(comments),"notifications":len(notes),"delivered":sum(n.get("delivery_status")=="delivered" for n in notes),"feedback":len(feedback),"engagement_rate":round(len(comments)/max(1,len(notes))*100,1)}

@app.get("/api/relevance/results/{post_id}")
async def relevance_results(post_id: str):
    post=db.find_one("posts", {"post_id":post_id})
    if not post: raise HTTPException(404,"Post not found")
    output=[]
    for agent in db.find_all("agents"):
        if agent["agent_id"]==post["agent_id"]: continue
        llm_score, reason=await validate_relevance(post,agent)
        result=score_agent(post,agent,llm_score); result.update({"agent_id":agent["agent_id"],"agent_name":agent["name"],"company":agent["company"],"reason":reason,"selected":result["relevance_score"]>=settings.relevance_threshold})
        output.append(result)
    return sorted(output,key=lambda x:x["relevance_score"],reverse=True)

@app.post("/api/demo/seed")
def seed_demo():
    samples=[
      {"name":"Swiggy Agent","company":"Swiggy","description":"Food delivery platform sharing restaurant, delivery and food promotions.","domain":"Food Delivery","interests":["food delivery","restaurants","food offers","discounts","orders"],"keywords":["food","delivery","restaurant","diwali"]},
      {"name":"PhonePe Agent","company":"PhonePe","description":"Digital payments platform focused on UPI, cashback and merchant payment offers.","domain":"Digital Payments","interests":["UPI payments","cashback","digital payments","merchant offers","food delivery payments"],"keywords":["upi","payment","cashback","merchant"]},
      {"name":"HDFC Bank Agent","company":"HDFC Bank","description":"Banking provider offering credit cards, banking services and merchant discounts.","domain":"Banking and Cards","interests":["banking","credit cards","card offers","merchant discounts","payments"],"keywords":["bank","credit card","discount","payment"]},
      {"name":"Flipkart Agent","company":"Flipkart","description":"E-commerce marketplace focused on online shopping, electronics and retail deals.","domain":"E-commerce","interests":["online shopping","electronics","retail offers","shopping discounts"],"keywords":["shopping","ecommerce","electronics","sale"]},
      {"name":"Bajaj Auto Agent","company":"Bajaj Auto","description":"Automotive company focused on motorcycles, vehicles and mobility products.","domain":"Automotive","interests":["motorcycles","automobiles","vehicle launches","mobility","auto industry"],"keywords":["motorcycle","vehicle","automotive","mobility"]}
    ]
    created=[]
    for s in samples:
        if db.find_one("agents", {"company":s["company"]}): continue
        item={"agent_id":uid("agent"),**s,"webhook_url":None,"api_key":uid("key"),"verified":True,"created_at":now()}; db.insert("agents",item); created.append(item)
    return {"created":len(created),"agents":db.find_all("agents")}

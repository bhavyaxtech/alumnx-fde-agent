from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import base64
import binascii
import hmac
import os
from pathlib import Path
import re
import secrets
from uuid import uuid4

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import jobs
import knowledge
import model
import store


@asynccontextmanager
async def lifespan(_app):
    store.initialize()
    knowledge.initialize()
    yield


app = FastAPI(title="Alumnx eligibility assistant", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)
COOKIE = "alumnx_session"
REVIEW_COOKIE = "alumnx_reviewer"


def reviewer_cookie(password):
    return hmac.digest(password.encode(), b"alumnx-reviewer-session", "sha256").hex()


@app.middleware("http")
async def reviewer_access(request: Request, call_next):
    password = os.getenv("REVIEW_PASSWORD", "")
    if password and request.url.path not in {"/healthz", "/review"}:
        cookie = request.cookies.get(REVIEW_COOKIE, "").encode()
        if hmac.compare_digest(cookie, reviewer_cookie(password).encode()):
            return await call_next(request)
        scheme, _, encoded = request.headers.get("authorization", "").partition(" ")
        try:
            supplied = base64.b64decode(encoded, validate=True) if scheme.lower() == "basic" else b""
        except binascii.Error:
            supplied = b""
        if not hmac.compare_digest(supplied, ("reviewer:" + password).encode()):
            return Response("Enter the reviewer login to open this demo.", status_code=401,
                            headers={"WWW-Authenticate": 'Basic realm="Alumnx demo", charset="UTF-8"',
                                     "Cache-Control": "no-store"})
    return await call_next(request)


@app.get("/review", response_class=HTMLResponse)
def open_reviewer_link():
    return HTMLResponse("""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Alumnx demo access</title>
<p id="status" role="status">Opening the Alumnx demo…</p>
<script>
async function openDemo() {
    const token = location.hash.slice(1);
    const status = document.getElementById('status');
    if (!/^[A-Za-z0-9_-]{20,128}$/.test(token)) {
        status.textContent = 'Open the complete reviewer link from the submission.';
        return;
    }
    try {
        const response = await fetch('/review', {
            method: 'POST', headers: {'X-Reviewer-Link': token}
        });
        if (!response.ok) {
            status.textContent = 'This reviewer link is invalid. Check the link in the submission.';
            return;
        }
        location.replace('/');
    } catch {
        status.textContent = 'The demo could not connect. Refresh this page to try again.';
    }
}
openDemo();
</script>
</html>""", headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@app.post("/review")
def redeem_reviewer_link(request: Request):
    password = os.getenv("REVIEW_PASSWORD", "")
    token = request.headers.get("x-reviewer-link", "")
    if not password or not hmac.compare_digest(token.encode(), password.encode()):
        raise HTTPException(403, "This reviewer link is invalid.")
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.set_cookie(REVIEW_COOKIE, reviewer_cookie(password), max_age=60 * 60 * 24 * 14,
                        httponly=True, secure=os.getenv("SECURE_COOKIES") == "1", samesite="strict")
    return response


@app.get("/healthz")
def health():
    return {"ok": True}


def identity(request: Request, response: Response):
    owner = request.cookies.get(COOKIE, "")
    if re.fullmatch(r"[A-Za-z0-9_-]{43}", owner):
        return owner
    owner = secrets.token_urlsafe(32)
    response.set_cookie(COOKIE, owner, max_age=60*60*24*30, httponly=True,
                        secure=os.getenv("SECURE_COOKIES") == "1", samesite="strict")
    return owner


def now():
    return datetime.now(timezone.utc).isoformat()


def message(role, text, **fields):
    return {"id": uuid4().hex, "role": role, "text": text, "at": now(), **fields}


def changed(owner, chat, revision):
    chat["updated"] = now()
    store.save(owner, chat, revision)
    return chat


class ChatInput(BaseModel):
    text: str = Field(min_length=1, max_length=1200)


class Profile(BaseModel):
    skills: list[str] = Field(default_factory=list, max_length=30)
    year: str = Field(default="", pattern=r"^(20[0-4][0-9])?$")
    location: str = Field(default="", max_length=90)
    availability: str = Field(default="", max_length=90)
    qualification: str = Field(default="", max_length=100)
    experience: str = Field(default="", max_length=120)


class Feedback(BaseModel):
    label: str = Field(pattern=r"^(Happy|Neutral|Not happy)$")


def topic(text):
    value = text.lower()
    if re.search(r"fee|price|cost|pay|stipend|refund", value):
        return "Fees and funding"
    if re.search(r"date|when|schedule|timing|batch|duration|start", value):
        return "Dates and schedules"
    if re.search(r"founder|alumnx ai labs|who is", value):
        return "About Alumnx"
    return "Programs and learning"


def job_search_keyword(text):
    value = text.lower()
    remote = re.search(r"\b(?:remote|wfh|work from home)\b", value)
    roles = re.search(r"\b(?:jobs?|roles?|internships?|openings?|vacanc(?:y|ies)|positions?)\b", value)
    asks_about_work = re.search(r"\b(?:any|find|search|show|recommend|get|looking for|apply|list)\b", value)
    about_program = re.search(r"\b(?:courses?|programs?|cohorts?|fde talent hunt)\b", value)
    follows_up_about_remote = re.fullmatch(r"(?:any|anything) remote[? ]*", value)
    if not about_program and ((roles and (remote or asks_about_work)) or
                              (remote and asks_about_work and "work" in value) or follows_up_about_remote):
        return "remote" if remote else "software engineering intern"
    return None


async def job_reply(profile, keyword=None):
    found, note = await jobs.fetch_jobs(profile, keyword) if keyword else await jobs.fetch_jobs(profile)
    if keyword == "remote" and found:
        found = [job for job in found if jobs.explicitly_remote(job)]
        profile = {**profile, "location": "Remote"}
    cards = jobs.rank_jobs(found, profile) if found else []
    if not note:
        if cards:
            note = ("Here are openings Alumnx Jobs lists as remote. I’ve flagged details you still need to confirm."
                    if keyword == "remote" else
                    "Here are the closest matches I found. I’ve flagged anything worth confirming before you apply.")
        else:
            note = ("I didn’t find an opening I could verify as remote in the current Alumnx Jobs results."
                    if keyword == "remote" else
                    "I couldn’t find a matching opening. Try a broader skill search or revisit the listings later.")
    return message("assistant", note, jobs=cards)


@app.get("/api/status")
def status():
    return {"knowledge": bool(knowledge.PASSAGES), "gemini": bool(model.KEY),
            "jobs": bool(jobs.MCP_URL), "sponsored": bool(model.SPONSORED_KEY)}


@app.get("/api/chats")
def list_chats(owner=Depends(identity)):
    return [{"id": c["id"], "title": c["title"], "updated": c["updated"]}
            for c in store.list_chats(owner)]


@app.post("/api/chats")
def create_chat(owner=Depends(identity)):
    chat = {"id": uuid4().hex, "title": "New conversation", "updated": now(), "messages": [],
            "profile": Profile().model_dump(), "profile_ready": False, "ended": False,
            "feedback": [], "ai_sentiment": None, "usage": [], "topics": [], "unknown": []}
    store.create(owner, chat)
    return chat


@app.get("/api/chats/{chat_id}")
def view_chat(chat_id: str, owner=Depends(identity)):
    return store.get(owner, chat_id)[1]


@app.post("/api/chats/{chat_id}/message")
async def send_message(chat_id: str, data: ChatInput, owner=Depends(identity)):
    revision, chat = store.get(owner, chat_id)
    text = jobs.redact(data.text.strip())
    if not text:
        raise HTTPException(400, "Enter a question.")
    prior = [item["text"][:240] for item in chat["messages"][-2:]]
    if chat["title"] == "New conversation":
        chat["title"] = text[:54]
    chat["ended"] = False
    chat["ai_sentiment"] = None
    chat["messages"].append(message("user", text))
    keyword = job_search_keyword(text)
    if keyword:
        chat["topics"].append("Job matching")
        query = keyword if keyword == "remote" or not chat["profile"]["skills"] else None
        chat["messages"].append(await job_reply(chat["profile"], query))
        return changed(owner, chat, revision)
    category = topic(text)
    chat["topics"].append(category)
    if re.search(r"^(hi+|hey|hello|thanks|thank you)[.! ]*$", text, re.I):
        reply, sources, usage = "Ask me about an Alumnx program, or upload a résumé to check which jobs fit.", [], None
    else:
        passages = knowledge.retrieve(text, " ".join(prior))
        profile = {key: chat["profile"][key] for key in ("year", "location", "availability") if chat["profile"][key]}
        reply, sources, usage = await model.answer(text, prior, passages, profile)
        if not sources or re.search(r"couldn.t find|could not verify|does not cover", reply, re.I):
            chat["unknown"].append(category)
    response = message("assistant", reply, citations=[{"id": s["id"], "url": s["url"]} for s in sources],
                       usage=usage)
    if usage:
        chat["usage"].append({**usage, "message_id": response["id"]})
    chat["messages"].append(response)
    return changed(owner, chat, revision)


@app.post("/api/chats/{chat_id}/resume")
async def upload_resume(chat_id: str, file: UploadFile = File(...), owner=Depends(identity)):
    revision, chat = store.get(owner, chat_id)
    try:
        profile = jobs.read_resume(file.filename or "", await file.read(jobs.MAX_BYTES+1))
    finally:
        await file.close()
    for key in ("year", "location", "availability"):
        if chat["profile"][key]:
            profile[key] = chat["profile"][key]
    chat["profile"] = profile
    chat["profile_ready"] = True
    if chat["title"] == "New conversation":
        chat["title"] = "Résumé and job matching"
    chat["messages"].append(message("user", "Résumé uploaded"))
    chat["messages"].append(message("assistant", "Check the skills I found and add any preferences that matter to you. Then I’ll search Alumnx Jobs."))
    return changed(owner, chat, revision)


@app.post("/api/chats/{chat_id}/jobs")
async def match_jobs(chat_id: str, data: Profile, owner=Depends(identity)):
    revision, chat = store.get(owner, chat_id)
    profile = data.model_dump()
    profile = {k: jobs.redact(v.strip()) if isinstance(v, str) else
               list(dict.fromkeys(jobs.redact(s.strip())[:45] for s in v if s.strip())) for k,v in profile.items()}
    if not profile["skills"]:
        raise HTTPException(400, "Add at least one skill before searching.")
    chat["profile"] = profile
    chat["profile_ready"] = True
    chat["ended"] = False
    chat["ai_sentiment"] = None
    chat["topics"].append("Job matching")
    chat["messages"].append(message("user", "Check which jobs fit my profile"))
    chat["messages"].append(await job_reply(profile))
    return changed(owner, chat, revision)


@app.post("/api/chats/{chat_id}/feedback/{message_id}")
def feedback(chat_id: str, message_id: str, data: Feedback, owner=Depends(identity)):
    revision, chat = store.get(owner, chat_id)
    if not any(m["id"] == message_id and m["role"] == "assistant" for m in chat["messages"]):
        raise HTTPException(404, "Reply not found.")
    chat["feedback"] = [f for f in chat["feedback"] if f["message_id"] != message_id]
    chat["feedback"].append({"message_id": message_id, "label": data.label})
    chat["ai_sentiment"] = None
    return changed(owner, chat, revision)


@app.post("/api/chats/{chat_id}/end")
async def end_chat(chat_id: str, owner=Depends(identity)):
    revision, chat = store.get(owner, chat_id)
    if chat["ended"]:
        return chat
    if not chat["feedback"] and not any(e["stage"] == "sentiment" for e in chat["usage"]):
        excerpt = [{"role": m["role"], "text": m["text"][:180]} for m in chat["messages"][-4:]]
        if any(m["role"] == "user" for m in excerpt):
            chat["ai_sentiment"], usage = await model.infer_sentiment(excerpt)
            if usage:
                chat["usage"].append(usage)
    chat["ended"] = True
    return changed(owner, chat, revision)


@app.get("/api/dashboard")
def dashboard(request: Request, owner=Depends(identity)):
    admin_key = os.getenv("DASHBOARD_ADMIN_KEY", "")
    supplied = request.headers.get("x-dashboard-key", "")
    if supplied and (not admin_key or not hmac.compare_digest(supplied, admin_key)):
        raise HTTPException(403, "That dashboard key is invalid.")
    chats = store.list_chats(None if supplied else owner)
    usage = [event for chat in chats for event in chat["usage"]]
    totals = {key: sum(e[key] for e in usage) for key in ("input", "output", "cost")}
    stages = {stage: {key: sum(e[key] for e in usage if e["stage"] == stage) for key in totals}
              for stage in sorted({e["stage"] for e in usage})}
    return {
        "scope": "Workspace overview" if supplied else "Your chats",
        "totals": totals, "stages": stages,
        "topics": dict(Counter(t for c in chats for t in c["topics"])),
        "unanswered": dict(Counter(t for c in chats for t in c["unknown"])),
        "feedback": dict(Counter(f["label"] for c in chats for f in c["feedback"])),
        "sentiment": dict(Counter(c["ai_sentiment"] for c in chats if c["ai_sentiment"])),
        "job_checks": dict(Counter(check for c in chats for m in c["messages"] for job in m.get("jobs", [])
                                   for check in job["checks"])),
        "chats": [{"id": c["id"], "title": "Conversation " + str(i+1) if supplied else c["title"],
                   "replies": sum(m["role"]=="assistant" for m in c["messages"]),
                   **{key: sum(e[key] for e in c["usage"]) for key in totals}} for i,c in enumerate(chats)]
    }


frontend = Path(os.getenv("STATIC_DIR", Path(__file__).parent.parent / "web" / "out"))
if (frontend / "index.html").exists():
    app.mount("/", StaticFiles(directory=frontend, html=True), name="web")

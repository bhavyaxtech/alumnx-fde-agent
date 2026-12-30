"""Extract a minimal profile and use read-only Alumnx Jobs tools."""
import asyncio
import io
import json
import os
import re
from datetime import date
from urllib.parse import urlparse
from zipfile import ZipFile

from docx import Document
from fastapi import HTTPException
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamablehttp_client
from pypdf import PdfReader

MCP_URL = os.getenv("ALUMNX_MCP_URL", "")
MAX_BYTES = 4 * 1024 * 1024
SKILLS = ("Python", "Java", "JavaScript", "TypeScript", "React", "Next.js", "Node.js", "Express", "FastAPI",
          "Django", "Flask", "Spring Boot", "PostgreSQL", "MySQL", "SQL", "SQLite", "MongoDB", "Git",
          "Docker", "AWS", "Azure", "GCP", "Kubernetes", "TensorFlow", "PyTorch", "RAG", "LLM",
          "REST", "GraphQL", "WebSockets", "HTML", "CSS", "C++", "C#", ".NET", "Flutter", "Figma")


def redact(value):
    value = re.sub(r"https?://\S+", "[link removed]", value)
    value = re.sub(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", "[email removed]", value)
    return re.sub(r"(?<!\w)(?:\+91[ -]?)?(?:\d[ -]?){10,12}(?!\w)", "[phone removed]", value)


def skill_matches(text, skills=SKILLS):
    text = re.sub(r"\breact\.?js\b", "React", text, flags=re.I)
    return [skill for skill in skills if re.search(r"(?<![\w.])" + re.escape(skill) + r"(?![\w+#]|\.\w)", text, re.I)]


def read_resume(filename, content):
    if not content or len(content) > MAX_BYTES:
        raise HTTPException(400, "Choose a PDF or Word document under 4 MB.")
    suffix = filename.rsplit(".", 1)[-1].lower()
    try:
        if suffix == "pdf":
            reader = PdfReader(io.BytesIO(content))
            if reader.is_encrypted or len(reader.pages) > 15:
                raise ValueError()
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        elif suffix == "docx":
            with ZipFile(io.BytesIO(content)) as archive:
                if sum(item.file_size for item in archive.infolist()) > 20*1024*1024:
                    raise ValueError()
            doc = Document(io.BytesIO(content))
            text = "\n".join([p.text for p in doc.paragraphs] +
                             [cell.text for table in doc.tables for row in table.rows for cell in row.cells])
        else:
            raise HTTPException(400, "Choose a PDF or .docx file.")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "I couldn’t read that document. Try an unlocked PDF or .docx file.")
    if len(text.strip()) < 25:
        raise HTTPException(400, "This file has very little selectable text. Try a text-based PDF or .docx.")
    text = redact(text[:16000])
    grad_lines = [line for line in text.splitlines() if re.search(r"graduat|education|b\.tech|degree", line, re.I)]
    grad_years = re.findall(r"\b(20[2-3][0-9])\b", " ".join(grad_lines))
    return {
        "skills": skill_matches(text),
        "year": max(grad_years) if grad_years else "",
        "location": "",
        "availability": "",
        "qualification": "B.Tech / B.E." if re.search(r"\bb\.?\s*(tech|e)\b", text, re.I) else "",
        "experience": "Internship experience mentioned" if re.search(r"\bintern(ship)?\b", text, re.I) else "",
    }


def search_args(tool, profile, keyword=None):
    schema = tool.inputSchema
    inferred = False
    args = {}
    skills = profile["skills"][:16]
    detail = ". ".join(filter(None, [f"Skills: {', '.join(skills)}",
                       f"Graduation year: {profile['year']}" if profile["year"] else "",
                       profile.get("qualification"), profile.get("experience")]))
    query = keyword or " ".join(skills[:2]) or "software engineering intern"
    for name, field in schema.get("properties", {}).items():
        key = re.sub("[^a-z]", "", name.lower())
        kind = field.get("type")
        if key in {"resume", "resumetext", "resumecontent", "profile", "candidateprofile", "text", "resumesummary"} and kind in ("string", None):
            args[name] = detail
            inferred = True
        elif key in {"keywords", "keyword", "query", "search", "searchquery", "q"}:
            args[name] = ([keyword] if keyword else skills[:4]) if kind == "array" else query
            inferred = True
        elif key == "skills":
            args[name] = skills if kind == "array" else ", ".join(skills)
            inferred = True
        elif key in {"limit", "maxresults", "pagesize", "topk", "topn"} and kind in ("integer", "number"):
            args[name] = min(10, field.get("maximum", 10))
        elif name in schema.get("required", []) and "default" in field:
            args[name] = field["default"]
    required = set(schema.get("required", []))
    return args if inferred and required.issubset(args) else None


def normalize_jobs(value):
    if isinstance(value, str):
        try:
            return normalize_jobs(json.loads(value))
        except ValueError:
            return parse_alumnx_list(value)
    if isinstance(value, list):
        return [job for item in value for job in normalize_jobs(item)]
    if not isinstance(value, dict):
        return []
    def pick(*keys):
        return next((str(value[k]) for k in keys if isinstance(value.get(k), (str, int)) and value[k]), "")
    url = pick("url", "link", "job_url", "jobUrl", "job_link", "apply_url", "application_url", "applicationUrl", "applyLink", "applyUrl")
    if url.startswith("/") and not url.startswith("//"):
        url = "https://alumnx.com"+url
    if url.startswith("#"):
        url = "https://alumnx.com/jobs"+url
    parsed = urlparse(url)
    title = pick("title", "job_title", "jobTitle", "position", "role")
    if title and parsed.scheme in {"http", "https"} and parsed.netloc and not parsed.username:
        location = pick("location", "job_location", "city")
        mode = pick("work_mode", "workMode", "workplace")
        batch = pick("graduation_year", "graduationYear", "batch")
        start = pick("start_date", "startDate")
        employment_type = pick("employment_type", "employmentType", "job_type", "jobType")
        return [{"title": title[:150], "url": url, "company": pick("company", "company_name", "companyName", "employer")[:100],
                 "location": location, "mode": mode,
                 "details": " • ".join(filter(None, [location, mode,
                         f"Employment type: {employment_type}" if employment_type else "",
                         f"Graduation year: {batch}" if batch else "",
                         f"Start date: {start}" if start else "",
                         pick("description", "jobDescription", "summary", "details"),
                         pick("requirements", "eligibility"), " ".join(str(s) for s in value.get("skills", [])) if isinstance(value.get("skills"), list) else "",
                         ]))[:3500]}]
    return [job for item in value.values() if isinstance(item, (list, dict)) for job in normalize_jobs(item)]


def parse_alumnx_list(value):
    """Read the numbered job list returned by Alumnx's search tools."""
    rows = []
    for block in re.split(r"(?m)^\s*\d+\.\s+(?=\*\*)", value):
        title = re.match(r"\*\*(?P<title>.+?)\*\*(?:\s+at\s+(?P<company>[^\r\n]+))?", block)
        link = re.search(r"(?im)^\s*Apply:\s*(https://alumnx\.com/jobs/[^\s)<>]+)", block)
        if not title or not link:
            continue
        details = block[title.end():link.start()].strip()
        location = re.search(r"(?i)\bLocation:\s*([^|\r\n]+)", details)
        mode = re.search(r"(?i)\b(?:Work )?Mode:\s*([^|\r\n]+)", details)
        rows.append({
            "title": title["title"][:150],
            "company": (title["company"] or "").strip()[:100],
            "url": link.group(1),
            "location": location.group(1).strip() if location else "",
            "mode": mode.group(1).strip() if mode else "",
            "details": details[:3500],
        })
    return rows


async def fetch_jobs(profile, keyword=None):
    if not MCP_URL:
        return None, "Live Alumnx Jobs search needs the server’s participant MCP link. Your profile is ready to search once it’s connected."
    if urlparse(MCP_URL).hostname != "api.alumnx.com" or urlparse(MCP_URL).scheme != "https":
        return None, "The configured Alumnx Jobs connection is invalid."
    try:
        transport = (sse_client(MCP_URL) if os.getenv("ALUMNX_MCP_TRANSPORT") == "sse"
                     else streamablehttp_client(MCP_URL, terminate_on_close=False))
        async with asyncio.timeout(16):
            async with transport as streams:
                async with ClientSession(streams[0], streams[1]) as session:
                    await session.initialize()
                    tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                    choices = ("search_jobs_by_keyword",) if keyword else ("search_jobs_by_resume", "search_jobs_by_keyword")
                    for name in choices:
                        if name not in tools:
                            continue
                        args = search_args(tools[name], profile, keyword)
                        if args is None:
                            continue
                        result = await session.call_tool(name, arguments=args)
                        if result.isError:
                            continue
                        structured = getattr(result, "structuredContent", None)
                        jobs = normalize_jobs(structured)
                        if not jobs:
                            jobs = [job for item in result.content for job in normalize_jobs(getattr(item, "text", ""))]
                        if jobs or structured is not None:
                            return list({job["url"]: job for job in jobs}.values()), ""
                        combined = " ".join(getattr(item, "text", "") for item in result.content)
                        if re.search(r"\bno (?:matching |relevant )?(?:jobs|openings|opportunities)\b", combined, re.I):
                            return [], ""
                    return None, "Alumnx Jobs didn’t return results in a supported format. Try again later."
    except Exception:
        return None, "I couldn’t reach Alumnx Jobs. You can retry without uploading the résumé again."


def explicitly_remote(job):
    work_terms = r"\b(?:remote|work from home|wfh)\b"
    location = job.get("location", "")
    mode = job.get("mode", "")
    details = job["details"]
    if re.search(r"\b(?:no remote|not remote|remote work (?:is )?not available)\b", details, re.I):
        return False
    if mode:
        return bool(re.search(work_terms, mode, re.I) and not re.search(r"\b(?:hybrid|on.?site|office)\b", mode, re.I))
    return bool(re.search(work_terms, location, re.I) or
                re.search(r"\b(?:fully remote|100% remote|remote only|work from home)\b", details, re.I))


def is_internship(job):
    return bool(re.search(r"\bintern(?:ship)?s?\b", job["title"], re.I) or
                re.search(r"\b(?:employment|job|role) type:\s*internship\b", job["details"], re.I))


def rank_jobs(jobs, profile):
    cards = []
    for job in jobs:
        details = job["details"]
        low = details.lower()
        matched = skill_matches(details + " " + job["title"], profile["skills"])
        reasons = ["Skills in common: " + ", ".join(matched[:5])] if matched else []
        checks, conflicts, questions, check_topics = [], [], [], []
        year_hint = re.search(r"(?:graduat\w*(?:\s+year)?|batch(?:es)?|pass.?out)[^.;\n•]{0,35}", low)
        if not year_hint or not re.search(r"\b20[2-3][0-9]\b", year_hint.group(0)):
            year_hint = re.search(r"(?:20[2-3][0-9].{0,8}){1,3}\s*(?:batch|graduat\w*|pass.?out)", low)
        years = [int(y) for y in re.findall(r"\b(20[2-3][0-9])\b", year_hint.group(0))] if year_hint else []
        if profile["year"] and not years:
            check_topics.append("Graduation batch")
            checks.append("The posting doesn’t specify eligible graduation batches.")
            questions.append(f"Are students graduating in {profile['year']} eligible?")
        if years and profile["year"].isdigit():
            year = int(profile["year"])
            hint = year_hint.group(0)
            accepted = min(years) <= year <= max(years) if re.search(r"\d\s*(?:-|–|to)\s*\d", hint) else year in years
            accepted = accepted or ("earlier" in hint and year <= max(years)) or ("later" in hint and year >= min(years))
            if not accepted:
                check_topics.append("Graduation batch")
                conflicts.append(f"The posting lists {', '.join(map(str, years))}. You graduate in {year}.")
                questions.append(f"Do you also consider students graduating in {year}?")
            else:
                reasons.append(f"Your {year} graduation batch meets the listed requirement.")
        preference = profile["location"].lower()
        if preference:
            location = job.get("location", "").lower().replace("bangalore", "bengaluru")
            mode = job.get("mode", "").lower()
            preference = preference.replace("bangalore", "bengaluru")
            cities = ("hyderabad", "bengaluru", "pune", "mumbai", "noida", "delhi", "chennai")
            listed_cities = {city for city in cities if city in location}
            desired_cities = {city for city in cities if city in preference}
            location_name = location.split(",", 1)[0].strip()
            named_location = bool(location_name and location_name not in {"india", "remote", "anywhere"} and
                                  re.search(r"\b" + re.escape(location_name) + r"\b", preference))
            remote = explicitly_remote(job)
            in_office = re.search(r"\b(on.?site|office|hybrid)\b", mode)
            remote_only = bool(re.fullmatch(r"(?:(?:fully |only )?remote(?: only)?|wfh|work from home)", preference.strip()))
            if remote and not in_office and (remote_only or "remote" in preference):
                reasons.append("Remote work is listed.")
            elif named_location or listed_cities.intersection(desired_cities):
                reasons.append("A preferred city is listed.")
            elif in_office and (remote_only or (listed_cities and desired_cities and "remote" not in preference)):
                check_topics.append("Work location")
                workplace = job.get("location") or "an office location to be confirmed"
                conflicts.append(f"The posting lists {mode} work in {workplace}. You prefer {profile['location']}.")
                questions.append(f"Is there a work option for someone who prefers {profile['location']}?")
            else:
                check_topics.append("Work location")
                checks.append("The work location or office days need confirmation.")
                questions.append("Where is the role based, and how often would I need to be in the office?")
        if profile["availability"]:
            start = re.search(r"\b(?:start(?:\s+date)?|joining)\s*[:\-]?\s*(20\d{2}-\d{2}-\d{2})", low)
            try:
                opening_date = date.fromisoformat(start.group(1)) if start else None
                available = date.fromisoformat(profile["availability"])
            except ValueError:
                opening_date = None
            if opening_date is None:
                check_topics.append("Start date")
                checks.append("The posting doesn’t give a start date I can compare.")
                questions.append(f"What is the expected start date? I’m available from {profile['availability']}.")
            elif opening_date < available:
                check_topics.append("Start date")
                conflicts.append(f"The posting lists a {opening_date.isoformat()} start. You’re available from {available.isoformat()}.")
                questions.append(f"Would a start date of {available.isoformat()} or later work?")
            else:
                reasons.append(f"The posted start date of {opening_date.isoformat()} works with your availability.")
        status = ("Doesn’t fit your preferences" if conflicts else "Ask before applying" if checks else
                  "Worth applying" if reasons else "Review listing")
        question = questions[0] if questions else "Is this position still accepting applications?"
        recruiter_question = f"Hi, I’m interested in the {job['title']} role. {question} Thanks!"
        cards.append({"title": job["title"], "company": job["company"], "url": job["url"], "status":status,
                      "location": job.get("location", ""), "mode": job.get("mode", ""),
                      "reasons": reasons, "checks": conflicts + checks, "conflict": bool(conflicts),
                      "check_topics": check_topics,
                      "recruiter_question": recruiter_question, "score": 5 * len(matched) + len(reasons) - len(checks)})
    return sorted(cards, key=lambda card: (card["conflict"], -card["score"]))[:3]

"""Retrieve short passages from the official guide without using Gemini tokens."""
import hashlib
import math
import os
import re
from collections import Counter
from pathlib import Path

import httpx

import store

SOURCE = "https://docs.google.com/document/d/12lz4L7rbOod86ouZ_ir5pd_uwySbnuw6uUKwNaZcd84/edit"
EXPORT = SOURCE.replace("/edit", "/export?format=txt")
CACHE = Path(__file__).with_name(".knowledge.txt")
DIMENSIONS = 768
PASSAGES = []
STOP = set("a the an to in at of and is are can i me you for on do does what how tell about it this there with my which who".split())
SYNONYMS = {"cost": "price", "fees": "price", "fee": "price", "when": "date", "start": "date", "starts": "date", "classes": "course", "courses": "course", "programmes": "program", "programs": "program", "refunds": "refund"}

# Allow only complete question shapes here. The lexical retriever below finds
# candidates for Gemini, but a close keyword match cannot verify an answer.
ACCELERATOR = r"(?:the )?(?:(?:alumnx )?ai )?fde accelerator(?: program)?"
MENTORSHIP = r"(?:the )?(?:personali[sz]ed )?ai mentorship(?: program)?"
PROGRAM_NAMES = (
    (r"\b(?:ai (?:fde )?|fde )?accelerator with placement support\b", "AI FDE Accelerator with Placement Support"),
    (r"\b(?:ai (?:fde )?|fde )?accelerator\s*(?:\(standard\)|standard(?: plan)?\b)", "AI FDE Accelerator Standard plan"),
    (r"\b(?:ai (?:fde )?|fde )?accelerator\b", "AI FDE Accelerator"),
    (rf"\b{MENTORSHIP}\b", "Personalised AI Mentorship"),
)
PROGRAM_FOLLOW_UPS = (
    (r"how long (?:is (?:it|that|the program)|does (?:it|that|the program) last)|what is (?:its|the) duration",
     "How long is the {program}?"),
    (r"how much (?:does (?:it|that|the program) cost|is (?:it|that|the program))|what is (?:its|the) (?:fee|cost|price)",
     "What is the fee for the {program}?"),
    (r"when does (?:it|that|the program|the cohort) (?:start|begin)", "When does the {program} start?"),
)
VERIFIED_FACTS = (
    (
        r"(?:who (?:founded|started) (?:alumnx(?: ai labs)?)|who is (?:the )?founder of alumnx(?: ai labs)?)",
        r"\bfounded by (Vijender Pochampally)\b",
        "Alumnx AI Labs was founded by {0}.",
    ),
    (
        rf"(?:what is|tell me about|what is included in) {ACCELERATOR}",
        r"\bA (live 6-week program for FDEs and AI engineers[^\n]+)",
        "The AI FDE Accelerator is a {0}",
    ),
    (
        rf"how long (?:is|does) {ACCELERATOR}(?: last)?",
        r"\bA live (6-week) program for FDEs and AI engineers\b",
        "The Alumnx guide describes the AI FDE Accelerator as a live {0} program.",
    ),
    (
        rf"(?:what is the (?:fee|cost|price) (?:for|of)|how much does) {ACCELERATOR}(?: cost)?",
        r"(?m)^The two plans\nStandard \((₹[\d,]+ incl\. GST)\)\nWith Placement Support \((₹[\d,]+ incl\. GST)\)",
        "The AI FDE Accelerator costs {0} for Standard or {1} with Placement Support.",
    ),
    (
        rf"what is the (?:fee|cost|price) (?:for|of) {MENTORSHIP}",
        r"(?m)^3\.2\s+Personalised AI Mentorship[^\n]*\n[^\n]+\n(₹[\d,]+)\nper participant\b",
        "Personalised AI Mentorship costs {0} per participant.",
    ),
    (
        rf"when (?:does|did) {ACCELERATOR}(?: cohort)? (?:start|begin)",
        r"(?m)^(18 Jan to 26 Feb 2027)\s*$",
        "The Alumnx guide lists the AI FDE Accelerator cohort as {0}.",
    ),
    (
        r"is (?:the )?(?:alumnx )?(?:ai )?fde (?:talent hunt )?internship paid",
        r"\bA (paid 2-month FDE internship at Alumnx AI Labs)\.",
        "Yes. The guide says the top two participants receive a {0}.",
    ),
)


def resolve_program_follow_up(question, messages):
    """Use the latest explicitly named program in the user's recent turns."""
    normalized = " ".join(question.lower().strip(" ?.!").replace("what's", "what is").split())
    for shape, rewrite in PROGRAM_FOLLOW_UPS:
        if not re.fullmatch(shape, normalized):
            continue
        for message in reversed([item for item in messages if item["role"] == "user"][-6:]):
            previous = message["text"].lower()
            mentions = set()
            for pattern, program in PROGRAM_NAMES:
                if re.search(pattern, previous):
                    mentions.add(program)
                    previous = re.sub(pattern, " ", previous)
            if len(mentions) == 1:
                return rewrite.format(program=mentions.pop())
            if mentions:
                break
        return None
    return question


def verified_answer(question):
    normalized = " ".join(question.lower().strip(" ?.!").split())
    for shape, evidence, response in VERIFIED_FACTS:
        if re.fullmatch(shape, normalized):
            for index, (passage, _) in enumerate(PASSAGES, 1):
                match = re.search(evidence, passage)
                if match:
                    return response.format(*match.groups()), [{"id": index, "url": SOURCE}]
    return None


def terms(value):
    return [SYNONYMS.get(word, word) for word in re.findall(r"[a-z0-9]+", value.lower())
            if word not in STOP and len(word) > 1]


def vector(tokens):
    values = [0.0] * DIMENSIONS
    for word, count in Counter(tokens).items():
        digest = hashlib.blake2s(word.encode(), digest_size=4).digest()
        number = int.from_bytes(digest, "big")
        values[number % DIMENSIONS] += (1 if number & 1 else -1) * (1 + math.log(count))
    norm = math.sqrt(sum(x*x for x in values)) or 1
    return [round(x / norm, 6) for x in values]


def chunks(document):
    """Keep each passage with its section heading and preserve short rows."""
    heading = ""
    group = []
    limit = 680
    for raw_line in document.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if re.match(r"^\d+(?:\.\d+)*\.?\s{2,}\S", line):
            if group:
                yield "\n".join(filter(None, [heading, *group]))
            heading, group = line, []
            continue
        parts = [line] if len(line) <= 550 else re.split(r"(?<=[.!?])\s+(?=[A-Z])", line)
        for part in parts:
            if group and len("\n".join([heading, *group, part])) > limit:
                yield "\n".join(filter(None, [heading, *group]))
                overlap = re.split(r"(?<=[.!?])\s+", group[-1])[-1]
                group = [overlap] if len(overlap) <= 150 and len(heading) + len(overlap) + len(part) < limit else []
            group.append(part)
    if group:
        yield "\n".join(filter(None, [heading, *group]))


def initialize():
    if not CACHE.exists():
        try:
            response = httpx.get(EXPORT, follow_redirects=True, timeout=12)
            response.raise_for_status()
            if "text/plain" not in response.headers.get("content-type", "") or len(response.content) < 400:
                return
            CACHE.write_text(response.text, encoding="utf-8")
        except (httpx.HTTPError, OSError):
            return
    PASSAGES[:] = [(p, Counter(terms(p))) for p in chunks(CACHE.read_text(encoding="utf-8-sig"))]
    if store.DATABASE_URL and os.getenv("USE_PGVECTOR", "1") == "1":
        with store.connection() as conn:
            store.query(conn, "CREATE EXTENSION IF NOT EXISTS vector")
            store.query(conn, f"CREATE TABLE IF NOT EXISTS knowledge_chunks (id INTEGER PRIMARY KEY, embedding vector({DIMENSIONS}))")
            store.query(conn, "DELETE FROM knowledge_chunks")
            for idx, (_, tokens) in enumerate(PASSAGES):
                store.query(conn, "INSERT INTO knowledge_chunks VALUES (?, ?::vector)",
                            (idx, str(vector(list(tokens.elements())))))


def retrieve(question, context=""):
    requested = set(terms(question))
    if not requested:
        return []
    context_words = set(terms(context))
    ingredients = list(requested)
    if len(requested) < 4:
        ingredients += sorted(context_words)[:12]
    all_ids = range(len(PASSAGES))
    if store.DATABASE_URL and PASSAGES and os.getenv("USE_PGVECTOR", "1") == "1":
        with store.connection() as conn:
            all_ids = [row[0] for row in store.query(
                conn, "SELECT id FROM knowledge_chunks ORDER BY embedding <=> ?::vector LIMIT 20",
                (str(vector(ingredients)),)).fetchall()]
    ranks = []
    for idx in all_ids:
        passage, words = PASSAGES[idx]
        matched = requested.intersection(words)
        if not matched:
            continue
        coverage = len(matched)/len(requested)
        if coverage < 0.34 and len(matched) < 3:
            continue
        score = 4*coverage + sum(1 + math.log(words[x]) for x in matched)
        score += min(3, len(context_words.intersection(words))) * (0.45 if len(requested) < 4 else 0.14)
        ranks.append((score, idx, passage))
    selected = []
    for _, idx, passage in sorted(ranks, reverse=True):
        if all(abs(idx - existing[0]) > 1 for existing in selected):
            selected.append((idx, passage))
        if len(selected) == 3:
            break
    return [{"id": idx + 1, "text": passage, "url": SOURCE} for idx, passage in selected]

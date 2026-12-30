# Can I actually apply?

A chat assistant for the Alumnx AI FDE Talent Hunt. It answers questions from the official program guide and helps students check whether an opening fits their experience, graduation year, location, and start date.

## Run locally

Requirements are Python 3.13 and Node.js 22. The examples below use PowerShell.

```powershell
Copy-Item .env.example .env
Set-Location api
python -m venv .venv
& ./.venv/Scripts/python.exe -m pip install -r requirements.txt
& ./.venv/Scripts/python.exe -m uvicorn main:app --env-file ../.env --port 8000 --no-access-log
```

In another terminal, run `npm ci` and then `npm run dev` from `web`. Open `http://localhost:3000`.

The app can load the official guide without credentials. Without Gemini, it answers a small set of questions only when the exact supporting fact appears in the guide. For other questions it says it couldn't verify the answer. To enable broader sourced answers and sentiment, set `GEMINI_API_KEY`. To enable live job matching, visit [Alumnx Jobs](https://alumnx.com/jobs), choose **Connect through MCP**, and set your personal link as `ALUMNX_MCP_URL`. The default transport is Streamable HTTP. Set `ALUMNX_MCP_TRANSPORT=sse` only if the account endpoint uses legacy SSE.

The default model is Gemini 3.1 Flash-Lite. For the challenge, set `GEMINI_FDE_TALENT_HUNT_KEY` to use the Alumnx proxy. The proxy logs prompts and replies for the organizers. Use fictional data in the demo. The app excludes saved profile fields from sponsored Gemini calls. Set the model and its per-million-token price in `.env` if you use a different model. The dashboard uses provider-reported token counts and displays an estimate in USD.

## Deploy

Deploy the root Dockerfile to a host that supports Docker and outbound HTTPS. It builds the Next.js static interface and serves it with FastAPI, so the deployment uses one origin. The host can set `PORT`, or use port 8000.

- Set the sponsored Gemini key and personal MCP URL as private runtime environment variables.
- Set `DATABASE_URL` to a PostgreSQL database with the pgvector extension available. SQLite is the local default. To persist SQLite on a host without PostgreSQL, mount a writable volume and point `SQLITE_PATH` to a file on it.
- Set `SECURE_COOKIES=1` when deployed over HTTPS.
- Configure the host health check at `/healthz`. The app opens at the root URL.
- Optionally set `DASHBOARD_ADMIN_KEY` to a separate secret for team-level totals. The ordinary dashboard shows the current browser session.

## How it works

1. Next.js sends chat and uploads to FastAPI. An anonymous cookie restores chats in the same browser. PostgreSQL or SQLite stores preferences, redacted chat history, and usage.
2. Program questions use local hashed text vectors and lexical scoring to find up to three official guide passages. Gemini receives the selected passages and bounded context. If there is no match, the app asks a follow-up or reports the gap without a Gemini call.
3. PDF and DOCX files are parsed in memory. The student confirms the extracted skills and preferences. The server searches Alumnx Jobs through its read-only MCP tools. Follow-ups such as “Remote only” reuse the last job keyword and filter by the posting’s work mode. Python ranks jobs with clear conflicts below other results. Each card includes a recruiter question the student can copy.
4. Students can rate each answer. Ending a conversation without feedback triggers up to one short Gemini sentiment check. The dashboard shows direct feedback and inferred sentiment separately, along with conversation and stage-level usage.

The app fetches the guide from the link in the participant brief on first start. It caches a local copy in `api/.knowledge.txt`. Remove the ignored cache and restart to refresh the guide. The application only stores chat and the editable structured profile, and does not keep uploaded files. Use a fictional résumé for a public demo.

## Demo checklist

- Ask about the AI FDE Accelerator, follow up about the schedule, and reopen the conversation.
- Upload a fictional PDF or DOCX, check the extracted skills, add your preferences, and search live jobs. Open the availability preview and try a different location or start date on the same cards. The preview uses the saved listings and consumes zero Gemini tokens.
- Rate a reply and open the dashboard. Show the cost of a program response and that job matching does not add Gemini usage. Use a separate unrated chat to demonstrate inferred sentiment.
- Open the deployed app and video in an incognito window. Make the source repository public, or grant the reviewer access to it.

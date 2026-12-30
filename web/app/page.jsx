'use client';

import { useEffect, useRef, useState } from 'react';

const samples = ['What is the AI FDE Accelerator?', 'When does the next cohort start?', 'Who founded Alumnx AI Labs?'];
const reactions = ['Happy', 'Neutral', 'Not happy'];
const defaults = { skills: [], year: '', location: '', availability: '', qualification: '', experience: '' };
const money = (value) => '$' + Number(value || 0).toFixed(6);

async function api(path, options = {}) {
  const response = await fetch('/api' + path, { cache: 'no-store', ...options });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Something went wrong. Please try again.');
  return payload;
}

function post(data) {
  return { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) };
}

function JobCard({ job, originalStatus }) {
  const [copyState, setCopyState] = useState('');
  const question = job.recruiter_question || `Hi, I’m interested in the ${job.title} role. Is it still accepting applications? Thanks!`;
  const workDetails = [job.location, job.mode].filter(Boolean).join(' · ');

  async function copyQuestion() {
    try {
      await navigator.clipboard.writeText(question);
      setCopyState('copied');
    } catch {
      setCopyState('manual');
    }
  }

  return <section className="job-card">
    <span className={'tag ' + (job.conflict || job.status === 'Potential conflict' ? 'warn' : '')}>{job.status}</span>
    {originalStatus && originalStatus !== job.status && <span className="previous-status muted">Originally {originalStatus.toLowerCase()}</span>}
    <h3>{job.title}</h3>
    {job.company && <p>{job.company}</p>}
    {workDetails && <p className="muted">{workDetails}</p>}
    {job.reasons.map(reason => <p key={reason}>{reason}</p>)}
    {job.checks.map(check => <p className="check" key={check}>{check}</p>)}
    <div className="job-actions">
      <a href={job.url} target="_blank" rel="noreferrer">View job</a>
      <button className="quiet" type="button" onClick={copyQuestion}>Copy recruiter question</button>
      {copyState === 'copied' && <span className="muted" role="status">Copied</span>}
    </div>
    {copyState === 'manual' && <label className="recruiter-question">Copy this message
      <textarea readOnly value={question} rows={3} onFocus={(event) => event.target.select()} />
    </label>}
  </section>;
}

function JobResults({ chatId, result }) {
  const [location, setLocation] = useState(result.job_profile?.location ?? '');
  const [availability, setAvailability] = useState(result.job_profile?.availability ?? '');
  const [preview, setPreview] = useState(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  async function updatePreview(event) {
    event.preventDefault();
    setPending(true);
    setError('');
    try {
      const data = await api(`/chats/${chatId}/jobs/${result.id}/preview`, post({ location, availability: availability || null }));
      setPreview(data.jobs);
    } catch (err) {
      setError(err.message);
    } finally {
      setPending(false);
    }
  }

  function resetPreview() {
    setLocation(result.job_profile.location);
    setAvailability(result.job_profile.availability);
    setPreview(null);
    setError('');
  }

  return <>
    {result.job_profile && <details className="availability-preview">
      <summary>Preview a different start date or work location</summary>
      <form className="profile" onSubmit={updatePreview}>
        <div className="preview-fields">
          <label>Available from <input type="date" value={availability} onChange={(e) => setAvailability(e.target.value)} disabled={pending} /></label>
          <label>Preferred work location <input value={location} onChange={(e) => setLocation(e.target.value)} maxLength={90} placeholder="Hyderabad or remote" disabled={pending} /></label>
        </div>
        <div className="job-actions">
          <button className="primary" disabled={pending}>{pending ? 'Updating…' : 'Update preview'}</button>
          {preview && <button className="quiet" type="button" onClick={resetPreview} disabled={pending}>Reset preview</button>}
        </div>
        {error && <p className="check" role="alert">{error}</p>}
      </form>
    </details>}
    {preview && <small className="usage-note" role="status">Preview applied to the same listings · 0 Gemini tokens</small>}
    <div className="job-stack">{(preview || result.jobs).map((job, index) =>
      <JobCard key={`${job.url}:${job.recruiter_question}`} job={job} originalStatus={preview && result.jobs[index].status} />)}
    </div>
  </>;
}

function Breakdown({ title, values, empty }) {
  return <section className="metric-card">
    <h3>{title}</h3>
    {Object.entries(values || {}).length
      ? Object.entries(values).sort((a, b) => b[1] - a[1]).map(([name, count]) =>
        <div className="bar-row" key={name}><span>{name}</span><b>{count}</b></div>)
      : <p className="muted">{empty}</p>}
  </section>;
}

function Dashboard({ data }) {
  if (!data) return <div className="center muted">Loading analytics…</div>;
  return <section className="dashboard">
    <div className="dash-heading"><div><h2>Analytics</h2><p>Questions, feedback, and the cost of answering.</p></div><span className="tag">{data.scope}</span></div>
    <div className="metric-grid totals">
      <section className="metric-card"><span>Input tokens</span><strong>{data.totals.input.toLocaleString()}</strong></section>
      <section className="metric-card"><span>Output tokens</span><strong>{data.totals.output.toLocaleString()}</strong></section>
      <section className="metric-card"><span>Estimated AI cost</span><strong>{money(data.totals.cost)}</strong></section>
    </div>
    <div className="metric-grid">
      <Breakdown title="What people ask" values={data.topics} empty="Questions will appear here." />
      <Breakdown title="Unanswered topics" values={data.unanswered} empty="No unanswered topics recorded." />
      <Breakdown title="Feedback from students" values={data.feedback} empty="No feedback yet." />
      <Breakdown title="AI-inferred sentiment" values={data.sentiment} empty="No sentiment estimates yet." />
      <Breakdown title="Job details to confirm" values={data.job_checks} empty="No job checks recorded." />
    </div>
    <section className="metric-card usage"><h3>Usage by AI step</h3>
      {Object.entries(data.stages).length ? Object.entries(data.stages).map(([stage, values]) =>
        <div className="bar-row" key={stage}><span>{stage === 'grounded_answer' ? 'Knowledge answer' : 'Sentiment check'}</span><b>{values.input} input · {values.output} output · {money(values.cost)}</b></div>)
        : <p className="muted">No metered Gemini calls yet.</p>}
    </section>
    <section className="metric-card usage"><h3>Usage by conversation</h3>
      {data.chats.length ? <div className="table-wrap"><table><thead><tr><th>Conversation</th><th>Replies</th><th>Input</th><th>Output</th><th>Est. USD</th></tr></thead>
        <tbody>{data.chats.map(chat => <tr key={chat.id}><td>{chat.title}</td><td>{chat.replies}</td><td>{chat.input}</td><td>{chat.output}</td><td>{money(chat.cost)}</td></tr>)}</tbody></table></div>
        : <p className="muted">Start a conversation to see usage here.</p>}
    </section>
  </section>;
}

export default function Home() {
  const [chat, setChat] = useState(null);
  const [chats, setChats] = useState([]);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [page, setPage] = useState('chat');
  const [analytics, setAnalytics] = useState(null);
  const [editing, setEditing] = useState(false);
  const [profile, setProfile] = useState({ ...defaults, skills: '' });
  const [connections, setConnections] = useState(null);
  const [adminKey, setAdminKey] = useState('');
  const file = useRef();
  const bottom = useRef();

  async function refresh() {
    setChats(await api('/chats'));
  }

  useEffect(() => {
    let mounted = true;
    api('/chats').then(async (items) => {
      if (!mounted) return;
      setChats(items);
      if (items.length) {
        const saved = await api('/chats/' + items[0].id);
        if (mounted) setChat(saved);
      }
      const config = await api('/status');
      if (mounted) setConnections(config);
    }).catch((err) => mounted && setError(err.message));
    return () => { mounted = false; };
  }, []);

  useEffect(() => { bottom.current?.scrollIntoView({ block: 'end', behavior: 'smooth' }); },
    [chat?.messages.length, busy, editing]);

  function edit(value = chat?.profile || defaults) {
    setProfile({ ...value, skills: value.skills.join(', ') });
    setEditing(true);
  }

  async function task(label, work) {
    if (busy) return;
    setBusy(label);
    setError('');
    try {
      await work();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function currentChat() {
    return chat || await api('/chats', post({}));
  }

  function send(text = draft) {
    if (!text.trim()) return;
    return task('Checking your request…', async () => {
      const active = await currentChat();
      const updated = await api('/chats/' + active.id + '/message', post({ text: text.trim() }));
      setChat(updated);
      setDraft('');
      await refresh();
    });
  }

  function upload(selected) {
    return task('Reading your résumé…', async () => {
      const active = await currentChat();
      const body = new FormData();
      body.append('file', selected);
      const updated = await api('/chats/' + active.id + '/resume', { method: 'POST', body });
      setChat(updated);
      edit(updated.profile);
      await refresh();
    });
  }

  function search(event) {
    event.preventDefault();
    return task('Checking job listings…', async () => {
      const active = await currentChat();
      const skills = profile.skills.split(',').map(s => s.trim()).filter(Boolean);
      setChat(await api('/chats/' + active.id + '/jobs', post({ ...profile, skills })));
      setEditing(false);
      await refresh();
    });
  }

  function showDashboard(key = '') {
    return task('Loading analytics…', async () => {
      const result = await api('/dashboard', key ? { headers: { 'X-Dashboard-Key': key } } : {});
      setAnalytics(result);
      setPage('dashboard');
    });
  }

  return <main className="workspace">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark" aria-hidden="true">A</div><div><strong>Alumnx</strong><span>AI Labs</span></div></div>
      <button className="new-chat" disabled={!!busy} onClick={() => { setChat(null); setDraft(''); setEditing(false); setPage('chat'); setError(''); }}>＋ New conversation</button>
      <nav aria-label="Workspace">
        <button className={page === 'chat' ? 'active' : ''} onClick={() => setPage('chat')}>Conversations</button>
        <button className={page === 'dashboard' ? 'active' : ''} disabled={!!busy} onClick={() => showDashboard()}>Analytics</button>
      </nav>
      <div className="history" aria-label="Conversation history">
        {chats.map(item => <button key={item.id} className={chat?.id === item.id && page === 'chat' ? 'selected' : ''} disabled={!!busy}
          onClick={() => task('Opening conversation…', async () => { setChat(await api('/chats/' + item.id)); setEditing(false); setDraft(''); setPage('chat'); })}>{item.title}</button>)}
      </div>
      {connections && <div className="connection">{connections.gemini ? 'Gemini connected' : 'Verified guide facts'}<br/>{connections.jobs ? 'Jobs connector configured' : 'Live jobs setup pending'}</div>}
    </aside>

    <section className="main-panel">
      <header className="topbar"><div><h1>Can I actually apply?</h1><p>Program questions and job eligibility</p></div>
        {page === 'chat' && chat?.messages.length > 0 && <button className="quiet" disabled={!!busy || chat.ended}
          onClick={() => task('Wrapping up…', async () => { setChat(await api('/chats/' + chat.id + '/end', post({}))); await refresh(); })}>{chat.ended ? 'Chat ended' : 'End chat'}</button>}
      </header>
      {error && <div role="alert" className="error">{error}<button onClick={() => setError('')} aria-label="Dismiss error">×</button></div>}
      {page === 'dashboard' ? <>
        <Dashboard data={analytics} />
        <form className="admin-form" onSubmit={(event) => { event.preventDefault(); showDashboard(adminKey); }}>
          <label>Team dashboard key <input type="password" value={adminKey} onChange={(e) => setAdminKey(e.target.value)} placeholder="Optional admin access" /></label>
          <button className="quiet" disabled={!adminKey || !!busy}>View team totals</button>
        </form>
      </> : <>
        <div className="feed" aria-live="polite">
          {!chat?.messages.length && <div className="welcome"><span className="welcome-mark" aria-hidden="true">✳</span>
            <h2>What would you like to check?</h2><p>Ask about an Alumnx program or share a résumé to see which jobs fit your skills and schedule.</p>
            <div className="prompts">{samples.map(sample => <button onClick={() => send(sample)} disabled={!!busy} key={sample}>{sample}</button>)}</div>
          </div>}
          {chat?.messages.map(m => <article key={m.id} className={'message ' + m.role}>
            <p>{m.text}</p>
            {!!m.citations?.length && <a className="source" href={m.citations[0].url} target="_blank" rel="noreferrer">Official Alumnx guide</a>}
            {m.usage && <small className="usage-note">{m.usage.input} input · {m.usage.output} output · {money(m.usage.cost)} estimated</small>}
            {m.job_search && <small className="usage-note">
              Alumnx Jobs · {m.job_search.keyword}{m.job_search.internship_only && ' · Internships only'}
              {m.job_search.remote_only && ' · Remote only'} · 0 Gemini tokens
            </small>}
            {!!m.jobs?.length && <JobResults chatId={chat.id} result={m} />}
            {m.role === 'assistant' && <div className="feedback"><span>Was this helpful?</span>
              {reactions.map(label => <button key={label} disabled={!!busy} aria-pressed={chat.feedback.some(f => f.message_id === m.id && f.label === label)}
                onClick={() => task('Saving feedback…', async () => setChat(await api('/chats/' + chat.id + '/feedback/' + m.id, post({ label }))))}>{label}</button>)}
            </div>}
          </article>)}
          {editing && <form className="profile" onSubmit={search}>
            <div className="profile-title"><h3>Check your job preferences</h3><button type="button" className="quiet" onClick={() => setEditing(false)}>Close</button></div>
            <label>Skills <input required value={profile.skills} onChange={(e) => setProfile({ ...profile, skills: e.target.value })} placeholder="Python, React, SQL" /></label>
            <div className="profile-grid">
              <label>Graduation year <input inputMode="numeric" pattern="20[0-4][0-9]" placeholder="2027" value={profile.year} onChange={(e) => setProfile({ ...profile, year: e.target.value })} /></label>
              <label>Preferred location <input maxLength={90} placeholder="Hyderabad or remote" value={profile.location} onChange={(e) => setProfile({ ...profile, location: e.target.value })} /></label>
              <label>Available from <input type="date" value={profile.availability} onChange={(e) => setProfile({ ...profile, availability: e.target.value })} /></label>
            </div>
            <button className="primary" disabled={!!busy}>Search Alumnx Jobs</button>
          </form>}
          {busy && <div className="loading" role="status">{busy}</div>}
          <div ref={bottom} />
        </div>
        <div className="compose">
          <form onSubmit={(event) => { event.preventDefault(); send(); }}>
            <label className="visually-hidden" htmlFor="question">Ask about Alumnx</label>
            <input id="question" type="text" maxLength={1200} placeholder="Ask about an Alumnx program…" value={draft} onChange={(e) => setDraft(e.target.value)} />
            <button className="primary" disabled={!draft.trim() || !!busy}>Send</button>
          </form>
          <div className="compose-actions">
            <input ref={file} type="file" accept=".pdf,.docx" hidden onChange={(event) => { const selected = event.target.files[0]; event.target.value = ''; if (selected) upload(selected); }} />
            <button className="quiet" type="button" onClick={() => file.current.click()} disabled={!!busy}>Attach résumé</button>
            <button className="quiet" type="button" onClick={() => edit()} disabled={!!busy}>Job preferences</button>
            <span>PDF or Word · 4 MB max</span>
            {connections?.sponsored && <span>Alumnx can review AI prompts and replies. Keep personal details out of chat.</span>}
          </div>
        </div>
      </>}
    </section>
  </main>;
}

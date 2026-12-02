import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import JobsPanel from "./Jobs.jsx";
import { SAMPLES } from "./samples.js";

const STATUS_LABEL = {
  processing: "Agents working…",
  awaiting_shortlist_approval: "Awaiting shortlist approval",
  awaiting_email_approval: "Awaiting email approval",
  completed: "Email sent",
  closed_without_email: "Closed (email discarded)",
  error: "Error",
};

const statusClass = (s) =>
  s?.startsWith("awaiting") ? "warn" : s === "completed" ? "ok" : s === "error" ? "err" : "muted";

// Message shown when a workflow finishes a background step (status change seen while polling).
function transitionMessage(app, before) {
  // Fast steps (e.g. sending an approved email) can finish between two polls, so a
  // direct awaiting_* -> next-status jump counts too.
  if (before !== undefined && before !== "processing" && !before.startsWith("awaiting")) return null;
  const name = app.candidate_name;
  switch (app.status) {
    case "awaiting_shortlist_approval":
      return { tone: "info", text: `🔎 ${name} was screened and matched to ${app.job_title} (score ${app.match_score}). Ready for your shortlist review.` };
    case "awaiting_email_approval":
      return { tone: "info", text: `✉️ The email draft for ${name} is ready for your approval.` };
    case "completed":
      return { tone: "ok", text: `✅ Email sent to ${name} (${app.candidate_email}).` };
    case "error":
      return { tone: "err", text: `⚠️ Something went wrong for ${name}: ${app.error || "unknown error"}` };
    default:
      return null;
  }
}

export default function App() {
  const [apps, setApps] = useState([]);
  const [jobs, setJobs] = useState([]);
  const [outbox, setOutbox] = useState([]);
  const [tab, setTab] = useState("pending");
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState("");
  const [toasts, setToasts] = useState([]);
  const prevStatus = useRef(null);

  const dismiss = useCallback((id) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const notify = useCallback(
    (text, tone = "ok") => {
      const id = `${Date.now()}-${Math.random()}`;
      setToasts((t) => [...t, { id, text, tone }]);
      setTimeout(() => dismiss(id), 7000);
    },
    [dismiss]
  );

  const refresh = useCallback(async () => {
    try {
      const [a, o] = await Promise.all([api.applications(), api.outbox()]);
      const prev = prevStatus.current;
      if (prev) {
        for (const app of a) {
          const before = prev.get(app.thread_id);
          if (before === app.status) continue;
          const msg = transitionMessage(app, before);
          if (msg) notify(msg.text, msg.tone);
        }
      }
      prevStatus.current = new Map(a.map((x) => [x.thread_id, x.status]));
      setApps(a);
      setOutbox(o);
      setError("");
    } catch (e) {
      setError(`Cannot reach the API: ${e.message}`);
    }
  }, [notify]);

  const reloadJobs = useCallback(() => api.jobs().then(setJobs).catch(() => {}), []);

  useEffect(() => {
    reloadJobs();
    refresh();
    const id = setInterval(refresh, 3000);
    return () => clearInterval(id);
  }, [refresh, reloadJobs]);

  const pending = apps.filter((a) => a.status.startsWith("awaiting"));
  const processing = apps.filter((a) => a.status === "processing");

  return (
    <div className="page">
      <header className="top">
        <div>
          <h1>🤝 HireMate AI</h1>
          <p className="sub">Multi-agent recruiting assistant · LangGraph + human-in-the-loop</p>
        </div>
        <div className="stats">
          <Stat label="Pending approvals" value={pending.length} tone="warn" />
          <Stat label="Applications" value={apps.length} />
          <Stat label="Emails sent" value={outbox.length} tone="ok" />
        </div>
      </header>

      {error && <div className="banner err">{error}</div>}

      <div className="layout">
        <NewApplication onCreated={refresh} />

        <main>
          {/* Only shown while agents are busy; announced politely to screen readers. */}
          <div role="status" aria-live="polite">
            {processing.length > 0 && (
              <div className="working">
                <span className="spinner" aria-hidden="true" />
                <span>
                  AI agents are working on{" "}
                  <b>{processing.map((a) => a.candidate_name).join(", ")}</b>… they'll show up in Pending approvals when ready.
                </span>
              </div>
            )}
          </div>
          <nav className="tabs">
            <button className={tab === "pending" ? "active" : ""} onClick={() => setTab("pending")}>
              Pending approvals {pending.length > 0 && <span className="pill">{pending.length}</span>}
            </button>
            <button className={tab === "all" ? "active" : ""} onClick={() => setTab("all")}>
              All applications
            </button>
            <button className={tab === "outbox" ? "active" : ""} onClick={() => setTab("outbox")}>
              Sent emails
            </button>
            <button className={tab === "jobs" ? "active" : ""} onClick={() => setTab("jobs")}>
              Jobs <span className="count">{jobs.length}</span>
            </button>
          </nav>

          {tab === "pending" &&
            (pending.length === 0 ? (
              <Empty text="No workflows are waiting for a human. Submit a resume to start one." />
            ) : (
              pending.map((a) => (
                <ApprovalCard key={a.thread_id} app={a} jobs={jobs} onDone={refresh} onOpen={setSelected} notify={notify} />
              ))
            ))}

          {tab === "all" && <ApplicationsTable apps={apps} onOpen={setSelected} />}
          {tab === "outbox" && <Outbox emails={outbox} />}
          {tab === "jobs" && <JobsPanel notify={notify} onChanged={reloadJobs} />}
        </main>
      </div>

      {selected && <Details threadId={selected} onClose={() => setSelected(null)} />}
      <Toasts toasts={toasts} onClose={dismiss} />
    </div>
  );
}

function Toasts({ toasts, onClose }) {
  return (
    <div className="toasts" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.tone}`} role="status">
          <span>{t.text}</span>
          <button className="link" aria-label="Dismiss message" onClick={() => onClose(t.id)}>
            ✕
          </button>
        </div>
      ))}
    </div>
  );
}

// Confirmation shown right after the human clicks Approve / Edit / Reject.
function decisionMessage(pending, action, draft, jobs, name) {
  if (pending.step === "shortlist") {
    if (action === "reject")
      return { tone: "muted", text: `✕ ${name} was not shortlisted. A polite rejection email is being drafted for your review.` };
    const jobId = action === "edit" ? draft.job_id : pending.match.job_id;
    const title = jobs.find((j) => j.id === jobId)?.title || pending.match.job_title;
    return { tone: "ok", text: `✓ ${name} is shortlisted for ${title}. Drafting the interview invitation…` };
  }
  if (action === "reject") return { tone: "muted", text: `✕ Email discarded. Nothing was sent to ${pending.to}.` };
  return {
    tone: "ok",
    text: action === "edit" ? `✓ Your edited email is being sent to ${pending.to}…` : `✓ Approved. Sending the email to ${pending.to}…`,
  };
}

function Stat({ label, value, tone }) {
  return (
    <div className={`stat ${tone || ""}`}>
      <strong>{value}</strong>
      <span>{label}</span>
    </div>
  );
}

function Empty({ text }) {
  return <div className="empty">{text}</div>;
}

const MAX_PDF_MB = 5;

function NewApplication({ onCreated }) {
  const blank = { candidate_name: "", candidate_email: "", resume: "" };
  const [form, setForm] = useState(blank);
  const [mode, setMode] = useState("pdf"); // pdf | text
  const [file, setFile] = useState(null);
  const [fileKey, setFileKey] = useState(0); // remount the file input to clear it
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  const pickFile = (e) => {
    const f = e.target.files?.[0] || null;
    setMsg("");
    if (f && !f.name.toLowerCase().endsWith(".pdf")) {
      setMsg("Error: please choose a .pdf file.");
      setFile(null);
      setFileKey((k) => k + 1);
      return;
    }
    if (f && f.size > MAX_PDF_MB * 1024 * 1024) {
      setMsg(`Error: PDF is larger than ${MAX_PDF_MB} MB.`);
      setFile(null);
      setFileKey((k) => k + 1);
      return;
    }
    setFile(f);
  };

  const submit = async (e) => {
    e.preventDefault();
    if (mode === "pdf" && !file) {
      setMsg("Error: please choose a PDF resume.");
      return;
    }
    setBusy(true);
    setMsg("");
    try {
      if (mode === "pdf") {
        const fd = new FormData();
        fd.append("candidate_name", form.candidate_name);
        fd.append("candidate_email", form.candidate_email);
        fd.append("resume_pdf", file);
        await api.upload(fd);
      } else {
        await api.create(form);
      }
      setForm(blank);
      setFile(null);
      setFileKey((k) => k + 1);
      setMsg("Submitted - the agents are screening and matching this resume.");
      onCreated();
    } catch (err) {
      setMsg(`Error: ${err.message}`);
    } finally {
      setBusy(false);
    }
  };

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  return (
    <aside className="card form">
      <h2>New application</h2>
      <form onSubmit={submit}>
        <label>
          Candidate name
          <input value={form.candidate_name} onChange={set("candidate_name")} required />
        </label>
        <label>
          Email
          <input type="email" value={form.candidate_email} onChange={set("candidate_email")} required />
        </label>

        <div className="mode" role="tablist" aria-label="Resume input">
          <button type="button" role="tab" aria-selected={mode === "pdf"} className={mode === "pdf" ? "active" : ""} onClick={() => setMode("pdf")}>
            Upload PDF
          </button>
          <button type="button" role="tab" aria-selected={mode === "text"} className={mode === "text" ? "active" : ""} onClick={() => setMode("text")}>
            Paste text
          </button>
        </div>

        {mode === "pdf" ? (
          <label className={`dropzone ${file ? "has-file" : ""}`}>
            <input key={fileKey} type="file" accept="application/pdf,.pdf" onChange={pickFile} />
            {file ? (
              <>
                <strong>📄 {file.name}</strong>
                <span>{(file.size / 1024).toFixed(0)} KB · click to choose a different file</span>
              </>
            ) : (
              <>
                <strong>Choose resume PDF</strong>
                <span>Text-based PDF, max {MAX_PDF_MB} MB / 10 pages (scanned images can't be read)</span>
              </>
            )}
          </label>
        ) : (
          <>
            <div className="samples">
              <span>Try a sample:</span>
              {SAMPLES.map((s) => (
                <button
                  key={s.label}
                  type="button"
                  className="chip"
                  onClick={() => {
                    const { label, ...rest } = s;
                    setForm(rest);
                  }}
                >
                  {s.label}
                </button>
              ))}
            </div>
            <label>
              Resume (plain text)
              <textarea rows={11} value={form.resume} onChange={set("resume")} required minLength={50} />
            </label>
          </>
        )}

        <button className="primary" disabled={busy}>
          {busy ? (mode === "pdf" ? "Uploading…" : "Submitting…") : "Run AI screening"}
        </button>
        {msg && <p className={`hint ${msg.startsWith("Error") ? "error-text" : ""}`}>{msg}</p>}
      </form>
    </aside>
  );
}

function ApprovalCard({ app, jobs, onDone, onOpen, notify }) {
  const [detail, setDetail] = useState(null);
  const [mode, setMode] = useState("view"); // view | edit | reject
  const [draft, setDraft] = useState({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    api.application(app.thread_id).then((d) => {
      setDetail(d);
      const p = d.pending;
      if (p?.step === "shortlist") setDraft({ job_id: p.match.job_id, note: "" });
      if (p?.step === "send_email") setDraft({ subject: p.email.subject, body: p.email.body });
    });
  }, [app.thread_id, app.status]);

  const pending = detail?.pending;
  if (!pending) return <div className="card loading">Loading {app.candidate_name}…</div>;

  const send = async (action) => {
    setBusy(true);
    setErr("");
    try {
      const payload = { action };
      if (action === "edit") Object.assign(payload, draft);
      if (action === "reject" && draft.note) payload.note = draft.note;
      await api.decide(app.thread_id, payload);
      const msg = decisionMessage(pending, action, draft, jobs, app.candidate_name);
      notify(msg.text, msg.tone);
      onDone();
    } catch (e) {
      setErr(e.message);
      setBusy(false);
    }
  };

  const isShortlist = pending.step === "shortlist";

  return (
    <article className="card approval">
      <div className="approval-head">
        <div>
          <span className={`badge ${isShortlist ? "blue" : "purple"}`}>
            {isShortlist ? "⏸ Before shortlist" : "⏸ Before send email"}
          </span>
          <h3>{pending.question}</h3>
        </div>
        <button className="link" onClick={() => onOpen(app.thread_id)}>
          Timeline →
        </button>
      </div>

      {isShortlist ? <ShortlistBody pending={pending} /> : <EmailBody pending={pending} />}

      {mode === "edit" && isShortlist && (
        <div className="edit">
          <label>
            Shortlist for job
            <select value={draft.job_id} onChange={(e) => setDraft({ ...draft, job_id: e.target.value })}>
              {jobs.map((j) => (
                <option key={j.id} value={j.id}>
                  {j.id} · {j.title}
                </option>
              ))}
            </select>
          </label>
          <label>
            Note for the email writer (optional)
            <input value={draft.note || ""} onChange={(e) => setDraft({ ...draft, note: e.target.value })} />
          </label>
        </div>
      )}

      {mode === "edit" && !isShortlist && (
        <div className="edit">
          <label>
            Subject
            <input value={draft.subject} onChange={(e) => setDraft({ ...draft, subject: e.target.value })} />
          </label>
          <label>
            Body
            <textarea rows={9} value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} />
          </label>
        </div>
      )}

      {mode === "reject" && isShortlist && (
        <div className="edit">
          <label>
            Reason (optional, passed to the rejection email)
            <input value={draft.note || ""} onChange={(e) => setDraft({ ...draft, note: e.target.value })} />
          </label>
        </div>
      )}

      {err && <p className="banner err">{err}</p>}

      <div className="actions">
        {mode === "view" ? (
          <>
            <button className="approve" disabled={busy} onClick={() => send("approve")}>
              ✓ Approve
            </button>
            <button disabled={busy} onClick={() => setMode("edit")}>
              ✎ Edit
            </button>
            <button className="reject" disabled={busy} onClick={() => (isShortlist ? setMode("reject") : send("reject"))}>
              ✕ Reject
            </button>
          </>
        ) : (
          <>
            <button
              className={mode === "edit" ? "approve" : "reject"}
              disabled={busy}
              onClick={() => send(mode)}
            >
              {mode === "edit" ? (isShortlist ? "Save & shortlist" : "Save & send") : "Confirm reject"}
            </button>
            <button disabled={busy} onClick={() => setMode("view")}>
              Cancel
            </button>
          </>
        )}
        {busy && <span className="hint">Resuming workflow…</span>}
      </div>
    </article>
  );
}

function ShortlistBody({ pending }) {
  const { screening: s, match: m } = pending;
  return (
    <div className="grid2">
      <section>
        <h4>Screener</h4>
        <p>
          <b>{s.primary_role}</b> · {s.years_experience} yrs · {s.education}
        </p>
        <p className="muted">{s.summary}</p>
        <div className="tags">
          {s.skills.map((k) => (
            <span key={k} className="tag">
              {k}
            </span>
          ))}
        </div>
        {s.red_flags?.length > 0 && <p className="flag">⚠ {s.red_flags.join("; ")}</p>}
      </section>
      <section>
        <h4>Matcher</h4>
        <p>
          <b>{m.job_title}</b> <span className="muted">({m.job_id})</span>
        </p>
        <Score value={m.match_score} />
        <p className="muted">{m.reasoning}</p>
        <div className="tags">
          {m.matched_skills.map((k) => (
            <span key={k} className="tag ok">
              ✓ {k}
            </span>
          ))}
          {m.missing_skills.map((k) => (
            <span key={k} className="tag miss">
              – {k}
            </span>
          ))}
        </div>
        <p className="tiny">via {m.method}</p>
      </section>
    </div>
  );
}

function Score({ value }) {
  const tone = value >= 80 ? "ok" : value >= 50 ? "warn" : "err";
  return (
    <div className="score">
      <div className={`bar ${tone}`} style={{ width: `${value}%` }} />
      <span>{value}/100</span>
    </div>
  );
}

function EmailBody({ pending }) {
  return (
    <div className="email">
      <p className="muted">
        To: {pending.to} · Type: <b>{pending.email.kind.replace("_", " ")}</b>
      </p>
      <p>
        <b>Subject:</b> {pending.email.subject}
      </p>
      <pre>{pending.email.body}</pre>
    </div>
  );
}

function ApplicationsTable({ apps, onOpen }) {
  if (apps.length === 0) return <Empty text="No applications yet." />;
  return (
    <div className="card table-wrap">
      <table>
        <thead>
          <tr>
            <th>Candidate</th>
            <th>Best match</th>
            <th>Score</th>
            <th>Status</th>
            <th>Updated</th>
          </tr>
        </thead>
        <tbody>
          {apps.map((a) => (
            <tr key={a.thread_id} onClick={() => onOpen(a.thread_id)}>
              <td>
                <b>{a.candidate_name}</b>
                <div className="tiny">{a.candidate_email}</div>
              </td>
              <td>{a.job_title || "—"}</td>
              <td>{a.match_score ?? "—"}</td>
              <td>
                <span className={`badge ${statusClass(a.status)}`}>{STATUS_LABEL[a.status] || a.status}</span>
              </td>
              <td className="tiny">{new Date(a.updated_at).toLocaleString()}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Outbox({ emails }) {
  if (emails.length === 0) return <Empty text="No emails sent yet. Emails are only sent after a human approves them." />;
  return emails.map((e) => (
    <article key={e.id} className="card email">
      <p className="muted">
        #{e.id} · To {e.to_email} · {e.kind?.replace("_", " ")} · {new Date(e.sent_at).toLocaleString()}
      </p>
      <p>
        <b>{e.subject}</b>
      </p>
      <pre>{e.body}</pre>
    </article>
  ));
}

function Details({ threadId, onClose }) {
  const [d, setD] = useState(null);
  useEffect(() => {
    api.application(threadId).then(setD);
  }, [threadId]);
  return (
    <div className="overlay" onClick={onClose}>
      <div className="drawer" onClick={(e) => e.stopPropagation()}>
        <button className="link close" onClick={onClose}>
          ✕
        </button>
        {!d ? (
          <p>Loading…</p>
        ) : (
          <>
            <h2>{d.candidate_name}</h2>
            <p className="tiny">Thread {d.thread_id}</p>
            <span className={`badge ${statusClass(d.status)}`}>{STATUS_LABEL[d.status] || d.status}</span>
            {d.error && <p className="banner err">{d.error}</p>}
            <h4>Agent timeline</h4>
            <ol className="timeline">
              {(d.state?.history || []).map((h, i) => (
                <li key={i}>
                  <span className={`who ${h.agent}`}>{h.agent}</span> {h.summary}
                </li>
              ))}
              {d.pending && (
                <li>
                  <span className="who human">human</span> ⏸ waiting: {d.pending.question}
                </li>
              )}
            </ol>
            <h4>Resume{d.state?.resume_filename ? ` (from ${d.state.resume_filename})` : ""}</h4>
            <pre className="resume">{d.state?.resume}</pre>
          </>
        )}
      </div>
    </div>
  );
}

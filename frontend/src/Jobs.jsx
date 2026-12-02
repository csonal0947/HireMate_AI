import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const SENIORITY = ["Junior", "Mid-level", "Mid-Senior", "Senior", "Lead"];
const EMPTY_JOB = {
  title: "",
  department: "",
  location: "",
  seniority: "Mid-level",
  min_years: 2,
  required_skills: [],
  nice_to_have: [],
  description: "",
};

export default function JobsPanel({ notify, onChanged }) {
  const [jobs, setJobs] = useState(null);
  const [editing, setEditing] = useState(null); // null | "new" | job object
  const [showClosed, setShowClosed] = useState(false);
  const [busyId, setBusyId] = useState(null);

  const load = useCallback(async () => {
    try {
      setJobs(await api.allJobs());
    } catch (e) {
      notify(`⚠️ Could not load jobs: ${e.message}`, "err");
    }
  }, [notify]);

  useEffect(() => {
    load();
  }, [load]);

  const afterChange = async () => {
    await load();
    onChanged();
  };

  const toggle = async (job) => {
    const closing = job.status === "open";
    if (closing && !window.confirm(`Close ${job.id} · ${job.title}?\n\nThe matcher will stop suggesting this job. You can reopen it later.`)) return;
    setBusyId(job.id);
    try {
      if (closing) {
        await api.closeJob(job.id);
        notify(`🔒 ${job.title} is closed. New applicants won't be matched to it.`, "muted");
      } else {
        await api.reopenJob(job.id);
        notify(`✓ ${job.title} is open again and searchable by the matcher.`, "ok");
      }
      await afterChange();
    } catch (e) {
      notify(`⚠️ ${e.message}`, "err");
    } finally {
      setBusyId(null);
    }
  };

  if (editing) {
    return (
      <JobForm
        initial={editing === "new" ? EMPTY_JOB : editing}
        jobId={editing === "new" ? null : editing.id}
        onCancel={() => setEditing(null)}
        onSaved={async (job, isNew) => {
          notify(
            isNew
              ? `✓ ${job.title} (${job.id}) was added. New applicants can be matched to it right away.`
              : `✓ ${job.title} was updated. Matching now uses the new requirements.`,
            "ok"
          );
          setEditing(null);
          await afterChange();
        }}
      />
    );
  }

  if (!jobs) return <div className="card loading">Loading jobs…</div>;

  const openCount = jobs.filter((j) => j.status === "open").length;
  const closedCount = jobs.length - openCount;
  const visible = jobs.filter((j) => showClosed || j.status === "open");

  return (
    <div>
      <div className="jobs-head">
        <div>
          <h2>Open roles ({openCount})</h2>
          <p className="tiny">The matcher only compares applicants against open roles. Edits apply to new applicants immediately.</p>
        </div>
        <button className="primary inline" onClick={() => setEditing("new")}>
          + New job
        </button>
      </div>
      {closedCount > 0 && (
        <label className="check">
          <input type="checkbox" checked={showClosed} onChange={(e) => setShowClosed(e.target.checked)} />
          Show closed roles ({closedCount})
        </label>
      )}
      {visible.map((job) => (
        <article key={job.id} className={`card job ${job.status}`}>
          <div className="approval-head">
            <div>
              <span className="tiny">{job.id}</span>{" "}
              {job.status === "closed" && <span className="badge muted">Closed</span>}
              <h3>{job.title}</h3>
              <p className="muted job-meta">
                {job.seniority} · {job.min_years}+ yrs · {job.department} · {job.location}
              </p>
            </div>
            <div className="job-actions">
              <button disabled={busyId === job.id} onClick={() => setEditing(job)}>
                ✎ Edit
              </button>
              <button className={job.status === "open" ? "reject" : "approve"} disabled={busyId === job.id} onClick={() => toggle(job)}>
                {job.status === "open" ? "Close" : "Reopen"}
              </button>
            </div>
          </div>
          <h4>Required skills</h4>
          <div className="tags">
            {job.required_skills.map((s) => (
              <span key={s} className="tag ok">
                {s}
              </span>
            ))}
          </div>
          {job.nice_to_have.length > 0 && (
            <>
              <h4>Nice to have</h4>
              <div className="tags">
                {job.nice_to_have.map((s) => (
                  <span key={s} className="tag">
                    {s}
                  </span>
                ))}
              </div>
            </>
          )}
          <p className="muted job-desc">{job.description}</p>
        </article>
      ))}
    </div>
  );
}

function JobForm({ initial, jobId, onCancel, onSaved }) {
  const [job, setJob] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const set = (k) => (e) => setJob({ ...job, [k]: k === "min_years" ? Number(e.target.value) : e.target.value });

  const save = async (e) => {
    e.preventDefault();
    if (job.required_skills.length === 0) {
      setErr("Add at least one required skill (type it and press Enter).");
      return;
    }
    setBusy(true);
    setErr("");
    const body = {
      title: job.title,
      department: job.department,
      location: job.location,
      seniority: job.seniority,
      min_years: job.min_years,
      required_skills: job.required_skills,
      nice_to_have: job.nice_to_have,
      description: job.description,
    };
    try {
      const saved = jobId ? await api.updateJob(jobId, body) : await api.createJob(body);
      await onSaved(saved, !jobId);
    } catch (e2) {
      setErr(e2.message);
      setBusy(false);
    }
  };

  return (
    <form className="card job-form" onSubmit={save}>
      <h2>{jobId ? `Edit ${jobId}` : "New job"}</h2>
      <label>
        Job title
        <input value={job.title} onChange={set("title")} required minLength={2} maxLength={120} placeholder="e.g. Machine Learning Engineer" />
      </label>
      <div className="row3">
        <label>
          Department
          <input value={job.department} onChange={set("department")} required maxLength={80} placeholder="e.g. AI Platform" />
        </label>
        <label>
          Location
          <input value={job.location} onChange={set("location")} required maxLength={120} placeholder="e.g. Remote (India)" />
        </label>
        <label>
          Seniority
          <select value={job.seniority} onChange={set("seniority")}>
            {SENIORITY.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
      </div>
      <label className="narrow">
        Minimum years of experience
        <input type="number" min={0} max={40} value={job.min_years} onChange={set("min_years")} required />
      </label>
      <SkillInput
        label="Required skills"
        hint="Type a skill and press Enter or comma. These decide the match."
        value={job.required_skills}
        onChange={(v) => setJob({ ...job, required_skills: v })}
        tone="ok"
      />
      <SkillInput
        label="Nice to have (optional)"
        hint="Bonus skills; they raise the score but aren't required."
        value={job.nice_to_have}
        onChange={(v) => setJob({ ...job, nice_to_have: v })}
      />
      <label>
        Description
        <textarea rows={5} value={job.description} onChange={set("description")} required minLength={20} maxLength={4000} placeholder="What will this person do? The matcher reads this too." />
      </label>
      {err && <p className="banner err">{err}</p>}
      <div className="actions">
        <button className="approve" disabled={busy}>
          {busy ? "Saving…" : jobId ? "Save changes" : "Add job"}
        </button>
        <button type="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function SkillInput({ label, hint, value, onChange, tone = "" }) {
  const [text, setText] = useState("");

  const add = (raw) => {
    const parts = raw.split(",").map((s) => s.trim()).filter(Boolean);
    const next = [...value];
    for (const p of parts) if (!next.some((v) => v.toLowerCase() === p.toLowerCase())) next.push(p);
    onChange(next);
    setText("");
  };

  const onKey = (e) => {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault();
      if (text.trim()) add(text);
    } else if (e.key === "Backspace" && !text && value.length) {
      onChange(value.slice(0, -1));
    }
  };

  return (
    <div className="skill-input">
      <span className="field-label">{label}</span>
      <div className="skill-box">
        {value.map((s) => (
          <span key={s} className={`tag ${tone}`}>
            {s}
            <button type="button" aria-label={`Remove ${s}`} onClick={() => onChange(value.filter((v) => v !== s))}>
              ×
            </button>
          </span>
        ))}
        <input
          aria-label={label}
          value={text}
          onChange={(e) => (e.target.value.includes(",") ? add(e.target.value) : setText(e.target.value))}
          onKeyDown={onKey}
          onBlur={() => text.trim() && add(text)}
          placeholder={value.length ? "" : "e.g. Python"}
        />
      </div>
      <span className="tiny">{hint}</span>
    </div>
  );
}

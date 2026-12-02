async function request(path, options = {}) {
  const res = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const detail = Array.isArray(body.detail) ? body.detail.map((d) => d.msg).join(", ") : body.detail;
    throw new Error(detail || `${res.status} ${res.statusText}`);
  }
  return res.json();
}

export const api = {
  jobs: () => request("/jobs"),
  allJobs: () => request("/jobs?include_closed=true"),
  createJob: (job) => request("/jobs", { method: "POST", body: JSON.stringify(job) }),
  updateJob: (id, job) => request(`/jobs/${id}`, { method: "PUT", body: JSON.stringify(job) }),
  closeJob: (id) => request(`/jobs/${id}/close`, { method: "POST" }),
  reopenJob: (id) => request(`/jobs/${id}/reopen`, { method: "POST" }),
  applications: () => request("/applications"),
  application: (id) => request(`/applications/${id}`),
  create: (data) => request("/applications", { method: "POST", body: JSON.stringify(data) }),
  // multipart/form-data: let the browser set the Content-Type (with boundary).
  upload: (formData) => request("/applications/upload", { method: "POST", body: formData, headers: {} }),
  decide: (id, decision) =>
    request(`/applications/${id}/decision`, { method: "POST", body: JSON.stringify(decision) }),
  outbox: () => request("/outbox"),
};

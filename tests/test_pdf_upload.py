"""PDF resume upload: text extraction and the /api/applications/upload endpoint.

The agent workflow itself is not run here (`_run` is stubbed); only Postgres is needed.
"""

import pytest
from fastapi.testclient import TestClient

from hiremate import api, store
from hiremate.pdf import ResumePDFError, extract_resume_text


def make_pdf(lines: list[str]) -> bytes:
    """Build a minimal one-page, text-based PDF (no extra libraries needed)."""
    text_ops = "BT /F1 11 Tf 50 750 Td 14 TL " + " ".join(
        "(" + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") '" for line in lines
    ) + " ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(text_ops), text_ops.encode("latin-1")),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, obj)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


RESUME_LINES = [
    "Priya Sharma - Data Engineer, 5 years",
    "Built PySpark pipelines processing 2 TB per day, orchestrated with Airflow.",
    "dbt models in Snowflake, Kafka streaming ingestion, Great Expectations checks.",
]


def test_extracts_text_from_pdf():
    text = extract_resume_text(make_pdf(RESUME_LINES))
    assert "Priya Sharma" in text
    assert "Airflow" in text


@pytest.mark.parametrize(
    "data, message",
    [
        (b"hello, I am not a pdf at all" * 5, "not a PDF"),
        (make_pdf([]), "No readable text"),  # e.g. a scanned / image-only PDF
        (b"%PDF-1.4 garbage that is not really a pdf", "Could not read"),
    ],
)
def test_rejects_unusable_pdfs(data, message):
    with pytest.raises(ResumePDFError, match=message):
        extract_resume_text(data)


@pytest.fixture
def client(monkeypatch):
    store.init_db()
    started = []
    monkeypatch.setattr(api, "_run", lambda thread_id, payload, name="": started.append(payload))
    # No `with` block: the app's startup (job seeding, graph) isn't needed for these tests.
    return TestClient(api.app), started


def test_upload_endpoint_starts_workflow(client):
    http, started = client
    res = http.post(
        "/api/applications/upload",
        data={"candidate_name": "Priya Sharma", "candidate_email": "priya@example.com"},
        files={"resume_pdf": ("priya_resume.pdf", make_pdf(RESUME_LINES), "application/pdf")},
    )
    assert res.status_code == 202, res.text
    assert store.get_application(res.json()["thread_id"])["candidate_name"] == "Priya Sharma"
    assert "PySpark" in started[0]["resume"]
    assert started[0]["resume_filename"] == "priya_resume.pdf"


@pytest.mark.parametrize(
    "filename, email, status, detail",
    [
        ("resume.docx", "priya@example.com", 415, ".pdf"),
        ("resume.pdf", "not-an-email", 422, "valid email"),
    ],
)
def test_upload_endpoint_validation(client, filename, email, status, detail):
    http, started = client
    res = http.post(
        "/api/applications/upload",
        data={"candidate_name": "Priya", "candidate_email": email},
        files={"resume_pdf": (filename, make_pdf(RESUME_LINES), "application/pdf")},
    )
    assert res.status_code == status
    assert detail in res.json()["detail"]
    assert started == []

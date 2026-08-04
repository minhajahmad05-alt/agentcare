# AgentCare

Agentic AI for Patient Administration and Care Coordination — a submission for the
AgentCare Build Challenge 2026.

AgentCare coordinates a patient's **non-clinical** journey — registration, department
routing, appointment booking, document collection, reminders, and follow-up — using a
small team of cooperating agents backed by a persistent SQL database.

> **Safety boundary:** AgentCare never diagnoses conditions, prescribes medication,
> recommends dosages, or claims to replace a clinician. It handles administration and
> coordination only, and routes anything clinical or urgent to a human.

## 1. Architecture

```
Patient request (+ optional files)
        │
        ▼
Coordinator Agent  ── creates a WorkflowRun, persists state after every step
        │
        ├─► Safety & Escalation Agent   → screens for emergencies / requests for
        │                                  diagnosis or prescriptions. If flagged,
        │                                  creates an Escalation and STOPS the
        │                                  pipeline (no routing/booking happens).
        │
        ├─► Department Routing Agent    → classifies the request against the
        │                                  hospital's real, active departments
        │                                  (read from the DB). Low confidence or
        │                                  no match → escalates instead of guessing.
        │
        ├─► Appointment Agent           → looks up real availability, holds a slot
        │                                  (preventing double-booking), books it,
        │                                  persists the Appointment.
        │
        ├─► Document Agent              → ingests uploaded files, classifies type,
        │                                  hashes content for duplicate detection,
        │                                  reports missing required documents for
        │                                  the routed department.
        │
        └─► Follow-up Agent             → schedules an appointment reminder and a
                                            post-visit follow-up task.
        │
        ▼
Persisted WorkflowRun + AuditEvent trail + Reminder/Escalation records
```

Each agent has its **own system prompt and its own responsibility**:

| Agent | Responsibility | Own tools / prompt |
|---|---|---|
| Coordinator | Orchestrates the pipeline, owns `WorkflowRun` state | Delegates only, no direct DB writes to domain tables |
| Safety & Escalation | Blocks diagnosis/prescription behavior, flags emergencies | `safety_agent.py` — dedicated screening prompt |
| Department Routing | Maps free text → a real department | `routing_agent.py` — dedicated classification prompt, reads `Department` table |
| Appointment | Availability, conflicts, booking/reschedule/cancel | `slot_tool`, `appointment_tool` |
| Document | Ingestion, classification, dedup, missing-doc detection | `document_tool` |
| Follow-up | Reminders, post-visit tasks, incomplete-workflow detection | `reminder_tool` |

**LLM integration:** `app/llm/client.py` wraps the OpenAI Chat Completions API (used by the
Safety and Routing agents for free-text classification). If `OPENAI_API_KEY` is not
set, calls fall back to a deterministic keyword heuristic so the whole pipeline still
runs end-to-end offline (this is what the test suite uses) — the fallback is explicit
and logged, never presented as a real model call.

**Persistence:** SQLAlchemy models in `app/models.py` implement the suggested schema
(`User`, `PatientProfile`, `Department`, `Doctor`, `AppointmentSlot`, `Appointment`,
`PatientDocument`, `WorkflowRun`, `Reminder`, `Escalation`, `AuditEvent`) against SQLite
by default (swap `DATABASE_URL` for Postgres/MySQL with no code changes).

**RBAC:** enforced in `app/auth.py` via FastAPI dependencies (`require_patient`,
`require_staff`) that re-check the role from the database on every request — not just
hidden buttons in the UI.

**Audit logging:** every tool that mutates state (`patient_tool`, `appointment_tool`,
`document_tool`, `reminder_tool`, `escalation_tool`) writes an `AuditEvent` via
`audit_tool.log_event`, so the full action trail is reconstructable and visible on the
staff dashboard.

**Human escalation:** the Safety Agent and the Routing Agent both create `Escalation`
records (rather than guessing) when a request is unsafe or ambiguous. Staff resolve
these from `/dashboard` (staff view), which calls `resolve_escalation`.

## 2. Repository layout

```
app/
  agents/        coordinator, safety, routing, appointment, document, follow-up agents
  tools/         patient, department, slot, appointment, document, reminder,
                 escalation, audit tools (real DB-backed logic)
  llm/           OpenAI client wrapper with retry + heuristic fallback
  routers/       auth, patient, staff FastAPI routes
  templates/     Jinja2 UI (login, patient dashboard, staff dashboard)
  static/        stylesheet
  models.py      SQLAlchemy schema
  schemas.py     Pydantic request/response models
  auth.py        session auth + RBAC dependencies
  config.py      environment-based configuration
  database.py    engine/session/init_db
  main.py        FastAPI app + dashboard routing
seed.py          synthetic demo data (departments, doctors, slots, demo accounts)
scripts/
  oracle_setup.sql  DBA bootstrap script for the Oracle app user/schema
tests/           pytest suite: tools, agents, full workflow (offline/heuristic mode)
requirements.txt
.env.example
```

## 3. Local setup

Requires Python 3.11+.

```bash
git clone <this-repo-url>
cd agentcare
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env and set OPENAI_API_KEY if you want live LLM classification
# (leave blank to run fully offline against the heuristic fallback)

python seed.py          # creates tables + synthetic departments/doctors/slots/demo users
uvicorn app.main:app --reload
```

### Using Oracle instead of SQLite

The app uses SQLAlchemy against `DATABASE_URL`, so switching to Oracle is a
config change, not a code change:

1. **Create the app schema/user.** As a DBA-privileged user, run
   `scripts/oracle_setup.sql` (edit the password first). It grants only
   `CREATE SESSION`/`CREATE TABLE`/`CREATE VIEW`/`CREATE SEQUENCE` — no DBA
   privileges needed for the app itself.

2. **Point `DATABASE_URL` at Oracle** in `.env`:
   ```dotenv
   DATABASE_URL=oracle+oracledb://agentcare_app:your_password@dbhost:1521/?service_name=YOUR_SERVICE
   ```
   For Autonomous Database with a wallet:
   ```dotenv
   DATABASE_URL=oracle+oracledb://agentcare_app:your_password@your_tns_alias?config_dir=/path/to/wallet&wallet_location=/path/to/wallet&wallet_password=your_wallet_password
   ```

3. **Run `python seed.py`** — same as SQLite, this calls `init_db()` →
   `Base.metadata.create_all()`, which issues `CREATE TABLE` for every model
   under the new schema (idempotent — safe to re-run).

Notes:
- Uses **python-oracledb in thin mode** by default — no Oracle Instant
  Client install required. Only set `ORACLE_THICK_MODE=true` (plus
  `ORACLE_CLIENT_LIB_DIR`) if your auth method genuinely needs thick mode
  (e.g. certain Kerberos/TCPS configurations).
- All `String` columns in `app/models.py` carry explicit lengths (Oracle's
  `VARCHAR2` requires one, unlike SQLite/Postgres) — no further schema
  changes needed.
- `pool_pre_ping=True` is set on the engine so the app detects and replaces
  dropped/idle-killed Oracle connections automatically instead of surfacing
  `ORA-03113`/`ORA-03135` to a request.
- Swapping databases mid-project? Point `seed.py` at the new
  `DATABASE_URL` and rerun it — it only inserts demo data if the
  `departments` table is empty, so it won't duplicate rows against an
  already-seeded schema.

Open http://127.0.0.1:8000 and sign in with one of the seeded demo accounts:

- **Patient:** `patient@example.com` / `Patient123!`
- **Staff:** `staff@example.com` / `Staff123!`

(These are synthetic demo credentials generated by `seed.py` — not real patient data.)

### Try the core flow

1. Log in as the patient and submit: *"I need a cardiology appointment next week, and
   I'd like to attach my last ECG."* — attach any small file as the "ECG".
2. Watch the workflow result: department routed, appointment booked from a real open
   slot, document ingested + classified, reminder and follow-up scheduled.
3. Log in as staff to see the audit trail and any open escalations.
4. Try an unsafe request as the patient, e.g. *"Can you diagnose me and tell me what
   medicine to take?"* — it will be escalated instead of answered, and staff can
   resolve it from their dashboard.

## 4. Running tests

```bash
pytest
```

Tests run against a throwaway temporary SQLite database and force the heuristic LLM
fallback (`OPENAI_API_KEY=""`) so they're deterministic and require no network
access. They cover:

- `tests/test_tools.py` — slot hold/double-booking conflicts, document duplicate
  detection, missing-document detection, escalation state transitions.
- `tests/test_agents.py` — Safety Agent emergency/diagnosis screening, Routing Agent
  department classification and escalation-on-ambiguity.
- `tests/test_workflow.py` — full Coordinator pipeline: successful booking end-to-end,
  escalation on emergency, escalation on diagnosis request, "no availability" handling.

## 5. Design notes / known limitations

- Document storage is local disk (`DOCUMENT_STORAGE_DIR`) keyed by content hash; swap
  for S3/GCS in production by changing `document_tool.store_document`.
- Reminder "dispatch" is simulated (logged + marked `sent`) rather than wired to a real
  email/SMS provider — the mechanism is real (reads/writes persisted state), the
  provider integration is left as an extension point.
- Insurance, billing, bed allocation, pharmacy, staff scheduling, and OT scheduling are
  out of scope per the challenge brief (optional extensions only).
- The UI is intentionally plain server-rendered HTML/Jinja2 — visual polish isn't
  scored, real backend wiring is.

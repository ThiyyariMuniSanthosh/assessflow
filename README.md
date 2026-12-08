# AssessFlow

AssessFlow is a campus examination and academic evaluation platform built with Flask, Jinja2, SQLite/PostgreSQL, and server-rendered HTML. It provides separate student, faculty, and administrator workspaces. The current implementation includes examination creation, reusable question banks, timed attempts, objective scoring, rubric-based descriptive grading, publication, re-evaluation, and database-backed analytics.

## Campus problem and solution

Campus examinations often involve disconnected schedules, answer collection, marking, publication, and student follow-up. AssessFlow keeps those steps in one workspace, applies the same availability and time rules on the server, and retains evaluation and administrative history.

### Target users

- **Students** register, update their profile, see available examinations, save and submit answers, view history and published results, and request a re-evaluation.
- **Faculty** create examinations, maintain a reusable question bank, add objective and descriptive questions, review submissions, grade written answers, and publish completed results.
- **Administrators** provision faculty accounts, manage subjects and accounts, configure grade and academic-support thresholds, review institutional counts, and read audit history.

## Features

- Student self-registration only. Faculty accounts are provisioned by administrators; the first administrator is created from a trusted command line.
- Password hashes use Werkzeug's password hashing utilities. Server-side authorization protects each portal and resource.
- All form submissions require a session-bound CSRF token. Session cookies are HTTP-only and SameSite Lax; secure cookies are enabled in production.
- Faculty can create draft examinations with subjects, availability windows, duration, instructions, and optional negative marking.
- Supported question types: multiple choice, multiple select, true/false, and descriptive. Faculty can reuse bank questions and configure descriptive marking criteria.
- Student answers are persisted while an attempt is in progress. Duplicate attempts are prevented, submitted answers become immutable, and the server enforces the attempt deadline.
- Objective answers are checked against keys kept out of student queries. Exact-set matching is used for multiple-select questions. Unanswered questions receive no marks; enabled negative marking is applied to an answered objective question that is incorrect.
- Descriptive marking is faculty-entered, optionally split across rubric criteria, with per-question evaluation history and feedback. AssessFlow does not claim to use AI grading.
- Results can be published after an examination is closed and all descriptive questions have an evaluation. Grades use administrator-configurable percentage thresholds.
- Re-evaluation decisions preserve previous and revised totals and update the published result when approved.
- Student subject averages, academic-support alerts, faculty class and question performance, and administrator counts are calculated from stored records. No example student data or prefilled analytics are created.
- Important account, examination, submission, evaluation, result, and re-evaluation actions create audit records. Audit history is read-only in the application.
- `/health` checks the configured database and returns HTTP 503 when it cannot be reached.

## Technology and architecture

- Python 3.11+, Flask, Jinja2, Werkzeug, HTML5, CSS3, and JavaScript.
- SQLite is the local default. When `DATABASE_URL` points to PostgreSQL, a small database adapter applies the project's parameterized SQL and schema setup to PostgreSQL.
- Gunicorn is the production WSGI server. Pytest covers core routes and end-to-end examination workflows.

```text
app.py                 Flask app factory, error handlers, admin CLI
wsgi.py                WSGI entry point
config.py              Environment-based settings
models/database.py     SQLite/PostgreSQL connections and additive schema setup
routes/auth.py         Registration, login, logout, profile
routes/portals.py      Role-specific workspace and real metrics
routes/exams.py        Question bank, exams, attempts, scoring, grading, re-evaluation
routes/admin.py        Accounts, subjects, thresholds, audit history
services/security.py   Session identity, role checks, CSRF
services/analytics.py  Record-derived performance metrics and support alerts
templates/             Shared, role, auth, admin, and exam pages
static/                Responsive styling and small interaction scripts
tests/                 Pytest route, authorization, migration, and workflow checks
render.yaml             Render web service and PostgreSQL Blueprint
```

### Database design

The schema stores users and student/faculty profiles separately, then subjects, examinations, reusable bank questions/options/rubrics, examination questions/options/rubrics, attempts, saved answers, selected options, evaluations and rubric scores, published results, re-evaluation requests, grade thresholds, academic settings, and audit logs. Foreign keys, unique constraints, checks, and indexes protect key relationships and states.

Initialization uses `CREATE TABLE IF NOT EXISTS` and additive column migrations. Existing rows in the original `examinations` table are retained. There is not yet a versioned migration framework; back up production data before schema changes.

## Application workflow

1. An administrator is provisioned from the command line, creates faculty accounts, and adds subjects.
2. Faculty create a draft examination, add questions or copy them from their question bank, then publish it.
3. Students start an available examination. Attempts are unique per student and examination; answer saves update the same attempt.
4. Submission locks the attempt. Objective scoring is computed when eligible results are published; descriptive answers wait for faculty grading.
5. Faculty close the examination, finish descriptive grading, and publish results.
6. Students view the result and may submit one re-evaluation request. Faculty or administrators record the decision, explanation, and revised total.

## Evaluation and analytics

Objective items earn their configured marks only when selected answers exactly match the answer key. Incorrect answered items lose the configured penalty only when negative marking is enabled. Scores are bounded between zero and the examination total. Descriptive marks are bounded by the question maximum; if a rubric exists, the per-criterion scores are summed and bounded by their criteria and question maximum.

Grade thresholds are stored in `grade_boundaries`. Student subject averages use published results only. If an average is below the administrator-configured `support_threshold`, the student sees a neutral academic-support alert with a suggested instructor/adviser follow-up. Faculty metrics use their own examinations and stored submissions/results. Administrator counts use active accounts and actual examination, evaluation, and result records.

## Security notes

- Roles are assigned by server code; public registration always creates a student.
- The app never stores or displays a plaintext password. The administrator provisioning command prompts for a hidden password and requires 12 or more characters.
- Resource ownership is checked for faculty actions. Students can access only their own attempts and results.
- Answer-key queries are restricted to faculty/admin pages. Student pages select option text and IDs only.
- Set `ASSESSFLOW_SECRET_KEY` to a strong random value in production. The development app generates an in-memory random key if none is set; existing sessions will expire when the process restarts.
- Set `ASSESSFLOW_ENV=production` for production cookie settings. Use HTTPS at the deployment edge.

## Local installation (Windows PowerShell 5.1)

Run these commands from the AssessFlow project directory:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

If PowerShell cannot activate the environment, call its Python directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open <http://127.0.0.1:5000>. The default local database is `instance/assessflow.sqlite3`. Set `ASSESSFLOW_DATABASE` to a different local SQLite path. `ASSESSFLOW_DEBUG=true` enables Flask's development debugger; do not use it in production.

### Provision the first administrator

With the virtual environment active, run this once and follow the prompts:

```powershell
python -m flask --app app provision-admin
```

The command is not exposed as a web route. Use the admin workspace to create faculty users and subjects. Students can register at `/auth/register`.

### Run tests

```powershell
python -m pytest -q
```

Tests use isolated temporary SQLite databases. They do not modify the local workspace database.

## Render deployment

`render.yaml` declares a Flask web service, PostgreSQL database, generated secret, and `/health` check. To deploy, connect the repository containing this file to Render and create the Blueprint. Render's Flask deployment guide uses Gunicorn; the Blueprint starts `wsgi:app` with the platform-provided port.

Environment variables:

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection URL in production; use the private Render URL for services in the same region. |
| `ASSESSFLOW_SECRET_KEY` | Required strong secret in production. |
| `ASSESSFLOW_ENV` | Set to `production` to enable production cookie settings. |
| `ASSESSFLOW_DATABASE` | Optional local SQLite path; ignored when `DATABASE_URL` is set. |
| `ASSESSFLOW_DEBUG` | Local debugging only. |

After the first deploy, use the Render shell to run `python -m flask --app app provision-admin`. The database schema is initialized additively at app startup. Back up the database before each application release that changes schema.

## Assumptions and current limitations

- Student self-registration does not verify campus email or student identifiers. Institutions should use controlled registration or add an email/invitation verification step before using real student records.
- Password reset, email delivery, multi-factor authentication, account invitation tokens, and formal retention/consent controls are not implemented.
- The PostgreSQL adapter and Render Blueprint are included, but this workspace has been tested against SQLite only. Validate against a provisioned PostgreSQL database before production use.
- A public Render demo is deployed at <https://assessflow-demo.onrender.com/> from the `main` branch. The current Render workspace has no Render-managed PostgreSQL instance attached, and the service's direct environment-variable list does not show `DATABASE_URL`; check whether a linked environment group supplies it. If `DATABASE_URL` is absent, the app falls back to local SQLite. On a Render service without a persistent disk, that SQLite file is not a reliable production store and may be lost when an instance is replaced. Treat the current deployment as a demonstration until a persistent PostgreSQL database (the planned provider is Neon) is connected and verified with create/read/update/restart tests. The `/health` route exists; configure the Render service health-check path as `/health`.
- A reusable question bank is faculty-scoped, and supports creating, copying, and removing questions. It does not yet support importing/exporting question-bank files or sharing banks between faculty.
- This is an early operational release. Complete institutional security review, load testing, backup/restore rehearsal, accessibility review, and privacy review before handling real academic records.


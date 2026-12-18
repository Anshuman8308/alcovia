# Alcovia - Assistant Tool Service

A deterministic FastAPI service for eight read/action tools. Python 3.11+; no API keys, database, model or frontend required.

## Run
From the repository root:
```bash
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Run tests with `python -m pytest -q`. Explore `/docs`, discover model-facing schemas via `GET /tools`, call `POST /tools/{tool_name}`, and restore the fixtures using `POST /reset`. Tool outcomes (including validation failures) return HTTP 200 with the specified JSON envelope; schemas use `parameters`.

## Data findings and decisions
- **Privacy:** Caller identity is authenticated upstream. Verify role/ID and reciprocal family/coach assignments before access; filter names within scope. Unknown/out-of-scope student/session IDs are indistinguishable. Allowlist response fields; never expose contacts, internal session notes (including the injection in S010), or journal contents. Coaches alone see internal FAQs.
- **Messy records:** P004 has two children, ST008 has two parents, and coach C02 has two Aaravs. Return all scoped name matches, trim whitespace, preserve name casing. Deduplicate identical S057; normalize the lowercase L010 student ID and DD/MM/YYYY log dates. ST015 has no roadmap (not_found), and no progress entries (empty list). ST002’s done milestone conflicts with L057; return needs_clarification instead of guessing. Paused students retain read/support access.
- **Time and policy:** Use only meta.json’s 21 Dec 2026, 10:00 IST as now. Normalize datetimes to IST; offset-free input means local time. Upcoming is future + scheduled; past uses start ≤ now, so S006 remains a recorded scheduled status despite being in the past. Unfiltered includes cancellations. S068 is already booked during the break; reads preserve that record, but new moves into the break are blocked. Progress bounds are inclusive ISO dates.
- **FAQ/action rules:** Newest FAQ per question supersedes older versions (F017/F018); specific intent aliases match the small corpus, with no fallback guess. Reschedules require active student, future scheduled session, ≥12h notice before both old/new starts, no overlap with student/mentor bookings or 30 Dec–3 Jan break, and ≤3 successful moves per student per request calendar month. Same-time moves are refused. Escalation and feedback record only; no notifications are sent.

## State and boundaries
Original JSON is unchanged. A single-process lock serializes reads, actions and reset. Successful actions append to `actions_log.jsonl` before mutation; journal replay restores moves and action IDs on restart. Reset clears the journal and restores data. This is a take-home service for trusted upstream identity and synthetic data; production needs authentication, protected reset, and durable multi-worker transactions.

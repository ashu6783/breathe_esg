# Tradeoffs

Three things I deliberately did not build, why each was the right thing to cut
for a four-day prototype, and what it would take to do properly.

## 1. PDF utility bills and OCR

The assignment notes utility data often arrives as a PDF bill. I handle the
**portal CSV export** instead and explicitly do not parse PDFs.

Why cut it: PDF bill parsing is a project, not a feature. Every utility's bill
has a different layout, the numbers you want (consumption in kWh, the billing
period) sit in different places, and scanned bills need OCR with its own error
rate. Doing it badly — a brittle regex against one utility's template — would be
worse than not doing it, because it would silently misread bills and feed wrong
kWh into Scope 2, the one thing this system exists to get right. The CSV export
is a real and common path (facilities teams pull these from utility portals),
and it lets me prove the modelling and review logic that actually carries the
grade.

What it takes to do right: a layout-aware extraction service (a hosted document
AI, or per-utility templates), a confidence score on every extracted field, and
— crucially — routing low-confidence extractions into the *same* review queue I
already built, as flagged rows an analyst confirms. The data model already
supports this: a PDF-sourced row is just another RawRecord whose payload is the
extracted fields and whose flags say "low extraction confidence."

## 2. Asynchronous / queued ingestion

Ingestion is synchronous: you upload, the request parses and loads the whole
file in one transaction, and you get the batch result back in the response.

Why cut it: for prototype-scale files (tens to hundreds of rows) synchronous is
not just adequate, it's *better* — the analyst gets immediate, all-or-nothing
feedback, and there's no queue, worker, or job-status UI to build and reason
about. Reaching for Celery/Redis here would be cargo-culted "best practice" that
adds three moving parts to solve a problem this prototype doesn't have.

Why it's a real limit: a single transaction holding a 200k-row SAP export will
time out the request and hold locks far too long. The honest scaling answer is a
job queue — accept the upload, return a batch id immediately, process in a worker,
let the dashboard poll batch status. I know this stack well (BullMQ/Redis in my
day job); I left it out on purpose because building it now would be solving an
imaginary scale problem at the cost of the real modelling work. The `IngestionBatch`
table already has a `status` field that a worker would drive, so the seam is there.

## 3. Reporting-period allocation of cross-month bills

I store each bill's true start and end dates and flag unusually long periods,
but I do **not** split a bill that straddles calendar/reporting boundaries across
those periods. A bill running 15 March → 18 April is stored whole and attributed
as one row.

Why cut it: correct allocation is a genuine ESG modelling decision, not a coding
chore. Do you split pro-rata by days? Weight by heating/cooling degree days?
Follow the client's accounting convention? The right method depends on the
reporting granularity and the client's methodology — which is a PM/methodology
question I flagged in DECISIONS, not something I should quietly invent. Inventing
an allocation rule would produce numbers that look precise and are
methodologically arbitrary, which is exactly the kind of unexplainable output the
assignment warns against.

What it takes to do right: a defined reporting-period model, a chosen allocation
policy agreed with the methodology team, and a way to show an auditor that a
single source bill produced several allocated rows that sum back to the original
— traceability the raw/canonical split already makes possible.

---

A note on what these have in common: each is a case where the *lazy* version
(brittle PDF regex, premature queue, invented allocation rule) would have made
the demo look more complete while making the actual emissions numbers less
trustworthy or the codebase harder to defend. For a system whose output goes to
auditors, "less but correct and explainable" is the right call, and these three
cuts are where I drew that line on purpose.

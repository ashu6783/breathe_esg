# Decisions

Every non-obvious choice, why I made it, and — where the assignment is genuinely
ambiguous — what I'd ask the PM before building the real thing.

## Ingestion mechanism: file upload, not live API pulls

All three sources are ingested as **uploaded files**, not live API integrations.

Why: the bottleneck the PM described is *shape*, not *transport*. "Every
client's data lives somewhere different, in a different shape, with different
gaps." A Concur OAuth integration is several days of credential plumbing that
proves nothing about whether I can model messy emissions data. A file upload
gets me straight to the hard part — parsing, normalising, flagging — and it
mirrors how onboarding actually starts in practice: a client emails you an
export before anyone has API credentials provisioned. The travel sample is
shaped like a Navan/Concur API *response* saved to a file, so the parser is
exactly the code I'd keep when a live pull replaces the upload; only the
transport layer changes.

**Ask the PM:** for this enterprise client specifically, is travel data going to
arrive as a one-off export, a scheduled SFTP drop, or a live API? That answer
decides whether the next increment is a scheduler or an OAuth client, and it's
not inferable from the brief.

## Raw and canonical as separate tables

Covered in MODEL.md, but it was a real fork: I could have stored the source
payload as a JSON column *on* the ActivityRecord. I split them so "was it edited"
is structural (a diff between two rows I both keep) rather than a flag I have to
trust, and so a parse failure can exist as evidence (a RawRecord with a
parse_error) without a half-formed computable row.

## Scope is derived, not entered

The analyst never picks a scope. It's determined at ingestion from what the row
is (a fuel material vs a procurement line vs an electricity reading vs a
flight). Asking a human to categorise scope per row doesn't scale and invites
inconsistency. The risk is mis-derivation, which is why the factor also carries a
scope and a mismatch is detectable.

## Emission factors stamped onto rows

I store the chosen factor's id and the computed `co2e_kg` on each row rather than
recomputing from a live factor table on read. The trade is storage and a small
denormalisation against reproducibility. For audited numbers, reproducibility
wins outright: a figure signed off in March must not change because a new factor
set published in June. **Ask the PM:** when a client restates a prior period
(common in ESG), do we recompute with new factors or preserve the original? I
assumed preserve; that's a policy call, not an engineering one.

## Synchronous ingestion in one transaction

A whole file is parsed and loaded inside a single database transaction. If it
blows up halfway, nothing is committed. A half-loaded batch is worse than a
failed one — it looks complete but isn't, and an analyst can't tell. For
prototype-scale files this is correct and simple. It does not scale to
hundred-MB exports; that's a deliberate TRADEOFF, not an oversight.

## The duplicate-detection key (a bug I fixed)

My first cut keyed duplicate detection on `source_ref` alone. That's wrong:
a meter legitimately produces a bill every month under the same meter id, so
consecutive months looked like duplicates. The dedup key is now
`(source_ref, period_start, period_end)` — the *same* meter for the *same*
period is a real duplicate; the same meter for a different period is not. The
utility sample contains one genuine repeated period to exercise this, and the
SAP sample contains a real duplicate document number on the same date.

## Block vs warn, and what blocks approval

I split flags into block (wrong math: missing factor, unknown unit, non-positive
quantity, bad/inverted dates) and warn (suspicious but computable: outliers,
likely duplicates, long periods). Only block flags prevent approval. The
alternative — blocking on anything suspicious — trains analysts to rubber-stamp,
because most warnings are fine. Reserving the hard stop for genuinely wrong
numbers keeps the stop meaningful.

## Approval locks server-side; reopen is admin-only

The lock is enforced by the API, not the UI. An analyst can approve and reject;
only an admin can reopen a locked row, and the reopen is itself audited. **Ask
the PM:** what's the real approval hierarchy — single analyst sign-off, or
maker/checker with a second approver? I built single-analyst-approve +
admin-reopen as the minimal defensible version; a maker/checker flow is a small
extension of the same state machine.

## Subset of each source handled, and what I ignored

**SAP — handled:** semicolon-delimited flat-file export (the realistic
"download to CSV" path), with German *and* English column-header aliases, German
decimal formatting (`1.234,56`), multiple SAP date formats, a plant-code → region
lookup, and a fuel-material vs procurement split. **Ignored:** IDoc/BAPI/OData
transports (justified in SOURCES — the flat file is what a facilities or finance
team actually exports), tax/condition lines, multi-currency conversion of spend,
and the full material master (I match a small set of fuel materials and treat
everything else as generic procurement spend).

**Utility — handled:** a portal CSV export of electricity consumption, with
unit normalisation (kWh/MWh), non-calendar billing periods preserved verbatim,
and meter/account as the source ref. **Ignored:** PDF bills and OCR (huge effort,
covered in TRADEOFFS), tariff/cost structures (irrelevant to Scope 2 — we need
kWh, not money), demand/kVA charges, and gas/water utilities (this client's
utility feed is electricity).

**Travel — handled:** a Concur/Navan-shaped JSON expense feed; flights (resolve
airport codes to great-circle distance with a routing uplift when distance isn't
given, multiply by passengers, bin by haul for the right factor), hotels
(nights), and ground transport by distance. **Ignored:** live OAuth, rail (I flag
it as unhandled rather than guess a factor), cabin-class multipliers on flights,
fare-only ground rows with no distance (flagged, not fabricated), and currency
on fares.

## Billing periods that cross calendar months

I store the real `period_start`/`period_end` and never snap them to month
boundaries. A 105-day or mid-month-to-mid-month bill is kept as-is and flagged if
unusually long. Properly *allocating* a cross-month bill across reporting periods
is real ESG work and a deliberate TRADEOFF. **Ask the PM:** what's the reporting
period granularity — monthly, quarterly, annual? That decides whether
period-splitting is even needed.

## Auth and roles

Token auth for the API (simple, stateless, fine for a prototype and for the SPA),
session auth left on for the Django admin. Three roles exist (analyst, admin,
viewer); the meaningful distinction in the workflow is analyst-approves vs
admin-reopens. I did not build org self-service or invitations — users are
seeded.

## Things I'd ask the PM, collected

1. Travel data transport: one-off export, scheduled drop, or live API?
2. Restatement policy: recompute prior periods with new factors, or preserve?
3. Approval hierarchy: single sign-off or maker/checker?
4. Reporting-period granularity (drives whether cross-month bills must be split)?
5. Which utilities and regions are in scope for this client (electricity only,
   or gas/water too; which countries' grid factors do we need)?

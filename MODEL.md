# Data model

The whole prototype is organised around one decision: **the row a source gave
us and the row we compute carbon from are two different things, and they should
be two different tables.** Almost everything else here follows from that.

A source row is evidence. It is whatever SAP or a utility portal or Navan
actually handed us, warts and all. It never changes. A computable row is our
interpretation of that evidence: normalised units, a chosen emission factor, a
CO₂e number, a review status. Interpretations get corrected; evidence does not.
Keeping them in separate tables is what makes "which source produced this row,
when, and was it edited" answerable structurally instead of by convention.

The tables, in dependency order:

```
Organization ── Membership ── User
     │
     ├── EmissionFactor        (versioned reference data, org-agnostic library)
     │
     └── IngestionBatch        (one upload event)
            │
            ├── RawRecord       (immutable: exactly what the source sent)
            │
            └── ActivityRecord  (normalised, computable, reviewable)
                   ├── emission_factor → EmissionFactor (which factor was used)
                   ├── ValidationFlag  (why this row looks suspicious)
                   └── AuditEvent      (append-only history of every change)
```

## Multi-tenancy

Every business table carries an `organization` foreign key, and every query is
filtered by the active org before it touches the database. The active org comes
from an `X-Org-Id` request header, which is verified against the user's
`Membership` rows on every request — a user can only ever act inside an org they
belong to. `OrgScopedMixin` enforces this on the record and batch endpoints so
the filter can't be forgotten on a new view.

I chose **row-level tenancy in a shared schema** over schema-per-tenant or a
database-per-tenant. The reasoning is honest about the stage: this is a
prototype onboarding one enterprise client. Schema-per-tenant buys you stronger
isolation and noisy-neighbour protection, but it costs you migration fan-out
(every schema change runs N times), cross-tenant reporting becomes painful, and
shared reference data like emission factors has to be duplicated or federated.
For one client — and for a system whose whole value is eventually rolling
emissions up across an entity — a shared schema with a disciplined org filter is
the right weight. The seed data deliberately creates a *second* org (Globex)
with its own user precisely so isolation can be tested: the Acme analyst gets a
403 if they try to act as Globex.

What I would not ship to real multi-tenant production without: a row-level
security backstop in Postgres (defence in depth, so a missing `.filter()` can't
leak data), and per-org rate limiting. Both are noted in TRADEOFFS.

## Scope 1 / 2 / 3 categorisation

`scope` is a small integer (1, 2, 3) and `ghg_category` is the GHG-Protocol
sub-category as text (e.g. `"3.6 Business travel"`, `"3.1 Purchased goods"`).
Scope is **derived at ingestion from what the row is**, not asked of the user:

- SAP fuel materials (diesel, petrol, CNG) → Scope 1, combustion.
- SAP procurement spend → Scope 3.1, purchased goods & services.
- Utility electricity → Scope 2, purchased electricity.
- Travel (flights, hotels, ground) → Scope 3.6, business travel.

Scope lives on the `EmissionFactor` too, and the factor's scope must agree with
the row's. That redundancy is deliberate: it means a mis-mapped factor (say,
attaching a Scope 1 factor to an electricity row) is detectable rather than
silently wrong. Storing scope as a first-class column — not inferring it at
report time — is what lets the dashboard filter and the summary endpoint total
emissions by scope cheaply and indexed.

## Source-of-truth tracking

This is the part the assignment weights, so it gets the most structure.

**Which source produced this row:** `ActivityRecord.source_system` (sap /
utility / travel) plus a foreign key to the `IngestionBatch`, which records the
original filename, who uploaded it, and when. `source_ref` holds the source's
own identifier for the row — an SAP document number, a meter id, a travel
expense id — so a row can be traced back to a line in the original export.

**When:** `IngestionBatch.uploaded_at` and `ActivityRecord.ingested_at`.

**Was it edited:** this is why `RawRecord` exists as its own table. The
`RawRecord.payload` is the verbatim source row as JSON and is never written
again after ingestion. The `ActivityRecord` is the editable interpretation. If
an analyst corrects a unit or a quantity, `is_edited` flips true, `edit_count`
increments, `last_edited_by` / `last_edited_at` are stamped — but the
`RawRecord` still shows what the source actually said. So "was it edited" is not
a boolean we have to trust; it's the *difference between two rows we both still
hold*. The review drawer shows both side by side ("As received" vs
"Normalized") for exactly this reason.

## Unit normalisation

Two columns, always: `quantity_original` + `unit_original` (what the source
said) and `quantity` + `unit` (normalised to a canonical unit). Normalisation is
done by unit *family* — volume → litre, energy → kWh, distance → km, nights →
night — and an unrecognised unit is **never silently coerced**. It raises, the
row still loads, and it gets an `unknown_unit` blocking flag. This matters
because the expensive carbon errors are unit errors: a US gallon is 3.78 litres,
and quietly treating "GAL" as litres understates fuel emissions by ~73%. I would
rather block a row and make a human look than guess.

Emissions are only ever computed against the *canonical* unit, and the chosen
`EmissionFactor` records its own `canonical_unit`, so the multiplication is unit-
consistent by construction.

## Emission factors as versioned reference data

Factors are rows, not constants in code. A factor is identified by
`(activity_type, region, year/valid_from, source)` and carries `kgco2e_per_unit`
and a `basis` (`activity` for physical units, `spend` for procurement money).
Factor selection prefers an exact region match, then falls back to `GLOBAL`, and
takes the most recent valid factor.

The important part: **the chosen factor's id is stamped onto the
`ActivityRecord`** (`emission_factor` FK), and `co2e_kg` is stored, not computed
on read. So when DEFRA publishes new 2025 factors next year, last year's
approved-and-audited numbers don't silently move. Reproducibility of an audited
figure beats always-latest. This is the single most important property for a
system whose output goes to auditors.

## Audit trail

`AuditEvent` is an **append-only** table written on every state change:
`ingested`, `flagged`, `edited`, `approved`, `rejected`, `reopened`. Each event
stores `actor`, `created_at`, an optional note, and a `before`/`after` JSON
snapshot of the fields that matter (quantity, unit, co2e, status). I hand-rolled
this rather than reaching for `django-simple-history` for three reasons: I wanted
the event vocabulary to match the review workflow exactly, I wanted to control
the snapshot shape, and I wanted to be able to defend in this review how it
works rather than how a library works. It is append-only by rule — nothing in
the code path ever updates or deletes an event.

**Approval locks the row server-side.** `is_locked` is true once status is
`approved`. A locked row rejects edits with a 409, and only an `admin` (not an
`analyst`) can reopen it, which itself writes an audit event. The lock is a
server rule, not a frontend flag — the React UI hides the edit button on locked
rows, but the API would refuse the edit even if you called it directly. For an
audit-facing system the lock has to be real, not cosmetic.

## Validation flags: block vs warn

`ValidationFlag` has a `severity` of either `block` or `warn`, and the
distinction drives the workflow:

- **block** — the number is or would be *wrong*: missing factor, unknown unit,
  non-positive quantity, inverted/invalid dates. A row with any block flag
  cannot be approved (the API returns 422). It can still be edited to fix the
  problem, after which it can re-enter review.
- **warn** — the number is *plausible but suspicious*: a statistical outlier, a
  likely duplicate, an unusually long billing period. The row still computes and
  can be approved by a human who has looked at it.

This split is the core of the "what looks suspicious" requirement: blocks stop
bad math, warns surface judgement calls, and neither silently drops data.

## What each status means

`pending` (loaded, clean, awaiting a human) → `flagged` (loaded but suspicious)
→ `approved` (locked for audit) or `rejected`. `reopened` returns an approved
row to `pending` and is admin-only. Failed-to-parse rows never become
ActivityRecords at all — they live only as `RawRecord`s with a `parse_error`, so
the batch counts can honestly show "received vs loaded vs failed."

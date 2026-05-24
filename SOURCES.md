# Sources

For each source: the real-world format I researched, what I learned, why the
sample data looks the way it does, and what would break in a real deployment.
The samples live in `backend/samples/` and are ingested by the seed command.

---

## 1. SAP — fuel and procurement

**Format researched.** SAP exposes data through several mechanisms: IDocs (EDI-
style structured messages), BAPIs/RFCs (function-call interfaces), OData services
(SAP Gateway REST), and plain table downloads via SE16/SQVI exported from SAP GUI
as a delimited file. I chose to handle the **delimited flat-file export**.

Justification: IDoc and BAPI/OData require SAP connectivity, credentials, and a
basis team's involvement — none of which exist at the start of an onboarding.
What a finance or facilities team can produce on day one is a flat-file export
from a transaction they already run. That is the realistic first artifact, so
it's what I parse. The parser is the part that survives if a live OData feed
replaces the file later; only the transport changes.

**What I learned about the shape, and how the sample reflects it:**

- **German technical column headers.** SAP field names are German abbreviations:
  `BUDAT` (posting date), `WERKS` (plant), `MATNR` (material), `MENGE` (quantity),
  `MEINS` (unit of measure), `DMBTR` (amount), `WAERS` (currency), `BELNR`
  (document number). The sample header is exactly this. The parser keeps an alias
  map so both German and English-configured exports work.
- **Semicolon delimiter + German decimals.** Because the decimal comma collides
  with a comma delimiter, German SAP exports use `;` as the separator and
  `1.234,56` for numbers (period as thousands separator, comma as decimal). The
  sample uses both, and `_parse_amount` handles them.
- **Plant codes mean nothing without a lookup.** `WERKS` is `1000`, `2000`,
  `3000` — opaque until mapped. The sample uses these and the parser maps them to
  regions (IN/DE/US), which then drives grid/region factor selection. An unknown
  plant (`9999` in the sample) is flagged rather than guessed.
- **Mixed units, including imperial.** One sample diesel row is in `GAL`, not `L`.
  This is the dangerous case: silently treating gallons as litres understates
  emissions by ~73%. The parser blocks it as `unknown_unit` for a human, rather
  than coercing. (Litres are recognised; gallons are deliberately left out of the
  canonical map for the prototype so the block path is demonstrable.)
- **Date format `DDMMYYYY`.** `15032026` is 15 March 2026, not 15 Mar in any ISO
  sense. The sample uses it; the parser handles `DDMMYYYY` and `YYYYMMDD`.
- **Fuel vs procurement in one export.** Rows with a fuel material (DIESEL,
  PETROL, CNG) are Scope 1 combustion; everything else is treated as Scope 3.1
  procurement spend, computed from `DMBTR` against a spend-based factor. The
  sample mixes both so the scope-derivation split is visible.
- **A genuine duplicate.** The sample repeats one document number (`BELNR
  4900001260`) on the same date — a real double-post, flagged as a duplicate.

**What would break in real deployment.** The plant→region and material→fuel maps
are tiny stubs; a real client has thousands of plants and a full material master
that has to be loaded, not hard-coded. Spend-based procurement emissions using a
single generic factor are crude — real work uses EEIO factors per spend category.
Multi-currency spend (the sample has INR/EUR/USD) is read but not FX-converted to
a reporting currency. And real SAP exports carry tax and condition lines that
must be filtered out so you don't double-count.

---

## 2. Utility — electricity

**Format researched.** Facilities teams get electricity data three ways: a PDF
bill, a CSV/Excel export from the utility's online portal, or (rarely) an API. I
chose the **portal CSV export**.

Justification: it's the most common machine-readable artifact a facilities team
can self-serve, and it contains the field that matters for Scope 2 — metered
consumption in energy units. PDF parsing is a separate project (see TRADEOFFS);
utility APIs are rare and region-specific.

**What I learned, and how the sample reflects it:**

- **Consumption has units that vary.** Bills report kWh, but larger sites report
  MWh. The sample includes a `920 MWh` row alongside kWh rows; the parser
  normalises energy to kWh (so 920 MWh → 920,000 kWh) rather than treating the
  number at face value. Getting this wrong is a 1000× error.
- **Billing periods don't align to calendar months.** Real meter-read cycles run
  mid-month to mid-month and vary in length. The sample periods are
  `18 Jan–16 Feb`, `17 Feb–18 Mar`, etc. — never clean months. I store them
  verbatim and never snap to month boundaries.
- **Tariff/cost is present but irrelevant to carbon.** The export carries a
  `bill_amount`; Scope 2 needs energy, not money, so I read consumption and
  ignore cost. Keeping it in the raw payload (for traceability) but not computing
  from it is the right separation.
- **The meter id is the natural source ref**, and the dedup key is
  (meter, period) — see the duplicate row in the sample (MTR-001 repeated for the
  same period) versus the same meter for consecutive *different* periods, which is
  not a duplicate.
- **Deliberately dirty rows** to exercise validation: an inverted date range
  (end before start → `bad_date` block), a negative consumption (`non_positive`
  block), and a ~105-day period (`long_period` warn).

**What would break in real deployment.** Region→grid-factor coverage is a handful
of countries; a real footprint needs current grid factors for every region a
meter sits in, ideally sub-national (US is per-eGRID-subregion, not one national
number). Market-based vs location-based Scope 2 (RECs, green tariffs) isn't
modelled — real reporting needs both methods. And column naming varies wildly
between utilities; the alias map would need to grow per provider, or the import
would need a per-client column-mapping step.

---

## 3. Corporate travel — flights, hotels, ground

**Format researched.** I looked at how Concur and Navan expose expense/trip data.
Both offer REST APIs returning JSON: an expense or trip report with line items,
each a typed category (airfare, lodging, ground) with amounts, dates, and
sometimes itinerary detail. I shaped the sample as a **Navan-style JSON export**
(the file form of that API response) and ingest it as an upload.

Justification: the JSON *shape* is the real interface; whether it arrives by file
or live pull is just transport. Building against the response shape means the
parser is reusable when a live OAuth pull replaces the file.

**What I learned, and how the sample reflects it:**

- **Different categories need different emission factors.** FLIGHT, HOTEL, and
  GROUND map to different activity types and factors. The sample has all three.
- **Distance is often missing for flights — you get airport codes.** This is the
  single most important travel lesson. Most flight expense lines give you
  `origin`/`destination` IATA codes and a fare, not a distance. The parser
  resolves codes to coordinates, computes great-circle distance, applies a
  routing uplift (real routes aren't straight lines), multiplies by passenger
  count, and bins by haul length to pick the short/medium/long-haul factor. The
  sample has `DEL→BOM` (short), `BLR→LHR` with 2 passengers (long, ×2), and one
  row (`DEL→JFK`) that *does* supply `distance_km` so the "use it if given, derive
  it if not" path is both visible.
- **Hotels are priced in nights, not money, for carbon.** `EXP-1004` is 4 nights
  in GB → hotel-night factor. Fare is ignored for the emissions math.
- **Ground transport mixes units.** One ground row is in km, another supplies
  `distance` in `mi` — normalised to km.
- **Rows that should fail, and do, honestly:** an unknown airport code (`ZZZ`) is
  flagged rather than dropped or guessed; a taxi row with a fare but *no distance*
  (`EXP-1008`) can't be computed and is flagged rather than fabricated; a `RAIL`
  row is flagged as an unhandled category rather than forced onto a wrong factor.
  These three are in the sample on purpose — they're the realistic gaps, and the
  right behaviour is to surface them to an analyst, not to invent numbers.

**What would break in real deployment.** The airport table is ~17 codes; real use
needs the full ~9,000-airport set (OpenFlights or similar). Great-circle distance
is an approximation even with an uplift — actual routings, layovers, and
cabin-class multipliers (business-class emits multiples of economy) all matter for
a defensible flight number. Rail and other modes need real factors. And fares are
multi-currency, untouched here.

---

## Common thread

In all three sources the same principle drives the sample design: the data is
*dirty in realistic ways* (mixed units, opaque codes, missing distances, genuine
duplicates, non-aligned periods), and the system's job is to **normalise what it
safely can, flag what it can't, and never silently guess** — because the output
is going to an auditor, and a fabricated number is worse than a flagged gap.

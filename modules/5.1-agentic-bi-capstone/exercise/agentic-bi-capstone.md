---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# Agentic BI capstone

## Day 5

---

## The datasets

Five public **health datasets** — all synthetic or open, no PHI, safe to poke at.

- **Claims & EHR** in the **OMOP Common Data Model** (a standard relational schema for observational health data: persons, visits, conditions, drugs, procedures, measurements), plus a Synthea-native EHR set with human-readable labels.
- **COVID-19 literature** metadata and **drug–target–disease** evidence.
- Originally hosted on AWS S3. For this week they live in Azure Blob so the whole stack stays inside Azure — full breakdown in the reference material.

---

## What's already there for you

In your Azure subscription, the same EU resource group from Day 1:

- **`rg-agentic-ai-academy`** (EU region)
- Storage account **`dragenticaiacademy`**
- Container **`health-open-data`** — the five datasets as Parquet, ready to query

> Everything is loaded and EU-resident; you query it in place — nothing is copied out.

---

## Your job

You're a **data/BI analyst** at a health-data organisation. The datasets above sit
in Azure, but answering even a simple business question — *"how many patients with
X?"*, *"which diseases are associated with gene Y?"*, *"how many COVID-19 papers per
year?"* — means waiting on an engineer to write a query.

**Build an agentic BI assistant that answers business questions about this data, in
plain language, with verifiable sources.**

---

## What "good" looks like

- **Accurate answers** to business questions about the data, across the datasets.
- **Verifiable.** Every answer shows *where the number came from* — the data it used
  and how it was derived — so the analyst (or an auditor) can trust and check it. No
  unsourced numbers.
- **Inside Azure, in the EU.** The two Day-1 non-negotiables hold (next slide).
- **Demonstrable.** You can show it works — ideally against questions whose answers
  are already known.
- *(Bonus)* it asks for clarification on an ambiguous question instead of guessing.

---

## How you build it is up to you

This is a **product goal, not a recipe.** We don't prescribe retrieval, SQL
generation, charts, or any particular framework — choose whatever gets you to
trustworthy, verifiable answers.

A complete **reference solution** arrives under `solution/` once your first
end-to-end answer works, to compare designs with. Yours doesn't have to look like it.

---

## Hard constraints

- **Everything runs inside Azure.** No direct calls to Gemini, OpenAI, Anthropic, etc. Data only comes from Azure.
- **Data and resources stay in the EU.** Every resource lives in an EU region (West Europe, North Europe, Sweden Central, France Central).

Same two non-negotiables as Day 1.

---

<!-- _class: section -->

# Reference material

The five datasets, their data dictionaries, schema maps, and example questions.

---

## The five datasets

| Dataset | Grain | Schema |
| --- | --- | --- |
| **synpuf** | OMOP CDM — ~100k Medicare beneficiaries (claims) | OMOP 5.x + dimension/admin tables |
| **synthea** | OMOP CDM subset — ~235k simulated persons | OMOP 5.x (no provider/care_site/location) |
| **coherent** | Synthea-native EHR — 3,539 patients | plain tables, human-readable labels |
| **open_targets** | target / disease / drug + associations | graph entities (**not** OMOP) |
| **cord19** | ~161k COVID-19 paper metadata | single standalone table |

Per-column descriptions, types, and foreign keys live in
`assets/catalog/catalog.yaml` — surfaced to the agent by `describe_tables`.

---

## Data dictionaries & further reading

| Dataset | Authoritative source | License |
| --- | --- | --- |
| synpuf · synthea | [OHDSI OMOP CDM v5.x field-level](https://github.com/OHDSI/CommonDataModel) · [Book of OHDSI](https://ohdsi.github.io/TheBookOfOhdsi/) | Apache-2.0 |
| coherent | [Synthea CSV Data Dictionary](https://github.com/synthetichealth/synthea/wiki/CSV-File-Data-Dictionary) | Apache-2.0 (MITRE) |
| open_targets | [Open Targets GraphQL schema](https://api.platform.opentargets.org/api/v4/graphql/schema) · [platform docs](https://platform-docs.opentargets.org/) | CC0 |
| cord19 | [allenai/cord19 README](https://github.com/allenai/cord19) · [Kaggle CORD-19](https://www.kaggle.com/datasets/allen-institute-for-ai/CORD-19-research-challenge) | CORD-19 dataset license |

Query patterns: [OHDSI Query Library](https://data.ohdsi.org/QueryLibrary/) ·
[Open Targets API](https://platform.opentargets.org/api).

---

<!-- _class: section -->

# Schema maps

Foreign keys taken straight from `catalog.yaml`. The `data-explorer` dev tool renders
these as live ER diagrams (Mermaid, generated from `catalog.yaml`); the relationships
per dataset:

---

## synpuf — relationships

Hub tables **`person`** (`person_id`) and **`visit_occurrence`**
(`visit_occurrence_id`); most event tables also reference **`provider`**
(`provider_id`), **`care_site`** (`care_site_id`) and **`location`** (`location_id`).
`drug_strength` stands alone.

---

## synthea — relationships

Same OMOP spine as synpuf, minus the dimension tables: event tables join to
**`person`** (`person_id`) and **`visit_occurrence`** (`visit_occurrence_id`). The
`provider_id` / `care_site_id` columns have no table to join to here.

---

## coherent — relationships

Five hub tables — **`patients`**, **`encounters`**, **`organizations`**,
**`providers`**, **`payers`** (each keyed by `id`) — and every clinical/financial row
links back to them via lowercase keys (`patient`, `encounter`, `organization`,
`provider`, `payer`).

---

## open_targets — relationships

`association_overall_indirect` fans out to **`target`** (`target_id`) and
**`disease`** (`disease_id`); **`drug_molecule`** self-references its parent drug
(`parent_id`).

---

## cord19 — relationships

A single standalone table (**`metadata`**) — no foreign keys; every question is
answered from `metadata` alone.

---

## Example BI questions

**synpuf** (OMOP claims)
- How many beneficiaries are there, by gender concept id?
- Top 10 condition concept ids by distinct patient count.
- Average number of visits per beneficiary.

**synthea** (OMOP simulation)
- How many persons are in the cohort? *(≈ 235,222)*
- Top conditions by patient count *(concept ids — readable names live in coherent)*.

**coherent** (human-readable EHR)
- Top 5 conditions by patient count, **by name**.
- Average `total_claim_cost` per encounter class.
- Most-prescribed medications, by name.

---

## Example BI questions (cont.)

**open_targets** (drug discovery)
- Which diseases are most strongly associated with **BRCA1**?
- Highest-scoring target–disease associations overall.
- Which targets are most associated with a disease (e.g. `EFO_0000305`)?

**cord19** (literature)
- How many papers were published per year?
- Top journals by paper count.
- Papers mentioning *remdesivir* in the title or abstract.

Seeded from the eval benchmark (`solution/tests/eval/benchmark.yaml`, with gold
answers).

---

<!-- _class: section -->

# Action time

Datasets, dictionaries, schema maps, example questions, and a benchmark with known
answers (`solution/tests/eval/benchmark.yaml`) — it's all here. Get familiar with the
data and the Azure footprint, then start building.

---

<!-- _class: lead -->

# Good luck. ✨

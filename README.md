# Biopharma Clinical Trials & Scientific Papers MCP

Zero-proxy, ultra-fast, **MCP-ready** life-sciences intelligence Actor powered directly by the official **ClinicalTrials.gov API v2** and **Crossref REST DOI API** — combining live clinical trial pipelines (`NCT` ID, status, phases, lead sponsor, enrollment, global site count) with top-cited peer-reviewed biomedical literature (`DOI`, journal, citation count, authors, publication date) in one normalized Dataset.

Built for **biotech equity analysts**, **pharma competitive intelligence teams**, **clinical operations researchers**, and **AI research agents (Claude, Cursor via Apify MCP)**.

---

## 3 Official Biopharma Research Modes
1. **`unified_drug_intel` (Default)** — Queries ClinicalTrials.gov v2 and Crossref concurrently for any disease, drug/intervention, or sponsor, returning active clinical trials alongside the highest-cited peer-reviewed studies in one unified Dataset.
2. **`clinical_trials_search`** — Direct ClinicalTrials.gov v2 study search with condition, intervention, sponsor, status (`RECRUITING`, `ACTIVE_NOT_RECRUITING`, `COMPLETED`), and phase (`PHASE1`–`PHASE4`) filters.
3. **`scientific_papers_doi`** — Direct Crossref DOI literature search ranked by citation count (`is-referenced-by-count`), publication date (`published`), or relevance, with optional `fromYear` cutoff.

## Using with AI Agents via Apify MCP
```text
https://mcp.apify.com/?tools=northstar-data-lab/biopharma-trials-research-mcp
```

## Pay-Per-Event (PPE) Pricing
- **Event**: `record-extracted` — **\$0.01 per clinical trial or peer-reviewed paper record** pushed to the Dataset.

Built and maintained by **Northstar Data Lab** (MIT Licensed).

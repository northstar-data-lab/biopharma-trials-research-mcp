"""Async HTTP client & normalizers for ClinicalTrials.gov v2 and Crossref DOI APIs."""

from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx

CLINICAL_TRIALS_API_URL = "https://clinicaltrials.gov/api/v2/studies"
CROSSREF_WORKS_URL = "https://api.crossref.org/works"
STUDIO_USER_AGENT = "NorthstarDataLab-Biopharma-MCP/1.0 (mailto:northstardatalab.hq@gmail.com)"

VALID_TRIAL_STATUSES = frozenset(
    {
        "ACTIVE_NOT_RECRUITING",
        "COMPLETED",
        "ENROLLING_BY_INVITATION",
        "NOT_YET_RECRUITING",
        "RECRUITING",
        "SUSPENDED",
        "TERMINATED",
        "WITHDRAWN",
        "AVAILABLE",
        "NO_LONGER_AVAILABLE",
        "TEMPORARILY_NOT_AVAILABLE",
        "APPROVED_FOR_MARKETING",
        "WITHHELD",
        "UNKNOWN",
    }
)


def normalize_phase_token(raw: str) -> str:
    """Normalize user phase input like 'Phase 3' or 'phase_2' to ClinicalTrials v2 enum token."""
    cleaned = re.sub(r"[\s\-]+", "", raw.strip().upper())
    if cleaned in {"EARLYPHASE1", "EARLY_PHASE1"}:
        return "EARLY_PHASE1"
    if cleaned in {"N/A", "NA", "NOTAPPLICABLE"}:
        return "NA"
    return cleaned


def _format_crossref_date(item: dict[str, Any]) -> str | None:
    for field in ("published-print", "published-online", "published", "issued", "created"):
        val = item.get(field)
        if not isinstance(val, dict):
            continue
        parts = val.get("date-parts")
        if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0]:
            nums = [int(x) for x in parts[0] if isinstance(x, int)]
            if len(nums) >= 3:
                return f"{nums[0]:04d}-{nums[1]:02d}-{nums[2]:02d}"
            if len(nums) == 2:
                return f"{nums[0]:04d}-{nums[1]:02d}"
            if len(nums) == 1:
                return f"{nums[0]:04d}"
    return None


def normalize_clinical_trial(study: dict[str, Any], *, checked_at: str) -> dict[str, Any]:
    proto = study.get("protocolSection") or {}
    ident = proto.get("identificationModule") or {}
    status_mod = proto.get("statusModule") or {}
    sponsor_mod = proto.get("sponsorCollaboratorsModule") or {}
    lead_sponsor = sponsor_mod.get("leadSponsor") or {}
    design_mod = proto.get("designModule") or {}
    cond_mod = proto.get("conditionsModule") or {}
    arms_mod = proto.get("armsInterventionsModule") or {}
    contacts_mod = proto.get("contactsLocationsModule") or {}

    nct_id = str(ident.get("nctId") or "").strip()
    title = str(ident.get("briefTitle") or ident.get("officialTitle") or nct_id).strip()
    official_title = str(ident.get("officialTitle") or "").strip() or None
    overall_status = str(status_mod.get("overallStatus") or "UNKNOWN").strip()

    raw_phases = design_mod.get("phases") or []
    phases = [str(p).strip().upper() for p in raw_phases if p]
    phase_label = ", ".join(phases) if phases else "N/A"

    enrollment_info = design_mod.get("enrollmentInfo") or {}
    enrollment_count = enrollment_info.get("count")
    enrollment_type = enrollment_info.get("type")

    sponsor_name = str(lead_sponsor.get("name") or "").strip() or None
    sponsor_class = str(lead_sponsor.get("class") or "").strip() or None

    conditions = [str(c).strip() for c in (cond_mod.get("conditions") or []) if c]
    interventions: list[str] = []
    for intr in arms_mod.get("interventions") or []:
        if isinstance(intr, dict) and intr.get("name"):
            name = str(intr["name"]).strip()
            if name and name not in interventions:
                interventions.append(name)

    locations = contacts_mod.get("locations") or []
    countries = sorted(
        {str(loc.get("country")).strip() for loc in locations if isinstance(loc, dict) and loc.get("country")}
    )[:10]

    start_date = (status_mod.get("startDateStruct") or {}).get("date")
    primary_completion_date = (status_mod.get("primaryCompletionDateStruct") or {}).get("date")
    last_update_posted = (status_mod.get("lastUpdatePostDateStruct") or {}).get("date")
    study_url = f"https://clinicaltrials.gov/study/{nct_id}" if nct_id else "https://clinicaltrials.gov/"

    return {
        "recordType": "clinical_trial",
        "identifier": nct_id,
        "nctId": nct_id,
        "title": title,
        "officialTitle": official_title,
        "statusOrVenue": overall_status,
        "status": overall_status,
        "phaseOrCitations": phase_label,
        "phases": phases,
        "studyType": design_mod.get("studyType"),
        "sponsorOrAuthors": sponsor_name,
        "sponsor": sponsor_name,
        "sponsorClass": sponsor_class,
        "conditions": conditions,
        "interventions": interventions[:15],
        "enrollmentCount": enrollment_count,
        "enrollmentType": enrollment_type,
        "locationsCount": len(locations),
        "countries": countries,
        "date": start_date,
        "startDate": start_date,
        "primaryCompletionDate": primary_completion_date,
        "lastUpdatePosted": last_update_posted,
        "source": "ClinicalTrials.gov v2",
        "url": study_url,
        "checkedAtIso": checked_at,
    }


def normalize_crossref_work(item: dict[str, Any], *, checked_at: str) -> dict[str, Any]:
    doi = str(item.get("DOI") or "").strip()
    titles = item.get("title") or []
    title = str(titles[0]).strip() if titles else doi
    journals = item.get("container-title") or []
    journal = str(journals[0]).strip() if journals else (str(item.get("publisher") or "").strip() or None)
    citations = int(item.get("is-referenced-by-count") or 0)
    pub_date = _format_crossref_date(item)

    raw_authors = item.get("author") or []
    authors: list[str] = []
    for auth in raw_authors[:8]:
        if not isinstance(auth, dict):
            continue
        given = str(auth.get("given") or "").strip()
        family = str(auth.get("family") or "").strip()
        name = f"{given} {family}".strip() or str(auth.get("name") or "").strip()
        if name:
            authors.append(name)

    authors_label = ", ".join(authors[:3]) + (" et al." if len(raw_authors) > 3 else "") if authors else None
    url = str(item.get("URL") or "").strip() or (f"https://doi.org/{doi}" if doi else "https://api.crossref.org/")

    return {
        "recordType": "scientific_paper",
        "identifier": doi,
        "doi": doi,
        "title": title,
        "statusOrVenue": journal,
        "journal": journal,
        "publisher": item.get("publisher"),
        "paperType": item.get("type"),
        "phaseOrCitations": f"{citations} citations",
        "citationCount": citations,
        "sponsorOrAuthors": authors_label,
        "authors": authors,
        "authorCount": len(raw_authors),
        "date": pub_date,
        "publishedDate": pub_date,
        "source": "Crossref",
        "url": url,
        "checkedAtIso": checked_at,
    }


class BiopharmaResearchClient:
    """Async read-only client for ClinicalTrials.gov v2 and Crossref REST API."""

    def __init__(
        self,
        *,
        timeout: float = 25.0,
        max_retries: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.timeout = timeout
        self.max_retries = max_retries
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "BiopharmaResearchClient":
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(self.timeout),
            headers={"User-Agent": STUDIO_USER_AGENT, "Accept": "application/json"},
            follow_redirects=True,
            transport=self._transport,
        )
        return self

    async def __aexit__(self, *_args: Any) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _get_json(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._client is None:
            raise RuntimeError("Client must be used inside async with")
        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = await self._client.get(url, params=params)
                if resp.status_code in {429, 500, 502, 503, 504} and attempt < self.max_retries:
                    await asyncio.sleep(0.8 * attempt)
                    continue
                resp.raise_for_status()
                data = resp.json()
                if not isinstance(data, dict):
                    raise ValueError("Unexpected non-object JSON payload")
                return data
            except (httpx.HTTPError, ValueError) as exc:
                last_err = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(0.6 * attempt)
        raise RuntimeError(f"GET {url} failed after {self.max_retries} attempts: {last_err}")

    async def search_clinical_trials(
        self,
        *,
        condition: str = "",
        intervention: str = "",
        sponsor: str = "",
        statuses: list[str] | None = None,
        phases: list[str] | None = None,
        max_trials: int = 10,
        checked_at: str,
    ) -> list[dict[str, Any]]:
        phase_filter = {normalize_phase_token(p) for p in (phases or []) if p.strip()}
        fetch_size = min(100, max(max_trials * 4, 25)) if phase_filter else min(100, max_trials)
        params: dict[str, Any] = {"pageSize": fetch_size}
        if condition:
            params["query.cond"] = condition
        if intervention:
            params["query.intr"] = intervention
        if sponsor:
            params["query.spons"] = sponsor

        clean_statuses = [s.strip().upper() for s in (statuses or []) if s.strip().upper() in VALID_TRIAL_STATUSES]
        if clean_statuses:
            params["filter.overallStatus"] = ",".join(clean_statuses)

        payload = await self._get_json(CLINICAL_TRIALS_API_URL, params=params)
        studies = payload.get("studies") or []
        results: list[dict[str, Any]] = []
        for study in studies:
            if not isinstance(study, dict):
                continue
            rec = normalize_clinical_trial(study, checked_at=checked_at)
            if phase_filter and not (phase_filter & set(rec["phases"])):
                continue
            results.append(rec)
            if len(results) >= max_trials:
                break
        return results

    async def search_crossref_papers(
        self,
        *,
        query: str,
        sort: str = "is-referenced-by-count",
        from_year: int = 0,
        max_papers: int = 10,
        checked_at: str,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "query": query,
            "rows": min(100, max(1, max_papers)),
            "sort": sort,
        }
        if sort != "relevance":
            params["order"] = "desc"
        if from_year and from_year >= 1900:
            params["filter"] = f"from-pub-date:{from_year}-01-01"

        payload = await self._get_json(CROSSREF_WORKS_URL, params=params)
        items = ((payload.get("message") or {}).get("items")) or []
        return [
            normalize_crossref_work(item, checked_at=checked_at)
            for item in items[:max_papers]
            if isinstance(item, dict)
        ]

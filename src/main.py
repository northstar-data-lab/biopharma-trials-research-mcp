"""Main pipeline for Biopharma Clinical Trials & Scientific Papers MCP."""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from .client import BiopharmaResearchClient

PPE_EVENT_NAME = "record-extracted"
VALID_MODES = frozenset({"unified_drug_intel", "clinical_trials_search", "scientific_papers_doi"})
VALID_SORTS = frozenset({"is-referenced-by-count", "published", "relevance"})

PushAndChargeFn = Callable[[dict[str, Any], str], Awaitable[bool]]


def _clean_list(raw: Any) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        items = [x.strip() for x in raw.split(",")]
    elif isinstance(raw, list):
        items = [str(x).strip() for x in raw]
    else:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for x in items:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def parse_actor_input(raw_input: dict[str, Any] | None) -> dict[str, Any]:
    data = raw_input or {}
    mode = str(data.get("mode") or "unified_drug_intel").strip()
    if mode not in VALID_MODES:
        mode = "unified_drug_intel"

    condition = str(data.get("condition") or "").strip()
    intervention = str(data.get("intervention") or "").strip()
    sponsor = str(data.get("sponsor") or "").strip()
    paper_query = str(data.get("paperQuery") or "").strip()

    if not any([condition, intervention, sponsor, paper_query]):
        condition = "obesity"
        intervention = "semaglutide"

    if not paper_query:
        parts = [p for p in (intervention, condition, sponsor) if p]
        paper_query = " ".join(parts) if parts else "semaglutide obesity"

    paper_sort = str(data.get("paperSort") or "is-referenced-by-count").strip()
    if paper_sort not in VALID_SORTS:
        paper_sort = "is-referenced-by-count"

    from_year_raw = data.get("fromYear")
    from_year = int(from_year_raw) if from_year_raw is not None else 2020
    from_year = max(0, min(from_year, 2030))

    max_trials = max(1, min(int(data.get("maxTrials") or 10), 100))
    max_papers = max(1, min(int(data.get("maxPapers") or 10), 100))
    max_items_raw = data.get("maxItems")
    max_items = max(0, min(int(max_items_raw if max_items_raw is not None else 20), 200))

    return {
        "mode": mode,
        "condition": condition,
        "intervention": intervention,
        "sponsor": sponsor,
        "paperQuery": paper_query,
        "statuses": _clean_list(data.get("statuses")),
        "phases": _clean_list(data.get("phases")),
        "paperSort": paper_sort,
        "fromYear": from_year,
        "maxTrials": max_trials,
        "maxPapers": max_papers,
        "maxItems": max_items,
    }


async def run_pipeline(
    raw_input: dict[str, Any] | None,
    *,
    push_and_charge: PushAndChargeFn,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    cfg = parse_actor_input(raw_input)
    mode = cfg["mode"]
    checked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    warnings: list[str] = []
    trials: list[dict[str, Any]] = []
    papers: list[dict[str, Any]] = []

    async with BiopharmaResearchClient(transport=transport) as client:
        if mode == "unified_drug_intel":
            trial_coro = client.search_clinical_trials(
                condition=cfg["condition"],
                intervention=cfg["intervention"],
                sponsor=cfg["sponsor"],
                statuses=cfg["statuses"],
                phases=cfg["phases"],
                max_trials=cfg["maxTrials"],
                checked_at=checked_at,
            )
            paper_coro = client.search_crossref_papers(
                query=cfg["paperQuery"],
                sort=cfg["paperSort"],
                from_year=cfg["fromYear"],
                max_papers=cfg["maxPapers"],
                checked_at=checked_at,
            )
            trial_res, paper_res = await asyncio.gather(trial_coro, paper_coro, return_exceptions=True)
            if isinstance(trial_res, Exception):
                warnings.append(f"ClinicalTrials.gov v2 error: {trial_res}")
            else:
                trials = trial_res
            if isinstance(paper_res, Exception):
                warnings.append(f"Crossref API error: {paper_res}")
            else:
                papers = paper_res
        elif mode == "clinical_trials_search":
            try:
                trials = await client.search_clinical_trials(
                    condition=cfg["condition"],
                    intervention=cfg["intervention"],
                    sponsor=cfg["sponsor"],
                    statuses=cfg["statuses"],
                    phases=cfg["phases"],
                    max_trials=cfg["maxTrials"],
                    checked_at=checked_at,
                )
            except RuntimeError as exc:
                warnings.append(f"ClinicalTrials.gov v2 error: {exc}")
        elif mode == "scientific_papers_doi":
            try:
                papers = await client.search_crossref_papers(
                    query=cfg["paperQuery"],
                    sort=cfg["paperSort"],
                    from_year=cfg["fromYear"],
                    max_papers=cfg["maxPapers"],
                    checked_at=checked_at,
                )
            except RuntimeError as exc:
                warnings.append(f"Crossref API error: {exc}")

    records = trials + papers
    matched_total = len(records)
    if cfg["maxItems"] > 0:
        records = records[: cfg["maxItems"]]

    pushed = 0
    budget_hit = False
    for rec in records:
        hit = await push_and_charge(rec, PPE_EVENT_NAME)
        pushed += 1
        if hit:
            budget_hit = True
            break

    return {
        "schemaVersion": "1.0",
        "mode": mode,
        "clinicalTrialsFound": len(trials),
        "scientificPapersFound": len(papers),
        "matchedRecords": matched_total,
        "recordsReturned": pushed,
        "budgetLimitReached": budget_hit,
        "ppeEventName": PPE_EVENT_NAME,
        "warnings": warnings,
        "checkedAtIso": checked_at,
    }


async def run_apify_actor() -> None:
    from apify import Actor

    async with Actor:
        raw_input = await Actor.get_input() or {}
        cfg = parse_actor_input(raw_input)
        Actor.log.info("Starting Biopharma Trials & Scientific Papers MCP (mode=%s)", cfg["mode"])

        async def _push_and_charge(record: dict[str, Any], event_name: str) -> bool:
            res = await Actor.push_data(record, charged_event_name=event_name)
            return bool(getattr(res, "event_charge_limit_reached", False))

        summary = await run_pipeline(raw_input, push_and_charge=_push_and_charge)
        await Actor.set_value("OUTPUT", summary)
        Actor.log.info(
            "Completed run: trials=%s papers=%s returned=%s warnings=%s",
            summary["clinicalTrialsFound"],
            summary["scientificPapersFound"],
            summary["recordsReturned"],
            len(summary["warnings"]),
        )


async def cli_or_actor_main() -> None:
    parser = argparse.ArgumentParser(description="Biopharma Clinical Trials & Scientific Papers MCP")
    parser.add_argument("--local-input", type=str, default=None)
    args, _ = parser.parse_known_args()
    if args.local_input is not None:
        raw_input = json.loads(Path(args.local_input).read_text(encoding="utf-8"))
        items: list[dict[str, Any]] = []

        async def _local_push(rec: dict[str, Any], _ev: str) -> bool:
            items.append(rec)
            return False

        summary = await run_pipeline(raw_input, push_and_charge=_local_push)
        print(json.dumps({"summary": summary, "items": items}, ensure_ascii=False, indent=2))
        return
    await run_apify_actor()

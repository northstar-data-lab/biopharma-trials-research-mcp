"""Unit and schema guardrail tests for biopharma-trials-research-mcp."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx

from src.main import PPE_EVENT_NAME, run_pipeline

REPO_ROOT = Path(__file__).resolve().parents[1]


def _mock_transport() -> httpx.MockTransport:
    def _handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if "clinicaltrials.gov/api/v2/studies" in url:
            return httpx.Response(
                200,
                json={
                    "studies": [
                        {
                            "protocolSection": {
                                "identificationModule": {
                                    "nctId": "NCT06903923",
                                    "briefTitle": "Semaglutide Outcomes in Obesity",
                                    "officialTitle": "Phase 3 Randomized Study of Semaglutide in Adult Obesity",
                                },
                                "statusModule": {
                                    "overallStatus": "RECRUITING",
                                    "startDateStruct": {"date": "2025-05-01"},
                                    "primaryCompletionDateStruct": {"date": "2027-06-30"},
                                    "lastUpdatePostDateStruct": {"date": "2026-11-12"},
                                },
                                "sponsorCollaboratorsModule": {
                                    "leadSponsor": {"name": "Novo Nordisk A/S", "class": "INDUSTRY"}
                                },
                                "designModule": {
                                    "studyType": "INTERVENTIONAL",
                                    "phases": ["PHASE3"],
                                    "enrollmentInfo": {"count": 1200, "type": "ESTIMATED"},
                                },
                                "conditionsModule": {"conditions": ["Obesity"]},
                                "armsInterventionsModule": {
                                    "interventions": [{"type": "DRUG", "name": "Semaglutide"}]
                                },
                                "contactsLocationsModule": {
                                    "locations": [
                                        {"country": "United States"},
                                        {"country": "Germany"},
                                    ]
                                },
                            }
                        },
                        {
                            "protocolSection": {
                                "identificationModule": {
                                    "nctId": "NCT06900001",
                                    "briefTitle": "Early Phase Safety Trial",
                                },
                                "statusModule": {"overallStatus": "RECRUITING"},
                                "sponsorCollaboratorsModule": {
                                    "leadSponsor": {"name": "BioLab Inc", "class": "INDUSTRY"}
                                },
                                "designModule": {"phases": None, "studyType": "OBSERVATIONAL"},
                                "conditionsModule": {"conditions": ["Obesity"]},
                            }
                        },
                    ]
                },
            )
        if "api.crossref.org/works" in url:
            return httpx.Response(
                200,
                json={
                    "message": {
                        "items": [
                            {
                                "DOI": "10.1056/nejmoa2206038",
                                "title": ["Tirzepatide and Semaglutide Weight Reduction Trial"],
                                "container-title": ["New England Journal of Medicine"],
                                "publisher": "Massachusetts Medical Society",
                                "type": "journal-article",
                                "is-referenced-by-count": 4221,
                                "issued": {"date-parts": [[2022, 7, 21]]},
                                "author": [
                                    {"given": "Ania", "family": "Jastreboff"},
                                    {"given": "Louis", "family": "Aronne"},
                                ],
                                "URL": "https://doi.org/10.1056/nejmoa2206038",
                            }
                        ]
                    }
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(_handler)


def test_biopharma_modes() -> None:
    # 1. Unified mode returns both trial & paper
    unified_items: list[dict[str, Any]] = []

    async def _push_unified(rec: dict[str, Any], ev: str) -> bool:
        assert ev == PPE_EVENT_NAME
        unified_items.append(rec)
        return False

    summary = asyncio.run(
        run_pipeline(
            {"mode": "unified_drug_intel", "condition": "obesity", "intervention": "semaglutide"},
            push_and_charge=_push_unified,
            transport=_mock_transport(),
        )
    )
    assert summary["warnings"] == []
    assert summary["clinicalTrialsFound"] == 2
    assert summary["scientificPapersFound"] == 1
    assert len(unified_items) == 3
    assert unified_items[0]["nctId"] == "NCT06903923"
    assert unified_items[0]["locationsCount"] == 2
    assert unified_items[0]["url"] == "https://clinicaltrials.gov/study/NCT06903923"
    assert unified_items[1]["phases"] == []
    assert unified_items[2]["doi"] == "10.1056/nejmoa2206038"
    assert unified_items[2]["citationCount"] == 4221
    assert unified_items[2]["publishedDate"] == "2022-07-21"

    # 2. Clinical trials phase filtering normalizes 'Phase 3' -> 'PHASE3'
    trial_items: list[dict[str, Any]] = []

    async def _push_trials(rec: dict[str, Any], ev: str) -> bool:
        assert ev == PPE_EVENT_NAME
        trial_items.append(rec)
        return False

    summary_t = asyncio.run(
        run_pipeline(
            {"mode": "clinical_trials_search", "condition": "obesity", "phases": ["Phase 3"]},
            push_and_charge=_push_trials,
            transport=_mock_transport(),
        )
    )
    assert summary_t["warnings"] == []
    assert len(trial_items) == 1
    assert trial_items[0]["nctId"] == "NCT06903923"

    # 3. Crossref DOI papers only
    paper_items: list[dict[str, Any]] = []

    async def _push_papers(rec: dict[str, Any], ev: str) -> bool:
        assert ev == PPE_EVENT_NAME
        paper_items.append(rec)
        return False

    summary_p = asyncio.run(
        run_pipeline(
            {"mode": "scientific_papers_doi", "paperQuery": "semaglutide obesity", "fromYear": 2022},
            push_and_charge=_push_papers,
            transport=_mock_transport(),
        )
    )
    assert summary_p["warnings"] == []
    assert len(paper_items) == 1
    assert paper_items[0]["recordType"] == "scientific_paper"


def test_schema_guardrails() -> None:
    actor = json.loads((REPO_ROOT / ".actor/actor.json").read_text(encoding="utf-8"))
    assert actor["version"] == "1.0"
    assert len(actor["title"]) <= 63
    assert actor["output"] == "./output_schema.json"
    inp = json.loads((REPO_ROOT / ".actor/input_schema.json").read_text(encoding="utf-8"))
    for k, v in inp["properties"].items():
        if v.get("editor") == "stringList":
            assert "enum" not in (v.get("items") or {}), k
    ppe = json.loads((REPO_ROOT / ".actor/pay_per_event.json").read_text(encoding="utf-8"))
    assert ppe[PPE_EVENT_NAME]["eventPriceUsd"] == 0.01

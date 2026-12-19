"""Read company facts (industry, size, keywords) from the text of an Apollo company page."""

from __future__ import annotations

import re

from .models import CompanyFacts


def _title_case(value: str) -> str:
    small = {"and", "or", "of", "for", "to", "in", "the", "a", "an"}
    words = []
    for word in value.split():
        words.append(
            word
            if word in {"&", "&amp;"}
            else (word.lower() if word.lower() in small else word.title())
        )
    return " ".join(words)


def _clean_lines(text: str) -> list[str]:
    return [re.sub(r"\s+", " ", line).strip() for line in (text or "").splitlines() if line.strip()]


def _after_label(lines: list[str], labels: tuple[str, ...], max_lines: int = 4) -> str:
    lowered = [line.lower().rstrip(":") for line in lines]
    for idx, line in enumerate(lowered):
        if line in labels:
            for value in lines[idx + 1 : idx + 1 + max_lines]:
                if value.lower().rstrip(":") not in {
                    "industries",
                    "keywords",
                    "number of employees",
                    "annual revenue",
                    "revenue",
                    "stage",
                    "location",
                    "sic codes",
                    "naics codes",
                    "founded year",
                    "founding year",
                    "links",
                    "about",
                    "show all",
                }:
                    return value
    return ""


def parse_company_facts(text: str) -> CompanyFacts:
    lines = _clean_lines(text)
    facts = CompanyFacts()

    employees = ""
    match = re.search(r"Number of employees\s*\n\s*([\d,]+)\s*employees?", text, re.IGNORECASE)
    if match:
        employees = match.group(1).replace(",", "")
    else:
        match = re.search(r"([\d,]+)\s+employees", text, re.IGNORECASE)
        if match:
            employees = match.group(1).replace(",", "")
    facts.employees = employees

    industries: list[str] = []
    for idx, line in enumerate(lines):
        if line.lower().rstrip(":") == "industries":
            for value in lines[idx + 1 : idx + 8]:
                low = value.lower().rstrip(":")
                if low in {
                    "keywords",
                    "number of employees",
                    "annual revenue",
                    "revenue",
                    "stage",
                    "location",
                    "sic codes",
                    "naics codes",
                    "founded year",
                    "founding year",
                    "show all",
                    "links",
                }:
                    break
                if value and value not in industries:
                    industries.append(_title_case(value))
            break
    facts.industries = industries[:6]

    stage = _after_label(lines, ("stage",))
    if stage and stage.lower() not in {"no stage", "n/a", "-", "cold", "warm", "hot"}:
        facts.stage = stage

    revenue = ""
    match = re.search(r"(?:Annual revenue|Revenue)\s*\n\s*(\$[^\n]+)", text, re.IGNORECASE)
    if match:
        revenue = match.group(1).strip()
    facts.revenue = revenue

    founded = ""
    match = re.search(r"(?:Founded year|Founding year)\s*\n\s*(\d{4})", text, re.IGNORECASE)
    if match:
        founded = match.group(1)
    facts.founded = founded

    location = _after_label(lines, ("location",))
    if location:
        facts.location = location

    funding = _after_label(lines, ("recent funding", "funding"))
    if (
        funding
        and "no relevant funding" not in funding.lower()
        and funding.lower() not in {"funding", "4"}
    ):
        facts.funding = funding

    keywords: list[str] = []
    for idx, line in enumerate(lines):
        if line.lower().rstrip(":") == "keywords":
            for value in lines[idx + 1 : idx + 9]:
                if value.lower() in {"show all", "number of employees", "industry", "industries"}:
                    break
                if value and value not in keywords:
                    keywords.append(value)
            break
    facts.keywords = keywords[:8]
    return facts

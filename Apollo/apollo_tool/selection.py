"""Choose whose email to reveal and guess teammates' addresses from a learned pattern."""

from __future__ import annotations

import re

from .email_check import MXChecker, validate_email
from .models import CompanyFacts, CompanyResult, Person
from .names import split_full_name
from .patterns import (
    TEMPLATE_BY_DESCRIPTION,
    can_render_partial_name,
    email_domain,
    guess_email,
    infer_pattern,
)


def title_tier(title: str) -> int:
    value = (title or "").lower()
    if re.search(r"\bco[- ]?founder\b", value) or re.search(r"\bfounder\b", value):
        return 0
    if re.search(r"\b(ceo|chief executive officer)\b", value) and "assistant" not in value:
        return 1
    if re.search(r"\b(cto|chief technology officer)\b", value):
        return 2
    if re.search(
        r"(head of (talent|people|hr|recruiting)|talent acquisition|people operations|"
        r"people ops|recruit|human resources|\bhr\b|chief people|talent)",
        value,
    ):
        return 3
    return 4


def merge_facts(base: CompanyFacts, extra: CompanyFacts) -> CompanyFacts:
    merged = CompanyFacts(
        employees=base.employees or extra.employees,
        industries=list(dict.fromkeys([*base.industries, *extra.industries])),
        stage=base.stage or extra.stage,
        revenue=base.revenue or extra.revenue,
        founded=base.founded or extra.founded,
        location=base.location or extra.location,
        funding=base.funding or extra.funding,
        description=base.description or extra.description,
        keywords=list(dict.fromkeys([*base.keywords, *extra.keywords])),
    )
    return merged


def dedupe_people(people: list[Person]) -> list[Person]:
    result: list[Person] = []
    seen: set[str] = set()
    for person in people:
        if not person.person_key or person.person_key in seen:
            continue
        seen.add(person.person_key)
        person.tier = title_tier(person.title)
        result.append(person)
    return result


def select_candidate(people: list[Person], masked_ok: bool = False) -> tuple[Person | None, str]:
    """Choose the best available candidate, preferring verified + full name.

    masked_ok: the API search hides every last name but its reveal returns the full one.
    """
    # Person.reason carries the data-tour-id from Apollo. Treat unavailable as no email.
    available = [
        p
        for p in people
        if p.reason and "unavailable" not in (p.reason or "").lower() and p.full_name
    ]
    if not available:
        return None, "Apollo showed no people with an available email"

    for person in available:
        person.tier = title_tier(person.title)
    tiers = sorted({p.tier for p in available})
    notes: list[str] = []
    for tier in tiers:
        same_tier = [p for p in available if p.tier == tier]
        full = [
            p
            for p in same_tier
            if masked_ok or (not p.masked and split_full_name(p.full_name).usable)
        ]
        if not full:
            notes.append(f"tier {tier} candidates were masked")
            continue
        verified = [p for p in full if (p.reason or "").lower().strip() == "email-cell-verified"]
        chosen = verified[0] if verified else full[0]
        if tier > 0:
            notes.append(f"fell back to title tier {tier}")
        return chosen, "; ".join(notes)
    return None, "no full-name candidate with an available email (all masked on the Free plan)"


def rendered_email_counts(people: list[Person], template: str, domain: str) -> dict[str, int]:
    """Count how many contacts would produce each address under a pattern.

    A count above one means the guess is ambiguous. Masked teammates whose
    first name (or initial combination) collides with another contact are left
    blank instead of being given a duplicate address.
    """
    counts: dict[str, int] = {}
    for person in people:
        if not person.full_name:
            continue
        email = guess_email(template, person.full_name, domain)
        if email:
            counts[email] = counts.get(email, 0) + 1
    return counts


def _skip_person(person: Person, message: str, reason: str) -> bool:
    person.email = ""
    person.source = ""
    person.validation = message
    person.confidence = "n/a"
    person.reason = reason
    return False


def guess_from_pattern(
    person: Person,
    template: str,
    pattern_confidence: str,
    domain: str,
    mx: MXChecker,
    rendered_counts: dict[str, int],
) -> bool:
    """Fill one person's email from a company pattern.

    Returns True when an email was assigned. A masked/incomplete name is only
    guessed when the pattern can be rendered without the full last name; those
    guesses are always low confidence and are skipped when the address would be
    ambiguous (for example two masked people with the same first name).
    """
    parts = split_full_name(person.full_name)
    if not parts.first:
        return _skip_person(
            person,
            "skipped: contact has no usable first name",
            "incomplete_name",
        )

    partial = person.masked or not parts.usable
    if partial:
        if not can_render_partial_name(template, parts):
            if person.masked:
                return _skip_person(
                    person,
                    "skipped: pattern needs the full last name; Apollo masked this contact",
                    "masked_name",
                )
            return _skip_person(
                person,
                "skipped: pattern needs the full name; this contact is incomplete",
                "incomplete_name",
            )
        email = guess_email(template, person.full_name, domain)
        if not email:
            return _skip_person(
                person,
                "skipped: name could not be rendered with the pattern",
                "render_failed",
            )
        if rendered_counts.get(email, 0) > 1:
            reason = "duplicate_first_name" if template == "{first}" else "duplicate_rendered_email"
            message = (
                "skipped: duplicate first name; masked contact cannot be disambiguated"
                if reason == "duplicate_first_name"
                else "skipped: rendered email would collide with another contact"
            )
            return _skip_person(person, message, reason)
        validation = validate_email(email, mx)
        person.email = email
        person.source = "guessed"
        person.validation = "partial name; " + validation.validation
        person.confidence = "low"
        person.reason = "partial_name_guess"
        return True

    email = guess_email(template, person.full_name, domain)
    if not email:
        return _skip_person(
            person,
            "skipped: name could not be rendered with the pattern",
            "render_failed",
        )

    validation = validate_email(email, mx)
    person.email = email
    person.source = "guessed"
    person.validation = validation.validation
    duplicate_first = template == "{first}" and rendered_counts.get(email, 0) > 1
    if duplicate_first:
        person.validation += "; duplicate first name in team"
        person.confidence = "low"
    else:
        person.confidence = (
            "high" if pattern_confidence == "high" and validation.confidence == "high" else "low"
        )
    person.reason = "pattern_guess"
    return True


def reenrich_result(result: CompanyResult, mx: MXChecker) -> int:
    """Re-fill teammates on a saved result after the pattern engine improves.

    Older database rows already contain the revealed name/email but may have
    been written before a format was understood. This runs when output is
    rebuilt, so no new Apollo credit is spent.
    """
    if result.dry_run or not result.email or not result.revealed_name:
        return 0

    match = infer_pattern(result.email, result.revealed_name)
    if match is not None:
        template = match.template
        pattern_confidence = match.confidence
        result.pattern = match.description
        result.pattern_note = match.note
    else:
        template = TEMPLATE_BY_DESCRIPTION.get(result.pattern or "", "")
        pattern_confidence = "low"
    if not template:
        return 0

    domain = email_domain(result.email) or result.domain
    counts = rendered_email_counts(result.people, template, domain)
    # Reserve the verified address too: a masked teammate must never be given
    # the same address as the person Apollo already revealed.
    if result.email:
        counts[result.email.lower()] = counts.get(result.email.lower(), 0) + 1
    filled = 0
    for person in result.people:
        if person.email:
            continue
        if guess_from_pattern(person, template, pattern_confidence, domain, mx, counts):
            filled += 1
    if filled:
        note = (
            f"re-enriched {filled} teammate(s) with the stored {result.pattern or template} pattern"
        )
        result.notes = f"{result.notes}; {note}" if result.notes else note
    return filled

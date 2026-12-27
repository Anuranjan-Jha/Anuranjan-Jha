#!/usr/bin/env python3
"""Synchronize the profile README using the academic site's verified DOI feed."""
import datetime as dt
import html
import json
import re
import time
from pathlib import Path
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen

ORCID = "0009-0007-7657-2389"
URLS = (
    "https://raw.githubusercontent.com/Anuranjan-Jha/anuranjan-jha.github.io/main/publications.json",
    "https://anuranjan-jha.github.io/publications.json",
)
START = "<!-- PUBLICATIONS:START -->"
END = "<!-- PUBLICATIONS:END -->"
CURATED = {
    "10.1109/pimrc69400.2026.11711672",
    "10.1109/spcom71105.2026.11622949",
    "10.1109/eucnc/6gsummit63408.2025.11036936",
    "10.1109/ants63515.2024.10898371",
}
TYPES = {"journal-article", "proceedings-article"}


def doi_key(value):
    value = str(value or "").strip().lower()
    return value if re.fullmatch(r"10\.\d{4,9}/\S+", value) else ""


def escape(value):
    value = " ".join(html.unescape(str(value or "")).split())
    value = html.escape(value, quote=False).replace("|", "&#124;")
    return re.sub(r"([\\\[\]\*_\x60])", r"\\\1", value)


def fetch_feed():
    for url in URLS:
        for attempt in range(2):
            try:
                request = Request(url, headers={"Accept": "application/json", "User-Agent": "AnuranjanJhaProfileSync/1.0"})
                with urlopen(request, timeout=25) as response:
                    feed = json.load(response)
                if feed.get("orcid") != ORCID or not isinstance(feed.get("records"), list):
                    raise ValueError("Unexpected source identity or schema")
                if "ok" not in (feed.get("sources") or {}).values():
                    raise ValueError("No successful ORCID or Crossref check")
                checked = dt.datetime.fromisoformat(feed["checked_at"].replace("Z", "+00:00"))
                if checked.tzinfo is None:
                    raise ValueError("Missing timestamp timezone")
                return feed, checked.astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30))).strftime("%B %Y")
            except (OSError, ValueError, KeyError, TypeError) as exc:
                print(f"::warning::Publication feed attempt failed ({type(exc).__name__}); retaining existing bibliography")
                if attempt == 0:
                    time.sleep(2)
    return None, None


def row_from_record(record):
    if not isinstance(record, dict):
        return None
    doi = doi_key(record.get("doi"))
    year = record.get("year")
    if (not doi or record.get("type") not in TYPES or type(year) is not int or
            not 1900 <= year <= dt.date.today().year + 1 or
            record.get("verified_by") not in {"ORCID + Crossref", "Crossref ORCID"}):
        return None
    title = escape(record.get("title"))
    names = record.get("authors")
    if not title or not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        return None
    venue = escape(record.get("venue")) or ("Journal article" if record["type"] == "journal-article" else "Conference paper")
    authors = ", ".join("**" + escape(n) + "**" if n.strip().casefold() == "anuranjan jha" else escape(n) for n in names)
    url = "https://doi.org/" + quote(doi, safe="/")
    return doi, year, f"| {year} | {venue} | [{title}]({url})<br>{authors} |"


def peer_review_section(feed):
    """Render only the verified site's public aggregate count and check date."""
    fallback = "**4 verified peer reviews** — Web of Science, confirmed 27 Dec 2026."
    detail = "Public ORCID credit count temporarily unavailable."
    data = feed.get("peer_reviews")
    if isinstance(data, dict):
        count = data.get("count")
        try:
            checked = dt.datetime.fromisoformat(data["checked_at"].replace("Z", "+00:00"))
            if checked.tzinfo is None or type(count) is not int or count < 0:
                raise ValueError("Invalid aggregate")
            date = checked.astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30))).strftime("%d %b %Y").lstrip("0")
            if count >= 4:
                fallback = f"**{count} public ORCID peer-review credits** — organization-credited, auto-checked {date}."
                detail = "Only aggregate public ORCID credits are shown."
            else:
                detail = f"{count} public ORCID peer-review credit{'s' if count != 1 else ''} — auto-checked {date}."
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            pass
    return ("\n## Peer-review service\n\n" + fallback + "\n\n" + detail +
            " [Web of Science: current verified total](https://www.webofscience.com/wos/author/record/QWD-9941-2026) · "
            "[ORCID](https://orcid.org/" + ORCID + ") · [Academic website](https://anuranjan-jha.github.io/#experience).\n")


def update_readme(original, feed, month):
    if original.count(START) != 1 or original.count(END) != 1:
        raise ValueError("Expected exactly one pair of publication markers")
    before, rest = original.split(START, 1)
    block, after = rest.split(END, 1)
    rows = {}
    for line in block.splitlines():
        year_match = re.match(r"^\|\s*(\d{4})\s*\|", line)
        if not year_match:
            continue
        match = re.search(r"https://doi\.org/([^\s)]+)", line, re.I)
        doi = doi_key(unquote(match[1])) if match else ""
        if not doi:
            raise ValueError("Existing publication row lacks a valid DOI; refusing to overwrite")
        rows.setdefault(doi, (int(year_match[1]), line))
    for record in feed["records"]:
        parsed = row_from_record(record)
        if parsed is None:
            continue
        doi, year, row = parsed
        # Retain originally curated metadata, and refresh newly imported records.
        if doi not in CURATED or doi not in rows:
            rows[doi] = (year, row)
    ordered = [row for _, row in sorted(rows.values(), key=lambda entry: -entry[0])]
    valid = {}
    for record in feed["records"]:
        parsed = row_from_record(record)
        if parsed is not None:
            valid[parsed[0]] = record
    if not valid:
        return original  # Preserve the previous verified overview if the source is empty.
    verified = sorted(valid.values(), key=lambda r: (-r["year"], str(r["title"]).casefold(), doi_key(r["doi"])))
    journal_count = sum(r["type"] == "journal-article" for r in verified)
    conference_count = len(verified) - journal_count
    by_year = {}
    for r in verified:
        by_year[r["year"]] = by_year.get(r["year"], 0) + 1
    year_text = " · ".join(f"{year}: {count}" for year, count in sorted(by_year.items(), reverse=True))
    recent = []
    for r in verified[:3]:
        url = "https://doi.org/" + quote(doi_key(r["doi"]), safe="/")
        recent.append(f"- [{escape(r['title'])}]({url}) ({r['year']})")
    overview = ("\n### Academic resources and publication overview\n\n"
                "[**Academic CV (PDF)**](https://anuranjan-jha.github.io/resources/Anuranjan-Jha-CV.pdf) · "
                "[**Download BibTeX**](https://anuranjan-jha.github.io/resources/publications.bib) · "
                "[Research archive](https://anuranjan-jha.github.io/reports/)\n\n"
                f"**{len(verified)} verified publications** · {journal_count} journal papers · {conference_count} conference papers\n\n"
                f"**By publication year:** {year_text}\n\n"
                "### Recent publications\n\n" + "\n".join(recent) + "\n\n"
                "*Published journal and conference papers only; excludes reports and unpublished work.*\n")
    footer = ("*Automatically synchronized from [ORCID](https://orcid.org/" + ORCID +
              ") and [Crossref](https://api.crossref.org/works?filter=orcid:" + ORCID +
              "). Latest source check: " + month + ". See the [academic website]"
              "(https://anuranjan-jha.github.io/#publications) for publication links and supplementary material.*")
    replacement = overview + "\n### Journal and Conference Papers\n\n| Year | Venue | Publication |\n| --- | --- | --- |\n" + "\n".join(ordered) + "\n\n" + footer + "\n" + peer_review_section(feed)
    return before + START + replacement + END + after


def self_test():
    example = START + "\n| 2024 | IEEE ANTS | [Curated title](https://doi.org/10.1109/ANTS63515.2024.10898371)<br>**Anuranjan Jha** |\n" + END
    fixture = {"records": [{"doi": "10.1234/EXAMPLE", "title": "Synthetic | test", "year": 2026,
                            "type": "journal-article", "venue": "Example journal", "authors": ["Anuranjan Jha"],
                            "verified_by": "ORCID + Crossref"}]}
    result = update_readme(example, fixture, "December 2026")
    assert sum("10.1234/example" in line for line in result.splitlines() if line.startswith("| ")) == 1 and "Curated title" in result
    assert "**1 verified publications**" in result and "1 journal papers" in result
    assert "Synthetic &#124; test" in result and result.index("2026 |") < result.index("2024 |")
    assert update_readme(result, fixture, "December 2026") == result
    assert update_readme(result, {"records": []}, "December 2026") == result
    review_feed = dict(fixture, peer_reviews={"count": 5, "checked_at": "2026-12-27T09:00:00+00:00", "review_text": "DO NOT DISPLAY"})
    review_result = update_readme(example, review_feed, "December 2026")
    assert "**5 public ORCID peer-review credits**" in review_result and "DO NOT DISPLAY" not in review_result
    assert update_readme(review_result, review_feed, "December 2026") == review_result
    smaller = dict(fixture, peer_reviews={"count": 1, "checked_at": "2026-12-27T09:00:00+00:00"})
    assert "**4 verified peer reviews**" in update_readme(example, smaller, "December 2026")
    invalid = dict(fixture, peer_reviews={"count": True, "checked_at": "secret"})
    assert "temporarily unavailable" in update_readme(example, invalid, "December 2026")
    print("Self-tests passed: preservation, ordering, new DOI insertion, escaping and deduplication.")


def main():
    self_test()
    feed, month = fetch_feed()
    if feed is None:
        return
    path = Path("README.md")
    original = path.read_text(encoding="utf-8")
    updated = update_readme(original, feed, month)
    if original != updated:
        path.write_text(updated, encoding="utf-8")
        print("Updated publication section from verified academic feed.")
    else:
        print("Profile publication section already synchronized.")


if __name__ == "__main__":
    main()

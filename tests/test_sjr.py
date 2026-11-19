import csv

import pytest
import responses

from commatlas.cli import main
from commatlas.journals import Journal, check_journals, load_journals, write_journals
from commatlas.sjr import (
    SjrFileError,
    SjrJournal,
    SjrMatch,
    communication_quartile,
    match_sjr,
    merge_sjr,
    parse_issns,
    read_sjr_csv,
)
from conftest import FAKE_KEY, HEADERS_OK

FREE = dict(HEADERS_OK, **{"X-RateLimit-Credits-Used": "0"})
SOURCES = "https://api.openalex.org/sources/issn:"
#: The columns of the 2025 export, "Publisher" twice included.
HEADER = (
    "Rank;Sourceid;Title;Type;Issn;Publisher;Open Access;Open Access Diamond;SJR;SJR Quartile;"
    "H index;Total Docs. (2025);Total Docs. (3years);Total Refs.;Total Citations (3years);"
    "Citable Docs. (3years);Citations / Doc. (2years);Ref. / Doc.;%Female;Overton;Country;"
    "Region;Publisher;Coverage;Categories;Areas"
)


def line(rank, title, kind, issn, quartile, categories, publisher="Pub", country="Spain"):
    return (
        f'{rank};{rank};"{title}";{kind};"{issn}";"{publisher}";No;No;1,234;{quartile};10;20;60;'
        f'900;100;55;1,5;40,2;33,3;0;{country};Western Europe;"{publisher}";'
        f'"2000-2026";"{categories}";"Social Sciences"'
    )


def sjr_csv(tmp_path, rows, name="sjr_communication_2025.csv", header=HEADER):
    assert all(len(next(csv.reader([r], delimiter=";"))) == 26 for r in rows)  # as in the export
    path = tmp_path / name
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return path


ROWS = [
    line(
        1,
        "Journal of Communication",
        "journal",
        "14602466, 00219916",
        "Q1",
        "Communication (Q1); Linguistics and Language (Q1)",
        "Oxford University Press",
        "United Kingdom",
    ),
    line(
        2,
        "New Media and Society",
        "journal",
        "14617315, 14614448",
        "Q2",
        "Computer Networks and Communications (Q1); Communication (Q2)",
        "SAGE",
    ),
    line(3, "Bad ISSN Review", "journal", "00219917", "Q4", "Communication (Q4)"),
    line(4, "A Book Series", "book series", "15203653", "Q4", "Communication (Q4)"),
    line(
        5,
        "Comunicar (discontinued)",
        "journal",
        "11343478, 19883293",
        "-",
        "Communication; Education (Q1)",
    ),
]


def test_communication_quartile_and_issns():
    assert communication_quartile("Communication (Q2)") == "Q2"
    assert (
        communication_quartile("Computer Networks and Communications (Q1); Communication (Q3)")
        == "Q3"
    )
    assert communication_quartile("Linguistics (Q1)") == ""
    assert communication_quartile("Communication") == ""
    assert parse_issns("14602466, 00219916") == (("1460-2466", "0021-9916"), ())
    assert parse_issns("-") == ((), ())
    assert parse_issns("00219917") == ((), ("0021-9917",))


def test_read_sjr_csv(tmp_path):
    edition, journals, types = read_sjr_csv(sjr_csv(tmp_path, ROWS))
    assert edition == "2025"
    assert types == {"journal": 4, "book series": 1}
    assert [j.rank for j in journals] == [1, 2, 3, 5]
    joc, nms, bad, comunicar = journals
    assert joc.title == "Journal of Communication" and joc.issns == ("1460-2466", "0021-9916")
    assert (joc.quartile, joc.quartile_column, joc.publisher) == (
        "Q1",
        "Q1",
        "Oxford University Press",
    )
    assert (joc.country, joc.coverage, joc.discontinued) == ("United Kingdom", "2000-2026", False)
    assert nms.quartile == "Q2"  # the Communication quartile, not the best one
    assert (bad.issns, bad.invalid_issns) == ((), ("0021-9917",))
    assert (comunicar.title, comunicar.discontinued) == ("Comunicar", True)
    assert joc.areas == "Social Sciences"
    assert (comunicar.quartile, comunicar.quartile_column) == ("", "")


def test_a_bom_and_an_older_header_are_read(tmp_path):
    header = HEADER.replace("SJR Quartile", "SJR Best Quartile")
    path = sjr_csv(tmp_path, ROWS[:1], header="﻿" + header)
    _, journals, _ = read_sjr_csv(path)
    assert journals[0].rank == 1 and journals[0].quartile_column == "Q1"


def test_the_file_name_and_the_columns_must_agree(tmp_path):
    with pytest.raises(SjrFileError, match="the file name says 2024"):
        read_sjr_csv(sjr_csv(tmp_path, ROWS, name="sjr_communication_2024.csv"))
    with pytest.raises(SjrFileError, match="missing columns"):
        read_sjr_csv(sjr_csv(tmp_path, ROWS, header="Rank;Title"))
    with pytest.raises(SjrFileError, match="Total Docs"):
        read_sjr_csv(sjr_csv(tmp_path, ROWS, header=HEADER.replace(" (2025)", "")))
    with pytest.raises(SjrFileError, match="no journals"):
        read_sjr_csv(sjr_csv(tmp_path, [ROWS[3]]))
    empty = tmp_path / "sjr_communication_2025_empty.csv"
    empty.write_text("")
    with pytest.raises(SjrFileError, match="empty"):
        read_sjr_csv(empty)


def source(sid, name, issn_l, issns):
    return {
        "id": f"https://openalex.org/{sid}",
        "display_name": name,
        "issn_l": issn_l,
        "issn": issns,
    }


def mock_issn(mocked, issn, record):
    if record is None:
        mocked.add(responses.GET, SOURCES + issn, status=404, json={"error": "not found"})
    else:
        mocked.add(responses.GET, SOURCES + issn, json=record, headers=FREE)


def sjr(rank, title, issns, quartile="Q1", discontinued=False):
    return SjrJournal(
        rank,
        str(rank),
        title,
        "journal",
        tuple(issns),
        (),
        quartile,
        quartile,
        "Pub",
        "US",
        "2000-2025",
        f"Communication ({quartile})",
        discontinued,
    )


def test_a_quartile_column_that_disagrees_is_flagged(tmp_path, mocked, make_client):
    rows = [line(1, "Odd Journal", "journal", "00219916", "Q3", "Communication (Q1)")]
    _, journals, _ = read_sjr_csv(sjr_csv(tmp_path, rows))
    mock_issn(mocked, "0021-9916", None)
    (m,) = match_sjr(make_client(), journals)
    assert "SJR's quartile column says Q3, its categories Q1" in m.problems


def test_match_states(mocked, make_client):
    joc = source("S1", "Journal of Communication", "0021-9916", ["0021-9916", "1460-2466"])
    nms = source("S2", "New Media & Society", "1461-4448", ["1461-4448"])
    mock_issn(mocked, "1460-2466", joc)
    mock_issn(mocked, "0021-9916", joc)
    mock_issn(mocked, "1461-4448", nms)
    mock_issn(mocked, "1461-7315", None)
    mock_issn(mocked, "0093-6502", source("S3", "Communication Research", "0093-6502", []))
    mock_issn(mocked, "1552-3810", source("S4", "Communication Research Online", "1552-3810", []))
    mock_issn(mocked, "1050-3293", source("S5", "Communication Theory", "1468-2885", ["1050-3293"]))
    mock_issn(mocked, "1468-2885", source("S6", "Another Source", "1468-2885", ["1468-2885"]))
    mock_issn(mocked, "1041-0236", None)
    mock_issn(mocked, "1134-3478", source("S7", "Revista Comunicar Educación", "1134-3478", []))
    mock_issn(mocked, "1940-1612", source("S8", "Press/Politics", "1040-1620", ["1940-1612"]))
    journals = [
        sjr(1, "Journal of Communication", ["1460-2466", "0021-9916"]),
        sjr(2, "New Media and Society", ["1461-7315", "1461-4448"]),
        sjr(3, "Communication Research", ["0093-6502", "1552-3810"]),
        sjr(4, "Communication Theory", ["1050-3293"]),
        sjr(5, "Health Communication", ["1041-0236"]),
        sjr(6, "Comunicar", ["1134-3478"], discontinued=True),
        sjr(7, "International Journal of Press/Politics", ["1940-1612"]),
        sjr(8, "No ISSN Quarterly", []),
        sjr(9, "Journal of Communication (again)", ["0021-9916"]),
    ]
    joc_m, nms_m, cr, ct, hc, com, pp, none, again = match_sjr(make_client(), journals)
    assert (joc_m.status, joc_m.source_id, joc_m.issn_l) == ("matched", "S1", "0021-9916")
    assert joc_m.issns == ("0021-9916", "1460-2466") and joc_m.similarity == 1.0
    assert nms_m.status == "matched" and nms_m.issns == ("1461-4448",)
    assert "ISSN 1461-7315 has no OpenAlex source" in nms_m.problems
    assert cr.status == "ambiguous" and "different OpenAlex sources: S3" in cr.problems[0]
    assert ct.status == "ambiguous" and ct.problems == ["the ISSN-L 1468-2885 leads to S6, not S5"]
    assert hc.status == "unmatched" and hc.problems == ["no OpenAlex source for ISSN 1041-0236"]
    assert com.status == "matched" and com.problems[0].startswith("SJR marks it discontinued")
    assert com.problems[1].startswith("name differs")
    assert pp.status == "matched" and pp.issn_l == "1940-1612"
    assert "OpenAlex's ISSN-L 1040-1620 fails the check digit; left out" in pp.problems
    assert none.status == "unmatched" and none.problems == ["no valid ISSN in SJR"]
    assert again.source_id == "S1"
    # every ISSN is looked up once (0021-9916 serves two journals), each logged as free
    urls = [c.request.url for c in mocked.calls]
    assert len(urls) == len(set(urls)) == 11
    rows = make_client().usage.rows()
    assert {r["purpose"] for r in rows} == {"sjr: source by issn"}


def journal(name, sid, issns, origin, include="yes", reason="r", **kw):
    kw.setdefault("tag_scope", "yes" if include == "yes" else "")
    return Journal(
        name,
        issns[0] if issns else "",
        tuple(issns),
        sid,
        "",
        "",
        include,
        reason,
        origin=origin,
        **kw,
    )


def matched(rank, title, sid, issns, similarity=1.0, quartile="Q1"):
    return SjrMatch(
        sjr(rank, title, issns, quartile), "matched", sid, title, issns[0], tuple(issns), similarity
    )


def test_merge_applies_the_sjr_rule_and_retires_other_proposals():
    listed = [
        journal("JoC", "S1", ["0021-9916"], "seed", reason="ICA journal"),
        journal("Division", "S7", ["1520-5436"], "aejmc_division"),
        journal("No ISSN Division", "", [], "aejmc_division", include="no"),
        journal("NMS", "S2", ["1461-4448"], "topic_share", "pending", "OpenAlex proposal (strong)"),
        journal("Trade Title", "S9", [], "topic_share", "pending", "OpenAlex proposal (majority)"),
    ]
    matches = [
        matched(1, "Journal of Communication", "S1", ["0021-9916"]),
        matched(2, "New Media and Society", "S2", ["1461-4448"], quartile="Q2"),
        matched(3, "Public Opinion Quarterly", "S10", ["0033-362X", "1537-5331"], 0.6),
        SjrMatch(sjr(4, "Ambiguous Journal", ["0093-6502"]), "ambiguous", problems=["two sources"]),
        SjrMatch(sjr(5, "Not In OpenAlex", ["1041-0236"]), "unmatched", problems=["no source"]),
        matched(6, "JoC duplicate entry", "S1", ["0021-9916"]),
        matched(7, "Clash Journal", "S11", ["1520-5436", "1532-7825"]),
    ]
    rows, stats = merge_sjr(listed, matches, edition="2025", size=7, checked_on="2026-11-11")
    assert check_journals(rows) == []
    by = {r.name: r for r in rows}
    joc = by["JoC"]
    assert (joc.origin, joc.include, joc.sjr_edition, joc.sjr_quartile, joc.sjr_rank) == (
        "seed",
        "yes",
        "2025",
        "Q1",
        "1",
    )
    assert joc.reason.startswith("ICA journal; also in SJR 2025 Communication category: Q1, rank 1")
    assert "also lists 'JoC duplicate entry' (rank 6)" in joc.reason
    nms = by["NMS"]
    assert (nms.origin, nms.include, nms.sjr_quartile) == ("sjr", "yes", "Q2")
    assert nms.reason.endswith(
        "also a topic-share proposal (2026-11-11): OpenAlex proposal (strong)"
    )
    poq = by["Public Opinion Quarterly"]
    assert (poq.origin, poq.include, poq.issn_l, poq.openalex_source_id) == (
        "sjr",
        "yes",
        "0033-362X",
        "S10",
    )
    assert "OpenAlex calls it 'Public Opinion Quarterly' (similarity 0.60)" in poq.reason
    assert by["Ambiguous Journal"].include == "pending" and by["Not In OpenAlex"].include == "no"
    clash = by["Clash Journal"]
    assert clash.include == "pending" and clash.issns == ("1532-7825",)
    assert "ISSN 1520-5436 is already listed on 'Division' (S7), but leads to S11" in clash.reason
    trade = by["Trade Title"]
    assert trade.include == "no" and trade.reason.startswith(
        "replaced by the SJR rule (not in the SJR 2025 Communication category); "
        "topic-share evidence (2026-11-11): "
        "OpenAlex proposal (majority)"
    )
    assert [r.name for r in rows] == [
        "JoC",
        "Division",
        "No ISSN Division",
        "NMS",
        "Public Opinion Quarterly",
        "Ambiguous Journal",
        "Not In OpenAlex",
        "Clash Journal",
        "Trade Title",
    ]
    assert stats["sjr new, yes"] == 1 and stats["topic_share retired -> no"] == 1
    assert stats["sjr duplicate merged into one row"] == 1
    again, stats2 = merge_sjr(rows, matches, edition="2025", size=7, checked_on="2026-11-12")
    assert again == rows  # idempotent
    assert stats2["already merged"] == 6


def test_a_proposal_without_an_issn_l_takes_the_matched_one():
    # S1 left out OpenAlex's invalid ISSN-L for Press/Politics, so the row had none
    row = journal("Press/Politics", "S8", ["1940-1612", "1940-1620"], "topic_share", "pending")
    row = row.updated(issn_l="")
    m = matched(1, "International Journal of Press/Politics", "S8", ["1940-1612", "1940-1620"])
    rows, _ = merge_sjr([row], [m], edition="2025", size=1, checked_on="2026-11-11")
    assert check_journals(rows) == []
    assert (rows[0].include, rows[0].issn_l, rows[0].issns) == (
        "yes",
        "1940-1612",
        ("1940-1612", "1940-1620"),
    )


def test_a_discontinued_journal_is_noted_in_its_reason():
    m = matched(9, "Gone Journal", "S20", ["1041-0236"])
    m.sjr = sjr(9, "Gone Journal", ["1041-0236"], quartile="", discontinued=True)
    rows, _ = merge_sjr([], [m], edition="2025", size=9, checked_on="2026-11-11")
    assert rows[0].reason.startswith(
        "SJR 2025 Communication category: no quartile, rank 9 of 9 (marked discontinued)"
    )


def test_cli_journals_sjr(tmp_path, mocked, monkeypatch, capsys):
    monkeypatch.setenv("OPENALEX_API_KEY", FAKE_KEY)
    data = tmp_path / "data"
    write_journals(
        data / "journals.csv",
        [
            journal("Journal of Communication", "S1", ["0021-9916", "1460-2466"], "seed"),
            journal("Old Proposal", "S9", ["1940-1612"], "topic_share", "pending", "proposal"),
        ],
    )
    joc = source("S1", "Journal of Communication", "0021-9916", ["0021-9916", "1460-2466"])
    mock_issn(mocked, "1460-2466", joc)
    mock_issn(mocked, "0021-9916", joc)
    mock_issn(mocked, "1461-7315", None)
    mock_issn(mocked, "1461-4448", source("S2", "New Media & Society", "1461-4448", ["1461-4448"]))
    mock_issn(mocked, "1134-3478", source("S7", "Comunicar", "1134-3478", ["1134-3478"]))
    mock_issn(mocked, "1988-3293", source("S7", "Comunicar", "1134-3478", ["1134-3478"]))
    path = sjr_csv(tmp_path, ROWS)
    report = tmp_path / "sjr_match.csv"
    args = ["--data-dir", str(data), "journals", "sjr", "--csv", str(path), "--report", str(report)]
    assert main([*args, "--write"]) == 0
    out = capsys.readouterr().out
    assert "SJR 2025, 4 journals (rows by type: {'journal': 4, 'book series': 1})" in out
    assert "matching: {'matched': 3, 'unmatched': 1}" in out
    rows = load_journals(data / "journals.csv")
    comunicar = next(r for r in rows if r.name == "Comunicar")
    assert comunicar.sjr_quartile == "" and "(marked discontinued)" in comunicar.reason
    assert {r.name: r.include for r in rows} == {
        "Journal of Communication": "yes",
        "New Media and Society": "yes",
        "Bad ISSN Review": "no",
        "Comunicar": "yes",
        "Old Proposal": "no",
    }
    report_rows = list(csv.DictReader(report.open()))
    assert [r["status"] for r in report_rows] == ["matched", "matched", "unmatched", "matched"]
    assert report_rows[3]["discontinued"] == "True"
    before = (data / "journals.csv").read_text()
    assert main([*args, "--write"]) == 0  # a second run (the same free lookups) changes nothing
    assert (data / "journals.csv").read_text() == before
    assert len(mocked.calls) == 12
    cache = tmp_path / "cache.json"
    assert main([*args, "--cache", str(cache)]) == 0 and len(mocked.calls) == 18
    assert main([*args, "--cache", str(cache)]) == 0 and len(mocked.calls) == 18  # all cached
    assert "lookup cache: 6 ISSNs" in capsys.readouterr().out


def test_cli_journals_sjr_rejects_a_bad_file(tmp_path, capsys):
    path = sjr_csv(tmp_path, ROWS, name="sjr_communication_2024.csv")
    assert main(["--data-dir", str(tmp_path), "journals", "sjr", "--csv", str(path)]) == 2
    assert "the file name says 2024" in capsys.readouterr().err


# -- title searches for unmatched journals (P15 D4) ------------------------------------------

SEARCH = "https://api.openalex.org/sources"


def unmatched(name, issns, publisher):
    return Journal(
        name,
        "",
        tuple(issns),
        "",
        publisher,
        "",
        "no",
        "SJR 2025 Communication category: Q4, rank 9 of 9; unmatched in OpenAlex (free lookups, "
        "2026-11-11): no OpenAlex source for ISSN " + ", ".join(issns),
        origin="sjr",
        sjr_edition="2025",
        sjr_quartile="Q4",
        sjr_rank=str(len(name)),
    )


def test_publishers_agree():
    from commatlas.sjr import publishers_agree

    assert publishers_agree("Taylor and Francis Ltd.", "Taylor & Francis")
    assert publishers_agree("Universidad de Navarra", "Universidad de Navarra, Servicio de Pub")
    assert not publishers_agree("SAGE", "Elsevier BV")
    assert not publishers_agree("SAGE", "")


def test_search_includes_only_confident_matches(mocked, make_client):
    from commatlas.sjr import apply_search, search_unmatched

    good = unmatched("Literary Journalism Review", ["1944-897X"], "International Association")
    near = unmatched("Visual Ethnography Notes", ["2499-9288"], "Edizioni X")
    seed = journal("Seed", "S1", ["0021-9916"], "seed")
    hit = {
        "id": "https://openalex.org/S77",
        "display_name": "Literary Journalism Review",
        "issn_l": "1944-897X",
        "issn": ["1944-897X", "1944-8988"],
        "host_organization_name": "International Association",
    }
    other_issn = {
        "id": "https://openalex.org/S88",
        "display_name": "Visual Ethnography Notes",
        "issn_l": "2281-1605",
        "issn": ["2281-1605"],
        "host_organization_name": "Edizioni X",
    }
    search_headers = dict(HEADERS_OK, **{"X-RateLimit-Credits-Used": "10"})
    mocked.add(responses.GET, SEARCH, json={"results": [hit]}, headers=search_headers)
    mocked.add(responses.GET, SEARCH, json={"results": [other_issn]}, headers=search_headers)
    client = make_client()
    results = search_unmatched(client, [seed, good, near])
    assert [r.confident for r in results] == [True, False]
    assert results[1].shared_issns == () and results[1].name_similarity == 1.0
    assert "search=Literary+Journalism+Review" in mocked.calls[0].request.url
    assert sum(int(r["credits_used"]) for r in client.usage.rows()) == 20
    merged, added = apply_search([seed, good, near], results, checked_on="2026-11-11")
    assert added == 1 and check_journals(merged) == []
    rec = merged[1]
    assert (rec.include, rec.tag_scope, rec.openalex_source_id, rec.issn_l) == (
        "yes",
        "yes",
        "S77",
        "1944-897X",
    )
    assert rec.issns == ("1944-897X", "1944-8988")
    assert "recovered by an OpenAlex title search (2026-11-11)" in rec.reason
    assert "unmatched in OpenAlex" not in rec.reason
    assert merged[2] == near and merged[0] == seed


def test_cli_search_unmatched_writes_a_report(tmp_path, mocked, monkeypatch, capsys):
    monkeypatch.setenv("OPENALEX_API_KEY", FAKE_KEY)
    data = tmp_path / "data"
    write_journals(
        data / "journals.csv",
        [unmatched("Kodikas Code", ["0171-0834"], "Narr")],
    )
    mocked.add(responses.GET, SEARCH, json={"results": []}, headers=HEADERS_OK)
    report = tmp_path / "search.csv"
    report.write_text("name,decision,note\nKodikas Code,no,typed by hand\n", encoding="utf-8")
    args = ["--data-dir", str(data), "journals", "search-unmatched", "--report", str(report)]
    assert main([*args, "--write"]) == 0
    out = capsys.readouterr().out
    assert "1 unmatched SJR journals" in out and "0 confident matches of 1" in out
    (row,) = list(csv.DictReader(report.open()))
    assert row["candidates"] == "0"
    assert (row["decision"], row["note"]) == ("no", "typed by hand")  # kept on rewrite
    assert load_journals(data / "journals.csv")[0].include == "no"


WORKS = "https://api.openalex.org/works"


def test_doi_prefixes_hosts_and_coverage():
    from commatlas.sjr import coverage_ranges, doi_prefix, url_host

    assert doi_prefix("https://doi.org/10.1406/12345") == "10.1406"
    assert doi_prefix("10.12835/ve2016.1-0059") == "10.12835"
    assert doi_prefix(None) == "" and doi_prefix("https://doi.org/") == ""
    assert url_host("https://www.rivisteweb.it/doi/10.1406/1") == "rivisteweb.it"
    assert url_host(None) == ""
    assert coverage_ranges("1996-2001, 2003-2025") == [(1996, 2001), (2003, 2025)]
    assert coverage_ranges("2024") == [(2024, 2024)] and coverage_ranges("") == []


def source_works_page(n, start, prefix, host, year, next_cursor):
    works = [
        {
            "id": f"https://openalex.org/W{start + k}",
            "doi": f"https://doi.org/{prefix}/{start + k}" if prefix else None,
            "publication_year": year,
            "primary_location": {"landing_page_url": f"https://{host}/a/{start + k}"},
        }
        for k in range(n)
    ]
    return {"meta": {"count": 0, "next_cursor": next_cursor}, "results": works}


def test_the_identity_gate(mocked, make_client):
    from commatlas.sjr import apply_identity, check_identity

    good = unmatched("Rivista di Prova", ["1972-5094"], "Societa Editrice Il Mulino")
    bare = unmatched("Visual Notes", ["2499-9288"], "Altrimedia Edizioni")
    mocked.add(
        responses.GET,
        "https://api.openalex.org/sources/S77",
        json={
            "id": "https://openalex.org/S77",
            "display_name": "Rivista di prova",
            "host_organization_name": "Il Mulino",
            "works_count": 10,
        },
        headers=FREE,
    )
    # 9 of 10 works on one prefix (90%), one without a DOI; two pages
    mocked.add(
        responses.GET,
        WORKS,
        headers=HEADERS_OK,
        json=source_works_page(6, 0, "10.1406", "www.rivisteweb.it", 2018, "c2"),
    )
    mocked.add(
        responses.GET,
        WORKS,
        headers=HEADERS_OK,
        json=source_works_page(3, 6, "10.1406", "rivisteweb.it", 2010, "c3"),
    )
    mocked.add(
        responses.GET,
        WORKS,
        headers=HEADERS_OK,
        json=source_works_page(1, 9, "", "repo.example.org", 2010, "c4"),
    )
    mocked.add(
        responses.GET, WORKS, headers=HEADERS_OK, json=source_works_page(0, 0, "", "", 0, None)
    )
    mocked.add(
        responses.GET,
        "https://api.openalex.org/sources/S88",
        json={
            "id": "https://openalex.org/S88",
            "display_name": "Visual Notes",
            "host_organization_name": None,
            "works_count": 2,
        },
        headers=FREE,
    )
    mocked.add(
        responses.GET,
        WORKS,
        headers=HEADERS_OK,
        json=source_works_page(2, 20, "10.12835", "visualethnography.it", 2015, None),
    )
    client = make_client()
    a = check_identity(client, good, "S77", coverage="2016-2025", checked_on="2026-11-11")
    b = check_identity(client, bare, "S88", coverage="2012-2025", checked_on="2026-11-11")
    listed = [c.request.url for c in mocked.calls if c.request.url.startswith(WORKS)]
    assert all("select=id%2Cdoi%2Cpublication_year%2Cprimary_location" in u for u in listed)
    assert "primary_location.source.id:S77" in listed[0] and "cursor=c2" in listed[1]
    assert sum(int(r["credits_used"]) for r in client.usage.rows()) == 5  # list pages only
    assert a.top_prefix() == ("10.1406", 0.9) and a.in_coverage() == 6
    assert (a.prefix_ok, a.years_ok, a.publisher_ok, a.passes) == (True, True, True, True)
    row = a.report_row()
    assert row["doi_prefixes"] == "10.1406 90.0%; none 10.0%"
    assert row["landing_hosts"] == "rivisteweb.it 90.0%; repo.example.org 10.0%"
    assert (row["years"], row["works_listed"], row["works_with_doi"]) == ("2010-2018", 10, 9)
    assert not {"title", "display_name", "abstract_inverted_index"} & set(a.works[0])
    assert (b.prefix_ok, b.years_ok, b.publisher_ok, b.passes) == (True, True, False, False)
    assert b.failures() == ["publisher: OpenAlex has none, SJR has Altrimedia Edizioni"]
    merged, added = apply_identity([good, bare], [a, b])
    assert added == 1 and check_journals(merged) == [] and merged[1] == bare
    rec = merged[0]
    assert (rec.include, rec.tag_scope, rec.openalex_source_id, rec.harvest_by, rec.issn_l) == (
        "yes",
        "yes",
        "S77",
        "source_id",
        "",
    )
    assert rec.key == "S77" and rec.issns == ("1972-5094",)
    assert "harvested by OpenAlex source id (identity check, 2026-11-11)" in rec.reason
    assert "90% of its 10 works share the DOI prefix 10.1406" in rec.reason
    assert apply_identity(merged, [a, b]) == (merged, 0)  # idempotent


def test_a_gate_that_fails_on_prefix_and_years():
    from commatlas.sjr import SourceIdentity

    j = unmatched("Mixed Review", ["1972-5094"], "Il Mulino")
    works = source_works_page(3, 0, "10.1406", "a.org", 1999, None)["results"]
    works += source_works_page(2, 3, "10.9999", "b.org", 1998, None)["results"]
    i = SourceIdentity(
        j, {"id": "S1", "host_organization_name": "Il Mulino"}, works, "2016-2025", "2026-11-11"
    )
    assert i.top_prefix() == ("10.1406", 0.6) and not i.prefix_ok and not i.years_ok
    assert i.failures() == [
        "DOI prefix: the top prefix 10.1406 covers 60% of the works, under 80%",
        "years: no work in SJR's coverage (2016-2025)",
    ]
    empty = SourceIdentity(j, {"id": "S1"}, [], "", "2026-11-11")
    assert empty.top_prefix() == ("", 0.0) and not empty.passes


def test_identity_targets_read_the_maintainers_decisions():
    from commatlas.sjr import identity_targets

    a = unmatched("Rivista A", ["1972-5094"], "Il Mulino")
    b = unmatched("Rivista B", ["2279-7777", "1826-8889"], "Il Mulino")
    rows = [
        {"name": "Rivista A", "sjr_issns": "1972-5094", "best_source_id": "S1", "decision": "Yes"},
        {
            "name": "Rivista B",
            "sjr_issns": "2279-7777;1826-8889",
            "best_source_id": "S2",
            "decision": "no",
        },
        {"name": "Other", "sjr_issns": "0000-0000", "best_source_id": "", "decision": ""},
    ]
    assert identity_targets([a, b], rows) == ([(a, "S1")], [])
    bad = [
        {"name": "Rivista A", "sjr_issns": "1972-5094", "best_source_id": "", "decision": "yes"},
        {"name": "Nope", "sjr_issns": "1111-1111", "best_source_id": "S3", "decision": "yes"},
        {"name": "Rivista B", "sjr_issns": "2279-7777;1826-8889", "decision": "maybe"},
    ]
    assert identity_targets([a, b], bad) == (
        [],
        [
            "Rivista A: decision yes, but the search found no candidate",
            "Nope: no row in the journal list with these ISSNs",
            "Rivista B: unknown decision 'maybe'; use yes, no or leave blank",
        ],
    )


def test_cli_journals_identify(tmp_path, mocked, monkeypatch, capsys):
    monkeypatch.setenv("OPENALEX_API_KEY", FAKE_KEY)
    data = tmp_path / "data"
    good = unmatched("Rivista di Prova", ["1972-5094"], "Il Mulino")
    write_journals(data / "journals.csv", [good])
    rank = good.sjr_rank
    (data / "external").mkdir()
    sjr_csv(
        data / "external",
        [line(rank, good.name, "journal", "19725094", "Q4", "Communication (Q4)", "Il Mulino")],
    )
    results = tmp_path / "results"
    results.mkdir()
    search = results / "title_search_unmatched.csv"
    search.write_text(
        "name,sjr_issns,best_source_id,decision,note\n"
        f"{good.name},1972-5094,S77,yes,P18: yes if the identity check passes\n",
        encoding="utf-8",
    )
    mocked.add(
        responses.GET,
        "https://api.openalex.org/sources/S77",
        json={
            "id": "https://openalex.org/S77",
            "display_name": "Rivista di prova",
            "host_organization_name": "Il Mulino",
            "works_count": 2,
        },
        headers=FREE,
    )
    mocked.add(
        responses.GET,
        WORKS,
        headers=HEADERS_OK,
        json=source_works_page(2, 0, "10.1406", "rivisteweb.it", 2018, None),
    )
    report = results / "source_identity.csv"
    args = ["--data-dir", str(data), "journals", "identify", "--report", str(report)]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "PASSES Rivista di Prova = S77" in out and "1 of 1 pass" in out
    assert load_journals(data / "journals.csv")[0].include == "no"  # a dry run
    (row,) = list(csv.DictReader(report.open()))
    assert (row["passes"], row["sjr_coverage"], row["top_doi_prefix"]) == (
        "True",
        "2000-2026",
        "10.1406",
    )
    mocked.add(
        responses.GET,
        WORKS,
        headers=HEADERS_OK,
        json=source_works_page(2, 0, "10.1406", "rivisteweb.it", 2018, None),
    )
    assert main([*args, "--write"]) == 0
    (rec,) = load_journals(data / "journals.csv")
    assert (rec.include, rec.harvest_by, rec.openalex_source_id) == ("yes", "source_id", "S77")
    search.write_text("name,sjr_issns,best_source_id,decision\nX,1,S1,perhaps\n", encoding="utf-8")
    assert main(args) == 2
    assert "unknown decision 'perhaps'" in capsys.readouterr().err


# -- the maintainer's decision on sources that fail the gate -----------------------------------


def identity_row(sid, name, **kw):
    row = {
        "name": name,
        "source_id": sid,
        "source_name": name.lower(),
        "openalex_publisher": "",
        "works_listed": "10",
        "works_in_sjr_coverage": "4",
        "top_doi_prefix": "10.3270",
        "top_doi_prefix_share": "0.78",
        "landing_hosts": "rivisteweb.it 71.1%; francoangeli.it 18.4%",
        "prefix_ok": "False",
        "years_ok": "True",
        "publisher_ok": "False",
        "passes": "False",
        "checked_on": "2026-11-11",
    }
    return {**row, **kw}


def decision_fixture():
    a = unmatched("Rivista A", ["1972-5094"], "Il Mulino")
    b = unmatched("Rivista B", ["2279-7777"], "Altrimedia")
    old = journal("Rivista a", "S1", [], "topic_share", include="no")
    old = old.updated(
        reason="replaced by the SJR rule (not in the SJR 2025 Communication category); "
        "S1 evidence: 51% of 302 topic-classified works are in the Communication subfield"
    )
    search = [
        {"name": "Rivista A", "sjr_issns": "1972-5094", "best_source_id": "S1", "decision": "yes"},
        {"name": "Rivista B", "sjr_issns": "2279-7777", "best_source_id": "S2", "decision": "yes"},
    ]
    identity = [identity_row("S1", "Rivista A"), identity_row("S2", "Rivista B")]
    return [a, b, old], search, identity


def test_include_by_decision_merges_the_s1_row_and_is_idempotent():
    from commatlas.sjr import include_by_decision

    journals, search, identity = decision_fixture()
    out, notes, problems = include_by_decision(
        journals, search, identity, ["S1", "https://openalex.org/S2"], decided_on="2026-11-11"
    )
    assert problems == [] and check_journals(out) == []
    assert [j.name for j in out] == ["Rivista A", "Rivista B"]  # the S1 row is merged away
    a, b = out
    assert (a.include, a.tag_scope, a.harvest_by, a.openalex_source_id) == (
        "yes",
        "yes",
        "source_id",
        "S1",
    )
    assert a.reason.startswith("SJR 2025 Communication category: Q4, rank 9 of 9; harvested")
    assert "maintainer's decision (2026-11-11)" in a.reason
    assert "fails the identity gate on the DOI prefix and the publisher" in a.reason
    assert "78% of its 10 works share the DOI prefix 10.3270" in a.reason
    assert "top landing-page host is rivisteweb.it (71.1%)" in a.reason
    assert "OpenAlex lists no publisher (SJR: Il Mulino)" in a.reason
    assert a.reason.endswith(
        "merged from its own row: 51% of 302 topic-classified works are in the Communication "
        "subfield"
    )
    assert "unmatched in OpenAlex" not in a.reason and "topic-share proposal" not in b.reason
    assert notes[0].endswith("its topic-share row is merged into it")
    again, notes2, problems2 = include_by_decision(
        out, search, identity, ["S1", "S2"], decided_on="2026-11-12"
    )
    assert again == out and problems2 == []
    assert notes2 == [
        "Rivista A: already included by source id S1; unchanged",
        "Rivista B: already included by source id S2; unchanged",
    ]


def test_include_by_decision_refuses_and_then_changes_nothing():
    from commatlas.sjr import include_by_decision

    journals, search, identity = decision_fixture()

    def problems(js=journals, s=search, i=identity, sids=("S1",)):
        out, notes, found = include_by_decision(js, s, i, list(sids), decided_on="2026-11-11")
        assert out == list(js) and notes == []  # nothing changes on a problem
        return found

    assert problems(sids=["S9"]) == ["S9: no title-search row names it as its candidate"]
    assert problems(s=search + search[:1]) == [
        "S1: more than one title-search row names it as its candidate"
    ]
    assert problems(s=[{**search[0], "decision": "no"}]) == [
        "S1: the title-search row of 'Rivista A' is not decision=yes"
    ]
    assert problems(s=[{**search[0], "sjr_issns": "0000-0000"}]) == [
        "S1: no row of the journal list is 'Rivista A' with these ISSNs"
    ]
    assert problems(i=identity[1:]) == [
        "S1: not in the identity table (run `journals identify` first)"
    ]
    passing = identity_row("S1", "Rivista A", prefix_ok="True", publisher_ok="True")
    assert problems(i=[passing]) == ["S1: it passes the gate; include it with `journals identify`"]
    included = [journals[0].updated(include="yes", tag_scope="yes"), *journals[1:]]
    assert problems(js=included) == ["S1: 'Rivista A' is include=yes, not an excluded row"]
    taken = [*journals[:2], journals[2].updated(origin="seed", include="yes", tag_scope="yes")]
    assert problems(js=taken) == ["S1 is already on 'Rivista a' (origin seed, include yes)"]


def test_cli_journals_include_source(tmp_path, capsys):
    data = tmp_path / "data"
    journals, search, identity = decision_fixture()
    write_journals(data / "journals.csv", journals)
    results = tmp_path / "results"
    results.mkdir()
    for name, rows in (("title_search_unmatched.csv", search), ("source_identity.csv", identity)):
        with (results / name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    before = (data / "journals.csv").read_text()
    args = ["--data-dir", str(data), "journals", "include-source", "S1", "S2"]
    assert main([*args, "--decided-on", "11/11/2026"]) == 2
    assert "takes a date" in capsys.readouterr().err
    assert main([*args, "--decided-on", "2026-11-11"]) == 0
    out = capsys.readouterr().out
    assert "Rivista A: included by source id S1" in out and "dry run" in out
    assert "2 journals ({'yes': 2})" in out and (data / "journals.csv").read_text() == before
    assert main([*args, "--decided-on", "2026-11-11", "--write"]) == 0
    assert [j.include for j in load_journals(data / "journals.csv")] == ["yes", "yes"]
    assert main([*args[:-1], "S9", "--decided-on", "2026-11-11"]) == 2
    assert "nothing was changed" in capsys.readouterr().err
    (results / "source_identity.csv").unlink()
    assert main([*args, "--decided-on", "2026-11-11"]) == 2
    assert "no identity table" in capsys.readouterr().err


def test_the_topic_share_evidence_label_is_read_in_both_wordings():
    from commatlas.sjr import TOPIC_SHARE_EVIDENCE, TOPIC_SHARE_EVIDENCE_RE

    for label in (TOPIC_SHARE_EVIDENCE, "S1 evidence: "):
        reason = f"replaced by the SJR rule; {label}51% of 302 works"
        assert TOPIC_SHARE_EVIDENCE_RE.split(reason, maxsplit=1)[-1] == "51% of 302 works"

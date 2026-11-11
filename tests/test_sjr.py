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
    assert nms.reason.endswith("also an S1 topic-share proposal: OpenAlex proposal (strong)")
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
        "replaced by the SJR rule (not in the SJR 2025 Communication category); S1 evidence: "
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
    args = ["--data-dir", str(data), "journals", "search-unmatched", "--report", str(report)]
    assert main([*args, "--write"]) == 0
    out = capsys.readouterr().out
    assert "1 unmatched SJR journals" in out and "0 confident matches of 1" in out
    (row,) = list(csv.DictReader(report.open()))
    assert row["candidates"] == "0"
    assert load_journals(data / "journals.csv")[0].include == "no"

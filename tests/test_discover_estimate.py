import re
from urllib.parse import parse_qs, urlsplit

import pytest
import responses

from commatlas.discover import (
    Candidate,
    apply_verification,
    merge_proposals,
    propose_journals,
    title_similarity,
    verify_journal,
)
from commatlas.estimate import (
    count,
    estimate_backfill,
    group_counts,
    journal_batches,
    seconds_per_page_from_log,
)
from commatlas.journals import Journal
from conftest import HEADERS_OK

FREE = dict(HEADERS_OK, **{"X-RateLimit-Credits-Used": "0"})
WORKS = re.compile(r"https://api\.openalex\.org/works\?.*")


def journal(name, issn_l, issns, sid="", include="yes"):
    return Journal(name, issn_l, tuple(issns), sid, "", "ICA", include, "seed", origin="seed")


def source(sid, name, issn_l, issns, publisher="Oxford University Press", societies=()):
    return {
        "id": f"https://openalex.org/{sid}",
        "display_name": name,
        "issn_l": issn_l,
        "issn": list(issns),
        "host_organization_name": publisher,
        "societies": [{"organization": s, "url": "x"} for s in societies],
    }


def group_page(groups, next_cursor=None):
    return {
        "meta": {"count": sum(c for _, _, c in groups), "next_cursor": next_cursor},
        "group_by": [
            {"key": f"https://openalex.org/{k}", "key_display_name": n, "count": c}
            for k, n, c in groups
        ],
    }


# -- verification ----------------------------------------------------------------------------


def test_title_similarity_ignores_case_articles_and_ampersands():
    assert (
        title_similarity("Communication, Culture & Critique", "Communication Culture and Critique")
        == 1.0
    )
    assert title_similarity("The Journal of Communication", "Journal of Communication") == 1.0
    assert title_similarity("Journal of Communication", "Communication Theory") < 0.85


def test_verify_resolves_every_issn_with_free_lookups(mocked, make_client):
    rec = source(
        "S1", "Journal of Communication", "0021-9916", ["0021-9916", "1460-2466"], societies=["ICA"]
    )
    mocked.get("https://api.openalex.org/sources/issn:0021-9916", json=rec, headers=FREE)
    mocked.get("https://api.openalex.org/sources/issn:1460-2466", json=rec, headers=FREE)
    client = make_client()
    j = journal("Journal of Communication", "", ["1460-2466", "0021-9916"])
    result = verify_journal(client, j)
    assert result.ok, result.problems
    assert (result.source_id, result.issn_l, result.societies) == ("S1", "0021-9916", ("ICA",))
    filled = apply_verification(j, result)
    assert (filled.issn_l, filled.openalex_source_id, filled.publisher) == (
        "0021-9916",
        "S1",
        "Oxford University Press",
    )
    assert client.usage.credits_on("2026-11-11") == 0


def test_verify_flags_name_mismatch_and_does_not_fill(mocked, make_client):
    rec = source("S2", "Communication Theory", "1050-3293", ["1050-3293"])
    mocked.get("https://api.openalex.org/sources/issn:1050-3293", json=rec, headers=FREE)
    j = journal("Human Communication Research", "", ["1050-3293"])
    result = verify_journal(make_client(), j)
    assert not result.ok and result.problems[0].startswith("name mismatch")
    assert apply_verification(j, result) == j


def test_verify_flags_split_sources_and_missing_issns(mocked, make_client):
    mocked.get(
        "https://api.openalex.org/sources/issn:0021-9916",
        json=source("S1", "Journal of Communication", "0021-9916", ["0021-9916"]),
        headers=FREE,
    )
    mocked.get(
        "https://api.openalex.org/sources/issn:1460-2466",
        json=source("S9", "Journal of Communication", "1460-2466", ["1460-2466"]),
        headers=FREE,
    )
    mocked.get(
        "https://api.openalex.org/sources/issn:0000-0019", status=404, json={"error": "Not found"}
    )
    j = journal(
        "Journal of Communication", "0021-9916", ["0021-9916", "1460-2466", "0000-0019"], sid="S1"
    )
    result = verify_journal(make_client(), j)
    text = " ".join(result.problems)
    assert "different sources" in text and "0000-0019 has no OpenAlex source" in text


def test_verify_checks_the_issn_l_resolves_to_the_same_source(mocked, make_client):
    mocked.get(
        "https://api.openalex.org/sources/issn:1460-2466",
        json=source("S1", "Journal of Communication", "0021-9916", ["0021-9916", "1460-2466"]),
        headers=FREE,
    )
    mocked.get(
        "https://api.openalex.org/sources/issn:0021-9916",
        json=source("S7", "Journal of Communication", "0021-9916", ["0021-9916"]),
        headers=FREE,
    )
    result = verify_journal(make_client(), journal("Journal of Communication", "", ["1460-2466"]))
    assert any("does not resolve to S1" in p for p in result.problems)


def test_verify_with_nothing_found(mocked, make_client):
    mocked.get("https://api.openalex.org/sources/issn:0021-9916", status=404, json={"error": "x"})
    result = verify_journal(make_client(), journal("X", "0021-9916", ["0021-9916"]))
    assert not result.ok and "no OpenAlex source" in result.problems[0]
    assert not verify_journal(make_client(), journal("Y", "", [])).ok


# -- group-by counts and the estimate --------------------------------------------------------


def test_group_counts_follow_the_cursor(mocked, make_client):
    mocked.add(responses.GET, WORKS, json=group_page([("S1", "A", 5)], "c2"), headers=HEADERS_OK)
    mocked.add(responses.GET, WORKS, json=group_page([("S2", "B", 3)], "c3"), headers=HEADERS_OK)
    mocked.add(responses.GET, WORKS, json=group_page([], None), headers=HEADERS_OK)
    groups = group_counts(
        make_client(), "https://api.openalex.org/works?filter=x", "type", purpose="t"
    )
    assert [(g["key"], g["count"]) for g in groups] == [
        ("https://openalex.org/S1", 5),
        ("https://openalex.org/S2", 3),
    ]
    q = parse_qs(urlsplit(mocked.calls[0].request.url).query)
    assert q["group_by"] == ["type"] and q["cursor"] == ["*"]


def test_count_reads_meta_count(mocked, make_client):
    mocked.add(
        responses.GET, WORKS, json={"meta": {"count": 42}, "results": [{}]}, headers=HEADERS_OK
    )
    assert count(make_client(), "https://api.openalex.org/works?filter=x", purpose="t") == 42
    assert parse_qs(urlsplit(mocked.calls[0].request.url).query)["per_page"] == ["1"]


def test_estimate_backfill_pages_cost_and_time(mocked, make_client):
    seeds = [
        journal("A", "0021-9916", ["0021-9916", "1460-2466"], sid="S1"),
        journal("B", "1050-3293", ["1050-3293"], sid="S2"),
        journal("C", "1077-6990", ["1077-6990"], sid="S3"),
    ]
    mocked.add(
        responses.GET,
        WORKS,
        json=group_page([("S1", "A", 250), ("S2", "B", 100), ("S99", "A (dup)", 7)]),
        headers=HEADERS_OK,
    )
    est = estimate_backfill(
        make_client(), seeds, from_date="2000-01-01", to_date="2026-11-10", seconds_per_page=0.5
    )
    pages = {j.name: (j.works, j.pages) for j in est.journals}
    assert pages == {"A": (250, 3), "B": (100, 1), "C": (0, 1)}
    # the 7 works under S99 share a listed ISSN, so the ISSN harvest collects them too
    assert (est.works, est.unmatched_works, est.pages, est.credits, est.cost_usd, est.seconds) == (
        357,
        7,
        6,
        6,
        0.0006,
        3.0,
    )
    assert est.seconds_high == 12.0
    assert est.unmatched_sources == [{"source_id": "S99", "name": "A (dup)", "works": 7}]
    assert est.gb_uncompressed == round(357 * 17_614 / 1e9, 2)
    assert est.gb_gzip == round(357 * 17_614 / 5.71 / 1e9, 2)
    url = mocked.calls[0].request.url
    assert "primary_location.source.issn:0021-9916%7C1460-2466%7C1050-3293%7C1077-6990" in url or (
        "0021-9916|1460-2466|1050-3293|1077-6990" in parse_qs(urlsplit(url).query)["filter"][0]
    )


def test_seconds_per_page_is_the_median_of_harvest_calls():
    rows = [
        {"status": "200", "purpose": "harvest 0021-9916", "elapsed_s": "1.0"},
        {"status": "200", "purpose": "harvest 0021-9916", "elapsed_s": "3.0"},
        {"status": "200", "purpose": "harvest 0021-9916", "elapsed_s": "2.0"},
        {"status": "429", "purpose": "harvest 0021-9916", "elapsed_s": "9.0"},
        {"status": "200", "purpose": "verify source", "elapsed_s": "9.0"},
    ]
    assert seconds_per_page_from_log(rows, purpose_prefix="harvest") == 2.0
    with pytest.raises(ValueError):
        seconds_per_page_from_log([], purpose_prefix="harvest")


# -- proposals -------------------------------------------------------------------------------


def test_propose_applies_the_thresholds_and_skips_known_journals(mocked, make_client):
    # 1) Communication works per source
    mocked.add(
        responses.GET,
        WORKS,
        json=group_page(
            [
                ("S1", "Seed", 900),
                ("S2", "Comm J", 300),
                ("S3", "Mixed", 150),
                ("S4", "Small", 120),
                ("S5", "Tiny", 40),
            ]
        ),
        headers=HEADERS_OK,
    )
    # 2) works with a primary topic (S5 is below the floor of 101 and is never asked about)
    mocked.add(
        responses.GET,
        WORKS,
        json=group_page(
            [
                ("S1", "Seed", 1000),
                ("S2", "Comm J", 360),
                ("S3", "Mixed", 400),
                ("S4", "Small", 150),
            ]
        ),
        headers=HEADERS_OK,
    )
    # 3) all works
    mocked.add(
        responses.GET,
        WORKS,
        json=group_page(
            [
                ("S1", "Seed", 1100),
                ("S2", "Comm J", 380),
                ("S3", "Mixed", 420),
                ("S4", "Small", 160),
            ]
        ),
        headers=HEADERS_OK,
    )
    # 4) metadata for the passing sources
    mocked.get(
        "https://api.openalex.org/sources",
        json={
            "meta": {"count": 2},
            "results": [
                {
                    **source("S1", "Seed Journal", "0021-9916", ["0021-9916"]),
                    "country_code": "US",
                    "is_in_doaj": False,
                },
                {
                    **source("S2", "Comm Journal", "1050-3293", ["1050-3293"], publisher="Pub"),
                    "country_code": "GB",
                    "is_in_doaj": True,
                },
            ],
        },
        headers=HEADERS_OK,
    )
    known = [journal("Seed Journal", "0021-9916", ["0021-9916"], sid="S1")]
    proposals, stats, pool = propose_journals(
        make_client(), known, from_date="2000-01-01", to_date="2026-11-10"
    )
    assert [c.source_id for c in pool] == ["S1", "S2", "S3", "S4"]  # S5 is below the floor
    assert round(pool[2].share, 3) == 0.375
    assert [p.source_id for p in proposals] == ["S2"]
    p = proposals[0]
    assert (p.communication_works, p.works_with_topic, p.works, round(p.share, 3)) == (
        300,
        360,
        380,
        0.833,
    )
    assert p.tier == "strong" and p.country_code == "GB" and p.is_in_doaj is True
    assert stats == {
        "sources_with_communication_works": 5,
        "communication_floor": 101,
        "sources_checked": 4,
        "sources_passing": 2,  # S1 (known) and S2; S3 share 37.5%; S4 has 160 < 200 works
        "already_listed": 1,
        "proposed": 1,
    }
    first = parse_qs(urlsplit(mocked.calls[0].request.url).query)["filter"][0]
    assert (
        "primary_topic.subfield.id:3315" in first
        and "primary_location.source.type:journal" in first
    )
    second = parse_qs(urlsplit(mocked.calls[1].request.url).query)["filter"][0]
    assert "primary_topic.domain.id:1|2|3|4" in second


def test_merge_proposals_adds_pending_rows_and_skips_shared_issns():
    seeds = [journal("Seed", "0021-9916", ["0021-9916"], sid="S1")]
    a = Candidate("S2", "Comm J", 300, 360, 380, 300 / 360, "1050-3293", ("1050-3293",), "Pub")
    dup = Candidate("S3", "Comm J (print)", 200, 250, 260, 0.8, "1050-3293", ("1050-3293",), "Pub")
    merged, skipped = merge_proposals(seeds, [a, dup], since_year=2000)
    assert [j.openalex_source_id for j in merged] == ["S1", "S2"] and skipped == [dup]
    row = merged[1]
    assert row.include == "pending" and row.association == ""
    assert row.reason.startswith(
        "OpenAlex proposal (strong): 83% of 360 topic-classified works since 2000"
    )


def test_invalid_openalex_issns_are_left_out_and_named():
    cand = Candidate(
        "S8",
        "Press/Politics",
        500,
        600,
        650,
        500 / 600,
        "1040-1620",
        ("1040-1620", "1940-1612", "1940-1620"),
        "SAGE",
    )
    row = cand.to_journal(2000)
    assert row.issn_l == "" and row.issns == ("1940-1612", "1940-1620")
    assert "invalid ISSN 1040-1620 (check digit), left out; set the ISSN-L by hand" in row.reason


def test_a_proposal_without_issns_says_it_cannot_be_harvested_by_issn():
    row = Candidate("S9", "No ISSN", 300, 320, 330, 300 / 320).to_journal(2000)
    assert row.issns == () and "cannot be harvested by ISSN" in row.reason


def test_evidence_csv_round_trip(tmp_path):
    import csv as _csv

    from commatlas.discover import candidates_from_csv

    cands = [
        Candidate(
            "S2", "Comm J", 300, 360, 380, 300 / 360, "1050-3293", ("1050-3293",), "Pub", "GB", True
        ),
        Candidate("S9", "No ISSN", 300, 320, 330, 300 / 320),
    ]
    path = tmp_path / "ev.csv"
    with path.open("w", newline="") as handle:
        writer = _csv.DictWriter(handle, fieldnames=list(cands[0].to_dict()))
        writer.writeheader()
        writer.writerows(c.to_dict() for c in cands)
    back = candidates_from_csv(path)
    assert back[0] == cands[0]
    assert back[1].issns == () and back[1].is_in_doaj is None


def test_journal_batches_never_split_a_journal():
    def j(name, n):
        return journal(name, "", [f"0000-{i:04d}" for i in range(n)])

    batches = journal_batches([j("a", 60), j("b", 50), j("c", 30), j("d", 20)])
    assert [[x.name for x in b] for b in batches] == [["a"], ["b", "c", "d"]]
    with pytest.raises(ValueError, match="more than one filter allows"):
        journal_batches([j("e", 101)])


def test_estimate_groups_by_origin_and_quartile_and_counts_a_shared_source_once(
    mocked, make_client, monkeypatch
):
    monkeypatch.setattr("commatlas.estimate.journal_batches", lambda js: [[js[0]], [js[1], js[2]]])
    rows = [
        journal("A", "0021-9916", ["0021-9916"], sid="S1").updated(origin="seed"),
        journal("B", "1050-3293", ["1050-3293"], sid="S2").updated(
            origin="sjr", sjr_edition="2025", sjr_quartile="Q1", sjr_rank="1"
        ),
        journal("C", "1077-6990", ["1077-6990"], sid="S3").updated(
            origin="sjr", sjr_edition="2025", sjr_quartile="Q1", sjr_rank="2"
        ),
    ]
    mocked.add(responses.GET, WORKS, json=group_page([("S1", "A", 150)]), headers=HEADERS_OK)
    mocked.add(
        responses.GET,
        WORKS,
        json=group_page([("S1", "A", 150), ("S2", "B", 1000), ("S3", "C", 50)]),
        headers=HEADERS_OK,
    )
    est = estimate_backfill(
        make_client(), rows, from_date="2000-01-01", to_date="2026-11-11", seconds_per_page=1.0
    )
    assert est.shared_sources == ["S1"] and est.works == 1200
    assert set(est.by_origin) == {"seed", "sjr"} and set(est.by_sjr_quartile) == {"Q1", "none"}
    sjr = est.by_origin["sjr"]
    assert (sjr.journals, sjr.works, sjr.pages, sjr.cost_usd) == (2, 1050, 11, 0.0011)
    assert (sjr.minutes_low, sjr.minutes_high) == (0.2, 0.4)
    assert est.by_sjr_quartile["none"].works == 150

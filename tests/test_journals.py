import pytest

from commatlas.journals import (
    COLUMNS,
    Journal,
    JournalListError,
    check_journals,
    find_journal,
    issn_is_valid,
    load_journals,
    normalize_issn,
    short_source_id,
    write_journals,
)


def journal(**changes):
    base = {
        "name": "Journal of Communication",
        "issn_l": "0021-9916",
        "issns": ("0021-9916", "1460-2466"),
        "openalex_source_id": "S123",
        "publisher": "Oxford University Press",
        "association": "ICA",
        "include": "yes",
        "reason": "ICA journal",
        "origin": "seed",
    }
    base.update(changes)
    if "tag_scope" not in changes:
        base["tag_scope"] = "yes" if base["include"] == "yes" else ""
    return Journal(**base)


@pytest.mark.parametrize(
    ("issn", "ok"),
    [
        ("0021-9916", True),
        ("1460-2466", True),
        ("2161-430X", True),
        ("0021-9917", False),  # wrong check digit
        ("00219916", False),  # no hyphen
        ("0021-991x", False),  # lower-case x is normalized elsewhere, not accepted here
    ],
)
def test_issn_check_digit(issn, ok):
    assert issn_is_valid(issn) is ok


def test_normalize_issn_and_source_id():
    assert normalize_issn("2161430x") == "2161-430X"
    assert normalize_issn(" 0021-9916 ") == "0021-9916"
    assert short_source_id("https://openalex.org/S4210179129") == "S4210179129"
    assert short_source_id("") == ""


def test_harvest_issns_put_the_issn_l_first():
    j = journal(issns=("1460-2466", "0021-9916"))
    assert j.harvest_issns == ("0021-9916", "1460-2466")


def test_round_trip(tmp_path):
    path = tmp_path / "journals.csv"
    write_journals(
        path,
        [
            journal(),
            journal(
                name="B",
                issn_l="",
                issns=(),
                openalex_source_id="",
                include="pending",
                reason="no ISSN",
            ),
        ],
    )
    assert path.read_text().splitlines()[0] == ",".join(COLUMNS)
    loaded = load_journals(path)
    assert loaded[0] == journal()
    assert loaded[1].include == "pending"


def test_wrong_columns_are_refused(tmp_path):
    path = tmp_path / "journals.csv"
    path.write_text("name,issn\nX,0021-9916\n")
    with pytest.raises(JournalListError, match="expected exactly"):
        load_journals(path)


def test_problems_are_listed_with_line_numbers():
    rows = [
        journal(),
        journal(name="Dup", issn_l="0021-9916", issns=("0021-9916",), openalex_source_id="S123"),
        journal(name="Bad", issn_l="0021-9917", issns=("0021-9917",), openalex_source_id="X1"),
        journal(name="Gap", issn_l="1077-6990", issns=("2161-430X",), openalex_source_id="S9"),
        journal(
            name="Maybe", issn_l="", issns=(), openalex_source_id="", include="pending", reason=""
        ),
        journal(
            name="Hmm",
            include="perhaps",
            issn_l="1522-6379",
            issns=("1522-6379",),
            openalex_source_id="S10",
        ),
        journal(name="Unresolved", issn_l="", issns=("0090-4392",), openalex_source_id=""),
    ]
    problems = check_journals(rows)
    text = "\n".join(problems)
    assert "line 3 (Dup): ISSN 0021-9916 is also on line 2" in text
    assert "line 3 (Dup): the ISSN-L 0021-9916 is also on line 2" in text
    assert "line 3 (Dup): source S123 is also on line 2" in text
    assert "line 4 (Bad): '0021-9917' is not a valid ISSN" in text
    assert "openalex_source_id 'X1' is not like S123" in text
    assert "line 5 (Gap): the ISSN-L 1077-6990 is missing from issns" in text
    assert "line 6 (Maybe): a pending journal needs a reason" in text
    assert "line 7 (Hmm): include is 'perhaps'" in text
    assert "line 8 (Unresolved): an include=yes journal needs an ISSN-L and a source id" in text


def test_strict_load_raises_and_lenient_load_returns(tmp_path):
    path = tmp_path / "journals.csv"
    write_journals(path, [journal(include="maybe")])
    with pytest.raises(JournalListError):
        load_journals(path)
    assert load_journals(path, strict=False)[0].include == "maybe"


def test_find_journal_by_any_issn():
    rows = [journal()]
    assert find_journal(rows, "14602466") == rows[0]
    assert find_journal(rows, "0000-0000") is None


def test_the_header_has_the_origin_and_sjr_columns():
    assert COLUMNS == [
        "name",
        "issn_l",
        "issns",
        "openalex_source_id",
        "publisher",
        "association",
        "origin",
        "sjr_edition",
        "sjr_quartile",
        "sjr_rank",
        "include",
        "tag_scope",
        "tag_scope_reason",
        "harvest_by",
        "reason",
    ]


def test_sjr_columns_round_trip(tmp_path):
    path = tmp_path / "journals.csv"
    row = journal(origin="sjr", sjr_edition="2025", sjr_quartile="Q1", sjr_rank="7")
    write_journals(path, [row])
    assert load_journals(path)[0] == row


def test_lower_case_quartile_and_origin_are_normalized(tmp_path):
    path = tmp_path / "journals.csv"
    write_journals(
        path, [journal(origin="SJR", sjr_edition="2025", sjr_quartile="q2", sjr_rank="3")]
    )
    loaded = load_journals(path)[0]
    assert (loaded.origin, loaded.sjr_quartile) == ("sjr", "Q2")


def test_origin_and_sjr_problems():
    rows = [
        journal(origin=""),
        journal(
            name="B",
            issn_l="1050-3293",
            issns=("1050-3293",),
            openalex_source_id="S2",
            origin="sjr",
        ),
        journal(
            name="C",
            issn_l="1077-6990",
            issns=("1077-6990",),
            openalex_source_id="S3",
            origin="sjr",
            sjr_edition="25",
            sjr_quartile="Q5",
            sjr_rank="0",
        ),
        journal(
            name="D",
            issn_l="1522-6379",
            issns=("1522-6379",),
            openalex_source_id="S4",
            origin="seed",
            sjr_quartile="Q1",
        ),
        journal(
            name="E",
            issn_l="0360-3989",
            issns=("0360-3989",),
            openalex_source_id="S5",
            origin="topic_share",
        ),
    ]
    text = "\n".join(check_journals(rows))
    assert "line 2 (Journal of Communication): origin is ''" in text
    assert "line 3 (B): an origin=sjr journal needs sjr_edition and sjr_rank" in text
    assert "line 4 (C): sjr_edition '25' is not a year" in text
    assert "line 4 (C): sjr_quartile 'Q5' is not Q1 to Q4" in text
    assert "line 4 (C): sjr_rank '0' is not a positive whole number" in text
    assert "line 5 (D): an SJR rank or quartile needs sjr_edition" in text
    assert "line 6 (E): a topic_share journal cannot be include=yes" in text


def test_a_retired_topic_share_row_is_valid_as_no():
    row = journal(origin="topic_share", include="no", reason="replaced by the SJR rule")
    assert check_journals([row]) == []


def test_tag_scope_problems():
    rows = [
        journal(tag_scope=""),
        journal(
            name="B",
            issn_l="1050-3293",
            issns=("1050-3293",),
            openalex_source_id="S2",
            tag_scope="no",
        ),
        journal(
            name="C",
            issn_l="",
            issns=(),
            openalex_source_id="",
            include="no",
            reason="not in OpenAlex",
            tag_scope="yes",
        ),
        journal(
            name="D",
            issn_l="1077-6990",
            issns=("1077-6990",),
            openalex_source_id="S3",
            tag_scope="yes",
            tag_scope_reason="why",
        ),
        journal(
            name="E",
            issn_l="1522-6379",
            issns=("1522-6379",),
            openalex_source_id="S4",
            tag_scope="maybe",
        ),
    ]
    text = "\n".join(check_journals(rows))
    assert "line 2 (Journal of Communication): tag_scope is ''" in text
    assert "line 3 (B): a tag_scope=no journal needs a tag_scope_reason" in text
    assert "line 4 (C): tag_scope is only set for include=yes journals" in text
    assert "line 5 (D): tag_scope_reason is only for tag_scope=no journals" in text
    assert "line 6 (E): tag_scope is 'maybe'" in text


def test_a_journal_out_of_the_tagging_scope_is_valid_and_round_trips(tmp_path):
    row = journal(tag_scope="no", tag_scope_reason="not communication research")
    assert check_journals([row]) == []
    path = tmp_path / "journals.csv"
    write_journals(path, [row])
    assert load_journals(path)[0] == row


def test_a_journal_harvested_by_source_id_needs_no_issn_l():
    row = journal(
        issn_l="", issns=("1972-5094",), openalex_source_id="S4306506775", harvest_by="source_id"
    )
    assert check_journals([row]) == [] and row.by_source and row.key == "S4306506775"
    assert journal().key == "0021-9916" and not journal().by_source
    text = "\n".join(
        check_journals(
            [
                journal(issn_l="", issns=(), openalex_source_id="", harvest_by="source_id"),
                journal(
                    name="B",
                    issn_l="1050-3293",
                    issns=("1050-3293",),
                    openalex_source_id="S2",
                    harvest_by="ftp",
                ),
            ]
        )
    )
    assert (
        "line 2 (Journal of Communication): a harvest_by=source_id journal needs a source id"
        in text
    )
    assert "line 3 (B): harvest_by is 'ftp'" in text

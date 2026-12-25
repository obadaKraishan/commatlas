"""The reporting study's frame, list pass, orders and eligibility, on invented works."""

import csv
import re
from collections import Counter

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from commatlas import language, reporting
from commatlas.reporting import GROUPS, PERIODS, SAMPLE, Work
from conftest import HEADERS_OK

YEARS = {"2000-2014": 2010, "2015-2019": 2017, "2020-2022": 2021, "2023-2024": 2023}


def row(n: int, **over):
    base = {
        "id": f"W{n}",
        "title": f"An invented study number {n}",
        "publication_year": 2021,
        "source_id": "S1",
        "language": "en",
        "primary_license": "cc-by",
        "record_status": "current",
        "tagged": 1,
        "empirical": "empirical",
        "primary_method": "survey",
        "method_manual_content_analysis": 0,
    }
    return {**base, **over}


def works(per_cell: int) -> list[Work]:
    out, n = [], 0
    for g in GROUPS:
        for p in PERIODS:
            for _ in range(per_cell):
                n += 1
                out.append(Work(f"W{n}", g, p, YEARS.get(p, 2025), "S1", f"Title {n}"))
    return out


def listed(ws, **over):
    base = {w.id: {"id": w.id, "has_xml": "1", "license": "cc-by", "read_utc": "x"} for w in ws}
    return {**base, **over}


def test_the_frame_keeps_only_its_rule_and_sorts_by_id(tmp_path):
    rows = [
        row(10),
        row(9, method_manual_content_analysis=1, primary_method="computational"),
        row(8, primary_method="computational", publication_year=2000),
        row(1, tagged=0),
        row(2, empirical="not_empirical"),
        row(3, primary_license="cc-by-nc"),
        row(4, primary_license=None),
        row(5, record_status="merged"),
        row(6, language="es"),
        row(7, title=None, primary_license="public-domain"),
    ]
    path = tmp_path / "works.parquet"
    pq.write_table(pa.Table.from_pylist(rows), path)
    found = reporting.frame(path)
    assert [w.id for w in found] == ["W7", "W8", "W9", "W10"]
    # The content-analysis flag comes before the main method.
    assert [w.group for w in found] == ["other", "computational", "content_analysis", "other"]
    assert found[0].title == "" and found[1].period == "2000-2014"
    table = reporting.cell_table(found)
    assert table["content_analysis"]["2020-2022"] == 1 and sum(table["other"].values()) == 2


def test_the_sample_is_1000_and_the_pilot_20():
    assert sum(map(sum, SAMPLE.values())) == 1000
    assert {g: sum(v) for g, v in SAMPLE.items()} == {
        "content_analysis": 500,
        "computational": 200,
        "other": 300,
    }
    pilots = reporting.pilot_cells()
    assert sum(pilots.values()) == 20
    assert not any(period == "2000-2014" for _, period in pilots)
    assert [pilots[("content_analysis", p)] for p in reporting.PILOT_PERIODS] == [3, 3, 2, 2]


def test_the_list_pass_asks_100_ids_a_call_masks_them_and_resumes(mocked, make_client, tmp_path):
    ids = [f"W{n}" for n in range(1, 151)]

    def answer(request):
        asked = re.search(r"openalex:([^&]+)", request.url).group(1).replace("%7C", "|").split("|")
        results = [
            {
                "id": f"https://openalex.org/{i}",
                "has_content": {"pdf": True, "grobid_xml": i != "W2"},
                "primary_location": {"license": None if i == "W3" else "cc-by"},
            }
            for i in asked
            if i != "W4"
        ]
        import json

        body = {"meta": {"count": len(results)}, "results": results}
        return 200, HEADERS_OK, json.dumps(body)

    mocked.add_callback("GET", re.compile(r"https://api\.openalex\.org/works"), callback=answer)
    out = tmp_path / "list.csv"
    client = make_client()
    got = reporting.content_list(client, ids[:100], out)
    assert len(mocked.calls) == 1
    got = reporting.content_list(client, ids, out)
    assert len(mocked.calls) == 2 and len(got) == 150  # the first hundred are not asked again
    assert got["W2"]["has_xml"] == "0" and got["W3"]["license"] == "" and got["W4"]["has_xml"] == ""
    log = client.usage.path.read_text()
    assert "100-ids-masked" in log and "50-ids-masked" in log and "W17" not in log


def test_the_draw_is_seeded_and_every_cell_keeps_its_own_order():
    ws = works(130)
    one, two = (reporting.draw(x, listed(ws)) for x in (ws, list(reversed(ws))))
    assert one.rows == two.rows
    assert reporting.draw(ws, listed(ws), seed=1).rows != one.rows
    uses = Counter(r["use"] for r in one.rows)
    assert uses["sample"] == 1000 and uses["pilot"] == 20
    assert uses["reserve"] == 130 * 15 - 1020
    for g in GROUPS:
        for p in PERIODS:
            cell = [r for r in one.rows if (r["group"], r["period"]) == (g, p)]
            assert [r["rank"] for r in cell] == list(range(1, 131))
            places = [reporting.place(r["id"]) for r in cell]
            assert places == sorted(places)
            pilots = [r["rank"] for r in cell if r["use"] == "pilot"]
            assert pilots == list(range(131 - len(pilots), 131))


def test_works_without_a_text_or_an_open_license_are_counted_not_ordered():
    ws = works(110)
    blank = {"license": "", "read_utc": "x"}
    lists = listed(
        ws,
        W1={"id": "W1", "has_xml": "0", **blank},
        W2={"id": "W2", "has_xml": "", **blank},
        W3={"id": "W3", "has_xml": "1", "license": "cc-by-nc", "read_utc": "x"},
    )
    drawn = reporting.draw(ws, lists)
    first = drawn.counts["cells"][0]
    assert (first["no_text"], first["not_returned"], first["license_not_open_now"]) == (1, 1, 1)
    assert first["frame"] == 110 and first["ordered"] == 107
    assert drawn.counts["with_text"] == len(ws) - 2
    assert not {"W1", "W2", "W3"} & {r["id"] for r in drawn.rows}
    with pytest.raises(reporting.ReportingError, match="1 works of the frame were not listed"):
        reporting.draw(ws, {k: v for k, v in lists.items() if k != "W5"})


def test_a_small_cell_is_taken_whole_and_nothing_moves():
    ws = [w for w in works(130) if w.cell != ("computational", "2000-2014")]
    ws += [Work(f"W9{n}", "computational", "2000-2014", 2001, "S1", "T") for n in range(100, 112)]
    drawn = reporting.draw(ws, listed(ws))
    small = [r for r in drawn.rows if (r["group"], r["period"]) == ("computational", "2000-2014")]
    assert len(small) == 12 and {r["use"] for r in small} == {"sample"}
    assert sum(r["use"] == "sample" for r in drawn.rows) == 992


@pytest.mark.parametrize("first", [100, 300, 500, 750])
def test_any_first_part_of_the_download_list_has_the_shares_of_the_sample(first):
    ws = works(130)
    order = reporting.download_order(reporting.draw(ws, listed(ws)).rows)
    assert not any(r["use"] == "pilot" for r in order)
    assert [r["use"] for r in order[:1000]] == ["sample"] * 1000  # replacements come after
    got = Counter((r["group"], r["period"]) for r in order[:first])
    for (g, p), n in ((c, reporting.cell_sample(*c)) for c in reporting.cells()):
        assert abs(got[(g, p)] - n * first / 1000) <= 1


def test_the_orders_file_round_trips(tmp_path):
    ws = works(130)
    rows = reporting.draw(ws, listed(ws)).rows
    path = tmp_path / "orders.csv"
    digest = reporting.write_orders(path, rows)
    assert digest == reporting.write_orders(path, rows)
    back = reporting.read_orders(path)
    assert [r["id"] for r in reporting.download_order(back)] == [
        r["id"]
        for r in reporting.download_order([{**r, "position": float(r["position"])} for r in rows])
    ]
    with path.open(newline="") as handle:
        assert next(csv.reader(handle)) == ["id", "group", "period", "rank", "position", "use"]
    (tmp_path / "other.csv").write_text("a,b\n1,2\n")
    with pytest.raises(reporting.ReportingError):
        reporting.read_orders(tmp_path / "other.csv")


def test_an_ineligible_pilot_work_is_replaced_from_the_end_of_its_cell():
    ws = works(130)
    rows = reporting.draw(ws, listed(ws)).rows
    pilots = reporting.pilot_order(rows)
    assert len(pilots) == 20
    cell = (pilots[0]["group"], pilots[0]["period"])
    tried = {r["id"] for r in pilots}
    new = reporting.next_pilot(rows, cell, tried)
    in_cell = sum((r["group"], r["period"]) == cell for r in pilots)
    assert new["rank"] == 130 - in_cell and new["use"] == "reserve"
    everything = {r["id"] for r in rows if r["use"] != "sample"}
    assert reporting.next_pilot(rows, cell, everything) is None  # never from the sample


# -- eligibility -----------------------------------------------------------------------------------

SENTENCE = (
    "The participants of this invented study were asked which of the news stories they had read "
    "and whether they would share them with their friends. "
)
SPANISH = (
    "Las personas que participaron en este estudio inventado respondieron a las preguntas sobre "
    "las noticias que habían leído durante la semana y dijeron cuáles compartirían con sus amigos. "
)


class Doc:
    abstract = ()
    notes = ()

    def __init__(self, title="", body="", opening="", statements=()):
        self.title, self._b, self._o, self._s = title, body, opening, statements

    def body_text(self):
        return self._b

    def opening(self):
        return self._o

    def statements(self):
        return self._s


@pytest.fixture(scope="module")
def method_b():
    return language.MethodB()


@pytest.mark.parametrize(
    ("title", "text_title", "opening", "same"),
    [
        ("News Sharing Among Friends", "News sharing among friends", "", True),
        ("News sharing among friends: A survey", "NEWS SHARING AMONG FRIENDS", "", True),
        ("News sharing among friends", "Journal of Invented Studies", "", False),
        ("News sharing among friends", "", "Vol. 3 News Sharing among Friends A. Author", True),
        ("News sharing among friends", "", "Another text altogether", False),
        ("Editorial", "Journal of Invented Studies", "The editorial board", False),
        ("Editorial", "Editorial", "", True),
        ("", "News sharing among friends", "", False),
    ],
)
def test_the_title_check(title, text_title, opening, same):
    assert reporting.title_matches(title, text_title, opening) is same


@pytest.mark.parametrize(
    ("text", "flagged"),
    [
        (
            "This is an open access article distributed under the terms of the Creative Commons "
            "Attribution-NonCommercial-NoDerivatives License.",
            True,
        ),
        ("This article is licensed under CC BY-NC 4.0.", True),
        ("© 2023 The Authors. Published under a Creative Commons license (CC BY-ND).", True),
        ("This article is distributed under the Creative Commons Attribution 4.0 License.", False),
        ("The images were taken from a site that uses CC BY-NC licenses.", False),
        ("We interviewed members of noncommercial radio stations.", False),
    ],
)
def test_a_noncommercial_or_noderivatives_statement_about_the_article(text, flagged):
    assert reporting.nc_or_nd([text]) is flagged


def test_the_rules_of_eligibility_in_their_order(method_b):
    title = "News sharing among friends"
    long = SENTENCE * 80

    def reason(**kw):
        return reporting.eligibility(
            title, "", Doc(**{"title": title, "body": long, **kw}), method_b
        )

    ok = reason()
    assert ok.eligible and ok.words > 1500 and ok.english == "english"
    assert reason(title="Something else entirely").reason == "title_differs"
    assert reason(body="").reason == "no_body"
    assert reason(body=SPANISH * 80).reason == "not_english"
    assert reason(title="", body=SPANISH * 80).reason == "not_english"  # before the title
    assert reason(body=SENTENCE * 20).reason == "too_short"
    assert reason(statements=["This article is licensed under CC BY-NC."]).reason == (
        "nc_or_nd_statement"
    )
    assert reporting.eligibility("", "", Doc(title=title, body=long), method_b).reason == "no_title"


def test_an_english_article_that_quotes_another_language_is_eligible(method_b):
    title = "News sharing among friends"
    body = SENTENCE * 80 + SPANISH * 3
    verdict = reporting.eligibility(title, "", Doc(title=title, body=body), method_b)
    assert verdict.eligible and verdict.blocks == language.MIXED  # recorded, not decisive


def test_a_text_without_its_title_is_known_by_its_abstract(method_b):
    abstract = (
        "We asked four hundred invented readers which stories they pass on to friends. Readers "
        "who trust a source pass on more of its stories, and the effect is larger for local "
        "news. We discuss what this means for invented newsrooms."
    )
    other = "This study looks at the history of an invented radio station in a small town. " * 3
    doc = Doc(title="", body=f"Abstract {abstract} {SENTENCE * 80}")
    title = "News sharing among friends"
    found = reporting.eligibility(title, abstract, doc, method_b)
    assert found.eligible and found.matched_by == "abstract"
    assert reporting.eligibility(title, other, doc, method_b).reason == "title_differs"
    assert reporting.eligibility(title, "Too short to say.", doc, method_b).reason == (
        "title_differs"
    )


def test_the_abstracts_come_from_the_public_table(tmp_path):
    path = tmp_path / "abstracts.parquet"
    rows = [{"id": "W1", "abstract": "One."}, {"id": "W2", "abstract": None}]
    pq.write_table(pa.Table.from_pylist([*rows, {"id": "W3", "abstract": "Three."}]), path)
    assert reporting.read_abstracts(path, ["W1", "W2"]) == {"W1": "One."}

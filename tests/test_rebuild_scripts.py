"""The two standalone rebuild scripts that ship in the dataset: mocked responses and invented
exports only; no network, no real key."""

from __future__ import annotations

import gzip
import importlib.util
import io
import json
import urllib.error
from pathlib import Path

import pytest

from commatlas.normalize import rebuild_abstract

ROOT = Path(__file__).resolve().parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ra = load("rebuild_abstracts")
rs = load("rebuild_sjr")

INDEXES = [
    {"An": [0], "invented": [1, 4], "text": [2], "about": [3]},
    {"gap": [0, 5], "here": [2]},
    {"two": [1], "claims": [1]},
    {},
    None,
]


@pytest.mark.parametrize("index", INDEXES)
def test_the_script_rebuilds_as_commatlas_does(index):
    assert ra.rebuild_abstract(index) == rebuild_abstract(index)


def test_only_works_whose_abstract_does_not_ship_are_wanted():
    rows = [
        {"id": "W1", "license_group": "open", "abstract_sha256": "a"},
        {"id": "W2", "license_group": "not_open", "abstract_sha256": "b"},
        {"id": "W3", "license_group": "not_open", "abstract_sha256": ""},
    ]
    assert ra.wanted(rows) == [("W2", "b")]


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeOpener:
    """Answers each request from a queue of (status, body) and records the requests."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        status, body = self.answers.pop(0)
        if status == 200:
            return FakeResponse(json.dumps(body).encode())
        raise urllib.error.HTTPError(request.full_url, status, "x", {"Retry-After": "1"}, None)


def test_the_key_goes_in_the_header_and_never_the_url():
    opener = FakeOpener([(200, {"id": "W2", "abstract_inverted_index": {"a": [0]}})])
    sleeps = []
    fetch = ra.Fetcher("fake-key-0000", opener=opener, sleep=sleeps.append)
    assert fetch("W2")["id"] == "W2"
    (req,) = opener.requests
    assert "fake-key" not in req.full_url
    assert req.full_url == "https://api.openalex.org/works/W2?select=id,abstract_inverted_index"
    assert req.get_header("Authorization") == "Bearer fake-key-0000"


def test_retries_on_429_and_none_on_404():
    opener = FakeOpener([(429, None), (200, {"abstract_inverted_index": None}), (404, None)])
    sleeps = []
    fetch = ra.Fetcher("k", opener=opener, sleep=sleeps.append, pace=0)
    assert fetch("W1") == {"abstract_inverted_index": None}
    assert 1.0 in sleeps
    assert fetch("W2") is None
    broken = ra.Fetcher("k", opener=FakeOpener([(500, None)] * 3), sleep=lambda s: None, retries=2)
    with pytest.raises(RuntimeError, match="no answer"):
        broken("W3")
    with pytest.raises(RuntimeError, match="HTTP 403"):
        ra.Fetcher("k", opener=FakeOpener([(403, None)]), sleep=lambda s: None)("W4")
    with pytest.raises(ValueError):
        ra.Fetcher("")


def test_the_pacer_keeps_the_pace():
    now = [0.0]
    sleeps = []
    p = ra.Pacer(
        10, clock=lambda: now[0], sleep=lambda s: (sleeps.append(s), now.__setitem__(0, now[0] + s))
    )
    p.wait()
    p.wait()
    assert sleeps == [pytest.approx(0.1)]


def test_the_counts_and_the_local_file(tmp_path: Path):
    same = ra.rebuild_abstract({"same": [0]})
    records = {
        "W1": {"abstract_inverted_index": {"same": [0]}},
        "W2": {"abstract_inverted_index": {"other": [0]}},
        "W3": {"abstract_inverted_index": None},
        "W4": None,
    }

    def fetch(work_id):
        if work_id == "W5":
            raise RuntimeError("no answer")
        return records[work_id]

    out = tmp_path / "mine.csv.gz"
    writer = ra.LocalWriter(out)
    items = [(f"W{i}", ra.sha256_text(same)) for i in range(1, 6)]
    counts = ra.rebuild(items, fetch, writer)
    writer.close()
    assert dict(counts) == {"matched": 1, "changed": 1, "missing": 2, "failed": 1}
    with gzip.open(out, "rt") as handle:
        lines = handle.read().splitlines()
    assert lines[0] == "id,status,abstract_sha256_now,abstract" and len(lines) == 3
    with pytest.raises(ValueError):
        ra.LocalWriter("https://example.org/upload.csv")


def test_main_needs_the_users_key(tmp_path: Path, capsys):
    works = tmp_path / "works.csv"
    works.write_text("id,license_group,abstract_sha256\nW1,not_open,abc\n")
    assert ra.main(["--works", str(works)]) == 2
    assert "OPENALEX_API_KEY" in capsys.readouterr().err


# -- rebuild_sjr.py ---------------------------------------------------------------------------


EXPORT_HEADER = (
    "Rank;Sourceid;Title;Type;Issn;Publisher;SJR;SJR Quartile;Total Docs. (2025);Categories\n"
)


def export(tmp_path: Path, rows: list[str]) -> Path:
    path = tmp_path / "invented_export_2025.csv"
    path.write_text(EXPORT_HEADER + "".join(r + "\n" for r in rows), encoding="utf-8")
    return path


def test_issns_and_the_communication_quartile():
    assert rs.parse_issns("00219916, 14602466") == ["0021-9916", "1460-2466"]
    assert rs.parse_issns("00219917; -") == []  # a wrong check digit
    assert rs.communication_quartile("Linguistics (Q2); Communication (Q3)") == "Q3"
    assert rs.communication_quartile("Linguistics (Q2)") == ""


def test_the_export_is_read_and_matched_by_issn(tmp_path: Path):
    path = export(
        tmp_path,
        [
            '1;1;"Invented A";journal;"00219916";P;1,0;Q1;10;"Communication (Q1)"',
            '2;2;"Invented B";journal;"03603989, 10503293";P;0,9;Q1;10;"Communication (Q2)"',
            '3;3;"A book series";book series;"14602466";P;0,1;Q4;1;"Communication (Q4)"',
            '4;4;"Invented D";journal;"15577805";P;0,1;Q4;1;"Communication (Q4)"',
        ],
    )
    edition, entries = rs.read_export(path)
    assert edition == "2025" and [e["rank"] for e in entries] == [1, 2, 4]
    journals = [
        {"name": "A", "issns": "0021-9916"},
        {"name": "B", "issns": "0360-3989"},
        {"name": "B2", "issns": "1050-3293"},  # the same entry as B: ambiguous
        {"name": "E", "issns": "0091-3367"},
    ]
    rows, counts = rs.match(journals, entries, edition)
    assert rows[0]["sjr_quartile"] == "Q1" and rows[0]["sjr_rank"] == "1"
    assert rows[1]["sjr_rank"] == "" and rows[3]["sjr_edition"] == ""
    assert counts == {
        "matched": 1,
        "ambiguous": 2,
        "unmatched": 1,
        "export_journals": 3,
        "export_journals_matched": 1,
    }


def test_main_checks_the_exports_hash_and_writes_the_columns(tmp_path: Path, capsys):
    path = export(
        tmp_path, ['1;1;"Invented A";journal;"00219916";P;1,0;Q1;10;"Communication (Q1)"']
    )
    journals = tmp_path / "journals.csv.gz"
    with gzip.open(journals, "wt", encoding="utf-8") as handle:
        handle.write("name,journal_key,issns\nA,0021-9916,0021-9916\n")
    out = tmp_path / "with_sjr.csv"
    assert rs.main(["--journals", str(journals), "--export", str(path), "--out", str(out)]) == 0
    said = capsys.readouterr().out
    assert "differs from the 2025 edition" in said and "1 matched" in said
    assert out.read_text().splitlines()[0] == (
        "name,journal_key,issns,sjr_edition,sjr_quartile,sjr_rank,sjr_value"
    )
    assert out.read_text().splitlines()[1] == "A,0021-9916,0021-9916,2025,Q1,1,1.0"


def test_the_sjr_value_from_an_export_in_scimagos_own_format(tmp_path: Path):
    # invented rows in SCImago's format: semicolons, quoted cells, decimal commas
    path = export(
        tmp_path,
        [
            '1;101;"Invented A";journal;"00219916";"Invented Press";"3,456";Q1;12;'
            '"Communication (Q1); Linguistics (Q2)"',
            '2;102;"Invented B";journal;"03603989";"Invented Press";0,512;Q2;7;'
            '"Communication (Q2)"',
            '3;103;"Invented C";journal;"10503293";"Invented Press";;Q4;3;"Communication (Q4)"',
        ],
    )
    edition, entries = rs.read_export(path)
    assert [e["value"] for e in entries] == ["3.456", "0.512", ""]
    journals = [{"name": "A", "issns": "0021-9916"}, {"name": "B", "issns": "0360-3989"}]
    rows, _ = rs.match(journals, entries, edition)
    assert [r["sjr_value"] for r in rows] == ["3.456", "0.512"]
    assert rs.sjr_value(" 12,5 ") == "12.5" and rs.sjr_value("-") == ""


def test_an_export_without_the_sjr_column_leaves_the_value_blank(tmp_path: Path):
    path = tmp_path / "older.csv"
    path.write_text(
        "Rank;Title;Type;Issn;Total Docs. (2025);Categories\n"
        '1;"Invented A";journal;"00219916";12;"Communication (Q1)"\n',
        encoding="utf-8",
    )
    _, entries = rs.read_export(path)
    assert entries[0]["value"] == "" and entries[0]["quartile"] == "Q1"


def test_a_file_that_is_not_an_export(tmp_path: Path):
    bad = tmp_path / "bad.csv"
    bad.write_text("a;b\n1;2\n")
    with pytest.raises(ValueError, match="not an SJR export"):
        rs.read_export(bad)

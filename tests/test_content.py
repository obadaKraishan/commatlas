"""The downloader: the key, the limits, the replacements, the drive and a new start. Every
request is mocked, and every work and text is invented."""

import gzip
import itertools
import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import requests

from commatlas import content, language, reporting
from commatlas.client import BudgetExhausted, HTTPStatusError, OpenAlexError, RetriesExhausted
from commatlas.content import ContentClient, DriveGone, Lock, Runner, Store, StudyUsage
from commatlas.usage import UsageLog, build_record

KEY = "invented-key-" + "7" * 20
START = datetime(2026, 12, 25, 13, 0, tzinfo=timezone.utc)
SENTENCE = (
    "The participants of this invented study were asked which of the news stories they had read "
    "and whether they would share them with their friends. "
)


def tei_file(title: str, body: str = SENTENCE * 80) -> bytes:
    return (
        '<TEI xmlns="http://www.tei-c.org/ns/1.0"><teiHeader><fileDesc><titleStmt>'
        f'<title type="main">{title}</title></titleStmt></fileDesc></teiHeader>'
        f"<text><body><div><head>Method</head><p>{body}</p></div></body></text></TEI>"
    ).encode()


class Clock:
    def __init__(self, now=START):
        self.now = now
        self.waits = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += timedelta(seconds=seconds)


class Server:
    """The content address, with its own budget window: 10,000 credits from 17:42 UTC on."""

    def __init__(self, mocked, clock, short=(), missing=(), price=100):
        self.clock, self.short, self.missing, self.price = clock, set(short), set(missing), price
        self.used, self.window, self.gets, self.heads = 0, None, [], 0
        for method in ("GET", "HEAD"):
            mocked.add_callback(method, content_url(), callback=self.answer)

    def end(self):
        end = self.clock.now.replace(hour=17, minute=42, second=0, microsecond=0)
        return end if self.clock.now < end else end + timedelta(days=1)

    def answer(self, request):
        assert request.headers["Authorization"] == f"Bearer {KEY}" and KEY not in request.url
        if self.window != self.end():
            self.window, self.used = self.end(), 0
        wid = request.url.rsplit("/", 1)[-1].split(".")[0]
        cost = 0
        if request.method == "GET":
            self.gets.append((wid, self.clock.now))
            if self.used + self.price > 10_000:
                return 429, self.headers(0), json.dumps({"error": "Insufficient budget"})
            if wid not in self.missing:
                cost = self.price
        else:
            self.heads += 1
        self.used += cost
        if wid in self.missing:
            return 404, self.headers(0), json.dumps({"error": "not found"})
        body = tei_file(f"Title of {wid}", SENTENCE * (10 if wid in self.short else 80))
        return 200, self.headers(cost), body if request.method == "GET" else b""

    def headers(self, cost):
        return {
            "X-RateLimit-Limit": "10000",
            "X-RateLimit-Remaining": str(10_000 - self.used),
            "X-RateLimit-Credits-Used": str(cost),
            "X-RateLimit-Reset": str(int((self.end() - self.clock.now).total_seconds())),
        }


def content_url():
    import re

    return re.compile(r"https://content\.openalex\.org/works/W\d+\.grobid-xml$")


@pytest.fixture(scope="module")
def method_b():
    return language.MethodB()


@pytest.fixture
def store(tmp_path):
    (tmp_path / "drive").mkdir()
    return content.make_store(tmp_path / "drive" / "reporting")


def client(tmp_path, clock, **kwargs):
    usage = StudyUsage(tmp_path / "own.csv", tmp_path / "public.csv")
    return ContentClient(
        KEY, usage, run_id="t", clock=clock, sleep=clock.sleep, jitter=lambda: 1.0, **kwargs
    )


def orders(sizes):
    """Orders of invented works: {(group, period): works}, the ranks from 1."""
    rows, n = [], 0
    pilots = reporting.pilot_cells()
    for cell, size in sizes.items():
        for rank in range(1, size + 1):
            n += 1
            last = size - pilots[cell]
            use = "pilot" if rank > last else "reserve"
            use = "sample" if rank <= min(last, reporting.cell_sample(*cell)) else use
            rows.append(
                {
                    "id": f"W{n}",
                    "group": cell[0],
                    "period": cell[1],
                    "rank": rank,
                    "position": reporting.position(rank, reporting.cell_sample(*cell)),
                    "use": use,
                }
            )
    return rows


OLD = ("computational", "2000-2014")  # a sample of 20 and no pilot work


def runner(tmp_path, clock, store, rows, method_b, **kwargs):
    lines = []
    kwargs.setdefault("pace", 0.0)
    made = Runner(
        client=client(tmp_path, clock),
        store=store,
        orders=rows,
        titles={r["id"]: f"Title of {r['id']}" for r in rows},
        abstracts={},
        method_b=method_b,
        clock=clock,
        sleep=clock.sleep,
        echo=lines.append,
        **kwargs,
    )
    return made, lines


# -- the key ---------------------------------------------------------------------------------------


def test_the_key_is_in_the_header_only_and_in_no_log(mocked, tmp_path, caplog, capsys):
    clock = Clock()
    Server(mocked, clock)
    c = client(tmp_path, clock)
    with caplog.at_level(logging.DEBUG):
        xml, record = c.ask("GET", "W5", purpose="t", credits=100)
    assert xml.startswith(b"<TEI") and record.credits_used == 100
    assert record.url == content.MASKED and "W5" not in c.usage.path.read_text()
    said = c.usage.path.read_text() + caplog.text + "".join(capsys.readouterr())
    assert KEY not in said


def test_a_redirect_is_followed_without_the_key_and_its_signature_is_not_logged(
    mocked, tmp_path, caplog
):
    clock = Clock()
    signed = "https://files.invented.example/W5.xml?X-Amz-Signature=abcdef0123456789"
    mocked.get(
        "https://content.openalex.org/works/W5.grobid-xml",
        status=302,
        headers={"Location": signed, "X-RateLimit-Credits-Used": "100"},
    )
    mocked.get(signed, body=tei_file("Title of W5"))
    c = client(tmp_path, clock)
    with caplog.at_level(logging.DEBUG):
        xml, record = c.ask("GET", "W5", purpose="t", credits=100)
    assert xml.startswith(b"<TEI") and record.credits_used == 100
    first, second = (call.request for call in mocked.calls)
    assert first.headers["Authorization"] == f"Bearer {KEY}"
    assert "Authorization" not in second.headers and KEY not in second.url
    said = c.usage.path.read_text() + caplog.text
    assert KEY not in said and "abcdef0123456789" not in said


def test_a_redirect_to_an_address_that_is_not_https_is_refused(mocked, tmp_path):
    url = "https://content.openalex.org/works/W5.grobid-xml"
    mocked.get(url, status=302, headers={"Location": "http://files.invented.example/x"})
    with pytest.raises(OpenAlexError, match="not https"):
        client(tmp_path, Clock()).ask("GET", "W5", purpose="t", credits=100)


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (
            {"body": requests.ConnectionError(f"failed for /works/W5?api_key={KEY}")},
            RetriesExhausted,
        ),
        ({"body": requests.exceptions.ChunkedEncodingError(KEY)}, RetriesExhausted),
        ({"status": 500, "body": KEY}, RetriesExhausted),
        ({"status": 401, "json": {"error": f"bad key {KEY}"}}, HTTPStatusError),
        ({"status": 429, "json": {"error": f"daily budget of {KEY}"}}, BudgetExhausted),
        (
            {
                "status": 429,
                "json": {"error": f"budget pace of {KEY}"},
                "headers": {"X-RateLimit-Remaining": "8718"},
            },
            RetriesExhausted,
        ),
    ],
)
def test_no_failure_repeats_the_key_or_the_work(mocked, tmp_path, caplog, answer, error):
    mocked.get("https://content.openalex.org/works/W5.grobid-xml", **answer)
    c = client(tmp_path, Clock(), max_retries=1)
    with caplog.at_level(logging.DEBUG), pytest.raises(error) as raised:
        c.ask("GET", "W5", purpose="t", credits=100)
    said = str(raised.value) + c.usage.path.read_text() + caplog.text
    assert KEY not in said and "W5" not in said


def test_the_scan_counts_files_and_never_shows_a_match(tmp_path):
    (tmp_path / "clean.log").write_text("https://content.openalex.org/works/W1.grobid-xml\n")
    (tmp_path / "bad.log").write_text(f"x {KEY} y")
    (tmp_path / "bad.gz").write_bytes(gzip.compress(f"?api_key={KEY}".encode()))
    found = content.scan_for_key([tmp_path], KEY)
    assert (found["files"], found["key"], found["parameter"]) == (3, 2, 1)
    assert KEY not in str(found)
    assert content.scan_for_key([tmp_path / "clean.log"], KEY)["key"] == 0


def test_the_detached_command_line_holds_no_key(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", KEY)
    assert KEY not in " ".join(content.own_command(tmp_path, tmp_path / "works.parquet"))


# -- the limits ----------------------------------------


def test_a_file_without_a_cost_in_the_answer_is_counted_at_its_list_price(mocked, tmp_path):
    mocked.get("https://content.openalex.org/works/W5.grobid-xml", body=tei_file("T"))
    _, record = client(tmp_path, Clock()).ask("GET", "W5", purpose="t", credits=100)
    assert (record.credits_used, record.cost_source) == (100, "assumed")


def test_the_public_logs_rows_of_the_day_count_and_are_read_again(tmp_path):
    usage = StudyUsage(tmp_path / "own.csv", tmp_path / "public.csv")
    assert usage.credits_on("2026-12-25") == 0
    row = build_record(
        url="u",
        status=200,
        headers={"X-RateLimit-Credits-Used": "182"},
        payload=None,
        run_id="r",
        purpose="p",
        attempt=1,
        elapsed_s=0,
        now=START,
    )
    UsageLog(tmp_path / "public.csv").append(row)
    assert usage.credits_on("2026-12-25") == 182
    usage.append(row)
    assert usage.credits_on("2026-12-25") == 364 and usage.credits_on("2026-12-26") == 0
    assert len(UsageLog(tmp_path / "public.csv").rows()) == 1  # its own rows go to its own log


def test_the_whole_run_keeps_both_limits_replaces_and_ends(mocked, tmp_path, store, method_b):
    clock = Clock()
    # 100 + 60 + 20 works are needed; three texts are too short and one is not there.
    rows = orders({OLD: 24, ("content_analysis", "2000-2014"): 110, ("other", "2000-2014"): 70})
    server = Server(mocked, clock, short={"W1", "W2", "W30"}, missing={"W140"})
    made, lines = runner(tmp_path, clock, store, rows, method_b)
    assert made.run() == "done"
    index = store.rows()
    assert sum(r["eligible"] == "1" for r in index.values()) == 180
    reasons = [r["reason"] for r in index.values() if r["eligible"] == "0"]
    assert sorted(reasons) == ["no_file", "too_short", "too_short", "too_short"]
    old = [r for r in index.values() if (r["group"], r["period"]) == OLD]
    assert sorted(int(r["rank"]) for r in old) == list(range(1, 23))  # 20 and the next two
    asked = [w for w, _ in server.gets]
    assert len(asked) == len(set(asked)) == 184  # nothing twice
    per_day, per_window = {}, {}
    for _, at in server.gets:
        per_day[at.date()] = per_day.get(at.date(), 0) + 1
        window = (at - timedelta(hours=17, minutes=42)).date()
        per_window[window] = per_window.get(window, 0) + 1
    assert max(per_day.values()) <= 91 and max(per_window.values()) <= 91  # 90 paid, 1 not there
    paid = {}
    for r in made.client.usage.rows():
        paid[r["date_utc"]] = paid.get(r["date_utc"], 0) + int(r["credits_used"])
    assert max(paid.values()) <= 9000
    assert any("waiting until 2026-12-26 00:05" in line for line in lines)
    assert not any("Title of" in line for line in lines)


def test_an_evening_start_does_not_spend_two_days_in_one_budget_window(
    mocked, tmp_path, store, method_b
):
    clock = Clock(START.replace(hour=20))
    server = Server(mocked, clock)
    rows = orders({("content_analysis", "2000-2014"): 104, ("other", "2000-2014"): 70})
    made, lines = runner(tmp_path, clock, store, rows, method_b)
    assert made.run() == "done"
    first = [at for _, at in server.gets[:90]]
    assert {at.date() for at in first} == {START.date()}
    # A new UTC day alone is not enough: the window that began at 17:42 is still the same.
    assert server.gets[90][1] >= datetime(2026, 12, 26, 17, 42, tzinfo=timezone.utc)
    assert any("waiting until 2026-12-26 17:44" in line for line in lines)


def test_no_file_on_the_quiet_days(mocked, tmp_path, store, method_b):
    clock = Clock(datetime(2027, 1, 11, 9, 0, tzinfo=timezone.utc))
    server = Server(mocked, clock)
    made, _ = runner(tmp_path, clock, store, orders({OLD: 20}), method_b)
    assert made.run() == "done"
    assert {at.date().isoformat() for _, at in server.gets} == {"2027-01-13"}


def test_what_the_server_counts_for_the_key_holds_the_run_back(mocked, tmp_path, store, method_b):
    clock = Clock()
    server = Server(mocked, clock)
    server.window, server.used = server.end(), 8950  # spent elsewhere, in no log here
    made, lines = runner(tmp_path, clock, store, orders({OLD: 20}), method_b, wait=False)
    assert made.run() == "limit" and server.gets == []
    assert "at a limit" in lines[-1]


def test_a_file_dearer_than_planned_stops_the_run_and_is_kept(mocked, tmp_path, store, method_b):
    clock = Clock()
    Server(mocked, clock, price=200)
    made, _ = runner(tmp_path, clock, store, orders({OLD: 20}), method_b)
    with pytest.raises(content.PriceStop, match=r"\$0\.0200"):
        made.run()
    assert len(store.rows()) == 1


def test_a_refusal_for_the_pace_is_waited_out_and_files_are_spaced(
    mocked, tmp_path, store, method_b
):
    clock = Clock()
    url = "https://content.openalex.org/works/W5.grobid-xml"
    left = {"X-RateLimit-Limit": "10000", "X-RateLimit-Remaining": "8718"}
    mocked.get(url, status=429, json={"error": "budget"}, headers=left)
    mocked.get(url, body=tei_file("T"), headers={**left, "X-RateLimit-Credits-Used": "100"})
    c = client(tmp_path, clock)
    assert c.ask("GET", "W5", purpose="t", credits=100)[1].credits_used == 100
    assert clock.waits == [content.PACE_WAIT_SECONDS]
    mocked.reset()
    server = Server(mocked, clock)
    made, _ = runner(tmp_path, clock, store, orders({OLD: 20}), method_b, pace=35.0)
    assert made.run() == "done"
    times = [at for _, at in server.gets]
    assert min(b - a for a, b in itertools.pairwise(times)) >= timedelta(seconds=35)


# -- the drive and a new start ----------------------------------------


def test_a_new_start_goes_on_and_a_file_on_the_drive_is_not_asked_again(
    mocked, tmp_path, store, method_b
):
    clock = Clock()
    server = Server(mocked, clock)
    rows = orders({OLD: 20})
    store.save("W3", tei_file("Title of W3"))  # saved, and the run ended before its index row
    made, _ = runner(tmp_path, clock, store, rows, method_b, max_files=5, wait=False)
    assert made.run() == "limit"
    assert len(server.gets) == 5 and "W3" not in {w for w, _ in server.gets}
    clock.now += timedelta(days=1)
    again, _ = runner(tmp_path, clock, store, rows, method_b, wait=False)
    assert again.run() == "done"
    asked = [w for w, _ in server.gets]
    assert len(asked) == len(set(asked)) == 19 and len(store.rows()) == 20


def test_the_run_stops_when_the_drive_goes_away(mocked, tmp_path, store, method_b):
    clock = Clock()
    server = Server(mocked, clock)
    rows = orders({("content_analysis", "2000-2014"): 104})
    made, _ = runner(tmp_path, clock, store, rows, method_b, max_files=3)
    real = clock.sleep

    def sleep(seconds):
        real(seconds)
        if len(clock.waits) == 4:  # while it waits for the next day
            (store.root / content.MARKER).unlink()

    made.sleep = sleep
    with pytest.raises(DriveGone):
        made.run()
    assert len(server.gets) == 3 and len(clock.waits) == 4 and max(clock.waits) <= 60
    with pytest.raises(DriveGone):
        Store(tmp_path / "nowhere").check()
    with pytest.raises(DriveGone):
        content.make_store(tmp_path / "no-drive" / "reporting")
    assert not (tmp_path / "no-drive").exists()


def test_the_stop_file_ends_a_run(mocked, tmp_path, store, method_b):
    clock = Clock()
    Server(mocked, clock)
    stop = tmp_path / "STOP"
    stop.write_text("")
    made, _ = runner(tmp_path, clock, store, orders({OLD: 20}), method_b, stop_file=stop)
    assert made.run() == "stopped" and store.rows() == {}


def test_too_many_ineligible_texts_stop_the_study_for_a_decision(mocked, tmp_path, store, method_b):
    clock = Clock()
    cell = ("other", "2000-2014")  # a sample of 60
    server = Server(mocked, clock, short={f"W{n}" for n in range(1, 8)})
    made, lines = runner(tmp_path, clock, store, orders({cell: 90}), method_b)
    assert made.run() == "stopped"
    # 7 of 40 is 17.5%: the run ends at the first file that is judged, not at the first seven.
    assert len(server.gets) == reporting.MIN_TRIED == 40
    assert "7 of 40 English study texts are not eligible" in lines[-1]
    decided, _ = runner(tmp_path, clock, store, orders({cell: 90}), method_b, max_ineligible=0.2)
    assert decided.run() == "done"
    assert "0.2" in content.own_command(tmp_path, tmp_path / "w.parquet", 0.2)


def test_texts_in_another_language_have_a_limit_of_their_own(tmp_path, store, method_b):
    def rows(other_language, short, good):
        kinds = [("0", "not_english")] * other_language + [("0", "too_short")] * short
        kinds += [("1", "")] * good
        return {
            f"W{n}": {"part": "study", "eligible": e, "reason": r} for n, (e, r) in enumerate(kinds)
        }

    made, _ = runner(tmp_path, Clock(), store, [], method_b)
    held = {}
    made.store = SimpleNamespace(rows=lambda: held)
    for counts, said in (
        ((10, 4, 26), ""),  # 25% in another language, and 4 of the 30 English ones
        ((11, 0, 29), "11 of 40 study texts are not English: the maintainer decides"),
        ((10, 5, 25), "5 of 30 English study texts are not eligible: the maintainer decides"),
        ((20, 5, 14), ""),  # 39 tried: too early to say
    ):
        held = rows(*counts)
        assert made.too_many_ineligible() == said
    assert content.unusable([])["ineligible_share"] == 0.0


def test_one_downloader_at_a_time(tmp_path):
    one, two = Lock(tmp_path / "x" / "lock"), Lock(tmp_path / "x" / "lock")
    assert one.take() and not two.take()
    assert two.holder() is not None
    one.free()
    assert two.holder() is None and two.take()
    two.free()


# -- the pilot ----------------------------------------


def test_the_pilots_works_come_from_the_ends_and_never_enter_the_study(
    mocked, tmp_path, store, method_b
):
    clock = Clock()
    cell = ("other", "2025-2026")  # two pilot works, a sample of 60
    rows = orders({cell: 70})
    Server(mocked, clock, short={"W70"})
    pilot, _ = runner(tmp_path, clock, store, rows, method_b, part="pilot")
    assert pilot.run() == "done"
    index = store.rows()
    assert {i: r["eligible"] for i, r in index.items()} == {"W70": "0", "W69": "1", "W68": "1"}
    assert sorted(content.pilot_ids(rows, index)) == ["W68", "W69"]
    # A later check lets W70 in: the pilot is its first two works again, and W68 is a spare.
    judged_again = {**index, "W70": {**index["W70"], "eligible": "1"}}
    assert sorted(content.pilot_ids(rows, judged_again)) == ["W69", "W70"]
    # Every study text is ineligible in turn: the replacements never reach the pilot's works.
    dead = {f"W{n}": {"eligible": "0", "part": "study"} for n in range(1, 11)}
    left = [r["id"] for r in content.wanted(rows, {**index, **dead})]
    assert len(left) == 57 and not {"W68", "W69", "W70"} & set(left)


def test_the_counts_of_the_progress(mocked, tmp_path, store, method_b):
    clock = Clock()
    Server(mocked, clock, short={"W1"})
    rows = orders({OLD: 24})
    made, _ = runner(tmp_path, clock, store, rows, method_b, max_files=10, wait=False)
    made.run()
    got = content.progress(rows, store.rows(), clock.now)
    assert (got["study_files"], got["study_eligible"], got["study_left"]) == (10, 9, 11)
    assert got["credits_per_file"] == {"100": 10}
    assert got["replaced_by_reason"] == {"too_short": 1}
    assert got["expected_last_day_utc"] == "2026-12-26"
    assert content.next_day(datetime(2027, 1, 10, 3, tzinfo=timezone.utc)).day == 13


def test_the_files_on_the_drive_can_be_judged_again_without_a_request(mocked, tmp_path, store):
    clock = Clock()
    Server(mocked, clock, short={"W2"})
    rows = orders({OLD: 20})
    b = language.MethodB()
    made, _ = runner(tmp_path, clock, store, rows, b, max_files=4, wait=False)
    made.run()
    before, calls = store.rows(), len(mocked.calls)
    titles = {r["id"]: f"Title of {r['id']}" for r in rows}
    assert content.recheck(store, titles, {}, b) == {} and store.rows() == before
    titles["W3"] = "Quite another title for this one"
    assert content.recheck(store, titles, {}, b) == {"eligible -> title_differs": ["W3"]}
    # The published abstract stands in the text word for word: the text is the work's after all.
    abstracts = {"W3": SENTENCE * 2}
    changed = content.recheck(store, titles, abstracts, b)
    assert changed == {"title_differs -> eligible": ["W3"]}
    after = store.rows()
    assert (after["W3"]["matched_by"], after["W4"]["matched_by"]) == ("abstract", "title")
    assert after["W3"]["xml_sha256"] == before["W3"]["xml_sha256"] and after["W2"] == before["W2"]
    assert len(mocked.calls) == calls

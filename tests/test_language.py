"""The language check (commatlas.language). Every sentence here is invented."""

import csv
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from commatlas.cli import main
from commatlas.language import (
    A_ENGLISH,
    A_NOT_ENGLISH,
    CHANGES_COLUMNS,
    DISAGREE,
    ENGLISH,
    ENGLISH_WORDS,
    MIXED,
    NOT_ENGLISH,
    SHORT,
    LanguageError,
    Result,
    blocks,
    check,
    english_share,
    load_changes,
    settings,
    tag_language,
    verdict,
    words,
    write_changes,
)

EN = (
    "This study examines how exposure to partisan news shapes trust in public institutions. "
    "Using a two-wave panel survey of adults, we find that the effect is larger for those who "
    "rarely talk about politics, and that it fades when their friends hold other views."
)
EN_TECHNICAL = (
    "Structural equation models of perceived credibility, message sidedness and source "
    "expertise were estimated across three samples; measurement invariance held for "
    "configural and metric models, and the latent means differed between the groups."
)
ES = (
    "Este estudio analiza cómo la exposición a noticias partidistas influye en la confianza en "
    "las instituciones públicas. A partir de una encuesta en dos olas, encontramos que el "
    "efecto es mayor entre quienes hablan poco de política con sus amigos y familiares."
)
PT = (
    "Este artigo analisa como a exposição a notícias partidárias afeta a confiança nas "
    "instituições públicas. A partir de um painel com duas ondas, os resultados mostram que o "
    "efeito é maior entre as pessoas que pouco conversam sobre política no seu dia a dia."
)
FR = (
    "Cet article examine comment l'exposition aux informations partisanes façonne la confiance "
    "dans les institutions publiques. À partir d'une enquête par panel, nous montrons que "
    "l'effet est plus fort chez ceux qui parlent peu de politique avec leurs proches."
)
DE = (
    "Diese Studie untersucht, wie die Nutzung parteiischer Nachrichten das Vertrauen in "
    "öffentliche Institutionen prägt. Auf der Grundlage einer Panelbefragung zeigen wir, dass "
    "der Effekt bei Menschen größer ist, die selten über Politik sprechen."
)
DA = (
    "Denne undersøgelse ser på, hvordan brug af partiske nyheder påvirker tilliden til "
    "offentlige institutioner. På grundlag af en panelundersøgelse viser vi, at effekten er "
    "størst for dem, der sjældent taler om politik med deres venner."
)
NL = (
    "Dit onderzoek gaat na hoe blootstelling aan partijdig nieuws het vertrouwen in publieke "
    "instellingen beïnvloedt. Op basis van een panelonderzoek laten we zien dat het effect "
    "groter is bij mensen die weinig over politiek praten met hun vrienden."
)
ZH = (
    "本研究考察党派新闻接触如何影响公众对公共机构的信任。基于两波面板调查\uff0c"
    "我们发现这一效应在很少谈论政治的人群中更为明显。"
)
SHORT_EN = "Audience trust in local news."
MIXED_ES_EN = f"{ES} {ES} {EN} {EN}"


class FakeB:
    """A stand-in for py3langid: English probability by Method A's share."""

    def __call__(self, text):
        share = english_share(words(text))
        return ("en", 0.99) if share >= 0.15 else ("xx", 0.01)


def test_words_and_the_share():
    assert words("It's the Data, 2024: the end.") == ["it's", "the", "data", "the", "end"]
    assert words("党派新闻") == ["党", "派", "新", "闻"]  # one word per character
    assert english_share(words("the of and data")) == 0.75 and english_share([]) == 0.0
    assert english_share(["it\u2019s", "the"]) == 0.5  # "it's" is not in the list
    assert {"a", "in", "is", "to", "on", "at", "for", "as", "an", "was", "so"}.isdisjoint(
        ENGLISH_WORDS
    )
    assert verdict(A_ENGLISH, A_ENGLISH, A_NOT_ENGLISH) == ENGLISH
    assert verdict(A_NOT_ENGLISH, A_ENGLISH, A_NOT_ENGLISH) == NOT_ENGLISH
    assert verdict(0.1, A_ENGLISH, A_NOT_ENGLISH) == ""


def test_method_a_separates_english_from_other_languages():
    for text in (EN, EN_TECHNICAL):
        assert english_share(words(text)) >= A_ENGLISH, text[:20]
    for text in (ES, PT, FR, DE, DA, NL, ZH):
        assert english_share(words(text)) <= A_NOT_ENGLISH, text[:20]


def test_blocks():
    assert [len(b) for b in blocks(list(range(100)))] == [40, 40, 20]
    assert [len(b) for b in blocks(list(range(95)))] == [40, 55]  # 15 left over joins
    assert [len(b) for b in blocks(list(range(30)))] == [30]


def test_the_verdicts_with_a_stand_in_for_method_b():
    b = FakeB()
    assert check(EN, b).status == ENGLISH and check(EN, b).detected == "en"
    assert check(ES, b).status == NOT_ENGLISH and check(ES, b).detected == "xx"
    assert check(SHORT_EN, b).status == SHORT and check("", b).status == SHORT
    assert check(MIXED_ES_EN, b).status == MIXED
    # Method A undecided (a share between the thresholds): the methods do not agree.
    half = " ".join(["the"] * 3 + ["media"] * 27)  # a share of 0.10
    assert check(half, b).status == DISAGREE


def test_tag_language():
    def r(status, detected=""):
        return Result(status, 50, 0.3, "", "", 0.0, "", 1, detected)

    assert tag_language("en", r(NOT_ENGLISH, "da")) == "da"  # leaves the population
    assert tag_language("es", r(ENGLISH, "en")) == "en"  # joins it
    assert tag_language(None, r(ENGLISH, "en")) == "en"
    assert tag_language("es", r(NOT_ENGLISH, "pt")) == "es"  # not English either way
    assert tag_language("en", r(ENGLISH, "en")) == "en"
    for status in (SHORT, MIXED, DISAGREE):
        assert tag_language("en", r(status)) == "en" and tag_language("fr", r(status)) == "fr"
    assert tag_language("en", None) == "en" and tag_language("", None) is None


def test_the_changes_file(tmp_path):
    path = tmp_path / "language_changes.csv"
    assert load_changes(path) == {}
    rows = [
        {"work_id": "W10", "declared_language": "es", "detected_language": "en"},
        {"work_id": "W9", "declared_language": "en", "detected_language": "da"},
    ]
    assert write_changes(path, rows) == 2
    assert path.read_text(encoding="utf-8").splitlines()[0] == ",".join(CHANGES_COLUMNS)
    assert load_changes(path) == {"W9": "da", "W10": "en"}
    assert list(load_changes(path)) == ["W9", "W10"]
    path.write_text("work_id,x\nW1,en\n", encoding="utf-8")
    with pytest.raises(LanguageError, match="the columns"):
        load_changes(path)
    write_changes(path, [{"work_id": "nope", "detected_language": "en"}])
    with pytest.raises(LanguageError, match="line 2"):
        load_changes(path)


def test_settings_record_the_thresholds():
    s = settings()
    assert s["min_words"] == 20 and s["method_a"]["english_at_or_above"] == A_ENGLISH
    assert s["method_b"]["library"] == "py3langid" and s["method_b"]["version"] == "0.4.0"
    assert len(s["method_a"]["function_words_sha256"]) == 64


# -- with py3langid, the optional extra ----------------------------------------------------------


def test_py3langid_is_the_pinned_version():
    pytest.importorskip("py3langid")
    import importlib.metadata

    assert importlib.metadata.version("py3langid") == settings()["method_b"]["version"]


def test_method_b_on_invented_sentences():
    pytest.importorskip("py3langid")
    from commatlas.language import MethodB

    b = MethodB()
    assert b(EN)[0] == "en" and b(EN)[1] > 0.99
    for text, lang in ((ES, "es"), (PT, "pt"), (FR, "fr"), (DE, "de"), (DA, "da"), (NL, "nl")):
        assert b(text)[0] == lang and b(text)[1] < 0.01, lang
    assert b(ZH)[0] == "zh"
    assert check(EN, b).status == ENGLISH and check(EN_TECHNICAL, b).status == ENGLISH
    for text in (ES, PT, FR, DE, DA, NL, ZH):
        assert check(text, b).status == NOT_ENGLISH, text[:20]
    assert check(DA, b).detected == "da"
    assert check(SHORT_EN, b).status == SHORT
    assert check(MIXED_ES_EN, b).status == MIXED
    assert check(EN, b) == check(EN, MethodB())  # deterministic


def _table(path):
    rows = [
        # (id, type, declared language, abstract, scope, excluded)
        ("W1", "article", "en", EN, "yes", False),
        ("W2", "article", "en", DA, "yes", False),  # leaves
        ("W3", "review", "es", EN_TECHNICAL, "yes", False),  # joins
        ("W4", "article", None, EN, "yes", False),  # joins
        ("W5", "article", "es", ES, "yes", False),
        ("W6", "article", "en", SHORT_EN, "yes", False),  # short: stays
        ("W7", "article", "en", DA, "no", False),  # out of the tagging scope: not read
        ("W8", "erratum", "en", DA, "yes", False),  # not an article: not read
        ("W9", "article", "en", DA, "yes", True),  # excluded: not read
        ("W10", "article", "en", None, "yes", False),  # no abstract: not read
    ]
    table = pa.Table.from_pylist(
        [
            {
                "id": i,
                "type": ty,
                "language": lang,
                "abstract": text,
                "has_abstract": text is not None,
                "journal_tag_scope": scope,
                "excluded": excl,
                "publication_year": 2015,
                "journal_key": "0021-9916",
                "journal_sjr_quartile": "Q1",
                "title": f"Invented title {i}",
            }
            for i, ty, lang, text, scope, excl in rows
        ]
    )
    pq.write_table(table, path)


def _journals(data):
    from commatlas.journals import Journal, write_journals

    journal = Journal(
        "A Journal",
        "0021-9916",
        ("0021-9916",),
        "S1",
        "",
        "ICA",
        "yes",
        "",
        origin="seed",
        tag_scope="yes",
    )
    write_journals(data / "journals.csv", [journal])


def test_cli_language_detect_and_glance(tmp_path, capsys):
    pytest.importorskip("py3langid")
    data = tmp_path / "data"
    (data / "interim").mkdir(parents=True)
    _journals(data)
    table = data / "interim" / "works.parquet"
    _table(table)
    args = ["--data-dir", str(data), "language", "detect", "--progress", "2"]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "6 works checked" in out and "Invented" not in out
    assert "detected not English 1; declared another language or none, detected English 2" in out
    assert load_changes(data / "language_changes.csv") == {"W2": "da", "W3": "en", "W4": "en"}
    record = json.loads((tmp_path / "results" / "language_check.json").read_text("utf-8"))
    assert record["works_checked"] == 6 and record["population"] == {
        "declared_english": 3,
        "with_the_check": 4,
    }
    assert record["status_by_declared"]["en"]["unsure_short"] == 1
    assert record["changes"] == {"declared_en_detected_not_en": 1, "declared_other_detected_en": 2}
    results = pq.read_table(data / "interim" / "language_results.parquet").to_pylist()
    assert [r["id"] for r in results] == ["W1", "W2", "W3", "W4", "W5", "W6"]
    assert "abstract" not in results[0] and "title" not in results[0]

    glance = ["--data-dir", str(data), "language", "glance", "--n", "4"]
    assert main(glance) == 0
    assert "1 of 1 works that leave the population and 2 of 2 that join it" in (
        capsys.readouterr().out
    )
    from openpyxl import load_workbook

    ws = load_workbook(data / "interim" / "language_glance.xlsx")["glance"]
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0][-1] == "is the detected language right? yes / no"
    assert [r[0] for r in rows[1:]] == ["W2", "W3", "W4"] and rows[1][3:5] == ("en", "da")
    assert main(glance) == 2 and "may hold answers" in capsys.readouterr().err


def test_cli_language_calibrate(tmp_path, capsys):
    pytest.importorskip("py3langid")
    data = tmp_path / "data"
    (data / "interim").mkdir(parents=True)
    _table(data / "interim" / "works.parquet")
    sample = data / "interim" / "language_check.csv"
    with sample.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "title", "declared_language", "manual_language"])
        writer.writerows(
            [
                ["W1", "Invented", "en", "en"],
                ["W2", "Invented", "en", "da"],
                ["W10", "Invented", "en", "en"],
                ["W5", "Invented", "es", ""],  # not checked by hand: left out
            ]
        )
    assert main(["--data-dir", str(data), "language", "calibrate"]) == 0
    out = capsys.readouterr().out
    assert "3 works checked by hand; 2 with an abstract" in out and "Invented" not in out
    record = json.loads((tmp_path / "results" / "language_calibration.json").read_text("utf-8"))
    assert [r["status"] for r in record["works_checked"]] == [
        "english",
        "not_english",
        "no_abstract",
    ]

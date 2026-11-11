import re
from pathlib import Path

import reliacode

from commatlas.cli import main
from commatlas.codebook import DEFAULT_CODEBOOK, coding_columns, label, load

ROOT = Path(__file__).resolve().parents[1]
CODEBOOK = ROOT / DEFAULT_CODEBOOK


def test_the_codebook_is_valid_reliacode():
    cb = load(CODEBOOK)
    assert cb.name == "commatlas" and cb.version == "0.1" and len(cb.variables) == 18


def test_the_recorded_hash_matches_the_file():
    recorded = re.search(r"sha256:[0-9a-f]{64}", (ROOT / "docs" / "codebook.md").read_text())
    assert recorded, "docs/codebook.md must record the content hash"
    assert recorded.group(0) == load(CODEBOOK).content_hash(), (
        "the codebook changed: update the hash in docs/codebook.md"
    )


def test_topics_secondary_topics_and_methods_fit_together():
    cb = load(CODEBOOK)
    primary = cb.variable("primary_topic").codes
    assert len(primary) == 23 and primary[-1] == "other" and "none" not in primary
    for name in ("secondary_topic_1", "secondary_topic_2"):
        assert cb.variable(name).codes == ("none", *primary)
    methods = cb.variable("primary_method").codes
    flags = [v.name.removeprefix("method_") for v in cb.variables if v.name.startswith("method_")]
    assert sorted(methods) == sorted(flags) and len(flags) == 13
    for v in cb.variables:
        if v.name.startswith("method_"):
            assert v.codes == ("present", "absent")
    assert cb.variable("empirical").codes == ("empirical", "not_empirical")


#: ICA's 34 units for ICA 2027 (P18 task 5): 28 divisions, then 6 interest groups.
ICA_2027 = [
    "Activism, Communication & Social Justice",
    "Children, Adolescents & the Media",
    "Communication & Technology",
    "Communication History",
    "Communication Law & Policy",
    "Computational Methods",
    "Environmental Communication",
    "Ethnicity & Race in Communication",
    "Feminist Scholarship",
    "Game Studies",
    "Global Communication / Social Change",
    "Health Communication",
    "Human-Machine Communication",
    "Information Systems",
    "Instructional & Developmental Communication",
    "Intercultural Communication",
    "Interpersonal Communication",
    "Journalism Studies",
    "Language & Social Interaction",
    "Lesbian, Gay, Bisexual, Transgender & Queer (LGBTQ Studies)",
    "Mass Communication",
    "Mobile Communication",
    "Organizational Communication",
    "Philosophy, Theory & Critique",
    "Political Communication",
    "Popular Media & Culture",
    "Public Relations",
    "Visual Communication Studies",
    "Communication Science & Biology",
    "Intergroup Communication",
    "Media Industry Studies",
    "Public Diplomacy & International Relations",
    "Science Communication",
    "Sport Communication",
]


def test_every_ica_2027_unit_maps_to_one_topic():
    cb = load(CODEBOOK)
    where: dict[str, list[str]] = {}
    for c in cb.variable("primary_topic").categories:
        assert "verify against icahdq.org" not in c.definition, c.code
        if c.code == "other":
            continue
        assert "ICA unit" in c.definition, c.code  # "ICA unit(s): …" or "Not an ICA unit"
        named = c.definition.split("ICA unit", 1)[1]
        for unit in ICA_2027:
            if unit in named:
                where.setdefault(unit, []).append(c.code)
    assert len(ICA_2027) == 34 and sorted(where) == sorted(ICA_2027)
    assert all(len(codes) == 1 for codes in where.values()), where
    assert where["Science Communication"] == ["environment_science"]


def test_coding_columns_and_label():
    cb = load(CODEBOOK)
    assert coding_columns(cb)[:3] == ["primary_topic", "secondary_topic_1", "secondary_topic_2"]
    assert label(cb) == f"commatlas v0.1 {cb.content_hash()}"


def test_cli_codebook(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    assert main(["codebook"]) == 0
    assert f"content hash: {load(CODEBOOK).content_hash()}" in capsys.readouterr().out
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: x\nvariables: []\n")
    assert main(["codebook", "--path", str(bad)]) == 2
    assert "problem" in capsys.readouterr().err


def test_a_bad_codebook_lists_its_problems(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: x\nvariables:\n  - name: v\n    definition: d\n    categories: []\n")
    try:
        load(bad)
    except reliacode.CodebookError as exc:
        assert exc.problems
    else:  # pragma: no cover
        raise AssertionError("expected a CodebookError")

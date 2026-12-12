"""The SJR table (from version 1.2.0 on): SCImago's two fields under CC BY-NC 4.0, by its
permission, and the release check's rules around it. Every journal here is invented."""

from __future__ import annotations

import csv
import json
import re

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from commatlas import card, fields, pack, pack_check
from commatlas.journals import write_journals
from release_data import journal

QUARTILE = re.compile(r"\bQ[1-4]\b")


def test_has_sjr_from_1_2_0_on():
    assert not pack.has_sjr("1.0.0") and not pack.has_sjr("1.1.9")
    assert pack.has_sjr("1.2.0") and pack.has_sjr("1.2.1") and pack.has_sjr("2.0.0")


def test_the_sjr_rows_follow_the_journal_list(tmp_path):
    path = tmp_path / "journals.csv"
    write_journals(
        path,
        [
            journal("In, with a quartile", "0021-9916", "S1"),
            journal("In, no quartile", "0360-3989", "S2", sjr_quartile=""),
            journal(
                "A seed outside SJR",
                "1050-3293",
                "S3",
                origin="seed",
                association="ICA",
                sjr_edition="",
                sjr_quartile="",
                sjr_rank="",
            ),
            journal("Unmatched", "", "", include="no", tag_scope="", sjr_quartile="Q4"),
        ],
    )
    rows = pack.build_sjr(path).to_pylist()
    assert [r["name"] for r in rows] == [
        "In, with a quartile",
        "In, no quartile",
        "A seed outside SJR",
        "Unmatched",
    ]
    assert [r["in_sjr_communication"] for r in rows] == [1, 1, 0, 1]
    assert [r["sjr_quartile"] for r in rows] == ["Q2", None, None, "Q4"]
    assert {r["sjr_edition"] for r in rows} == {"2025"}
    assert rows[0]["journal_key"] == "0021-9916" and rows[0]["openalex_source_id"] == "S1"
    assert rows[3]["journal_key"] is None and rows[3]["issn_l"] is None
    assert "sjr_rank" not in rows[0] and not any("rank" in k for k in rows[0])


def test_another_edition_needs_scimagos_permission_again(tmp_path):
    path = tmp_path / "journals.csv"
    write_journals(path, [journal("J", "0021-9916", "S1", sjr_edition="2026")])
    with pytest.raises(pack.PackError, match="2025 edition only"):
        pack.build_sjr(path)


def test_the_catalogue_gives_scimagos_fields_cc_by_nc_and_the_ids_cc0():
    lic = {f.name: f.license for f in fields.CATALOGUE["sjr"]}
    assert {k for k, v in lic.items() if v == fields.CC_BY_NC} == set(fields.SJR_FIELDS)
    assert {k for k, v in lic.items() if v == fields.CC0} == {
        "name",
        "journal_key",
        "openalex_source_id",
        "issn_l",
    }


def build_120(mini):
    paths, inputs = mini
    manifest = pack.build(paths, version="1.2.0", inputs=inputs, log=lambda *_: None)
    return paths, inputs, manifest, pack.release_dir(paths.data, "1.2.0")


def test_a_1_2_0_pack_carries_the_sjr_table_and_passes(mini):
    _, inputs, manifest, out = build_120(mini)
    assert manifest["configs"][-1] == "sjr" and "sjr" in card.configs_yaml(manifest["configs"])
    assert manifest["facts"]["sjr"] == {
        "rows": 4,
        "in_category": 3,
        "with_quartile": 3,
        "edition": "2025",
    }
    assert (out / "sjr.parquet").exists() and (out / "sjr.csv.gz").exists()
    failures, _ = pack_check.check(out, inputs)
    assert failures == [], failures
    # fields.csv: the sjr rows, the SCImago fields CC BY-NC 4.0, the ids CC0
    with (out / "fields.csv").open(newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if r["table"] == "sjr"]
    assert [r["license"] for r in rows] == ["CC0-1.0"] * 4 + ["CC-BY-NC-4.0"] * 3
    # LICENSES.md and the card: the row, the CC0 line, the citation; no quartile written out
    licenses = (out / "LICENSES.md").read_text(encoding="utf-8")
    assert pack_check.SJR_LICENSE_ROW in licenses
    assert "https://creativecommons.org/licenses/by-nc/4.0/" in licenses
    assert "`journal_origin` (`sjr`), records CommAtlas's own selection rule" in licenses
    assert "No SJR rank and no SJR value" in licenses
    text = (out / "README.md").read_text(encoding="utf-8")
    assert "## The SJR table" in text and f"> {pack.SCIMAGO_CITATION}" in text
    assert "No table carries a rank or an SJR value" in text
    assert "`rebuild_sjr.py` adds the rank and the SJR value" in text
    assert "has been\nrequested" not in text  # the old paragraph is gone
    for name in ("README.md", "LICENSES.md", "manifest.json"):
        assert not QUARTILE.search((out / name).read_text(encoding="utf-8")), name


def test_the_check_refuses_a_quartile_elsewhere_a_rank_and_another_license(mini):
    _, inputs, _, out = build_120(mini)
    # a quartile in another table, a rank column anywhere, the sjr table's own columns allowed
    journals = pq.read_table(out / "journals.parquet")
    bad = journals.set_column(
        journals.schema.get_field_index("tag_scope_reason"),
        "tag_scope_reason",
        pa.array(["Q1 in SJR"] * journals.num_rows),
    )
    assert any("tag_scope_reason" in p for p in pack_check.sjr_cell_problems("journals", bad))
    sjr = pq.read_table(out / "sjr.parquet")
    assert pack_check.sjr_cell_problems("sjr", sjr) == []
    ranked = sjr.append_column("sjr_rank", pa.array(["7"] * sjr.num_rows))
    assert any("rank or SJR value column" in p for p in pack_check.sjr_cell_problems("sjr", ranked))
    valued = sjr.append_column("sjr_value", pa.array([1.5] * sjr.num_rows))
    assert any("sjr_value" in p for p in pack_check.sjr_cell_problems("sjr", valued))
    # a quartile that is not data/journals.csv's
    rows = sjr.to_pylist()
    rows[0]["sjr_quartile"] = "Q3"  # Journal A is Q1 in the list
    moved = pa.Table.from_pylist(rows, schema=fields.schema("sjr"))
    problems = pack_check.sjr_table_problems(inputs.journals, moved, journals)
    assert any("sjr_quartile differs" in p for p in problems)
    # the table under another license, in LICENSES.md or in fields.csv
    lic = out / "LICENSES.md"
    lic.write_text(lic.read_text().replace("**CC BY-NC 4.0** as a whole", "**CC BY 4.0**"))
    assert any("CC BY-NC 4.0" in p for p in pack_check.sjr_license_problems(out))
    fcsv = out / "fields.csv"
    fcsv.write_text(fcsv.read_text().replace("CC-BY-NC-4.0", "CC-BY-4.0"))
    assert any("fields.csv" in p for p in pack_check.sjr_license_problems(out))


def test_fields_csv_may_write_out_the_quartiles_once_only(mini):
    *_, out = build_120(mini)
    fcsv = out / "fields.csv"
    assert pack_check.text_file_problems(fcsv) == []
    fcsv.write_text(fcsv.read_text() + "works,x,1,string,ranked Q3,,,CC0-1.0\n")
    assert any("quartile" in p for p in pack_check.text_file_problems(fcsv))


def test_the_sjr_table_is_there_exactly_from_1_2_0_on(mini):
    paths, inputs = mini
    pack.build(paths, inputs=inputs, log=lambda *_: None)
    out = pack.release_dir(paths.data)
    manifest = json.loads((out / "manifest.json").read_text())
    assert "sjr" not in manifest["configs"] and not (out / "sjr.parquet").exists()
    assert pack_check.check(out, inputs)[0] == []
    manifest["version"] = "1.2.0"
    (out / "manifest.json").write_text(json.dumps(manifest))
    assert (
        "the SJR table must be there exactly from version 1.2.0 on"
        in pack_check.check(out, inputs)[0]
    )


def test_an_older_card_and_licenses_keep_their_words(mini):
    paths, inputs = mini
    pack.build(paths, inputs=inputs, log=lambda *_: None)
    out = pack.release_dir(paths.data)
    text = (out / "README.md").read_text(encoding="utf-8")
    assert "**No SJR quartile, rank or value.**" in text and "has no SJR table" in text
    assert "`sjr." not in text

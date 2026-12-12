"""The description of a version's Zenodo record, rendered from its manifest.

``tests/data/manifest_1.1.0.json`` is version 1.1.0's published manifest (counts, hashes and
file names; no id, title or abstract), and ``tests/data/zenodo_1.1.0_description.html`` the
description on 1.1.0's Zenodo record (24723625), read signed out on 2026-12-12."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from commatlas import zenodo_text
from commatlas.cli import main

DATA = Path(__file__).with_name("data")


def manifest_110() -> dict:
    return json.loads((DATA / "manifest_1.1.0.json").read_text(encoding="utf-8"))


def test_1_1_0s_manifest_renders_to_the_text_on_its_record():
    want = (DATA / "zenodo_1.1.0_description.html").read_text(encoding="utf-8")
    assert zenodo_text.render(manifest_110()) == want


def test_a_later_monthly_minor_and_a_carried_one():
    m = copy.deepcopy(manifest_110())
    m["version"] = "1.3.0"
    m["update"]["previous_version"] = m["previous_version"] = "1.2.0"
    m["update"]["run_date"] = "2027-03-12"
    assert "Version 1.3.0 is the monthly update of 2027-03-12, compared with version 1.2.0" in (
        zenodo_text.render(m)
    )
    c = copy.deepcopy(manifest_110())
    c.update(version="1.2.0", carries="1.1.1")
    c["configs"] = [*c["configs"][:-1], "sjr", "gold"]
    c["update"]["previous_version"] = "1.1.0"
    c["update"]["run_date"] = "2026-12-12"
    text = zenodo_text.render(c)
    assert "Version 1.2.0 holds version 1.1.1's data, the monthly update of 2026-12-12" in text
    assert "since version 1.1.0, the last version on Zenodo." in text
    assert "(works, journals, exclusions, reliability, changes and gold, each" in text
    assert "and the SJR table under CC BY-NC 4.0 (as Parquet and as gzipped CSV)" in text
    assert "under CC BY 4.0, but for the SJR table" in text
    assert "SJR - SCImago Journal &amp; Country Rank" in text and text.count("<p>") == 4


def test_the_command_reads_the_packs_manifest(tmp_path, capsys):
    root = tmp_path / "release"
    (root / "1.1.0").mkdir(parents=True)
    (root / "1.1.0" / "manifest.json").write_text(json.dumps(manifest_110()), encoding="utf-8")
    out = tmp_path / "d.html"
    args = ["release", "zenodo-description", "--version", "1.1.0", "--pack-root", str(root)]
    assert main([*args, "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == (DATA / "zenodo_1.1.0_description.html").read_text(
        encoding="utf-8"
    )
    assert main([*args[:3], "9.9.9", *args[4:]]) == 2

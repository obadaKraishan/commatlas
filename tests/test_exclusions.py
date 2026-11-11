import pytest

from commatlas.exclusions import (
    COLUMNS,
    Exclusion,
    ExclusionIndex,
    ExclusionsError,
    check_exclusions,
    load_exclusions,
    replace_rules,
    write_exclusions,
)


def ex(work="", source="", rule="rule_a", reason="a short reason"):
    return Exclusion(work, source, rule, reason)


def test_a_missing_file_means_no_exclusions(tmp_path):
    assert load_exclusions(tmp_path / "none.csv") == []


def test_round_trip_is_sorted_by_rule_then_id(tmp_path):
    path = tmp_path / "exclusions.csv"
    rows = [ex(work="W2", rule="rule_b"), ex(source="S9"), ex(work="W1")]
    write_exclusions(path, rows)
    assert path.read_text().splitlines()[0] == ",".join(COLUMNS)
    assert load_exclusions(path) == [ex(work="W1"), ex(source="S9"), ex(work="W2", rule="rule_b")]


def test_problems_are_listed_with_line_numbers():
    rows = [
        ex(work="W1", source="S1"),
        ex(),
        ex(work="X1"),
        ex(source="1234"),
        ex(work="W5", rule="Bad Rule"),
        ex(work="W6", reason=""),
        ex(work="W7"),
        ex(work="W7"),
    ]
    text = "\n".join(check_exclusions(rows))
    assert "line 2: fill exactly one of work_id and source_id" in text
    assert "line 3: fill exactly one of work_id and source_id" in text
    assert "line 4: work_id 'X1' is not like W123" in text
    assert "line 5: source_id '1234' is not like S123" in text
    assert "line 6: rule 'Bad Rule' is not a lower-case name" in text
    assert "line 7: the reason is empty" in text
    assert "line 9: W7 under rule rule_a is also on line 8" in text


def test_a_bad_file_is_refused(tmp_path):
    path = tmp_path / "exclusions.csv"
    path.write_text("work_id,rule\nW1,x\n")
    with pytest.raises(ExclusionsError, match="expected exactly"):
        load_exclusions(path)
    path.write_text("work_id,source_id,rule,reason\nW1,S1,x,y\n")
    with pytest.raises(ExclusionsError, match="exactly one"):
        load_exclusions(path)
    assert load_exclusions(path, strict=False)[0].work_id == "W1"
    with pytest.raises(ExclusionsError):
        write_exclusions(path, [ex(work="W1", source="S1")])


def test_replace_rules_keeps_other_rules():
    existing = [ex(work="W1", rule="auto"), ex(work="W2", rule="by_hand")]
    new = [ex(work="W3", rule="auto")]
    assert replace_rules(existing, new, {"auto"}) == [ex(work="W2", rule="by_hand"), new[0]]
    with pytest.raises(ValueError, match="not being replaced"):
        replace_rules(existing, [ex(work="W4", rule="other")], {"auto"})


def test_index_matches_works_and_sources():
    index = ExclusionIndex([ex(work="W1", rule="r1"), ex(source="S5", rule="r2"), ex(work="W1")])
    assert index.rules_for("W1", "S1") == ["r1", "rule_a"]
    assert index.rules_for("W2", "S5") == ["r2"]
    assert index.rules_for("W2", None, "S5") == ["r2"]
    assert index.rules_for("W3", "S3") == []

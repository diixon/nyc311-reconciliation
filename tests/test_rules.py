"""The rule registry is data, so these tests are about the data being well formed."""
from pathlib import Path

import pytest

from nyc311 import rules

RULES_PATH = Path(__file__).resolve().parent.parent / "config" / "rules.yml"


def test_every_rule_is_well_formed():
    registry = rules.load(RULES_PATH)
    assert len(registry) >= 10
    assert len({rule.id for rule in registry}) == len(registry)
    for rule in registry:
        assert rule.action in ("reject", "repair", "flag")
        assert rule.predicate.strip()
        assert rule.field.strip()
        if rule.action == "repair":
            assert rule.repair, f"{rule.id} repairs nothing"


def test_match_cte_has_one_column_per_rule():
    registry = rules.load(RULES_PATH)
    sql = rules.match_cte(registry)
    for rule in registry:
        assert rule.flag_column in sql
    assert sql.count("case when") == len(registry)


def test_a_duplicate_rule_id_is_refused(tmp_path):
    bad = tmp_path / "rules.yml"
    bad.write_text(
        "rules:\n"
        "  - id: R01\n    field: a\n    action: flag\n    description: x\n    predicate: '1=1'\n"
        "  - id: R01\n    field: b\n    action: flag\n    description: y\n    predicate: '1=0'\n",
        encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate rule id"):
        rules.load(bad)


def test_a_repair_rule_without_an_expression_is_refused(tmp_path):
    bad = tmp_path / "rules.yml"
    bad.write_text(
        "rules:\n  - id: R01\n    field: a\n    action: repair\n    description: x\n    predicate: '1=1'\n",
        encoding="utf-8")
    with pytest.raises(ValueError, match="repairs nothing|no repair expression"):
        rules.load(bad)

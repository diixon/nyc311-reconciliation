"""The rule registry: config/rules.yml turned into SQL.

A rule is data (id, field, action, predicate, optional repair). The pipeline builds one
`case when <predicate> then 1 else 0 end` per rule and works from that, so adding a rule is a
config change. Predicates are repo-owned configuration, never user input.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

ACTIONS = ("reject", "repair", "flag")


@dataclass(frozen=True)
class Rule:
    id: str
    field: str
    action: str
    description: str
    predicate: str
    repair: tuple[tuple[str, str], ...] = ()

    @property
    def flag_column(self) -> str:
        return f"m_{self.id}"


def load(path: Path) -> list[Rule]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    rules: list[Rule] = []
    seen: set[str] = set()
    for item in raw["rules"]:
        if item["id"] in seen:
            raise ValueError(f"duplicate rule id {item['id']} in {path}")
        seen.add(item["id"])
        if item["action"] not in ACTIONS:
            raise ValueError(f"rule {item['id']} has unknown action {item['action']}")
        repair: list[tuple[str, str]] = []
        if item["action"] == "repair":
            if not item.get("repair"):
                raise ValueError(f"repair rule {item['id']} has no repair expression")
            for part in item["repair"].split(","):
                column, _, expression = part.partition("=")
                repair.append((column.strip(), expression.strip()))
        rules.append(Rule(id=item["id"], field=item["field"], action=item["action"],
                          description=item["description"], predicate=item["predicate"],
                          repair=tuple(repair)))
    return rules


def by_action(rules: list[Rule], action: str) -> list[Rule]:
    return [rule for rule in rules if rule.action == action]


def match_cte(rules: list[Rule]) -> str:
    """One row per staged record with a 0/1 column per rule."""
    columns = ",\n           ".join(
        f"case when ({rule.predicate}) then 1 else 0 end as {rule.flag_column}" for rule in rules
    )
    return ("select s.stg_id,\n           " + columns +
            "\n      from stg.requests s\n     where s.run_id = :run_id")

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from onto_check import check_cq, check_structure, check_vocab, main  # noqa: E402


def ent(name, *props, keys=("ext_id",)):
    return {"name": name, "id_keys": list(keys),
            "properties": [{"name": "ext_id", "type": "string", "required": True},
                           *[{"name": p, "type": "string"} for p in props]]}


def rel(name, f, t, *props, aliases=()):
    r = {"name": name, "from": f, "to": t, "properties": [{"name": p, "type": "string"} for p in props]}
    if aliases:
        r["extract_hints"] = {"aliases": list(aliases)}
    return r


ONT = {
    "ontology_version": "0.2.0",
    "entities": [ent("Person", "name"), ent("Organization", "name"), ent("CorporateEvent", "kind")],
    "relationships": [
        rel("OFFICER_OF", "Person", "Organization", "position", "status"),
        rel("HOLDS_STAKE", "Organization", "Organization", aliases=["HOLDS_STAKE"]),
        rel("PERSON_HOLDS_STAKE", "Person", "Organization", aliases=["HOLDS_STAKE"]),
        rel("ORG_PARTICIPATES_IN", "Organization", "CorporateEvent", "role", aliases=["PARTICIPATES_IN"]),
    ],
}

SCHEMA = {
    "entity_types": {"Person": "", "Organization": "", "CorporateEvent": ""},
    "relations": {
        "OFFICER_OF": {"from": ["Person"], "to": ["Organization"], "roles": [],
                       "props": {"status": ["현직", "전직"], "position": None}, "def": ""},
        "HOLDS_STAKE": {"from": ["Person", "Organization"], "to": ["Organization"], "roles": [], "def": ""},
    },
}


def test_structure_reports_compiler_validation_errors():
    assert check_structure(ONT) == []
    bad = {**ONT, "entities": [ent("person")]}
    msgs = check_structure(bad)
    assert len(msgs) == 1 and "person" in msgs[0]


def test_vocab_is_aligned_when_every_type_pair_and_prop_has_a_home():
    assert check_vocab(ONT, SCHEMA) == []


def test_vocab_flags_missing_entity_relation_domain_and_prop():
    onto = {**ONT, "entities": [e for e in ONT["entities"] if e["name"] != "CorporateEvent"],
            "relationships": [r for r in ONT["relationships"] if r["name"] != "PERSON_HOLDS_STAKE"]}
    onto["relationships"][0] = rel("OFFICER_OF", "Person", "Organization", "position")  # status 없음
    problems = check_vocab(onto, SCHEMA)
    assert any("CorporateEvent" in p for p in problems)
    assert any("HOLDS_STAKE" in p and "Person" in p for p in problems)  # 다중 도메인 한쪽 누락
    assert any("OFFICER_OF.status" in p for p in problems)


def test_vocab_roles_need_a_role_property():
    schema = {"entity_types": {"Organization": "", "CorporateEvent": ""},
              "relations": {"PARTICIPATES_IN": {"from": ["Organization"], "to": ["CorporateEvent"],
                                                "roles": ["존속", "소멸"], "def": ""}}}
    assert check_vocab(ONT, schema) == []
    onto = {**ONT, "relationships": [rel("ORG_PARTICIPATES_IN", "Organization", "CorporateEvent",
                                         aliases=["PARTICIPATES_IN"])]}
    assert any("ORG_PARTICIPATES_IN.role" in p for p in check_vocab(onto, schema))


def test_cq_coverage_lists_missing_tokens_and_out_of_graph():
    cq = {"CQ-01": ["Person", "OFFICER_OF.position"],
          "CQ-02": ["Person", "OFFICER_OF.resigned_at"],
          "CQ-03": ["Filing", "AMENDS"],
          "CQ-21": None}
    r = check_cq(ONT, cq)
    assert r["covered"] == ["CQ-01"]
    assert r["missing"] == {"CQ-02": ["OFFICER_OF.resigned_at"], "CQ-03": ["Filing", "AMENDS"]}
    assert r["out_of_graph"] == ["CQ-21"]


def test_cli_returns_nonzero_on_problems(tmp_path, capsys):
    import json
    import yaml

    (tmp_path / "o.yaml").write_text(yaml.safe_dump(ONT, allow_unicode=True), encoding="utf-8")
    (tmp_path / "s.json").write_text(json.dumps(SCHEMA, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "c.json").write_text(json.dumps({"CQ-01": ["Person"], "CQ-02": ["Filing"]}), encoding="utf-8")
    assert main([str(tmp_path / "o.yaml"), "--schema", str(tmp_path / "s.json")]) == 0
    assert main([str(tmp_path / "o.yaml"), "--cq", str(tmp_path / "c.json")]) == 1
    out = capsys.readouterr().out
    assert "CQ-02" in out and "1/2" in out

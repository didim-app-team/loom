import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from gold_eval import evaluate, same_triple  # noqa: E402


def t(s, p, o, role=None, gate="pass"):
    return {"subject": s, "predicate": p, "object": o, "role": role, "gate": gate}


def g(s, p, o, role=None):
    return {"s": s, "p": p, "o": o, "role": role}


def test_same_triple_normalizes_names_and_allows_event_name_containment():
    assert same_triple(t("아시아나항공(주)", "ABSORBED_BY", "(주)대한항공"), g("아시아나항공", "ABSORBED_BY", "대한항공"))
    assert same_triple(t("메디포스트(주)", "PARTICIPATES_IN", "소규모합병", "존속"),
                       g("메디포스트", "PARTICIPATES_IN", "합병", "존속"))
    assert not same_triple(t("메디포스트", "PARTICIPATES_IN", "합병", "소멸"), g("메디포스트", "PARTICIPATES_IN", "합병", "존속"))
    assert not same_triple(t("대한항공", "ABSORBED_BY", "아시아나항공"), g("아시아나항공", "ABSORBED_BY", "대한항공"))
    assert not same_triple(t("김", "OFFICER_OF", "가"), g("김", "HOLDS_STAKE", "가"))


def test_evaluate_reports_precision_by_gate_and_recall_against_gold():
    preds = {"c1": [t("A사", "R", "B사"), t("A사", "R", "C사", gate="review"), t("X", "R", "Y", gate="cooccur")],
             "c2": []}
    gold = {"c1": [g("A사", "R", "B사"), g("A사", "R", "D사")], "c2": [g("E", "R", "F")]}
    m = evaluate(preds, gold)
    assert m["pass"] == {"n": 1, "correct": 1, "precision": 1.0}
    assert m["review"] == {"n": 1, "correct": 0, "precision": 0.0}
    assert m["gold"] == 3
    assert m["recall_pass"] == round(1 / 3, 3) and m["recall_pass_review"] == round(1 / 3, 3)
    assert m["f1_pass"] == round(2 * 1.0 * (1 / 3) / (1.0 + 1 / 3), 3)


def test_restrict_drops_gold_predicates_outside_schema_and_errors_lists_misses():
    from gold_eval import errors, restrict

    gold = {"c": [g("A", "R", "B"), g("A", "NEW", "B")]}
    assert restrict(gold, {"R"}) == {"c": [g("A", "R", "B")]}
    e = errors({"c": [t("A", "R", "X")]}, {"c": [g("A", "R", "B")]})
    assert e == [{"chunk_id": "c", "kind": "fp", "triple": t("A", "R", "X")},
                 {"chunk_id": "c", "kind": "fn", "triple": g("A", "R", "B")}]


def test_gold_names_may_list_aliases():
    assert same_triple(t("에어서울", "P", "임대차 연장 계약", "계약당사자"), g("에어서울", "P", ["리스", "임대차"], "계약당사자"))


def test_duplicate_predictions_are_scored_once_keeping_pass():
    preds = {"c": [t("A", "R", "B", gate="review"), t("A(주)", "R", "B"), t("X", "R", "Y", gate="review")]}
    m = evaluate(preds, {"c": [g("A", "R", "B")]})
    assert m["pass"] == {"n": 1, "correct": 1, "precision": 1.0}
    assert m["review"] == {"n": 1, "correct": 0, "precision": 0.0}


def test_gold_triple_is_matched_at_most_once():
    preds = {"c": [t("A", "R", "B"), t("A사", "R", "B")]}
    m = evaluate(preds, {"c": [g("A", "R", "B")]})
    assert m["pass"] == {"n": 2, "correct": 1, "precision": 0.5}


def test_evaluate_measures_direction_and_role_error_rates():
    preds = {
        "c1": [
            t("대한항공", "ABSORBED_BY", "아시아나항공"),  # 역방향 오류
            t("이뮤니크", "ABSORBED_BY", "메디포스트"),    # 정방향 정답
            t("아시아나항공", "PARTICIPATES_IN", "합병", role="존속"),  # role 오류 (정답: 소멸)
            t("메디포스트", "PARTICIPATES_IN", "합병", role="존속"),    # role 정답
        ]
    }
    gold = {
        "c1": [
            g("아시아나항공", "ABSORBED_BY", "대한항공"),
            g("이뮤니크", "ABSORBED_BY", "메디포스트"),
            g("아시아나항공", "PARTICIPATES_IN", "합병", role="소멸"),
            g("메디포스트", "PARTICIPATES_IN", "합병", role="존속"),
        ]
    }
    m = evaluate(preds, gold)
    assert m["direction_errors"] == 1
    assert m["direction_error_rate"] == 0.25  # 1 / 4 evaluated predictions
    assert m["role_errors"] == 1
    assert m["role_error_rate"] == 0.5        # 1 / 2 role-bearing predictions


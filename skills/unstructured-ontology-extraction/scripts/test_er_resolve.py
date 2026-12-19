import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from er_resolve import (  # noqa: E402
    candidate_pairs,
    exact_clusters,
    judge_pair,
    normalize_name,
    pair_metrics,
    resolve,
    to_records,
)


def test_normalize_strips_legal_form_space_case_and_punctuation():
    assert normalize_name("(주) 대한항공") == "대한항공"
    assert normalize_name("아시아나항공㈜") == "아시아나항공"
    assert normalize_name("엔에이치투자증권(주 )") == "엔에이치투자증권"
    assert normalize_name("키움증권 주식회사") == "키움증권"
    assert normalize_name("Suncor Energy Inc.") == "suncorenergyinc"
    assert normalize_name("한앤코에어서비스홀딩스 유한회사") == "한앤코에어서비스홀딩스"


def test_exact_clusters_group_by_normalized_name_and_keep_all_aliases():
    cl = exact_clusters(["(주)진에어", "㈜진에어", "주식회사 진에어", "에어부산(주)", "(주)진에어"])
    by = {c["canonical_norm"]: c for c in cl}
    assert set(by) == {"진에어", "에어부산"}
    assert by["진에어"]["aliases"] == ["(주)진에어", "㈜진에어", "주식회사 진에어"]  # 중복 제거·순서 유지


def vec(d):
    return d


def test_candidate_pairs_only_between_clusters_above_threshold():
    cl = exact_clusters(["한앤코에어서비스홀딩스", "한앤코에어홀딩스서비스", "대한항공"])
    emb = {"한앤코에어서비스홀딩스": [1.0, 0.0], "한앤코에어홀딩스서비스": [0.99, 0.14], "대한항공": [0.0, 1.0]}
    pairs = candidate_pairs(cl, lambda names: [emb[n] for n in names], low=0.9)
    assert [(a, b) for a, b, _ in pairs] == [(0, 1)]
    assert pairs[0][2] > 0.9


def test_judge_pair_parses_decision_and_defaults_to_different_on_garbage():
    def chat_for(reply):
        return lambda messages, fmt=None: {"content": reply, "prompt_tokens": 1, "out_tokens": 1}

    same = json.dumps({"same": True, "reason": "표기 차이"})
    assert judge_pair("A", "B", chat_for(same))["same"] is True
    assert judge_pair("A", "B", chat_for("not json"))["same"] is False


def test_resolve_merges_judged_same_and_marks_pending_for_judged_different():
    names = ["(주)진에어", "㈜진에어", "에어부산(주)", "에어부산 주식회사", "한앤코에어서비스홀딩스", "한앤코에어홀딩스서비스"]
    emb = {"진에어": [1.0, 0.0, 0.0], "에어부산": [0.0, 1.0, 0.0],
           "한앤코에어서비스홀딩스": [0.0, 0.0, 1.0], "한앤코에어홀딩스서비스": [0.0, 0.14, 0.99]}

    def embed(ns):
        return [emb[n] for n in ns]

    def chat(messages, fmt=None):
        same = "서비스홀딩스" in messages[-1]["content"] and "홀딩스서비스" in messages[-1]["content"]
        return {"content": json.dumps({"same": False if same else True, "reason": "r"}),
                "prompt_tokens": 1, "out_tokens": 1}

    out = resolve(names, embed, chat, low=0.9)
    sizes = sorted(len(c["aliases"]) for c in out["clusters"])
    assert sizes == [1, 1, 2, 2]  # 진에어·에어부산 표기 병합, 한앤코 둘은 분리
    assert out["judged"] == 1 and out["merged_by_judge"] == 0
    recs = to_records(out["clusters"], "Organization")
    assert {r["method"] for r in recs} == {"exact"}
    assert all(r["status"] == "merged" for r in recs)


def test_pair_metrics_precision_recall_over_mention_pairs():
    gold = [["a", "b", "c"], ["d"], ["e", "f"]]
    pred = [["a", "b"], ["c", "d"], ["e", "f"]]
    m = pair_metrics(pred, gold)
    assert m["tp"] == 2 and m["fp"] == 1 and m["fn"] == 2
    assert round(m["precision"], 3) == 0.667 and round(m["recall"], 3) == 0.5


def test_pair_metrics_ignores_uncertain_mentions():
    gold = [["a", "b"]]
    pred = [["a", "b", "u"], ["v"]]
    m = pair_metrics(pred, gold, ignore={"u", "v"})
    assert (m["tp"], m["fp"], m["fn"]) == (1, 0, 0)


def test_pair_metrics_ignores_uncertain_pairs_only():
    gold = [["a", "b"]]
    pred = [["a", "b", "c"]]  # (a,c),(b,c)는 오류지만 (a,b)=정답, (b,c)만 불확실로 제외
    m = pair_metrics(pred, gold, ignore_pairs=[("b", "c")])
    assert (m["tp"], m["fp"]) == (1, 1)


def test_resolve_review_mode_keeps_judged_same_pairs_separate_but_flagged():
    names = ["에어부산", "에어부산 이사회"]
    emb = {"에어부산": [1.0, 0.0], "에어부산이사회": [0.99, 0.14]}

    def chat(messages, fmt=None):
        return {"content": json.dumps({"same": True, "confidence": "high", "reason": "r"}),
                "prompt_tokens": 1, "out_tokens": 1}

    out = resolve(names, lambda ns: [emb[n] for n in ns], chat, low=0.9, auto_merge=False)
    assert len(out["clusters"]) == 2 and out["merged_by_judge"] == 0
    assert {c["status"] for c in out["clusters"]} == {"PendingReview"}
    assert out["review_pairs"] == [["에어부산", "에어부산 이사회"]]

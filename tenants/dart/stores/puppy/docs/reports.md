# 정기보고 DS002 → `dart` 유형 테이블

상장사 `corp_master.stock_code <> ''`에 대해 회사 1회×API 1회로 받는다. 기본 `bsns_year`는 전년도, `reprt_code`는 `11011`(사업보고서).

| API | 테이블 |
|-----|--------|
| `exctvSttus` | `dart.exctv` |
| `hyslrSttus` | `dart.major_holder` |
| `accnutAdtorNmNdAdtOpinion` | `dart.audit_opinion` |
| `otrCprInvstmntSttus` | `dart.other_corp_invest` |

진행표 `dart.report_fetch` (`corp_code`,`api`,`bsns_year`,`reprt_code`). `013`은 빈 결과로 기록하고, `020`이면 그때까지 flush 후 종료한다.

```bash
.venv/bin/python -m pipeline.opendart.reports --apply-kubectl
```

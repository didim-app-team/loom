# dart / store hydra — PLAN

테넌트 `dart`의 **Hydra 스토어**에서 Open DART 샘플을 검증하는 계획.  
설계: [DESIGN.md](DESIGN.md). 수집 사용법: [data/README.md](../../../../data/README.md).  
형제 스토어(Puppy): [../puppy/PLAN.md](../puppy/PLAN.md).  
루트 계약·일정 문서에는 이 작업을 펼치지 않는다.

## 결정

| 항목 | 내용 |
|------|------|
| 테넌트 | `dart` (`tenants/dart/ontology.yaml` SSOT) |
| 스토어 | `store_id: hydra`, `backend: hydra` |
| 온톨로지 | `tenants/dart/ontology.yaml` `0.4.0` (엔티티 12 · 관계 21, 임원=`OFFICER_OF`; 재무 6타입·관계 6개는 puppy 호스팅) |
| 데이터 | Open DART 정형 JSON + 공시 원문. Hydra Pipeline |
| Puppy | 동일 테넌트 `stores/puppy` (교차 조인·다홉은 MCP M8) |
| `demo` | 단일 hydra store 스모크 테넌트. DART 원천은 `dart` |

## 범위

포함:

- `sources.yaml` 샘플 범위로 Open DART 수집 (`fetch-source`)
- 정형 API → ingest `fields` (규칙 추출)
- 공시 원문 → ingest `text` (LLM 스키마 추출)
- Hydra Stage1: ingest → extract → normalize → ER 밴드 → 관측
- MCP는 테넌트 `dart` 핀 (To-Be: 멀티 스토어; As-Is: hydra 백엔드 단일)

제외:

- PuppyGraph / `puppy-postgres` 적재 (`stores/puppy`)
- Hydra `loom` 인덱스를 Puppy 원천으로 쓰기
- Canonical 확장(재무·Document·날짜 타입) — 필요해지면 테넌트 ontology부터
- 과거 전 기간 대량 수집. 당일 공시 목록·원문은 [today-filings](../puppy/docs/today-filings.md)

## 순서

1. 정형 샘플 유지 — `company` · `exctvSttus` → `Person`/`Organization`/`OFFICER_OF` (`fields`)
2. 비정형 추가 — 오늘 `list.json`으로 `rcept_no`를 고르고 `document.xml` 원문을 `text`에 넣기. 상세: [../puppy/docs/today-filings.md](../puppy/docs/today-filings.md)
3. 추출 경로 C 확인 — 규칙은 `fields` 우선, 원문만 LLM, 실패는 `:PendingReview`
4. ER·Active·관측 — `store_id=hydra` 스코프 (런타임 이전은 M7; As-Is는 구 `tenant_id` 가능)

## 검증

- Pipeline 배치 1회 · pending/Active 관측
- MCP list / search / run_cypher (테넌트 `dart` · ontology `0.1.0`)

## 수집·적재 로드맵 (2026-12-20)

현황: 정형(`company`·`exctvSttus`·`majorstock`·`fnltt`)은 puppy 쪽으로 수집 완료. hydra 전용 데이터(`Security`·`BusinessGroup`·`SUBSIDIARY_OF`·`ABSORBED_BY`·`MEMBER_OF_GROUP`·`AUDITED_BY`·`ISSUED`·`AMENDS`·`CONCERNS_SECURITY`)는 공시 원문에서만 나오며, 원문은 표본 456건·gold 30 트리플뿐이다. `fetch-source`의 `list`·`document.xml` 연결(H0)은 2026-12-20 구현, `catalog.yaml` `mappings`는 비어 있다. 입력 보고서: `data/opendart/reports/opendart-extraction.md`(§3 매핑·§3H gold) · `opendart-profile.md`(우선순위표, 로컬).

| 단계 | 내용 | 완료 기준 (Step → Verify) |
|------|------|--------------------------|
| H0 | `fetch-source`에 `list`(기간·`corp_cls`·`pblntf_ty`)와 `document.xml` ZIP 연결. 이미 받은 `rcept_no`는 건너뛰고(재개), `020`이면 중단·보존 | fixture 테스트(목록 N건→ZIP dump N건, 재실행 시 0건 추가, `020` 중단) 통과 → live 소량 1회 |
| H1 | 결정적 층: D002·E005(코드 매핑, LLM 없음) → `mappings` 작성 → 적재. **완료(2026-12-20): E005(`12020`, 해임 `DSM_*`·선임 `ELC_*`) 121건 + D002(`00634`, 임원 `OFFICER_OF` 직위·등기·선임일·퇴임일 + 주요주주 `PERSON_HOLDS_STAKE`·`HOLDS_STAKE` 역할만, 수량·비율은 puppy 정본이라 제외) 3,713건 수집·적재 완료(Hydra Active 총 7,653 노드·7,278 엣지, `pending_count=0`, 재실행 멱등 확인)** **추가(2026-12-21, 매핑·테스트만 — 적재 전):** 서식별 표본 50건(`data/opendart/scripts/form_sample_fetch.py`, 최근 3개월)으로 A001~A003(`11011`·`11012`·`11013` 공유: 임원 `OFFICER_OF` 직위·등기·상근·임기만료 · 계열 `BusinessGroup`+`MEMBER_OF_GROUP`(계열사 키 = 법인등록번호, 해외 등록번호 제외) · 당기 감사인 `AUDITED_BY`(감사인 키 = 정규화 이름)) · D001(`00636`·`00637`: 보고자 지분 관계·사유 + 특별관계자 `HOLDS_STAKE`/`PERSON_HOLDS_STAKE`(`holder_role=특별관계자`)·`RELATED_PERSON`, 수량·보유목적은 puppy 정본). B001 합병 결정(`11344`: `CorporateEvent{kind=합병}` + 보고자·상대 회사 `ORG_PARTICIPATES_IN`(상대 키 = 정규화 이름). 존속·소멸은 서술에만 있어 `ABSORBED_BY`는 H3) · F001/F002 감사보고서(`00760`·`00761`: 머리 `SUMMARY/EXTRACTION`의 `AUDIT_CIK`(감사법인 고유번호) → `AUDITED_BY`, 의견 코드 원값). 대조(`docmap_check.py`, 본문 XML 기준): A 175건 임원 행 2,017 → `OFFICER_OF` 2,015(생년월 없는 2행 제외) · D001 100 · D002 50 · E005 50 · 합병 50 · 감사 75건 모두 파싱 실패 0. 파서 보강: 꺾쇠 텍스트(`<NICE 신용평가 …>`)·ENG 속성 따옴표 깨짐 → XML 원문 전부 파싱(HTML 원문은 LLM 경로). **남은 것:** J001(서식 30여 종)은 H2 표 파서로 이어서 · 감사인 키가 A(정규화 이름)와 F(고유번호)로 갈려 ER(H4)에서 합침 · D001 보유목적은 온톨로지 속성 없음 | 표본 대조(교차검산)·compiler definition 통과 → hydra 업로드 후 CQ 질의 |
| H2 | 표 파싱 층: J004·J001·A001~A003(임원·주주·계열·감사 장). 서식별 라벨 사전. **진행(2026-12-21, 매핑·테스트만 — 적재 전):** 모양 확정(ARCHITECTURE §4 `labels`·`tables` → 가상 코드). J004(`80621`): 기업집단명 → `BusinessGroup`+`MEMBER_OF_GROUP`, 채무보증 표(가·나 두 머리글) → `CorporateEvent{kind=채무보증, amount=원}` + 보증인(작성회사)·피보증인·채권자 `ORG_PARTICIPATES_IN`. 대조 50건: 파싱 실패 0 · 기업집단 50 · 채무보증 42행(보증 행 있는 문서 7) · 골드 일진글로벌 금액 합 330,082백만원 = 소계 · 보증한 회사 = 작성회사(빈 서식 견본 1건 제외). 단위 혼재(`천USD, 백만원`)·`-`는 금액 null. J001 라벨 카드형 27종(`&j001_card` 공유, 라벨 번호 무시·대체 목록·문서 단위·`${date.*}`·`${doc.form_name}`): 거래 = `CorporateEvent{kind=서식명, event_date=이사회의결일, amount=원}` + 보고자·거래상대방 `ORG_PARTICIPATES_IN`, 기업집단 소속(작성회사 + `회사와의관계=계열회사`인 상대). 대조 449건: 파싱 실패 0 · 거래 421(이사회 의결일 `-` 등 28건 제외) · 금액 393 · 상대 계열 소속 404 · 골드 CQ-08(키움증권 20261217000568: 다우키움, 상대 (주)키움이앤에스 계열, 수익증권거래, 이사회 2026-12-17, 약 85,277백만원) 일치. **남은 것:** 채무잔액 속성 없음 · (해결 2026-12-21) 이름 끝 각주(`※1`·`*1`·`주1)`·`註1)`)를 정규화 키에서 제거 · (해결 2026-12-21, 적재 전) J001 `80757` 약관 금융거래: 두 줄 `TH` 머리글·ROWSPAN은 기존 표 파서로 충분, `columns` 대체 머리글(운용자금·조달자금 중 값 있는 쪽)·단위 `억 원[, %]`만 추가 → 상대·기간별 상품 행 = 이벤트(소계·총계 제외, 상품명 `-`은 거래목적물로 대체). 표본 28건: 정정 취소 1건(빈 표) 제외 27건 이벤트 79·금액 75, 골드 농협 20261126000281 12행 합 40,596억 = 총계 · (해결 2026-12-21) 사채발행(`80710`·`80712`, `&j001_bond`): 조건 라벨 + 하단 인수자 표(TD 머리글) → 인수자별 거래 이벤트(금액 = 발행권면총액 원), 표본 4건 일치 · (해결 2026-12-21) 카드형 이사회 의결일 `-`도 적재: 키 날짜 = 이사회의결일→거래일자→계약체결일→공시일자 중 값 있는 첫 날짜, `event_date`는 null(표본 449건 중 이벤트 448→449). J001 표형 상품ㆍ용역거래(`80702`·`80703`, `&j001_goods`, 표 `until`·TD 머리글): A형 상대별 행(합계액) · B형 라벨 상대 + 분기별 행, 키 = 상대 + 거래기간/분기(이사회 의결일은 `event_date`만), 상대 = 동일인등출자계열회사라 같은 기업집단 소속. 대조 98건: 파싱 실패 0 · 이벤트 없는 문서 0 · 이벤트 215(금액 212, 의결일 188) **적재(2026-12-21):** 상장사 3개월 캐시(A001~A003·D001·B001·J001·J004) + 서식 표본·골드 원문, 매핑 행 212,266 → 노드 58,088·엣지 69,986, 재실행 멱등. CQ-01·07·08·09·10 골드 일치, CQ-14 부분(원천 사업자번호 불일치로 ER 보류) — [docs/cq.md](docs/cq.md) **I001 타법인주식취득(2026-12-22, 거래소 HTML):** XML이 아닌 거래소 xforms 원문을 `parse_html_filing`(표 트리)으로 읽고 키 = `<title>` 서식명, 기존 `labels`로 발행회사·취득금액·취득 후 지분율·예정일·이사회결의일 → `CorporateEvent`(금액) + `ORG_PARTICIPATES_IN`(양수·발행회사) + `HOLDS_STAKE`(`canonical_source=I001`). 첫 행 '자회사인|종속회사인 X의 주요경영사항신고'면 취득 주체 = 자회사(`when: {TA_SUB: ~}`, 55건 — 가드 없으면 보고 회사 지분으로 오적재). 제목 '(종속회사의 주요경영사항)' 변형도 같은 표라 키만 추가. 252건 중 매핑 251(지분 250, 원문 없음 1) → 적재 엔티티 815·관계 1,097, 이름 충돌 12·엣지 22 보류(기존 이름 키 노드 ↔ corp_code·사업자번호 키, H4 대상). CQ-13 골드 재현: HD Hyundai Marine Solution Global → Goltens 100%·330,623,104,186원·결의 2026-12-16(단, 발행회사 2곳을 한 칸에 적은 문서라 이름에 주석이 붙음). 예: 삼성전자 → Samsung Electronics America 100%·19.0조 원 **I001 공급계약·지분처분(2026-12-22):** 단일판매ㆍ공급계약체결(+자율공시) → 이벤트(계약금액 총액·계약일) + 공급자·계약상대방(비공개 `-`면 상대 없이 키 = 계약 내용), 타법인주식처분결정(4변형) → 이벤트(처분금액) + 양도·발행회사(처분 후 지분율 대부분 `-`라 지분 엣지 없음). 이벤트 키 = `서식 기본명|${norm.<자회사>|norm.doc.corp_name}|대상|날짜`(보간 대체값, ARCHITECTURE §4) — 자회사 본인 공시와 모회사 대리 공시가 같은 이벤트로 합쳐짐(공급 1,306→1,258, 처분 55→52, 취득 204). 대조: 공급 1,498건 중 이벤트 1,495·상대 1,443·금액 null 22, 처분 84건 중 83. 세 서식 재적재 엔티티 4,847·관계 6,815, 이름 충돌 28·엣지 44 보류, 옛 키(제출사 corp_code) 이벤트 1,576개(정정 오류 날짜 3개 포함) 삭제 → I001 이벤트 1,514. 남은 것: 같은 대상·날짜의 한글/영문 표기 차이(`HD현대중공업`↔`에이치디현대중공업`)는 H4 대상 **I001 확장 범위(2026-12-22):** 서식 711종·11,216건 중 관계 있는 서식(1단계) + 한 회사 사건(2단계)만, 안내성(주주명부폐쇄·IR·조회공시 답변 등) 제외. 1단계-1 채무보증(보증인·피보증인·채권자)·담보제공(담보제공자·채무자·채권자)·금전대여(채권자·채무자, 상대 라벨 2종): 327·54·97건 전부 매핑, 금액 null 12(보증 종료 정정 `-`), 사람 상대 1명(금전대여, Organization으로 적재) → 엔티티 1,580·관계 2,026, 이름 충돌 17·엣지 16 보류. 예: NAVER → 네이버클라우드 보증 18.74조 원. 1단계-2 종속회사 합병(26건: 종속회사·합병상대 `계약당사자` + 합병방법 양끝 LLM 과업 → `ABSORBED_BY` 26, 방향 26/26, 삼각합병 1건은 빈 결과) · 소송 제기/판결 6키(247건, 이벤트 이름 = 사건의 명칭, 청구·판결금액, 원고·피고는 마스킹·다수 나열이라 노드 없이 보고자만) → 엔티티 666·관계 835, 이름 충돌 4. 예: 에어부산·에어서울 → 진에어(2027-03-16). 2단계 한 회사 사건 16종(배당·주식소각·병합·신규시설투자·유형자산취득·단기차입·유상증자(종속·HTML 소수)·거래중단·공급계약해지·생산중단·회생절차·횡령배임·중대재해·사채 만기 전 취득 3종): 이벤트(키 = 서식명|실행 주체|날짜, 금액) + `주체`. 1,092건 중 이벤트 1,069(빠진 23 = 날짜 `-`인 정정·철회 — 다른 날짜로 대체하면 원 공시와 키가 갈려 건너뜀) → 엔티티 2,637·관계 2,827, 이름 충돌 17. 제외: 전환가액조정·전환청구권행사(값이 머리글 표 → `tables` 필요), 주총·IR·주주명부·기타경영사항·투자판단(서술). 한계: 대리 공시 자회사 칸 표기(`에스케이하이닉스`)와 본인 상호(`SK하이닉스`)가 달라 같은 사건이 두 이벤트(H4 이름 표기 정규화 대상). 예: 삼성전자 분기배당 30.0조 원 | 서식별 표본 5건 이상으로 필드 존재율 확정(3단계 "표본 부족" 해소) |
| H3 | LLM 층: 서술 장·B001·I001 등, 관계 프롬프트 "빠짐없이", pass 자동 + review 검수 큐(`:PendingReview`). **H3-1 완료(2026-12-22): A003 임원 주요경력(`SH5_SKL`) 주어 고정 과업(ARCHITECTURE §4) → `OFFICER_OF`(position·status, `source=LLM:<서식>`).** 로컬 175건 → 과업 2,004 → `pipeline.llm_extract` 물질화(`qwen4:35b-a3b-nvfp4`, 약 48분): 관계 4,032 통과 · `evidence_review` 109(2.6%) · 빈 결과 437(학력만 등) → `org_identity` 조직 3,719행 중 corp_code 1,536 · 이름 모호 135 · 미상 2,048(기관·해외·비상장, 이름 키) → 적재 엔티티 3,545·관계 2,951(같은 사람·회사 여러 직위는 엣지 1개) · 이름 충돌 87·엣지 92 보류. 표본 30 수동 판정(힌트 적용 후): 목적어 정밀도 ≈0.97, (목적어·직위·현/전직) ≈0.93, 누락 4(나열형 회사). 보정: 관계 `llm_hint`(학력 제외·현/전직 규칙)·`llm_skip_names`(당사·동사). CQ-03 보고서 예시 재현(김용태 現 법무법인(유)화우 고문 · 김창호 現 남서울대 교수·학교법인 중앙학원 감사). **H3-2 완료(2026-12-22): B001 합병 서술(`MGR_MTH`) 양끝 과업(ARCHITECTURE §4, `from` 생략) → `ABSORBED_BY`(소멸→존속, `effective_date`=합병기일).** 50건 → 관계 51 · `evidence_review` 1(같은 회사 자기쌍) · 방향 50/50(정규식 정답 36 일치 + 나머지 14 수동) → corp_code 58 · 이름 모호 5 · 미상 38 → 적재 엔티티 84·관계 44, 이름 충돌 5·엣지 5 보류(예: 이뮤니크 — 계열사표의 법인등록번호 키 노드와 이름 키가 갈림, H4 보조 대상). 보고 회사가 소멸인 경우(SK시그넷 → SK일렉링크)·소멸 회사 다수(성호전자 7사)도 맞음. **남은 것:** `evidence_review`는 `pending_review.jsonl` 로컬 사본만(Hydra `:PendingReview` 쓰기 미구현) · 같은 쌍 다중 직위 병합 · 확대 gold · 이름 키↔법인등록번호 키 보류분 | 확대 gold 재평가(pass 정밀도 ≥0.85 목표), 방향·role 오류율 측정 | 확대 gold 재평가(pass 정밀도 ≥0.85 목표), 방향·role 오류율 측정 |
| H4 | 개체 통합(ER)·Active 승격·`loom` 인덱스 동기화. **진단(2026-12-21, h2-5 보류 5,313):** Person 4,878(생년월 다름 4,514 · 같음 364) · Organization 435(키 종류 혼재: `corp_code`·법인등록번호·`I:`/`N:`/`W:`/`C:` 사업자번호·정규화 이름). 방침: 코드(결정적)가 기본, 모델은 남는 애매한 쌍에 판정·근거만 붙여 검수 큐로 보내는 보조(자동 승격 없음). **H4-1 완료(2026-12-21):** `extract_hints.er_distinct_by`(Person `birth_ym`) — 이름이 같아도 생년월이 양쪽에 있고 다르면 다른 개체. 재적재(h4-1): 보류 5,313→822(Person 387·Org 435), 버려진 엣지 6,835→1,245, 노드 61,282·엣지 73,941. **H4-2 완료(2026-12-21, 코드·테스트만 — 적재 전):** `pipeline.opendart.org_identity`(회사개황 53,694건 → `jurir_no`→`bizr_no`→키→정규화 이름 순, 한 `corp_code`로만 풀릴 때 치환). h2 ingest 대조: Organization 키 14,201→12,325, 같은 이름·다른 키 622→211(남은 건 회사개황에 없는 비상장·이름 표기 차이). **적재(2026-12-21):** 예전 키 노드 3,753개(Organization 3,729 · 이전 키의 CorporateEvent 24) 삭제 — 기준은 적재한 세 ingest(h1·D002·h2)의 통일 키 집합에 없는 Hydra 노드. 그 뒤 통일본 재적재(h4-2): h2 보류 822→580(Person 387·Org 193), 버려진 엣지 1,245→690. CQ-01·07·08·09·10 유지, CQ-14는 원천 사업자번호 불일치라 그대로 부분. **H4-3 전수 실행(2026-12-21, `qwen4:35b-a3b`, 3시간 24분):** 3,114쌍 → same 2,442(Org 173 · Person 2,269) · different 669(Org 9 · Person 660) · unsure 3, 판정 실패 0. 결과 `data/opendart/hydra/h2/er_review.jsonl`(로컬). 주의: Person은 이름·생년월이 같은데 회사만 달라서 different로 본 사례가 섞여 있다(예: 윤재승 한올바이오파마·대웅제약 — 실제 같은 사람) → Person different는 신뢰하지 말고, 정밀도는 gold로 측정 후 검수. **Person 보완(2026-12-22):** `er_distinct_by`에 `sex` 추가 · 온톨로지 `er_judge_hint`(겸직은 흔하므로 소속·직위 차이만으로 different 금지) · 근거 한국어. 이전 different·unsure 663쌍 재판정(45분): 성별로 제외 4 · same 348 · unsure 41 · different 270(윤재승은 same으로 바뀜). 남은 different도 대부분 '소속 회사가 다름'이 근거라 힌트를 다 따르지 않음 → Person은 모델 판정보다 사람 검수·추가 식별 정보(같은 회사 동시 등장 등) 쪽이 낫다. 결과 `er_review.person_recheck.jsonl`(로컬). **Organization gold 측정(2026-12-22, `er-org-gold`, 이름만·맥락 없음, `data/opendart/scripts/er_gold_eval.py` 로컬):** 후보 245쌍(정규화 군집 간 임베딩 ≥0.8 ∪ 정답 쌍) → same 정밀도 **0.33**(tp 2 · fp 4) · 재현율 1.00 · tn 195. 거짓 same 4건은 모두 증권사끼리(NH·KB·하나·메리츠) '사명 변경·인수' 같은 외부 지식을 지어낸 근거 → 모델 판정은 검수 큐 전용 유지, 프롬프트에 '입력에 있는 근거만, 사명 변경·인수 추정 금지' 보강 후보. **다음:** H4-3 모델 보조(로컬 Ollama 판정 "다르다고 보되 명확히 같을 때만", 근거 첨부, 검수 큐) | `er-org-gold` 대비 Organization ER 정밀도, puppy 교차 조인(`id_keys` 병합) 확인 |

순서는 H0→H1→H2→H3→H4. H1·H2는 LLM 비용이 없어 먼저 가치를 낸다.

### 결정 필요

| 항목 | 제안 | 이유 |
|------|------|------|
| 수집 범위 | 상장사(`corp_cls` Y·K·N) · 최근 3개월 · 순위 1~7 서식 → 이후 확대 | `list.json`은 `corp_code` 없이 3개월 제한. 호출 한도(일 20,000)를 puppy 수집과 나눠 씀 |
| LLM 모델 | 로컬 `qwen4:35b-a3b-nvfp4`(gold 평가 모델) 유지. `gemma4:e2b-mlx`는 품질 미달 | 청크당 약 16초 → 1만 청크 약 45시간. 범위·샘플링 상한 필요 |
| 중복 호스팅 | D002·D001은 puppy 정형 뷰가 정본, hydra는 원문 확인·`AMENDS` 등 문서 고유 관계만 | 같은 지분 사실이 양 스토어에 이중 집계되는 것을 방지(`canonical_source` 규칙) |
| `mappings` 모양 | **확정(2026-12-20)**: `mappings.documents.<ACODE>.emit[]` — ARCHITECTURE §3. `12020` 작성 완료, Pipeline 해석기는 다음 | ROADMAP 결정 로그 |

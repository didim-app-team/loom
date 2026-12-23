# dart / store hydra — CQ 질의

Hydra에 적재한 문서 매핑(H1·H2)을 CQ(`data/opendart/gold/cq-paths.json`)로 확인하는 Cypher. 범위·계획은 [../PLAN.md](../PLAN.md), 매핑 정본은 [../catalog.yaml](../catalog.yaml).

- 질의는 특정 회사(`Organization.ext_id` = 고유번호) 또는 공시(`Filing.ext_id` = 접수번호)에서 출발한다. 전체 관계 스캔은 Hydra 질의 제한(30초)을 넘는다.
- 금액은 원 단위(`float`), 날짜는 `yyyymmdd`.
- 실행: Hydra 포트 포워딩 후 `pipeline.hydra_client.HydraClient(url, token=...).query(cypher, params)`.

## 확인 결과 (2026-12-21, 적재 `h2-4`)

적재: 문서 매핑 행 212,390 → 노드 58,104 · 엣지 70,041(재실행 시 건수 동일). ER 보류 5,311(`identity_ambiguous`, 동명이인 사람·키가 다른 같은 이름 회사) → 의존 엣지 6,833 제외. 고유번호 키 회사와 정규화 이름 키 회사(계열사·거래상대방)가 같은 이름이면 보류되어 그 회사의 참여 엣지가 빠진다(H4 ER 대상).
`h2-4`는 카드형 이사회 의결일 없는 거래(날짜 null)와 각주 제거 정규화를 반영했다. 이전 키(`…주1` 등)로 들어간 노드 39개(이벤트 24·회사 15)는 Hydra에 남아 있다.

| CQ | 골드 | 결과 | 지연 |
|---|---|---|---|
| CQ-01 | 아이지넷 현직 임원 9명·직위·등기·상근·임기만료 | 일치(9명) | 36ms |
| CQ-07 | 키움증권 → 다우키움 | 일치(다우키움 소속 65개사) | 25ms |
| CQ-08 | 키움증권 ← (주)키움이앤에스(계열) 수익증권거래 85,277백만원, 이사회 2026-12-17 | 일치(+ 같은 날 키움캐피탈 자금대여) | 26ms |
| CQ-09 | 일진글로벌 → 피보증 3개사, 채권자 하나·SC·씨티, 보증금액 합 330,082백만원 | 일치(13건) | 866ms |
| CQ-10 | 감사인 고유번호 00260116, 의견 100000000000 | 일치. 감사인 노드는 고유번호만(이름 없음), 회사 이름은 목록 현재명 | 7ms |
| CQ-14 | 에스엔디코1호조합 → MSDI, 사유 유상증자납입 | 부분. D001 보고자(`C:565-80-04067`)가 D002 기존 노드(`N:565-80-06067`, 같은 이름·다른 사업자번호)와 충돌해 ER 보류. D002 쪽 `HOLDS_STAKE`(사실상지배주주)는 조회됨 | 13ms |
| CQ-05 | 아이지넷 최대주주 특수관계(A003 `D-0-7`) | 일치(김창균 → 강진솔·김길수·김용천·김지태·이구영·이헌호·임지운·최한식 8명, Hydra 전체 `RELATED_PERSON` 9,841건) | 55ms |
| CQ-12 | 합병 존속·소멸(C009·B001·J001·I001) | 일치(메디포스트 존속·이뮤니크 소멸 결의 20261207·합병기일 20270211, 진에어 존속·에어부산/에어서울 소멸 3사 합병 등 `CorporateEvent{kind:'합병'}` 112건·`ABSORBED_BY` 72건) | 19ms |

## 질의

```cypher
// CQ-01 회사 X의 현직 임원 ($corp = '01728167' 아이지넷)
MATCH (o:Organization {ext_id:$corp})<-[r:OFFICER_OF]-(p:Person) WHERE r.status = '현직'
RETURN p.name, r.position, r.registered, r.full_time, r.term_end ORDER BY p.name

// CQ-07 회사 X가 속한 기업집단과 소속 회사 수 ($corp = '00296290' 키움증권)
MATCH (o:Organization {ext_id:$corp})-[:MEMBER_OF_GROUP]->(g:BusinessGroup)
OPTIONAL MATCH (m:Organization)-[:MEMBER_OF_GROUP]->(g)
RETURN g.name, count(DISTINCT m)

// CQ-08 회사 X의 특수관계인 거래: 상대·유형·금액·일자, 상대가 같은 기업집단이면 집단명
MATCH (o:Organization {ext_id:$corp})-[:ORG_PARTICIPATES_IN {role:'보고자'}]->(e:CorporateEvent)
      <-[:ORG_PARTICIPATES_IN {role:'거래상대방'}]-(cp:Organization)
OPTIONAL MATCH (cp)-[:MEMBER_OF_GROUP]->(g:BusinessGroup)<-[:MEMBER_OF_GROUP]-(o)
RETURN e.kind, cp.name, e.amount, e.event_date, g.name ORDER BY e.event_date

// CQ-09 공시의 채무보증: 보증인·피보증인·채권자·보증금액 ($rcept = '20261202000386')
MATCH (f:Filing {ext_id:$rcept})-[:DISCLOSES]->(e:CorporateEvent {kind:'채무보증'})
MATCH (g:Organization)-[:ORG_PARTICIPATES_IN {role:'보증인'}]->(e)<-[:ORG_PARTICIPATES_IN {role:'피보증인'}]-(t:Organization)
MATCH (c:Organization)-[:ORG_PARTICIPATES_IN {role:'채권자'}]->(e)
RETURN g.ext_id, t.name, c.name, e.amount ORDER BY t.name, c.name

// CQ-10 감사보고서 공시의 감사인·의견·사업연도 ($rcept = '20261216000456')
MATCH (f:Filing {ext_id:$rcept})-[:FILED_BY]->(o:Organization)-[r:AUDITED_BY]->(a:Organization)
RETURN o.name, a.ext_id, a.name, r.opinion, r.fiscal_year

// CQ-14 대량보유 보고서 발행회사의 보유자·역할·사유 (D001 정본 관계만, $rcept = '20261217000598')
MATCH (f:Filing {ext_id:$rcept})-[:FILED_BY]->(o:Organization)
MATCH (h)-[r:HOLDS_STAKE|PERSON_HOLDS_STAKE]->(o) WHERE r.canonical_source = 'D001'
RETURN labels(h)[0], h.name, r.holder_role, r.reason, r.as_of

// CQ-05 회사 X의 자연인 최대주주와 특수관계인 ($corp = '01728167' 아이지넷)
MATCH (maj:Person {corp_code:$corp})-[r:RELATED_PERSON]->(rel:Person)
RETURN maj.name, rel.name, r.relation ORDER BY rel.name

// CQ-12 합병 공시의 존속·소멸 회사와 결의일·합병기일 ($rcept = '20261208000383' 메디포스트, '20261203000467' 진에어 3사)
MATCH (f:Filing {ext_id:$rcept})-[:DISCLOSES]->(e:CorporateEvent {kind:'합병'})
MATCH (surv:Organization)-[:ORG_PARTICIPATES_IN {role:'존속'}]->(e)<-[:ORG_PARTICIPATES_IN {role:'소멸'}]-(dead:Organization)
OPTIONAL MATCH (dead)-[ab:ABSORBED_BY]->(surv)
RETURN surv.name, dead.name, e.event_date, ab.effective_date ORDER BY dead.name
```

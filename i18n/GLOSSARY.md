# English glossary — app UI, sample data, tutorial, videos

One source for the English edition: the app's English mode (shell, Studio screens, menus), the
English sample set, the English tutorial (en/docs/ontological-studio) and the English videos all use
these words. Add a term here before using a new one in more than one place.

## Product and home screen

| Korean | English |
|---|---|
| 홈 | Home |
| 최근 항목 / 온톨로지 / 대화 / 앱 / 데이터소스 (sidebar) | Recent / Ontologies / Conversations / Apps / Data Sources |
| 바로 열기 | Quick open |
| 로그 폴더 / 데이터 폴더 | Logs folder / Data folder |
| 온톨로지 구축 (card, tab) | Build Ontology |
| 질의·액션 | Ask & Act |
| 데이터소스 | Data Sources |
| 온톨로지 앱 | Ontology Apps |
| 품질 검수 | Quality Review |
| 시스템 등록 | Systems |
| 설정 | Settings |
| Ontological 연결됨 | Ontological connected |
| 첫 실행 준비 | First-run setup |
| 런타임 › 에이전트 (menu) | Runtime › Agent |
| 보기 › 언어 (menu) | View › Language |
| 파일 › 의미 모델 내보내기 · 가져오기 (Ossie YAML)… (menu) | File › Export · Import Semantic Model (Ossie YAML)… |
| 새 창으로 분리 | Open in new window |

## Concepts

| Korean | English |
|---|---|
| 온톨로지 · 클래스 · 속성 · 관계 · 인스턴스 · 스키마 | ontology · class · property · relationship · instance · schema |
| 데이터 패브릭 | data fabric |
| 의미 모델 (Apache Ossie · NVIDIA Auto Ontology 와 주고받는 것) | semantic model |
| 참고용 SQL 행위 | reference SQL behavior |
| 원천 (DB) | source (database) |
| 가상 노드 · 가상 관계 | virtual node · virtual relationship |
| 골든 퀘스천 · 골든 커맨드 | Golden Question · Golden Command |
| 구축 의도 · 브리프 | build intent · brief |
| 발행 | publish |
| 근거 | evidence |
| 액션 · 계획 · 정책 · 승인 · 실행 · 취소 · 보상 | action · plan · policy · approve (approval) · execute · cancel · compensation |
| 드라이런 | dry run |
| 액션 실행기 | action executor |
| 업무 시스템 | business system |
| 대시보드 · 코드 앱 · 위젯 · 구성안 · 적용 · 멘션 | dashboard · code app · widget · proposal · apply · mention |
| 바이템포럴 · 시간 여행 · 유효 시간 · 기록 시간 | bitemporal · time travel · valid time · system time |
| 에이전트 · 코딩 에이전트 · 내장 에이전트 | agent · coding agent · built-in agent |
| 부 · 장 (tutorial) | Part · Chapter |
| 따라 하기 · 확인 문제 · 정답 보기 | Try it · Check yourself · Show answers |

## Sample set (English mode seeds these instead of the Korean ones; IDs stay the same)

| Korean | English |
|---|---|
| 공급망 운영 (예제) | Supply Chain Operations (Sample) |
| 구매 ERP · 물류 WMS · 고객 CRM | Purchasing ERP · Logistics WMS · Customer CRM |
| 한빛정밀 (S-KR-01) · 대성케이블 (S-KR-02) | Hanbit Precision · Daesung Cable |
| PCB 기판 · 전원 케이블 · 마그넷 코어 · 완제품 컨트롤러 | PCB board · Power cable · Magnet core · Controller (finished) |
| 서울전자 (C-100) | Seoul Electronics |
| 컨트롤러 전원 불량 · 케이블 포장 파손 · PCB 납땜 불량 (claims T-1..T-3) | Controller power failure · Damaged cable packaging · PCB soldering defect |
| 협력사 · 품목 · 구매 발주 · 입고 선적 · 고객 · 판매 주문 · 고객 클레임 (classes) | Supplier · Item · Purchase order · Inbound shipment · Customer · Sales order · Customer claim |
| 미결 · 보류 · 긴급 | open · on hold · urgent |

Golden Questions (sample):
1. Which inbound shipments are more than 3 days late, and which supplier and purchase order are they for?
2. What are Shenzhen Goldline PCB's open purchase orders?
3. Which customer's order did the PCB soldering defect claim come from?

Golden Commands (sample):
1. Expedite the inbound shipments that are more than 3 days late (reason: risk of production disruption)
2. Put all of Shenzhen Goldline PCB's open purchase orders on hold (reason: investigating the PCB soldering defect)
3. Send a remediation notice to the customer who filed the PCB soldering defect claim
4. Cancel what you just did

Actions keep their names: `expediteShipment`, `holdPurchaseOrder`, `notifyCustomer`.

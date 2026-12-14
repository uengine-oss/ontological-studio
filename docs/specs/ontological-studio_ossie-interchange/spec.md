# 의미 모델 주고받기 (Apache Ossie YAML)

## Purpose

NVIDIA Auto Ontology 가 쓰는 의미 모델 형식(Apache Ossie YAML, 그리고 NVIDIA 고유 YAML)으로 Studio 의 스키마를 내보내고
가져온다. 한쪽에서 정리한 용어·동의어·관계·계산식을 다른 쪽에서 이어 쓸 수 있게 한다. Ossie 에 없는 우리 개념(인증·Cypher
behavior·골든 퀘스천)은 `custom_extensions`(vendor `x-ontological`)에 담는다. 형식과 대응표: `docs/interchange/ossie-format.md`.

### Requirement: 파일 메뉴에서 내보낸다

「파일 › 의미 모델 내보내기 (Ossie YAML)…」는 스키마를 고르게 하고, Ossie `version: 0.2.0.dev0` 파일을 저장해야 한다(SHALL).
파일에는 원천 테이블마다 dataset, 관계, 동의어, 그리고 `x-ontological` 확장이 들어가야 한다(SHALL).

#### Scenario: 예제 온톨로지를 내보낸다
- **WHEN** 「공급망 운영 (예제)」를 내보낸다
- **THEN** 파일에 `- name: supplier` / `source: erp.erp.supplier` dataset, `relationships:`, 동의어 「공급사」, `x-ontological` 확장이 있다

### Requirement: 파일 메뉴에서 가져온다

「파일 › 의미 모델 가져오기 (Ossie YAML)…」는 Ossie 와 NVIDIA 고유 YAML 을 알아보고, 새 스키마로 만들거나 기존 스키마에
합쳐야 한다(SHALL). 결과는 보고서(복사 가능)로 알려야 한다(SHALL).

#### Scenario: NVIDIA 파일을 새 스키마로
- **WHEN** NVIDIA 고유 YAML(`resources/interchange/fixtures/retail.auto_ontology.yaml`)을 새 스키마로 가져온다
- **THEN** 스키마 「retail」이 생기고 클래스 Customer·SalesOrder 가 있다

# 연간 UC 공통 입력 스키마 v1

## 제출 계약

5-B는 수요·BTM·재생, 5-C는 화력·ESS·DR와 해당 비용·배출 및 초기 상태의 근거를 제출한다. 네트워크·공통 달력·단위·키와 병합 승인 표는 5-A 계약을 따르며, 제출 자료에는 출처 버전과 결측 목록을 첨부한다. 이 문서는 자료 교환 규약이다. 후속 모델 어댑터나 검증 프로그램은 아직 구현하지 않았다.

- **연구 범위.** `study_id, scenario_id, release_id, table_name`을 매니페스트에 두고 각 파일의 상대 경로, SHA-256, 행 수, 스키마 버전, 생산 세션, 생성 UTC, 출처 판본을 기록한다. 2030 단일 Full-horizon은 8,760개 결정 시각을 하나의 목적함수와 연간 제약으로 연결한다. 내부 시점에 48시간 순환, SOC 리셋이나 개별 배출 예산을 적용하지 않는다.
- **키.** 표별 기본키는 아래 PK 앞에 `scenario_id`를 붙인다. 정적·구간 표의 유효 범위는 `effective_from_kst ≤ t < effective_to_kst`다. 같은 ID·변수의 범위 중복을 금지한다. 시간 패널의 `timestamp_kst`는 ISO 8601 시작 시각에 `+09:00`을 붙이며 2030-01-01 00:00부터 2030-12-31 23:00까지다. 연초 직전 이력과 2031년 미집계 참고 시점은 별도 경계 레코드로 관리한다. OPEN 로컬 시각·Period 1의 변환 규칙을 검증하고, 원본의 날짜·슬롯을 보존한다.
- **형식.** UTF-8 CSV, 한 줄 헤더, 영문 snake_case 컬럼, 기존 OPEN ID의 원래 표기 보존. 정수/유한 십진/ISO 날짜·시각/문자열/true·false를 스키마에서 구분한다. 빈 칸은 미확인·미적용이며 사유가 필요하다. 0은 출처 있는 수치 또는 승인된 가정일 때만 사용한다. 소수점 및 단위 변환은 명시한다.
- **값 단위 계보.** 데이터 테이블의 비키 값마다 `release_id, table_name, row_key, field_name`으로 provenance를 연결한다. `row_key`는 PK 순서의 문자열 JSON 배열이다. 여러 값에 동일 근거를 적용할 경우, 기계적으로 중복 없이 펼칠 수 있는 적용 범위와 예외를 제출하며 승인 시 값별 대응이 성립해야 한다. 동등한 단위로 변환한 경우에도 원본 값·단위, 변환식, 기준년·계량단을 남긴다. 서로 다른 출처의 충돌 값은 근거 레코드로 병존시키며 승인된 release에서 한 키에 한 값만 채택한다.
- **버전과 승인.** A0 기존 OPEN 재현과 A1 정책 시나리오의 데이터를 별도 release로 묶는다. 원본 해시 고정 → 생산자 검증 → 5-A 단위·키·적용 범위 대조 → 미해결 목록 공개 → 공통 승인 순으로 기록한다. 5-B·5-C 검증 완료 전 A1은 미승인이다. 5-B/5-C 상태는 이번 폴더에서 확인되지 않아 PENDING으로 둔다.

## 독립 입력 테이블

한 셀의 모델 변수와 근거 기록은 [사전](input_data_dictionary.md)과 함께 읽는다. 아래 경로는 향후 제출 파일 이름이며 이번 산출물에 가짜 데이터 행을 만들지 않았다.

| 테이블 | PK | 값 필드 및 요구 해상도 | 생산/연결 |
|---|---|---|---|
| `demand_hourly.csv` | timestamp_kst, load_id | bus_id, demand_mw, meter_boundary, btm_treatment, dr_already_reflected. 모든 채택 부하 ID의 시간별 패널 | 5-B → OPEN Load.p_set |
| `btm_hourly.csv` | timestamp_kst, btm_id | bus_id 또는 검증된 집계 공간, gross_generation_mw, self_consumed_mw, exported_mw, meter_boundary, treatment. 미계량 구간 별도 표시 | 5-B → 총부하 복원 또는 순수요 계량과 발전 주입 대사 |
| `renewable_capacity.csv`, `renewable_availability.csv` | asset_id,effective_from_kst / timestamp_kst,asset_id | bus_id, technology, p_nom_mw_per_unit, available_units, effective_to_kst / availability_pu. 시점별 가용 상한과 실적은 구분 | 5-B → Generator.p_nom, nb_0 및 가용 달력, p_max_pu |
| `thermal_limits.csv` | asset_id,effective_from_kst | bus_id, fuel_id, unit_count, p_nom_mw_per_unit, existing_p_min_pu, below_min_floor_pu, selected_p_min_pu, p_max_pu, ramp_up/down_mw_per_min, startup/shutdown_ramp_pu_per_step, min_up/down_h, effective_to_kst. 필요시 시간별 가용 대수나 한계는 동일 키 정책의 별도 시간 파트 | 5-C → OPEN Generator 및 승인 시나리오별 한계 |
| `ess_units.csv`, `ess_availability.csv` | asset_id,effective_from_kst / timestamp_kst,asset_id | bus_id, charge_max_mw, discharge_max_mw, internal_energy_mwh, soc_min/max_pu, eta_charge/discharge, standing_loss_pu_per_h, pcc_id, effective_to_kst / 방향별 가용 MW 또는 승인한 마스크 | 5-C → Storage 물리·방향·SOC, 양수 inflow/spill 별도 식별 |
| `dr_availability.csv`, `dr_response.csv` | timestamp_kst,resource_id,product_id / resource_id,product_id,effective_from_kst | bus_id, reduction_available_mw, recovery_available_mw, eligible_load_mw / recovery_fraction, recovery_deadline_h, event_min/max_h, event_limit, limit_period, cooldown_h, effective_to_kst. 독립 증대 상품과 회복 의무 구분 | 5-C → 승인된 방향·사건 및 미복구 에너지 규칙 |
| `network_assets.csv`, `network_limits.csv` | component_type,asset_id,effective_from_kst / timestamp_kst,component_type,asset_id | bus0_id,bus1_id, ac_rating_mva, x_pu, dc_lower/upper_mw, efficiency, effective_to_kst. 시점별 정격·가용 예외. 별도 권역 예비력은 timestamp_kst,zone_id,direction 키와 requirement_mw | 공통 기존 모형, 승인 이후 Line/Link·권역 행으로 연결 |
| `operating_costs.csv` | subject_type,subject_id,cost_type,state_id,effective_from_kst | value, unit, currency, price_base_year, heat_basis, effective_to_kst, accounting_scope, objective_version. 연료·열비·PWL 및 원시 사건 계수를 구분 | 5-C → Legacy 혹은 별도 Corrected 목적/회계 |
| `emission_factors.csv` | subject_type,subject_id,pollutant,basis,effective_from_kst | factor,unit, heat_basis, measurement_boundary, effective_to_kst. 연간 예산과 초과 정책은 시나리오 메타의 별도 값 | 5-C → 모형 출력계수 또는 독립 연료계량 |
| `boundary_conditions.csv` | boundary_id,subject_type,subject_id,state_name | state_value, unit, boundary_timestamp_kst, policy_id, basis, condition_kind. 앞선 시간의 종료 상태와 말단 제약을 분리 | 5-C 자원 이력 / 공통 시간 계약 |

네트워크/단위 ID의 근거는 [매핑 장부](unit_bus_mapping_register.csv)에 있다. 실제 변전소와 지역 대표 모선, 거래지역과 부하 관할을 각각 별도 확인한다. Full-horizon 실행 가능성과 RAM, 기존 행을 연간 시계열에 연결한 결과는 아직 미측정이다. [4-D 준비도](../../session4/integration/annual_uc_readiness_assessment.md)

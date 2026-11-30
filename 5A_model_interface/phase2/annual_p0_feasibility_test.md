# A0-P0 개발 타당성 시험

시험 입력은 OPEN Legacy 공통 원본과 기존 F0 `fef08deb73a4` manifest로 확인했다. 2030년 KST 8,760시간, 11모선, 단일 운영 기간을 전처리에서 확인했다. 모선별 시간 부하의 계약 파일과 최대 절대 오차는 0 MW다. 시간 간격 1 h의 전국 수요는 610,752,465 MWh, 최대 부하는 112,145.427 MW다.

경계 검증에 필요한 2,514개 키 중 발전기 2,492개, Link 6개, Storage 16개를 산출했다. 승인 가능한 값을 담은 연간 경계 CSV가 없어 본 시험은 모델 조립과 솔버 호출 전에 중단했다. 따라서 수학적 실행 가능성은 미판정이며 incumbent, best bound와 MIP gap은 없다. P0~P7 연구 결과에 집계하지 않는다.

별도 구조 시험은 동일한 전체 기간 OPEN 모델의 자원 사용량만 측정한다. 경계 적용 모델의 타당성에 대한 인증 범위는 없다.

[전처리 측정](p0_boundary_check/test_result.json) · [구조 시험](p0_structural/test_result.json) · [성능 보고](solver_performance_report.md)

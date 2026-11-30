# Full-year UC 개발·재현 방법

`annual_uc_engine.py`는 기존 조사 폴더 안에서 실행하는 A0-P0 개발 진입점이다. F0 `fef08deb73a4` manifest의 공통 SHA-256과 기본·BPLE·end_dates·policy_2030 CSV를 대조한다. 기본 CSV는 새 출력 폴더에 복사 후 해시를 재검증한다. 장기간 자산 가동 시점은 OPEN ST 전처리를 사용한다. 작업 경로가 이미 있으면 실행을 중단한다.

프로젝트 루트에서 다음과 같이 전처리를 확인할 수 있다.

```bash
OPENBLAS_NUM_THREADS=1 /home/work/ir-open/.venv-open-clean/bin/python -E -s -B \
  -m research.IR.annual_uc.session5.5A_model_interface.phase2.annual_uc_engine \
  --output research/IR/annual_uc/session5/5A_model_interface/phase2/p0_new_check \
  --address-limit-gib 24
```

- `--boundaries`는 Phase 1 `boundary_conditions.csv` 계약에 맞춘 별도 파일을 읽는다. 필수 키 목록은 전처리에서 자동 생성한다.
- `--solve`는 경계 승인 자료가 제공되고 실제 조립이 완료된 경우 HiGHS 진입을 요청한다. 조립 후 변수·제약 수와 종료 후 HiGHS 진단을 JSON에 남긴다. Solver 진단 경로는 본 세션에서 검증되지 않았다.
- `--structural-build`는 원형 OPEN 8,760시간 구조만 조립한다. 경계 핀과 추가 예비력 보정을 적용하지 않고 솔버 진입을 금지한다.
- 현재 지원 경로는 A0-P0다. 정책 수요·BTM, 신규 재생·ESS 매핑과 DR의 연간 입력 병합은 후속 구현이다.

[경계 설계](initial_terminal_state_design.md) · [기존 Run manifest](../../../../portfolio/bess_cyclic/runs/fef08deb73a4/run_manifest.json)

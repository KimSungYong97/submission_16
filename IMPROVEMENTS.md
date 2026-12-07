# 수정 및 개선 필요 사항 정리

> 기준 커밋: `39a20a4`  
> 목적: 현재 구현된 코드·산출물·테스트·문서에서 확인된 버그 및 개선 항목을 우선순위별로 정리합니다.

---

## 1. 우선 수정 필요 (버그 및 도메인 로직 이슈)

### 1-1. `exporter.py` 구버전 import 경로 오류 (실행 불가)
- **위치**: `src/file_io/exporter.py` (8~11행)
- **현상**: 리팩터링 이전 모듈 경로(`service.limit_check`, `service.nav`, `service.valuation`)를 import하고 있어 `python src/main.py` 실행 시 `ModuleNotFoundError`가 발생함.
- **조치**:
  - `service.limit.limit_check.LimitCheckResult`
  - `service.nav.nav.FundNavResult`
  - `service.valuation.valuation.ValuationRecord`
  로 경로 수정.

### 1-2. `main.py`의 `--as-of-date` / `--s01` 분기 버그
- **위치**: `src/main.py` (212~234행)
- **현상**:
  - `run_s01 = args.s01 or explicit_as_of or explicit_prev`로 작성되어 있어 `--as-of-date 2026-06-30`처럼 기준일만 변경해 F-01~F-03을 실행하려 해도 무조건 S-01 분기로 진입함.
  - `--as-of-date 2026-06-30` 입력 시 기본 `prev_date(2026-06-30)`와 같아 `as_of_date <= prev_date` 경고만 남기고 종료되며, `_resolve_output_dir()`로 구현된 `output/<기준일>/` 저장 경로가 사실상 도달 불가(dead code) 상태임.
  - `--s01` 실행 시 `output/run_log.txt`를 덮어써 기본 실행 로그가 유실됨.
- **조치**:
  - `run_s01 = args.s01 or explicit_prev`로 변경해 `--as-of-date` 단독 지정 시 해당 기준일로 F-01~F-03을 실행하도록 수정.
  - S-01 로그는 `output/S01/run_log.txt`로 분리 저장.

### 1-3. 환율 대체 적용 시 미래 환율 참조 가능성 (Look-ahead 위험)
- **위치**: `src/service/valuation/valuation_fx.py` (51~62행)
- **현상**:
  - 기준일 당일 환율이 없을 때 `abs((d - as_of_date).days)`로 날짜 차이가 가장 작은 환율을 선택함.
  - 현재 데이터(`05_환율.csv`)는 `09-29`(1일 전)가 `10-15`(15일 후)보다 가까워 우연히 과거 환율이 선택되었으나, 기준일 이후 날짜가 더 가까우면 미래 환율을 적용하는 오류가 발생할 수 있음.
- **조치**:
  - 기준일 평가 원칙에 맞게 `기준일 <= as_of_date` 조건으로 먼저 필터링한 뒤 가장 최근 일자의 환율을 적용하도록 수정.

### 1-4. 보유내역 `취득일` 및 펀드 `설정일` 기준일 필터링 미반영
- **위치**: `src/service/nav/nav.py` (81~143행, 178~195행)
- **현상**:
  - `data_loader.py`에서 `03_보유내역.csv`의 `취득일`과 `01_펀드.csv`의 `설정일`을 파싱하지만, NAV 계산 시 기준일 이전 여부(`취득일 <= as_of_date`, `설정일 <= as_of_date`)를 필터링하지 않음.
  - 기준일을 과거로 변경할 경우 아직 취득하지 않은 기초자산이나 미설정 펀드가 NAV에 포함될 수 있음.
- **조치**:
  - `취득일`이 존재하는 행은 `취득일 <= as_of_date`인 보유내역만 반영하고, 기준일 이후 취득 자산은 제외 처리(필요 시 로그 기록).

### 1-5. `output/S01/result_s01_nav_diff.csv` 결과 갱신 및 `tests/test_s01.py` fixture 오류
- **위치**: `output/S01/result_s01_nav_diff.csv`, `tests/test_s01.py` (36~46행)
- **현상**:
  - 현재 저장된 `output/S01/result_s01_nav_diff.csv`는 `전분기NAV`와 `당분기NAV`가 동일하게 기록되어 증감액/증감률이 모두 `0`으로 남아 있음.
  - `tests/test_s01.py`의 임시 `03_보유내역.csv`에 `2026-06-30`과 `2026-09-30` 행을 중복 작성했는데, `nav.py`가 날짜 구분 없이 전 행을 합산해 지분율이 2배로 계산된 값을 기대값으로 검증하고 있음.
- **조치**:
  - `exporter.py` 수정 후 `python src/main.py --s01` 재실행하여 `output/S01/result_s01_nav_diff.csv` 갱신.
  - `tests/test_s01.py`의 보유내역 fixture를 실제 스키마(`펀드코드,자산코드,지분율,취득일`)에 맞게 수정.

---

## 2. 테스트 케이스 보강 필요

현재 `tests/`에 5개 테스트가 통과하지만 기본 정상 시나리오 위주이며, `SUBMISSION.md`에서 요구하는 **정상 / 경계 / 예외** 케이스 보강이 필요함.

- **F-01 (Valuation)**
  - `[경계]` 평가기준일 == 기준일 당일 포함 여부, 기준일 이후 평가(예: `A003` 2026-10-15) 무시 검증
  - `[경계]` 오래된 평가 경계값(90일 미만 vs 90일 이상 경고 발생)
  - `[예외]` 기준일 환율 누락 시 직전 환율 대체 적용 및 경고, 미래 환율 미참조 검증
  - `[예외]` 통화 환율 자체가 없는 경우 `fx_rate_dec=None`, `krw_amount_dec=None` 처리
- **F-02 (NAV)**
  - `[경계]` 펀드귀속액 원 미만 절사(`ROUND_DOWN`) 검증
  - `[예외]` 상환완료 자산(`A009`) 보유내역 잔존 시 NAV 제외 및 경고 검증
  - `[예외]` 만기 경과 후 '정상' 상태(`A006`) 경고, 지분율 합계 100% 불일치 경고
  - `[예외]` 현금/부채 데이터 누락 시 0원 대체 및 경고 검증
- **F-03 (Limit Check)**
  - `[경계]` 비율 == 한도(예: `45.00% == 45.00%`, `30.00% == 30.00%`)일 때 `준수` 판정, `0.01%` 초과 시 `초과` 판정
  - `[예외]` NAV <= 0일 때 0으로 나누기 방지 및 경고 검증
  - `[예외]` 차주그룹코드 누락 시 `'미분류'` 처리 및 경고 검증
- **S-01 / Exporter / CLI**
  - `[예외]` `as_of_date <= prev_date` 입력 시 비교 중단 및 경고 로그 검증
  - `[정상]` `exporter.py` CSV 헤더·정렬 순서·소수점 포맷(`0.00`) 검증

---

## 3. 구조 및 코드 품질 개선 권장

1. **문자열 매칭 기반 경고 전파 개선**
   - `src/service/nav/nav_audit.py` (64~68행), `src/service/limit/limit_audit.py` (77행)에서 `rec.note` 문자열(`"오래된 평가"`, `"가장 가까운 일자"`)을 검사해 경고를 전파함.
   - `ValuationRecord`에 `is_stale: bool`, `is_fallback_fx: bool` 같은 명시적 플래그를 추가하면 경고 문구 변경 시에도 로직이 깨지지 않음.
2. **출력 대상 라벨 하드코딩 제거**
   - `src/service/limit/limit_rules.py`는 한도 규칙을 데이터 기반으로 동적 확장하도록 설계했으나, `src/file_io/exporter.py` (34~41행)에서 `L03 -> "부동산"`, `L04 -> "외화"`로 하드코딩되어 있음.
3. **함수 Docstring 위치 정리**
   - `src/file_io/data_loader.py`, `src/service/valuation/valuation.py`, `valuation_fx.py`, `valuation_selector.py` 등에서 `"""..."""`가 `def` 위에 위치해 파이썬 `__doc__` 속성으로 인식되지 않음. `def` 내부 첫 줄로 이동 권장.

---

## 4. 문서화 (`SUBMISSION.md`) 보완 필요

- **1-2 구현한 범위 비고 오타 수정**: `s01.sudit.py` → `s01_audit.py`
- **2. 가정(Assumptions) 완성**: 실제 데이터에서 발견된 이상치와 판단 근거 정리
  - `A004`: `2026-09-30` EUR 환율 누락 → 직전 영업일(`2026-09-29`) 환율 적용
  - `A010`: 최신 평가일이 `2025-12-31`(273일 경과) → 기준일 이하 최신 평가 적용 + 오래된 평가 경고
  - `A003`: 기준일 이후 수시평가(`2026-10-15`) 존재 → 기준일 이후 데이터 배제
  - `A006`: 만기일(`2026-08-31`) 경과했으나 상태가 `'정상'` → 정상 자산으로 반영하되 정합성 경고
  - `A009`: 상태 `'상환완료'`이나 보유내역(`03_보유내역.csv`)에 지분율 잔존 → NAV 제외 + 경고
  - `A001, A002, A003, A007, A008`: 펀드별 지분율 합계가 100% 미만 → 외부 투자자 지분 가능성 고려해 경고 기록 후 반영
- **3. 설계 / 4. 테스트 / 5. AI 활용 기록 / 6. 실행 확인 / 7. 참고한 자료**: 빈 항목 작성 완료 필요

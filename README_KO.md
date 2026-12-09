# Bithumb Auto Trader v2 (모의매매 전용)

## 기능
- 총 투자 한도 및 1회 매수금액 변경
- 자동 선정 / 원화마켓 직접 선정
- 동시 보유 종목 1~5개
- 익절률 / 손절률 변경
- 일일 손실 한도 및 연속 손실 중단
- 신규 매수 일시 중지 / 긴급 정지
- 기존 보유분은 진입 당시 익절·손절 기준 유지
- SQLite 설정 및 거래내역 저장
- 15초 화면 자동 갱신

## 배포
GitHub 저장소 루트에 app.py, requirements.txt, README_KO.md 업로드.
Streamlit Community Cloud의 Main file path는 app.py로 설정.

## 주의
이 버전은 빗썸 공개 시세만 사용하며 실제 주문 기능은 없습니다.
무료 Streamlit Cloud는 절전될 수 있고 로컬 SQLite 데이터의 영구 보존을 보장하지 않습니다.
실거래 전 별도 상시 서버, 영속 DB, API 키 보안, 주문/체결 확인, 중복 주문 방지,
수수료/슬리피지 반영, 백테스트와 장애 복구 검증이 필요합니다.
API 키와 Secret Key를 GitHub나 채팅에 올리지 마세요.

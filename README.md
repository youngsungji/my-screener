# 코스피 상위 200 스크리너

코스피 시가총액 상위 200종목 중 아래 조건을 모두 만족하는 종목을 카드로 보여 준다.

- 52주 최고가에서 10% 안
- 20일 평균 가격보다 위
- RS 점수 80점 이상 ([달리나음 RS](https://dalinaum.github.io/rs/)의 최신 코스피 점수)

## 데이터 새로 만들기 (내 컴퓨터)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python screener.py            # 저장된 파일이 있으면 그 파일부터 사용
.venv\Scripts\python screener.py --refresh  # 전부 새로 받기
```

- 받은 원본(주가·RS 표·상장 목록)은 `data/`에 저장되고 git 에는 올리지 않는다.
- 결과 화면과 계산한 데이터는 `site/index.html`, `site/screen_result.json`에 만들어진다.
- 새 결과를 올리려면 위 명령을 돌린 뒤 `site/`를 commit·push 하면 Vercel 이 다시 배포한다.

## 배포 (Vercel)

`vercel.json`에 따라 빌드 없이 `site/` 폴더만 정적 파일로 배포한다. Vercel 에서는 Python 이 돌지 않는다.

출처: 주가·상장회사 목록 — [FinanceDataReader](https://github.com/FinanceData/FinanceDataReader), RS 점수 — [달리나음 RS](https://dalinaum.github.io/rs/). 투자 권유가 아님.

"""코스피 시가총액 상위 200 종목 스크리너.

실행:  .venv\\Scripts\\python screener.py            (저장된 파일이 있으면 그 파일부터 사용)
       .venv\\Scripts\\python screener.py --refresh  (저장된 파일을 무시하고 새로 받기)

데이터는 data/ 폴더에 저장되고, 결과 화면과 계산한 데이터는 site/ 폴더(index.html, screen_result.json)에 만들어진다.
Vercel 은 site/ 폴더만 그대로 배포한다 (vercel.json).
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

import pandas as pd
import FinanceDataReader as fdr

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
RS_DIR = DATA / "rs"
LISTING_DIR = DATA / "listing"
PRICE_DIR = DATA / "prices"
SITE = ROOT / "site"
OUT_JSON = SITE / "screen_result.json"
OUT_HTML = SITE / "index.html"

RS_BASE = "https://dalinaum.github.io"
RS_HOME = RS_BASE + "/rs/"
UA = "Mozilla/5.0 (personal stock screener; reads public RS table once per day)"

TOP_N = 200
NEAR_HIGH_PCT = 10.0   # 52주 최고가에서 10% 안
SMA_DAYS = 20
RS_MIN = 80


# ---------------------------------------------------------------- 공통
def http_get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8")


def last_weekday(today: dt.date) -> dt.date:
    """오늘 이전(오늘 포함 X)의 마지막 평일. 공휴일은 고려하지 않는다."""
    d = today - dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def to_int(s: str) -> int | None:
    s = s.replace(",", "").strip()
    return int(s) if re.fullmatch(r"-?\d+", s) else None


# ---------------------------------------------------------------- 1. RS 점수
def parse_rs_page(page: str) -> pd.DataFrame:
    """공개된 RS 표(첫 번째 <table>)의 행을 읽는다."""
    m = re.search(r"<table>.*?<tbody>(.*?)</tbody>", page, re.S)
    if not m:
        raise RuntimeError("RS 표를 찾지 못했습니다.")
    rows = []
    for tr in re.findall(r"<tr>(.*?)</tr>", m.group(1), re.S):
        tds = [re.sub(r"<[^>]+>", "", td).strip() for td in re.findall(r"<td>(.*?)</td>", tr, re.S)]
        if len(tds) != 6:
            continue
        code, name, prev, close, ret, rs = tds
        rs_m = re.match(r"(\d+)", rs)
        rows.append({
            "Code": code,
            "Name": html.unescape(name),
            "RSClose": to_int(close),
            "Ret1Y": ret,
            "RS": int(rs_m.group(1)) if rs_m else None,
        })
    df = pd.DataFrame(rows)
    if df.empty:
        raise RuntimeError("RS 표가 비어 있습니다.")
    return df


def load_rs(refresh: bool) -> tuple[pd.DataFrame, str, str]:
    """(RS 표, 기준일 YYYY-MM-DD, 원문 URL). 저장된 파일이 최신이면 그대로 쓴다."""
    RS_DIR.mkdir(parents=True, exist_ok=True)
    cached = sorted(RS_DIR.glob("kospi_rs_*.csv"))
    want = last_weekday(dt.date.today()).isoformat()
    if cached and not refresh:
        newest = cached[-1]
        date = newest.stem.replace("kospi_rs_", "")
        if date >= want:
            meta = json.loads((RS_DIR / f"kospi_rs_{date}.json").read_text("utf-8"))
            print(f"[RS] 저장된 파일 사용: {newest.name}")
            return pd.read_csv(newest, dtype={"Code": str}), date, meta["url"]

    print("[RS] 달리나음 RS 사이트에서 최신 코스피 RS 글을 찾는 중...")
    home = http_get(RS_HOME)
    links = re.findall(r'href="(/rs/rs/(\d{4})/(\d{2})/(\d{2})/kospi-rs\.html)"', home)
    if not links:
        raise RuntimeError("RS 홈에서 코스피 RS 글 링크를 찾지 못했습니다.")
    path, y, mth, d = max(links, key=lambda t: t[1:])
    date = f"{y}-{mth}-{d}"
    url = RS_BASE + path
    if (RS_DIR / f"kospi_rs_{date}.csv").exists() and not refresh:
        print(f"[RS] 사이트 최신 글({date})은 이미 저장돼 있음")
    else:
        df = parse_rs_page(http_get(url))
        df.to_csv(RS_DIR / f"kospi_rs_{date}.csv", index=False, encoding="utf-8-sig")
        (RS_DIR / f"kospi_rs_{date}.json").write_text(
            json.dumps({"url": url, "fetched_at": dt.datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False),
            "utf-8")
        print(f"[RS] {date} 코스피 RS {len(df)}종목 저장")
    return pd.read_csv(RS_DIR / f"kospi_rs_{date}.csv", dtype={"Code": str}), date, url


# ---------------------------------------------------------------- 2. 상장회사 목록
def load_listing(rs_date: str, refresh: bool) -> tuple[pd.DataFrame, str]:
    LISTING_DIR.mkdir(parents=True, exist_ok=True)
    f = LISTING_DIR / f"kospi_listing_{rs_date}.csv"
    if f.exists() and not refresh:
        print(f"[목록] 저장된 파일 사용: {f.name}")
    else:
        print("[목록] FinanceDataReader StockListing('KOSPI') 받는 중...")
        df = fdr.StockListing("KOSPI")
        df[["Code", "Name", "Stocks"]].to_csv(f, index=False, encoding="utf-8-sig")
        (LISTING_DIR / f"kospi_listing_{rs_date}.json").write_text(
            json.dumps({"fetched_at": dt.datetime.now().isoformat(timespec="seconds")}), "utf-8")
    meta = json.loads((LISTING_DIR / f"kospi_listing_{rs_date}.json").read_text("utf-8"))
    return pd.read_csv(f, dtype={"Code": str}), meta["fetched_at"][:10]


# ---------------------------------------------------------------- 3. 주가
def load_prices(code: str, end: str, refresh: bool) -> pd.DataFrame:
    """일봉. data/prices/<code>.csv 에 기준일까지 들어 있으면 그 파일을 쓴다."""
    PRICE_DIR.mkdir(parents=True, exist_ok=True)
    f = PRICE_DIR / f"{code}.csv"
    if f.exists() and not refresh:
        df = pd.read_csv(f, parse_dates=["Date"], index_col="Date")
        if len(df) and df.index.max().strftime("%Y-%m-%d") >= end:
            return df
    start = (pd.Timestamp(end) - pd.Timedelta(days=550)).strftime("%Y-%m-%d")
    for attempt in range(3):
        try:
            df = fdr.DataReader(code, start, end)
            break
        except Exception as e:  # 네트워크 일시 오류 재시도
            if attempt == 2:
                raise
            time.sleep(2)
    df.index.name = "Date"
    df.to_csv(f, encoding="utf-8")
    time.sleep(0.15)
    return df


# ---------------------------------------------------------------- 4. 계산
def evaluate(code: str, prices: pd.DataFrame, rs_date: str) -> dict:
    p = prices[prices.index <= pd.Timestamp(rs_date)]
    if p.empty or p.index.max().strftime("%Y-%m-%d") != rs_date:
        return {"error": f"{rs_date} 주가가 없음"}
    close = float(p["Close"].iloc[-1])
    win = p[p.index > pd.Timestamp(rs_date) - pd.DateOffset(weeks=52)]
    hi_row = win["High"].idxmax()
    high52 = float(win["High"].max())
    sma = float(p["Close"].iloc[-SMA_DAYS:].mean()) if len(p) >= SMA_DAYS else None
    return {
        "close": close,
        "high52": high52,
        "high52_date": hi_row.strftime("%Y-%m-%d"),
        "high52_from": win.index.min().strftime("%Y-%m-%d"),
        "pct_from_high": (close / high52 - 1) * 100,
        "sma20": sma,
        "sma20_from": p.index[-SMA_DAYS].strftime("%Y-%m-%d") if len(p) >= SMA_DAYS else None,
        "pct_vs_sma": (close / sma - 1) * 100 if sma else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="저장된 파일을 무시하고 새로 받기")
    args = ap.parse_args()

    rs, rs_date, rs_url = load_rs(args.refresh)
    listing, listing_date = load_listing(rs_date, args.refresh)

    # 시가총액 = 주식 수(StockListing) × RS 표 종가
    df = listing.merge(rs[["Code", "RSClose", "RS", "Ret1Y"]], on="Code", how="left")
    df["CapPriceSrc"] = "rs"
    missing = df[df["RSClose"].isna()]
    for i, row in missing.iterrows():
        # RS 표에 없는 종목(상장 1년 미만 등): 같은 날 FinanceDataReader 종가로 대신 계산
        try:
            pr = load_prices(row.Code, rs_date, args.refresh)
            pr = pr[pr.index == pd.Timestamp(rs_date)]
            if len(pr):
                df.at[i, "RSClose"] = float(pr["Close"].iloc[0])
                df.at[i, "CapPriceSrc"] = "fdr"
        except Exception as e:
            print(f"  ! {row.Code} {row.Name} 종가 대체 실패: {e}")
    df["MarketCap"] = df["Stocks"] * df["RSClose"]
    df = df.dropna(subset=["MarketCap"]).sort_values("MarketCap", ascending=False).reset_index(drop=True)
    df["CapRank"] = df.index + 1
    top = df.head(TOP_N)
    print(f"[순위] 시총 상위 {TOP_N}개 확정 (RS 종가 없음→FDR 종가 대체: {(top.CapPriceSrc=='fdr').sum()}개)")

    print(f"[주가] {TOP_N}종목 일봉 준비 중 (data/prices/)...")
    results = []
    downloaded = 0
    for n, row in enumerate(top.itertuples(), 1):
        f = PRICE_DIR / f"{row.Code}.csv"
        before = f.stat().st_mtime if f.exists() else None
        try:
            prices = load_prices(row.Code, rs_date, args.refresh)
            ev = evaluate(row.Code, prices, rs_date)
        except Exception as e:
            ev = {"error": str(e)}
        if (f.stat().st_mtime if f.exists() else None) != before:
            downloaded += 1
        if n % 25 == 0:
            print(f"  {n}/{TOP_N}")
        rs_val = None if pd.isna(row.RS) else int(row.RS)
        item = {
            "code": row.Code, "name": row.Name, "cap_rank": int(row.CapRank),
            "market_cap": float(row.MarketCap), "stocks": int(row.Stocks),
            "cap_price": float(row.RSClose), "cap_price_src": row.CapPriceSrc,
            "rs": rs_val, "ret1y": None if pd.isna(row.Ret1Y) else row.Ret1Y,
            **ev,
        }
        if "error" not in ev:
            c1 = ev["pct_from_high"] >= -NEAR_HIGH_PCT
            c2 = ev["sma20"] is not None and ev["close"] > ev["sma20"]
            c3 = rs_val is not None and rs_val >= RS_MIN
            # 조건별 모자란 정도 (아깝게 빠진 종목 정렬용): %p, %, RS 점수
            g1 = max(0.0, -NEAR_HIGH_PCT - ev["pct_from_high"])
            g2 = max(0.0, -(ev["pct_vs_sma"] or 0)) + (0.0001 if not c2 else 0)
            g3 = max(0, RS_MIN - rs_val) if rs_val is not None else 99
            item.update({"c_high": c1, "c_sma": c2, "c_rs": c3, "pass": c1 and c2 and c3,
                         "n_pass": int(c1) + int(c2) + int(c3), "gap": round(g1 + g2 + g3, 4)})
        results.append(item)
    print(f"[주가] 새로 받은 파일 {downloaded}개, 나머지는 저장된 파일 사용")

    out = {
        "rs_date": rs_date, "rs_url": rs_url, "listing_date": listing_date,
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "params": {"top_n": TOP_N, "near_high_pct": NEAR_HIGH_PCT, "sma_days": SMA_DAYS, "rs_min": RS_MIN},
        "stocks": results,
    }
    SITE.mkdir(exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    template = (ROOT / "template.html").read_text("utf-8")
    OUT_HTML.write_text(template.replace("/*__DATA__*/null", json.dumps(out, ensure_ascii=False)), "utf-8")
    passed = [s for s in results if s.get("pass")]
    print(f"[완료] 조건 통과 {len(passed)}종목 → {OUT_HTML}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()

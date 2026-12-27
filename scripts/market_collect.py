#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
"오늘의 시장 한눈에"(pomiai_market.html) 공개 자료 수집기.

- 출처 표시만 하면 다시 실을 수 있거나 원문 링크로 안내하는 자료만 모은다.
  한국거래소의 주가·지수는 재배포가 금지되어 있어 싣지 않는다
  (https://www.data.go.kr/data/15094808/openapi.do).
- 개인의 관심 종목, 보유 현황, 알림 기준은 여기에 넣지 않는다. 이 저장소는 공개되어 있다.
- 판정, 신호, 점수, 추천은 만들지 않는다.
- 한 곳이 실패하면 지난 자료를 그대로 두고 sources 에 실패를 남긴다.
"""
import datetime as dt
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET

import requests
from bs4 import BeautifulSoup

KST = dt.timezone(dt.timedelta(hours=9))
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "market", "latest.json")
UA = {"User-Agent": "Mozilla/5.0 (compatible; market-collect/1.0)", "Accept-Language": "ko-KR,ko;q=0.9"}

COINS = [("BTC", "bitcoin"), ("ETH", "ethereum"), ("XRP", "ripple"), ("SHIB", "shiba-inu"), ("DOGE", "dogecoin")]
FX = [("USD", 1), ("JPY", 100), ("EUR", 1), ("CNY", 1)]

# 공시 제목에 든 말로 주제만 나눈다. 좋고 나쁨은 판단하지 않는다. 위에서부터 먼저 맞는 것을 쓴다.
TOPICS = [
    ("risk", ["관리종목", "거래정지", "상장폐지", "회생절차", "부도", "횡령", "배임", "불성실공시"]),
    ("capital", ["유상증자", "무상증자", "전환사채", "신주인수권부사채", "교환사채", "감자"]),
    ("treasury", ["자기주식", "주식소각"]),
    ("dividend", ["배당"]),
    ("contract", ["공급계약"]),
    ("earnings", ["잠정실적", "매출액또는손익구조"]),
    ("structure", ["합병", "분할", "최대주주변경", "주식교환", "영업양수", "영업양도"]),
]


def get(url, **kw):
    r = requests.get(url, headers={**UA, **kw.pop("headers", {})}, timeout=20, **kw)
    r.raise_for_status()
    return r


def parse_coins(rows):
    by = {r["id"]: r for r in rows}
    out = []
    for symbol, cid in COINS:
        r = by.get(cid)
        if not r or not r.get("current_price"):
            continue
        spark = (r.get("sparkline_in_7d") or {}).get("price") or []
        out.append({
            "symbol": symbol, "price": r["current_price"], "currency": "KRW",
            "pct_24h": r.get("price_change_percentage_24h_in_currency"),
            "pct_7d": r.get("price_change_percentage_7d_in_currency"),
            "pct_30d": r.get("price_change_percentage_30d_in_currency"),
            "ath": r.get("ath"), "ath_date": (r.get("ath_date") or "")[:10],
            "from_ath_pct": r.get("ath_change_percentage"),
            "at": r.get("last_updated"),
            # 7일 시간별 값이 달러 기준이라 선의 모양을 그리는 데만 쓴다
            "spark": [float("%.6g" % v) for v in spark[::6]],
        })
    if len(out) != len(COINS):
        raise ValueError("코인 %d개 가운데 %d개만 받음" % (len(COINS), len(out)))
    return out


def fetch_coins():
    key = os.environ.get("COINGECKO_DEMO_KEY", "").strip()
    if not key:
        raise LookupError("COINGECKO_DEMO_KEY 가 아직 없음")
    return parse_coins(get(
        "https://api.coingecko.com/api/v3/coins/markets",
        params={"vs_currency": "krw", "ids": ",".join(c for _, c in COINS),
                "sparkline": "true", "price_change_percentage": "24h,7d,30d"},
        headers={"x-cg-demo-api-key": key}).json())


def parse_fx(content):
    """유럽중앙은행의 1유로당 기준환율을 원화 기준으로 바꾼다."""
    days = []
    for cube in ET.fromstring(content).iter():
        if cube.get("time"):
            rate = {c.get("currency"): float(c.get("rate")) for c in cube}
            rate["EUR"] = 1.0
            if all(k in rate for k in ["KRW"] + [c for c, _ in FX]):
                days.append((cube.get("time"), rate))
    days.sort(key=lambda d: d[0])
    if len(days) < 2:
        raise ValueError("환율 자료가 이틀치보다 적음")
    out = []
    for cur, unit in FX:
        vals = [d["KRW"] / d[cur] * unit for _, d in days]
        out.append({"symbol": cur, "unit": unit, "price": round(vals[-1], 2),
                    "pct": round((vals[-1] / vals[-2] - 1) * 100, 2),
                    "date": days[-1][0].replace("-", ""), "low": round(min(vals), 2), "high": round(max(vals), 2),
                    "spark": [round(v, 2) for v in vals]})
    return out


def fetch_fx():
    return parse_fx(get("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml").content)


def topic_of(title):
    t = re.sub(r"\s", "", title)
    return next((k for k, words in TOPICS if any(w in t for w in words)), None)


def parse_filings(html, market):
    out = []
    for tr in BeautifulSoup(html, "html.parser").select("table tbody tr"):
        tds = tr.find_all("td")
        if len(tds) < 3 or not tds[1].find("a") or not tds[2].find("a"):
            continue
        link = tds[2].find("a")
        title = re.sub(r"\s+", " ", link.get_text(" ", strip=True))
        no = re.search(r"rcpNo=(\d{14})", link.get("href", ""))
        topic = topic_of(title)
        if no and topic:
            out.append({"no": no.group(1), "date": no.group(1)[:8], "time": tds[0].get_text(strip=True),
                        "market": market, "name": tds[1].find("a").get_text(strip=True),
                        "title": title, "topic": topic})
    return out


def fetch_filings():
    out = []
    for path, market in (("mainY.do", "KOSPI"), ("mainK.do", "KOSDAQ")):
        out += parse_filings(get("https://dart.fss.or.kr/dsac001/" + path).text, market)
        time.sleep(0.5)
    out.sort(key=lambda x: (x["date"], x["time"], x["no"]), reverse=True)
    return out[:40]


def load_previous():
    try:
        with open(OUT, encoding="utf-8") as fp:
            return json.load(fp)
    except (OSError, ValueError):
        return {}


def collect(previous, now, fetchers):
    doc = {"schema": 1, "generated_at": now, "sources": {}}
    for name, fn in fetchers.items():
        old = (previous.get("sources") or {}).get(name) or {}
        try:
            data, msg = fn(), ""
        except Exception as e:  # noqa: BLE001 - 한 곳이 실패해도 나머지는 모은다
            data, msg = None, type(e).__name__ + (": " + str(e) if isinstance(e, (LookupError, ValueError)) else "")
        if data is None:
            doc[name] = previous.get(name) or []
            doc["sources"][name] = {"ok": False, "msg": msg[:120], "received_at": old.get("received_at")}
        else:
            # 공시가 한 건도 없는 새벽·쉬는 날에는 지난 목록을 남긴다(날짜가 함께 보인다)
            doc[name] = data or previous.get(name) or []
            doc["sources"][name] = {"ok": True, "msg": "", "received_at": now}
    return doc


def main():
    now = dt.datetime.now(KST).isoformat(timespec="seconds")
    doc = collect(load_previous(), now, {"coins": fetch_coins, "fx": fetch_fx, "filings": fetch_filings})
    print(json.dumps(doc["sources"], ensure_ascii=False, indent=1))
    if not any(s["ok"] for s in doc["sources"].values()):
        print("받은 자료가 하나도 없어 파일을 바꾸지 않음")
        return 1
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fp:
        json.dump(doc, fp, ensure_ascii=False, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

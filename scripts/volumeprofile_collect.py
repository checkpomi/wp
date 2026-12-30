# -*- coding: utf-8 -*-
"""매물대 보기(pomiai_volumeprofile.html) 자료 수집기.

자료: 금융위원회_주식시세정보 (공공데이터포털 15094808, 공공누리 제1유형, 2026-12-31 확인)
저장: data/volumeprofile/s/<종목코드>.csv  날짜,시가,고가,저가,종가,거래량[,조정비율]  (뒤에 덧붙이기만 함)
      data/volumeprofile/latest.json       시가총액 상위 종목 요약

원자료는 비수정주가라서, 거래소가 정한 기준가(종가 - 대비)와 전날 종가가 다르면
그 비율(액면분할·증자 등)을 마지막 칸에 적고, 계산할 때 이전 가격에 곱한다.
인증키는 환경 변수 DATA_GO_KR_KEY 로만 받고 어디에도 출력하지 않는다. 표준 라이브러리만 쓴다.
"""
import concurrent.futures as cf
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("VP_API", "https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3")
OUT = os.environ.get("VP_OUT", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "volumeprofile"))
START = "20230102"
TOP = {"KOSPI": 200, "KOSDAQ": 150}
KEY = urllib.parse.unquote(os.environ.get("DATA_GO_KR_KEY", "").strip())
PAGE = 3000


class Stop(Exception):
    pass


def call(**q):
    """한 쪽을 받는다. 오류 문구에 주소(인증키)가 섞이지 않게 종류만 알린다."""
    url = API + "?" + urllib.parse.urlencode(dict(q, serviceKey=KEY, resultType="json"))
    why = ""
    for i in range(4):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                raw = r.read().decode("utf-8", "replace")
            d = json.loads(raw)
            d = d.get("response", d)
            code = str(d.get("header", {}).get("resultCode", ""))
            if code in ("00", "0", "000"):
                return d["body"]
            why = "결과코드 " + code
        except urllib.error.HTTPError as e:
            why = "HTTP %d" % e.code
            if e.code in (401, 403):
                break
        except ValueError:
            why = "JSON이 아닌 응답(인증키 등록 여부 확인)"
        except (OSError, KeyError) as e:
            why = type(e).__name__
        time.sleep(2 * (i + 1))
    raise Stop("자료를 받지 못했습니다: " + why)


def fetch(**q):
    rows, page = [], 1
    while True:
        b = call(numOfRows=PAGE, pageNo=page, **q)
        it = (b.get("items") or {})
        it = it.get("item") if isinstance(it, dict) else it
        it = [it] if isinstance(it, dict) else (it or [])
        rows += it
        if not it or len(rows) >= int(b.get("totalCount") or 0):
            return rows
        page += 1


def num(x):
    return float(str(x or 0).replace(",", ""))


def norm(r):
    code = str(r["srtnCd"]).strip()
    code = code[1:] if len(code) == 7 else code
    c, o, h, l = (int(num(r.get(k))) for k in ("clpr", "mkp", "hipr", "lopr"))
    if c <= 0:
        return None
    if min(o, h, l) <= 0:           # 거래정지일
        o = h = l = c
    return {"code": code, "d": str(r["basDt"]), "o": o, "h": max(h, o, c), "l": min(l, o, c), "c": c,
            "v": int(num(r.get("trqu"))), "base": c - num(r.get("vs")), "flt": num(r.get("fltRt")),
            "name": str(r.get("itmsNm", "")).strip(), "mkt": str(r.get("mrktCtg", "")).strip().upper(),
            "cap": num(r.get("mrktTotAmt"))}


def path(code):
    return os.path.join(OUT, "s", code + ".csv")


def read(code):
    out = []
    if os.path.exists(path(code)):
        with open(path(code), encoding="ascii") as f:
            for ln in f:
                p = ln.strip().split(",")
                if len(p) >= 6:
                    out.append([p[0]] + [int(x) for x in p[1:6]] + [float(p[6]) if len(p) > 6 else 1.0])
    return out


def append(code, rows):
    """저장된 마지막 날 뒤의 줄만 덧붙인다."""
    old = read(code)
    last, prev = (old[-1][0], old[-1][4]) if old else ("", None)
    lines = []
    for r in sorted(rows, key=lambda r: r["d"]):
        if r["d"] <= last:
            continue
        f = r["base"] / prev if prev and r["base"] > 0 else 1.0
        tail = ",%.6g" % f if abs(f - 1) > 0.002 else ""
        lines.append("%s,%d,%d,%d,%d,%d%s\n" % (r["d"], r["o"], r["h"], r["l"], r["c"], r["v"], tail))
        last, prev = r["d"], r["c"]
    if lines:
        os.makedirs(os.path.dirname(path(code)), exist_ok=True)
        with open(path(code), "a", encoding="ascii", newline="\n") as f:
            f.writelines(lines)
    return len(lines)


def adjusted(rows):
    out, k = [], 1.0
    for d, o, h, l, c, v, f in reversed(rows):
        out.append((d, o * k, h * k, l * k, c * k, v / k))
        k *= f
    return out[::-1]


def summary(code):
    r = adjusted(read(code))
    c = r[-1][4]
    s = {"n": len(r)}
    if len(r) >= 120:
        s["dp"] = round(c / (sum(x[4] for x in r[-120:]) / 120) * 100, 1)
    a = t = 0.0
    for _, _, h, l, _, v in r[-240:]:
        t += v
        if l >= c and h > c:
            a += v
        elif h > c:
            a += v * (h - c) / (h - l)
        elif h == l == c:
            a += v / 2
    if t:
        s["ov"] = round(100 * a / t, 1)
    return s


def main():
    if not KEY:
        print("DATA_GO_KR_KEY 가 아직 없어 수집하지 않았습니다.")
        return 0
    meta = os.path.join(OUT, "latest.json")
    old = {}
    if os.path.exists(meta):
        with open(meta, encoding="utf-8") as f:
            old = json.load(f)
    if old:
        begin = old["as_of"]                  # 같은 날도 다시 받아 순위 목록을 온전히 만든다
    else:
        begin = time.strftime("%Y%m%d", time.gmtime(time.time() + 9 * 3600 - 14 * 86400))
    recent = [x for x in (norm(r) for r in fetch(beginBasDt=begin)) if x]
    if not recent:
        raise Stop("새 자료가 비어 있습니다")
    day = max(x["d"] for x in recent)
    if old and day <= old["as_of"]:
        print("새 거래일이 없습니다. 마지막 자료 " + day)
        return 0
    today = [x for x in recent if x["d"] == day]
    tops = []
    for m, n in TOP.items():
        ranked = sorted((x for x in today if x["mkt"] == m), key=lambda x: -x["cap"])[:n]
        if len(ranked) < n:
            raise Stop("%s 종목이 %d개뿐이라 저장하지 않았습니다" % (m, len(ranked)))
        tops += [(i + 1, x) for i, x in enumerate(ranked)]
    by = {}
    for x in recent:
        by.setdefault(x["code"], []).append(x)
    have = {f[:-4] for f in os.listdir(os.path.join(OUT, "s"))} if os.path.isdir(os.path.join(OUT, "s")) else set()
    new = [x["code"] for _, x in tops if x["code"] not in have]
    if old:
        for code in have:
            append(code, by.get(code, []))

    def backfill(code):
        rows = [y for y in (norm(r) for r in fetch(srtnCd=code, beginBasDt=START)) if y and y["code"] == code]
        return append(code, [y for y in rows if y["d"] <= day])

    with cf.ThreadPoolExecutor(4) as ex:
        for code, n in zip(new, ex.map(backfill, new)):
            if not n:
                raise Stop("%s 의 지난 시세가 비어 있습니다" % code)
    stocks = []
    for rank, x in tops:
        s = {"code": x["code"], "name": x["name"], "m": x["mkt"], "r": rank, "c": x["c"], "p": x["flt"]}
        s.update(summary(x["code"]))
        stocks.append(s)
    with open(meta, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"as_of": day, "stocks": stocks}, f, ensure_ascii=False, separators=(",", ":"))
    print("기준일 %s, %d종목, 새로 채운 종목 %d개" % (day, len(stocks), len(new)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Stop as e:
        print("중단: %s" % e)
        sys.exit(1)

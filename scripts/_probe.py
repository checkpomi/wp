import time, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import volumeprofile_collect as m, json, urllib.parse, urllib.request
def t(label, **q):
    a = time.time()
    try:
        u = m.API + "?" + urllib.parse.urlencode(dict(q, serviceKey=m.KEY, resultType="json"))
        raw = urllib.request.urlopen(u, timeout=45).read().decode("utf-8", "replace")
        try:
            d = json.loads(raw); d = d.get("response", d); b = d.get("body") or {}
            it = (b.get("items") or {}); it = it.get("item") if isinstance(it, dict) else it
            it = [it] if isinstance(it, dict) else it or []
            print(label, "%.1fs" % (time.time() - a), d.get("header"), "total", b.get("totalCount"), "got", len(it), {k: v for k, v in (it[0] if it else {}).items()}, flush=True)
        except ValueError:
            print(label, "%.1fs" % (time.time() - a), "not json", len(raw), raw[:150].replace(m.KEY, "***"), flush=True)
    except Exception as e:
        print(label, "%.1fs" % (time.time() - a), type(e).__name__, getattr(e, "code", ""), flush=True)
t("basDt", basDt="20261229", numOfRows=10, pageNo=1)
t("basDt3000", basDt="20261229", numOfRows=3000, pageNo=1)
t("basDt1000", basDt="20261228", numOfRows=1000, pageNo=1)
t("begin", beginBasDt="20261226", numOfRows=1000, pageNo=1)
t("srtn+begin", srtnCd="005930", beginBasDt="20230102", numOfRows=1000, pageNo=1)
t("srtn+begin3000", srtnCd="000660", beginBasDt="20230102", numOfRows=3000, pageNo=1)
t("likeSrtn", likeSrtnCd="005930", beginBasDt="20230102", numOfRows=1000, pageNo=1)
t("isin", isinCd="KR7005930003", beginBasDt="20230102", numOfRows=1000, pageNo=1)
t("like month", likeBasDt="202611", numOfRows=1000, pageNo=1)

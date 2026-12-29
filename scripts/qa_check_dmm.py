"""DMM の候補取り（hq_dmm.py）の回帰テスト。DMM・Firestore には触らない（偽物で確かめる）。

    python scripts/qa_check_dmm.py
"""
import contextlib
import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from scripts import hq_dmm as h  # noqa: E402

KEY, AFF = "SECRETKEY123", "dummy-990"


def check(cond, msg):
    if not cond:
        print(f"NG: {msg}")
        sys.exit(1)
    print(f"OK: {msg}")


class Res:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def json(self):
        return self.data


class DB:
    def __init__(self):
        self.rows = {}

    def collection(self, name):
        self.name = name
        return self

    def document(self, i):
        self.i = i
        return self

    def set(self, d, merge=False):
        self.rows[(self.name, self.i)] = d


def item(cid, title, genre="ドラマ", link="https://example.com/a"):
    return {"content_id": cid, "title": title, "affiliateURL": link, "date": "2026-12-01 00:00:00",
            "prices": {"price": "300~"}, "review": {"count": 5, "average": "4.50"}, "imageURL": {"large": "x"},
            "iteminfo": {"genre": [{"id": 1, "name": genre}], "actress": [{"id": 2, "name": "出演者名"}]}}


ITEMS = [item("ok1", "雨の夜の話"), item("ng1", "学園の話"), item("ng2", "夜の話", genre="女子校生"), item("ng3", "夜の話", link="")]


def go(get, enabled="1", aff=AFF, dry=False):
    os.environ.update(KCS_DMM_ENABLED=enabled, DMM_API_ID="\ufeff" + KEY, DMM_AFFILIATE_ID=aff)
    db, buf = DB(), io.StringIO()
    with contextlib.redirect_stdout(buf):
        res = h.run(db, dry_run=dry, get=get)
    return res, db, buf.getvalue()


calls = []


def good(url, params, timeout):
    calls.append(params)
    return Res({"result": {"status": 200, "items": ITEMS}})


def boom(url, params, timeout):
    raise ConnectionError(f"{url}?api_id={params['api_id']}")


res, db, out = go(good, enabled="")
check(res.get("off") and not calls, "スイッチが切なら、DMM を呼ばない")
res, db, out = go(good)
check(res["kept"] == 1 and list(db.rows) == [("dmm_items", "ok1")], "決まりに触れる作品・リンクの無い作品は見送る")
row = db.rows[("dmm_items", "ok1")]
check(row["entityId"] == "personal" and row["businessId"] == "adult", "名義と事業が付く")
check("出演者名" not in str(row) and "image" not in str(row), "出演者名・画像を保存しない")
check(calls[-1]["api_id"] == KEY, "鍵に混ざった BOM を取り除く")
check("雨の夜" not in out and KEY not in out and "example.com" not in out, "ログに題名・リンク・鍵が出ない")
res, db, out = go(good, dry=True)
check(res["kept"] == 1 and not db.rows, "dry-run は保存しない")
n = len(calls)
res, db, out = go(good, aff="dummy-001")
check(not res["ok"] and len(calls) == n, "アフィリエイトIDの末尾が違えば、呼ばずに止まる")
res, db, out = go(boom)
check(not res["ok"] and KEY not in out and "ConnectionError" in out, "通信の失敗でも、鍵がログに出ない")
res, db, out = go(lambda *a, **k: Res({}, 400))
check(not res["ok"] and "HTTP 400" in out, "API のエラーは番号だけ出す")
print("すべて通過")

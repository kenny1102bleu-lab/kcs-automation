"""エマの紹介候補を DMM の商品情報API から取り、Firestore の dmm_items（非公開）に置く（WF-27）。

- 投稿も下書きもしない。候補を置くだけ。使う作品は謙一が選ぶ。
- スイッチ: リポジトリの変数 KCS_DMM_ENABLED が 1 のときだけ動く（最初は切。DMM へ利用規約 第9条1項(8)(9) の扱いを確かめてから入れる）。
- このリポジトリは公開。ログに出すのは件数だけ（題名・リンク・鍵は出さない）。

    python scripts/hq_dmm.py [--sort rank] [--dry-run]
"""
import argparse
import datetime as dt
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts import hq_discord as hd  # noqa: E402
from scripts.common import dmm_client as dmm  # noqa: E402
from scripts.common.env_clean import clean_env  # noqa: E402


def run(db, sort: str = "rank", dry_run: bool = False, now=None, get=None) -> dict:
    if clean_env("KCS_DMM_ENABLED") != "1":
        print("[DMM] スイッチが切れているので、何もしません")
        return {"ok": True, "off": True}
    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        items = dmm.fetch(clean_env("DMM_API_ID"), clean_env("DMM_AFFILIATE_ID"), sort, get=get)
    except dmm.DmmError as e:
        print(f"[DMM] 取得できませんでした（{e}）")
        return {"ok": False}
    rows = [c for n, it in enumerate(items, 1) if (c := dmm.candidate(it, sort, n, now.isoformat()))]
    if not dry_run:
        for c in rows:
            doc_id = re.sub(r"[^A-Za-z0-9_-]", "_", c["contentId"])
            db.collection("dmm_items").document(doc_id).set(c, merge=True)
    print(f"[DMM] 取得 {len(items)}件 → 候補 {len(rows)}件・見送り {len(items) - len(rows)}件{'（dry-run: 保存していません）' if dry_run else ''}")
    return {"ok": True, "fetched": len(items), "kept": len(rows)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sort", choices=dmm.SORTS, default="rank")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    db = None
    if not args.dry_run and clean_env("KCS_DMM_ENABLED") == "1":
        db = hd.firestore_client()
        if db is None:
            print("[DMM] FIREBASE_SERVICE_ACCOUNT_JSON がありません")
            return 1
    return 0 if run(db, args.sort, args.dry_run)["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

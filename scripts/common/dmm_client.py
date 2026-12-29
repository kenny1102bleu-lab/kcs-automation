"""DMMアフィリエイト 商品情報API（v3 ItemList）の取得と、エマの決まりに合う作品だけを残す部品。

- 鍵: DMM_API_ID / DMM_AFFILIATE_ID（末尾は 990〜999。それ以外は API がエラーを返す）。値はログに出さない。
- requests の例外の文には api_id 入りの URL が入ることがあるので、外へ出すのは例外の種類か HTTP の番号だけ。
- 出演者名・画像は保存しない（エマの決まり）。
"""
import re

import requests

from . import planner

API = "https://api.dmm.com/affiliate/v3/ItemList"
SORTS = ("rank", "date", "review")
# 題名・ジャンルにあれば見送る語（planner.ALWAYS_BLOCK_WORDS に足すもの）。迷ったら見送る
EXTRA_BLOCK = (
    "女子校生", "女子高生", "女子大生", "学園", "学校", "生徒", "教え子", "ブルマ", "セーラー", "スクール", "幼", "妹", "娘",
    "初めて", "初体験", "お泊まり", "無理やり", "強制", "強姦", "レイプ", "痴漢", "盗撮", "睡眠", "催眠", "監禁", "脅迫", "凌辱", "拘束",
)


class DmmError(RuntimeError):
    """外に出してよい短い理由だけを持つ。"""


def valid_affiliate_id(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_]+-99[0-9]", value or ""))


def fetch(api_id: str, affiliate_id: str, sort: str = "rank", hits: int = 30, get=None) -> list[dict]:
    """FANZA動画の作品一覧。失敗は DmmError（鍵や URL は含めない）。"""
    if not api_id or not affiliate_id:
        raise DmmError("鍵がありません")
    if not valid_affiliate_id(affiliate_id):
        raise DmmError("DMM_AFFILIATE_ID の末尾が 990〜999 ではありません")
    if sort not in SORTS:
        raise DmmError("並び順が不正です")
    params = {"api_id": api_id, "affiliate_id": affiliate_id, "site": "FANZA", "service": "digital", "floor": "videoa",
              "hits": max(1, min(int(hits), 100)), "sort": sort, "output": "json"}
    try:
        r = (get or requests.get)(API, params=params, timeout=30)
        status = r.status_code
        data = r.json() if status == 200 else {}
    except Exception as e:  # noqa: BLE001
        raise DmmError(type(e).__name__) from None
    if status != 200:
        raise DmmError(f"HTTP {status}")
    result = data.get("result") if isinstance(data, dict) else None
    if not isinstance(result, dict) or str(result.get("status")) != "200" or not isinstance(result.get("items"), list):
        raise DmmError("APIの応答が想定と違います")
    return result["items"]


def _genres(item: dict) -> list[str]:
    return [str(g.get("name", "")) for g in (item.get("iteminfo") or {}).get("genre") or [] if g.get("name")]


def blocked_word(item: dict) -> str:
    """見送る理由の語（無ければ空）。"""
    text = " ".join([str(item.get("title", "")), *_genres(item)])
    return next((w for w in (*planner.ALWAYS_BLOCK_WORDS, *EXTRA_BLOCK) if w in text), "")


def candidate(item: dict, sort: str, rank: int, fetched_at: str) -> dict | None:
    """保存する形にする。見送る作品・リンクの無い作品は None。"""
    link = str(item.get("affiliateURL") or "")
    if not item.get("content_id") or not link.startswith("https://") or blocked_word(item):
        return None
    review, price = item.get("review") or {}, item.get("prices") or {}
    return {
        "contentId": str(item["content_id"]), "title": str(item.get("title", "")), "link": link,
        "genres": _genres(item), "releaseDate": str(item.get("date", "")),
        "priceText": str(price.get("price", "")), "listPriceText": str(price.get("list_price", "")),
        "reviewAverage": str(review.get("average", "")), "reviewCount": int(review.get("count") or 0),
        "sort": sort, "position": rank, "fetchedAt": fetched_at,
        "entityId": "personal", "businessId": "adult", "accountId": "emma",
    }

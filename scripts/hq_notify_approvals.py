"""新しい承認待ち（Firestore の approvals）を、担当マネージャーの Discord チャンネルへ送る。

- 承認待ちは事業（businessId）を持つ。事業には担当マネージャー（managerId）が付いている。
  → その担当のチャンネルへ。対応表が無い・担当が無いときは「総合」へ。
- 送ったものには notifiedAt を付け、二度送らない。
- Xの下書き（kind=x_post）は、全キャラ共通の形にする: 「〇〇-x投稿」の部屋へ、文面と「Xで開いて投稿する」リンクを送る。
  謙一はリンクを押し、アカウントを確かめて「ポスト」を押すだけ。秘書室での承認は要らないので、状態を「部屋へ送付」にして
  承認待ちから外す（WF-24 は「承認」だけを見るので、二重に投稿されない）。部屋の指定（対応表の x_◯◯）が無いアカウントは今までどおり。
- 対応表（knowledge/discord）がまだ無ければ、何もしない（チャンネルを作るのが先）。
- ログに出すのは件数だけ。承認待ちの題名・取引先名・金額は、公開リポジトリのログに出さない（Discord にだけ送る）。

    python scripts/hq_notify_approvals.py [--dry-run]
"""
import argparse
import datetime as dt
import os
import sys
from urllib.parse import quote

# `python scripts/xxx.py` で起動すると、リポジトリの直下が import の探す場所に入らない。先に足す（secretary_morning.py と同じ）
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts import hq_discord as hd  # noqa: E402
from scripts.common.post_writer import X_MAX_WEIGHT, x_weight  # noqa: E402

ROOM_SENT = "部屋へ送付"  # Xの下書きを部屋に届けたあとの状態
DISCORD_MAX = 2000


def message_of(a: dict) -> str:
    dept = a.get("department") or ""
    entity = hd.ENTITY_LABEL.get(a.get("entityId"), "")
    mark = f"【{entity}】" if entity else ""
    return (
        f"**承認待ち**{mark}（{dept}）\n{a.get('title', '')}\n"
        "→ 中枢アプリの「秘書室」で、承認・却下してください"
    )


def x_messages(a: dict, plan: dict) -> list[str]:
    """Xの下書きを、みなとと同じ形にする。長すぎてDiscordの上限を超えるときは、リンクを別の1通に分ける。"""
    name = str(plan.get("name") or a.get("accountId") or "").split("（")[0]
    text = str(a.get("text") or "")
    planned = str(a.get("plannedDate") or "")
    day = f"{int(planned[5:7])}/{int(planned[8:10])}" if len(planned) == 10 else ""
    handle = str(plan.get("xHandle") or "").lstrip("@")
    head = f"**{name}｜X投稿案**" + (f"（{day}に出す分）" if day else "")
    link = f"👉 [Xで開いて投稿する](<https://x.com/intent/post?text={quote(text, safe='')}>)"
    foot = f"アカウントが **{'@' + handle if handle else name}** になっているのを確かめてから「ポスト」を押してください。"
    reply = f"投稿したあと、自分の返信に貼る文（リンクも付ける）:\n```\n{a['reply']}\n```" if a.get("reply") else ""
    size = f"文字数の目安 {x_weight(text)}/{X_MAX_WEIGHT}"
    one = "\n\n".join(x for x in (f"{head}\n{text}", link, f"{foot}\n{size}", reply) if x)
    if len(one) <= DISCORD_MAX:
        return [one]
    return ["\n\n".join(x for x in (f"{head}\n{text}", f"{foot}\n{size}", reply) if x), link]


def send_x_drafts(db, waiting, channels, send, dry_run, now) -> tuple[set, int, int]:
    """部屋のあるアカウントのXの下書きを届ける。(ここで扱ったID, 送信数, 失敗数)。期限切れは送らず、そのまま残す。"""
    handled, sent, failed, plans = set(), 0, 0, {}
    rows = [(d.id, d.to_dict() or {}) for d in waiting]
    for doc_id, a in sorted(rows, key=lambda r: str(r[1].get("plannedDate") or "")):
        room = hd.x_room_for(a, channels)
        if not room or not a.get("text"):
            continue
        handled.add(doc_id)
        if a.get("expiresAt") and dt.datetime.fromisoformat(a["expiresAt"]) < now:
            continue
        if dry_run:
            sent += 1
            continue
        account = a["accountId"]
        if account not in plans:
            snap = db.collection("knowledge").document(f"plan_{account}").get()
            plans[account] = (snap.to_dict() or {}) if snap.exists else {}
        if all([send(room, m) for m in x_messages(a, plans[account])]):
            db.collection("approvals").document(doc_id).update(
                {"status": ROOM_SENT, "notifiedAt": a.get("notifiedAt") or now.isoformat(), "roomSentAt": now.isoformat()})
            sent += 1
        else:
            failed += 1
    return handled, sent, failed


def run(db, dry_run: bool = False, send=None, now=None) -> dict:
    send = send or hd.send_to_channel
    now = now or dt.datetime.now(dt.timezone.utc)
    doc = db.collection(hd.DOC[0]).document(hd.DOC[1]).get()
    if not doc.exists:
        print("[通知] Discord の対応表がまだありません（チャンネル作成が先）。何もしません")
        return {"skipped": True, "sent": 0, "failed": 0, "new": 0}
    channels = hd.effective_channels(doc.to_dict() or {})
    businesses = {d.id: d.to_dict() for d in db.collection("businesses").stream()}
    waiting = [
        d for d in db.collection("approvals").where("status", "==", "待ち").stream()
    ]
    handled, x_sent, x_failed = send_x_drafts(db, waiting, channels, send, dry_run, now)
    fresh = [d for d in waiting if d.id not in handled and not (d.to_dict() or {}).get("notifiedAt")]
    sent = failed = 0
    for d in fresh:
        a = d.to_dict() or {}
        channel_id = hd.channel_for(a, businesses, channels)
        if not channel_id:
            failed += 1
            continue
        if dry_run:
            sent += 1
            continue
        if send(channel_id, message_of(a)):
            db.collection("approvals").document(d.id).update({"notifiedAt": now.isoformat()})
            sent += 1
        else:
            failed += 1
    tail = "（dry-run: 送っていません）" if dry_run else ""
    print(f"[通知] 承認待ち {len(waiting)}件のうち新しいもの {len(fresh)}件 → 送信 {sent}件・失敗 {failed}件／Xの部屋へ {x_sent}件・失敗 {x_failed}件{tail}")
    return {"skipped": False, "sent": sent, "failed": failed, "new": len(fresh), "x_sent": x_sent, "x_failed": x_failed}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    db = hd.firestore_client()
    if db is None:
        print("[通知] FIREBASE_SERVICE_ACCOUNT_JSON がありません")
        return 1
    run(db, dry_run=args.dry_run)
    return 0  # 失敗の件数はログに出る。30分ごとに失敗メールが飛ばないよう、終了コードは 0（鍵の問題などは上で 1）


if __name__ == "__main__":
    sys.exit(main())

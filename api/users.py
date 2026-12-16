"""账号管理命令（密码在终端里输入，不会显示、不会留在命令历史里）。

  uv run python -m api.users add admin --role admin     创建 / 重设管理员
  uv run python -m api.users add sato --employee E1001  创建 / 重设普通用户（关联员工）
  uv run python -m api.users demo                       一次创建 5 个演示员工账号（共用一个密码）
  uv run python -m api.users list                       一览
  uv run python -m api.users delete sato                删除
"""
import argparse
import getpass
import sys

from api.auth import hash_password
from rag import appdb, hr

DEMO = {"sato": "E1001", "suzuki": "E1002", "takahashi": "E1003", "tanaka": "E1004", "ito": "E1005"}


def ask_password(label: str) -> str:
    while True:
        p1 = getpass.getpass(f"{label} のパスワード（8 文字以上）: ")
        if len(p1) < 8:
            print("8 文字以上にしてください")
            continue
        if getpass.getpass("もう一度: ") != p1:
            print("一致しません")
            continue
        return p1


def employee_name(no: str) -> str:
    try:
        return hr.get_profile(no)["氏名"]
    except Exception as e:
        sys.exit(f"社員 {no} が見つかりません（人事DBは起動していますか？）：{e}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("username")
    a.add_argument("--role", choices=["admin", "user"], default="user")
    a.add_argument("--employee", help="関連付ける社員番号（例 E1001）")
    a.add_argument("--name", help="表示名（省略時：社員名 / ユーザー名）")
    sub.add_parser("demo")
    sub.add_parser("list")
    d = sub.add_parser("delete")
    d.add_argument("username")
    args = ap.parse_args()

    if args.cmd == "add":
        if args.role == "user" and not args.employee:
            sys.exit("一般ユーザーは --employee（社員番号）が必要です")
        name = args.name or (employee_name(args.employee) if args.employee else args.username)
        appdb.upsert_user(args.username, hash_password(ask_password(args.username)), args.role, args.employee, name)
        print(f"✅ {args.username}（{args.role}{' / ' + args.employee if args.employee else ''}）を保存しました")
    elif args.cmd == "demo":
        pw = ask_password("デモ社員 5 人共通")
        for username, no in DEMO.items():  # 同じパスワードでも、ハッシュはユーザーごとに別の salt
            appdb.upsert_user(username, hash_password(pw), "user", no, employee_name(no))
            print(f"✅ {username} → {no}")
    elif args.cmd == "list":
        for u in appdb.list_users():
            print(f"{u['username']:<12} {u['role']:<6} {u['employee_no'] or '-':<6} {u['display_name']}  最終ログイン {u['last_login_at'] or '-'}")
    elif args.cmd == "delete":
        print("削除しました" if appdb.delete_user(args.username) else "見つかりません")


if __name__ == "__main__":
    main()

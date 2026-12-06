#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gdrive_auth.py — 一次性给 screener.py 授权访问 Google Drive（个人Gmail，设备码流程）。

用法（在VM上）：
    source ~/.asx_env && cd ~/asx && python3 gdrive_auth.py          # 授权 + 写入~/.asx_env + 上传一个测试文件
    source ~/.asx_env && cd ~/asx && python3 gdrive_auth.py --test   # 只测试上传（不重新授权）

前提：~/.asx_env 里已有
    export GDRIVE_CLIENT_ID="..."
    export GDRIVE_CLIENT_SECRET="..."
（Google Cloud里创建OAuth客户端时，类型选"电视和受限输入设备 / TVs and Limited Input devices"。
 详细步骤见 GDRIVE_SETUP.md。）

权限范围只有 drive.file：本程序只能访问它自己创建的文件/文件夹，看不到你Drive里的其他文件。
授权成功后，refresh token 写入 ~/.asx_env（写入前自动备份为 ~/.asx_env.bak_gdrive）。
screener.py 每天从环境变量读取凭据，无需再手动操作。
"""
import os
import sys
import time
import shutil
from datetime import datetime

import requests

SCOPE           = "https://www.googleapis.com/auth/drive.file"
DEVICE_CODE_URL = "https://oauth2.googleapis.com/device/code"
TOKEN_URL       = "https://oauth2.googleapis.com/token"
GRANT_TYPE      = "urn:ietf:params:oauth:grant-type:device_code"
ENV_PATH        = os.path.expanduser("~/.asx_env")
HERE            = os.path.dirname(os.path.abspath(__file__))


def _client_from_env() -> tuple:
    cid = os.environ.get("GDRIVE_CLIENT_ID", "").strip()
    sec = os.environ.get("GDRIVE_CLIENT_SECRET", "").strip()
    if not cid or not sec:
        print("❌ 环境变量里没有 GDRIVE_CLIENT_ID / GDRIVE_CLIENT_SECRET。")
        print("   先把它们写进 ~/.asx_env（export GDRIVE_CLIENT_ID=\"...\" 这种格式），")
        print("   然后用 source ~/.asx_env && python3 gdrive_auth.py 重新运行。")
        sys.exit(1)
    return cid, sec


def request_device_code(cid: str) -> dict:
    r = requests.post(DEVICE_CODE_URL, data={"client_id": cid, "scope": SCOPE}, timeout=30)
    if r.status_code != 200:
        print("❌ 申请设备码失败：HTTP", r.status_code)
        print(r.text[:600])
        if "invalid_scope" in r.text:
            print("→ Google 不接受 drive.file 这个范围用于设备码流程。把上面这段输出贴给 Claude，换成在电脑上授权的方案。")
        elif "invalid_client" in r.text or "unauthorized_client" in r.text:
            print("→ 检查 Client ID 是否复制完整，客户端类型是否选了「电视和受限输入设备」。")
        sys.exit(1)
    return r.json()


def poll_for_token(cid: str, sec: str, dev: dict) -> str:
    interval = int(dev.get("interval", 5))
    deadline = time.time() + int(dev.get("expires_in", 1800))
    while time.time() < deadline:
        time.sleep(interval)
        r = requests.post(TOKEN_URL, data={
            "client_id": cid, "client_secret": sec,
            "device_code": dev["device_code"], "grant_type": GRANT_TYPE,
        }, timeout=30)
        try:
            j = r.json()
        except ValueError:
            j = {}
        if r.status_code == 200:
            if j.get("refresh_token"):
                return j["refresh_token"]
            print("❌ 授权成功但响应里没有 refresh_token：", str(j)[:300])
            sys.exit(1)
        err = j.get("error", "")
        if err == "authorization_pending":
            continue
        if err == "slow_down":
            interval += 5
            continue
        if err == "access_denied":
            print("❌ 你在授权页面点了拒绝。")
            sys.exit(1)
        if err == "expired_token":
            print("❌ 验证码已过期，请重新运行脚本。")
            sys.exit(1)
        print("❌ 换取token失败：HTTP", r.status_code, r.text[:400])
        sys.exit(1)
    print("❌ 等待授权超时，请重新运行脚本。")
    sys.exit(1)


def write_env(key: str, value: str) -> None:
    lines = []
    if os.path.exists(ENV_PATH):
        backup = ENV_PATH + ".bak_gdrive"
        if not os.path.exists(backup):
            shutil.copy2(ENV_PATH, backup)
        with open(ENV_PATH, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    prefixes = ("export " + key + "=", key + "=")
    lines = [ln for ln in lines if not ln.strip().startswith(prefixes)]
    lines.append('export ' + key + '="' + value + '"')
    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def test_upload() -> bool:
    for k in ("GDRIVE_CLIENT_ID", "GDRIVE_CLIENT_SECRET", "GDRIVE_REFRESH_TOKEN"):
        if not os.environ.get(k, "").strip():
            print("❌ 缺少环境变量 " + k + "（先 source ~/.asx_env）")
            return False
    sys.path.insert(0, HERE)
    import screener  # 用的就是每天真实运行的那套上传代码，测试结果有代表性
    name = "asx_drive_test_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".txt"
    ok, info = screener.upload_to_drive(name, "ASX Drive upload test OK\n中文测试 ✔\n")
    if ok:
        print("✅ 测试文件已上传（" + info + "）：" + name)
        print("   去 Google Drive 找名为 " + screener.GDRIVE_FOLDER_NAME + " 的文件夹（默认在「我的云端硬盘」根目录）。")
        print("   文件夹可以随意移动到别的位置，不会影响以后的自动上传。")
        return True
    print("❌ 测试上传失败：" + info)
    return False


def main() -> None:
    if "--test" in sys.argv:
        sys.exit(0 if test_upload() else 1)

    cid, sec = _client_from_env()
    dev = request_device_code(cid)
    url = dev.get("verification_url") or dev.get("verification_uri") or "https://www.google.com/device"
    print("")
    print("=" * 50)
    print("请在手机浏览器打开：", url)
    print("输入代码：", dev.get("user_code"))
    print("用你的个人Gmail登录并点「允许」。")
    print("（若提示「应用未验证」：点 高级 → 继续前往，这是你自己的应用。）")
    print("=" * 50)
    print("等待授权中...（Ctrl+C 取消）")

    refresh = poll_for_token(cid, sec, dev)
    print("✅ 授权成功。")

    ans = input("把 refresh token 写入 " + ENV_PATH + " ？[Y/n] ").strip().lower()
    if ans in ("", "y", "yes"):
        write_env("GDRIVE_REFRESH_TOKEN", refresh)
        print("✅ 已写入 " + ENV_PATH + "（原文件备份在 " + ENV_PATH + ".bak_gdrive）")
    else:
        print("请手动把下面这行加进 " + ENV_PATH + "：")
        print('export GDRIVE_REFRESH_TOKEN="' + refresh + '"')

    os.environ["GDRIVE_REFRESH_TOKEN"] = refresh
    print("\n开始上传测试文件...")
    sys.exit(0 if test_upload() else 1)


if __name__ == "__main__":
    main()

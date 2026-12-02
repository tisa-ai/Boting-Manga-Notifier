import os
import json
import urllib.request
import urllib.parse

# 從 GitHub Secrets 取得 Telegram 設定
BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

if not BOT_TOKEN or not CHAT_ID:
    raise ValueError("找不到 Telegram Bot Token 或 Chat ID")

# 測試通知內容
message = """
📚 柏廷的漫畫更新通知系統

✅ GitHub Actions 測試成功！

追蹤漫畫：魔法少年賈修 II
追蹤版本：台灣中文版（東立）

目前 Telegram 通知功能正常。
"""

# 發送 Telegram 訊息
url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

data = urllib.parse.urlencode({
    "chat_id": CHAT_ID,
    "text": message
}).encode("utf-8")

request = urllib.request.Request(url, data=data, method="POST")

with urllib.request.urlopen(request, timeout=30) as response:
    result = json.loads(response.read().decode("utf-8"))

if result.get("ok"):
    print("Telegram 通知發送成功！")
else:
    raise RuntimeError("Telegram 通知發送失敗")

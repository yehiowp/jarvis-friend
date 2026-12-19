from __future__ import annotations

"""Permission levels L0-L5 from the merged design spec."""

LEVELS = {
    0: "公開資訊研究",
    1: "本地低風險分析",
    2: "已授權例行任務",
    3: "程式更新/一般設備控制",
    4: "敏感資料/新增權限/付費",
    5: "正式交易/轉帳/門鎖/高風險操作",
}

_L5 = ("下單", "買入", "賣出", "轉帳", "提領", "付款", "門鎖", "開鎖", "槓桿")
_L4 = ("刪除", "寄出", "傳送訊息", "傳訊息", "授權", "安裝套件", "改密碼")
_L3 = ("關閉視窗", "鎖定電腦", "打開", "開啟", "截圖", "音量", "捲動", "點擊")


def classify(text: str) -> int:
    compact = text.replace(" ", "")
    if any(word in compact for word in _L5):
        return 5
    if any(word in compact for word in _L4):
        return 4
    if any(word in compact for word in _L3):
        return 3
    if any(word in compact for word in ("搜尋", "查詢", "新聞", "天氣")):
        return 0
    return 1


def requires_confirmation(level: int) -> bool:
    return level >= 4

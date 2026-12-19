"""推版前安全掃描：掃到密鑰樣式或敏感檔案就中止（exit 1）。"""
import re, sys
from pathlib import Path
PATTERNS = [r"sk-[A-Za-z0-9]{20,}", r"ghp_[A-Za-z0-9]{20,}", r"AKIA[0-9A-Z]{16}",
            r"-----BEGIN [A-Z ]*PRIVATE KEY", r"(?i)(api[_-]?key|password|token)\s*[:=]\s*['\"][^'\"]{8,}"]
BANNED = {".owner.voice", "owner.voice", "profile.json", ".env"}
bad = []
for p in Path(".").rglob("*"):
    if p.is_dir() or str(p)=="memory/profile.json" or "data" in p.parts or "models" in p.parts or "__pycache__" in p.parts:
        continue
    if p.name in BANNED:
        bad.append(f"敏感檔案: {p}")
        continue
    if p.suffix in {".py", ".md", ".json", ".txt", ".bat", ".js", ".html"} and p.name != "atlas.html":
        text = p.read_text(encoding="utf-8", errors="ignore")
        for pat in PATTERNS:
            if re.search(pat, text):
                bad.append(f"密鑰樣式 {pat[:18]}…: {p}")
if bad:
    print("安全掃描未通過，禁止推送："); [print(" -", b) for b in bad]; sys.exit(1)
print("安全掃描通過：無密鑰樣式、無敏感檔案。")

"""TTS Pronunciation, Polyphone & Anti-AI-Slop Guard for 智竞学堂 V5.2.

Audits every beat's `tts_text` (and `subtitle`) in vibe_samples_2.json so Edge-TTS
(`zh-CN-YunyangNeural` / `zh-CN-YunxiNeural` / `zh-CN-YunjianNeural`) NEVER reads raw
symbols, mangled English abbreviations (e.g. `mid` -> "mèi"), homophone traps
(e.g. `按是什么` -> "暗示什么"), or mispronounced Chinese polyphones (e.g. `新的一行` -> "xíng").

Usage:
  python scripts/tts_pronunciation_guard.py packages/shared-specs/v5/samples/vibe_samples_2.json
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

# 1. Banned AI-slop & marketing hype clichés (zero hits allowed anywhere)
BANNED_AI_MARKETING: list[str] = [
    "降维打击",
    "极限飙车",
    "硬核锚点",
    "彻底终结玄学",
    "一秒测出",
    "神器",
    "保姆级",
    "暴力瓶颈",
    "痛点引入",
    "综上所述",
    "总而言之",
    "不难发现",
    "由此可见",
    "众所周知",
    "极大地提升",
    "极大地降低",
    "范式",
    "赋能",
    "闭环",
    "acwing",
]

# 2. Raw code symbols / abbreviations that MUST NEVER be fed directly into tts_text
FORBIDDEN_TTS_TOKENS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"<<|>>|<=|>=|!=|==|&&|\|\||//|/\*"), "raw C++ operator (translate to natural Chinese)"),
    (re.compile(r"[\[\]{};；\"'`<>]"), "raw code bracket/quote/semicolon in tts_text"),
    (re.compile(r"\b(?:mid|endl|cout|cin|scanf|printf|int|while|for|if|else|return|std|iostream|namespace|vector|lower_bound|upper_bound|target)\b", re.I),
     "raw C++ identifier that TTS may misread (e.g. mid->mèi); use natural Chinese or tested spoken phrasing"),
    (re.compile(r"O\s*\("), "Big-O notation in tts_text (spell out naturally in Chinese)"),
    (re.compile(r"C\+\+", re.I), "raw 'C++' (use 'C 加加' or '程序' if needed — actually test C++ vs C加加)"),
]

# 3. Known Edge-TTS YunjianNeural polyphone traps explicitly forbidden in tts_text
FORBIDDEN_POLYPHONE_PHRASES: list[tuple[str, str]] = [
    ("新的一行", "YunjianNeural misreads '新的一行' as xíng! Rewrite as '换到下一排' or '另起一排'"),
    ("的一行", "Ambiguous '的一行' risks xíng! Rewrite as '一句代码' or '一排文字'"),
    ("几行", "Ambiguous '几行' risks xíng! Rewrite as '几句代码'"),
    ("两行", "Ambiguous '两行' risks xíng! Rewrite as '两句代码' or '两排'"),
    ("三行", "Ambiguous '三行' risks xíng! Rewrite as '三句代码'"),
    ("四行", "Ambiguous '四行' risks xíng! Rewrite as '四句代码'"),
    ("六行", "Ambiguous '六行' risks xíng! Rewrite as '六句代码'"),
    ("七行", "Ambiguous '七行' risks xíng! Rewrite as '七句代码'"),
    ("这行", "Ambiguous '这行' risks xíng! Rewrite as '这句代码'"),
    ("那行", "Ambiguous '那行' risks xíng! Rewrite as '那句代码'"),
    ("每行", "Ambiguous '每行' risks xíng! Rewrite as '每一句'"),
    ("多行", "Ambiguous '多行' risks xíng! Rewrite as '多句'"),
    ("一行", "Ambiguous '一行' risks xíng! Rewrite as '一句' or '第一排'"),
    ("各行", "Ambiguous '各行' risks xíng! Rewrite as '每一句'"),
    ("按是什么", "Homophone trap: sounds like '暗示什么'! Rewrite as '分四步' or '按照是什么'"),
    ("单调", "YunyangNeural misreads '单调性' as dān tiáo xìng! Rewrite as '有序性' or '升序性质'"),
    ("分子", "YunyangNeural misreads '分子' as fèn zǐ! Rewrite as '括号内加一' or '差值加一'"),
    ("运行", ""),  # placeholder ignored below; handled via whitelist
]

# 4. Polyphone character whitelist audit:
# Every occurrence of these high-risk polyphone characters inside tts_text MUST appear
# inside an audio-verified safe Chinese word/phrase!
POLYPHONE_SAFE_WORDS: dict[str, list[str]] = {
    "行": ["运行", "执行", "换行", "第一行", "这一行代码"],
    "重": ["重复", "重新", "重点", "重要", "去重"],
    "数": ["数字", "数组", "数列", "整数", "人数", "次数", "页数", "函数", "算数", "算术", "对数", "指数", "数据", "个数", "负数", "常数", "数一数", "倒数", "元素个数", "数量"],
    "差": ["差值", "相差", "差不多", "误差", "差别", "差距"],
    "传": ["传入", "传递", "传送"],
    "模": ["模板", "模拟", "取模", "模型", "规模"],
    "倒": ["倒序", "倒过来", "倒数"],
    "调": ["调用", "调试", "调整"],
    "弹": ["弹出"],
    "为": ["因为", "为什么", "设为", "成为", "改为", "作为", "变为", "认为"],
    "空": ["空格", "空白", "空间", "清空"],
    "长": ["长度", "很长", "变长", "拉长", "最长", "更长", "总长"],
    "分": ["二分", "分界", "分工", "分号", "分支", "部分", "十分", "满分", "得分", "失分", "分钟", "一分多钟", "区分", "拆分", "分成", "分数", "分四步", "分三步", "分步"],
    "着": ["跟着", "顺着", "照着", "紧接着", "接着", "看着", "试着", "沿着", "带着", "盯着", "守着", "坐着", "对着", "跳着"],
}


def audit_tts_text(text: str, beat_id: str) -> list[str]:
    issues: list[str] = []
    t = (text or "").strip()
    if not t:
        return [f"[{beat_id}] empty tts_text"]
    low = t.lower()

    for bw in BANNED_AI_MARKETING:
        if bw in low:
            issues.append(f"[{beat_id}] banned AI/marketing word in tts_text: {bw!r}")

    for pat, reason in FORBIDDEN_TTS_TOKENS:
        m = pat.search(t)
        if m:
            issues.append(f"[{beat_id}] forbidden TTS token {m.group(0)!r}: {reason}")

    for bad_p, reason in FORBIDDEN_POLYPHONE_PHRASES:
        if reason and bad_p in t:
            # Allow '第一行' and '这一行代码' explicitly tested cleanly on YunjianNeural
            if bad_p == "一行" and ("第一行" in t or "这一行代码" in t):
                tmp_chk = t.replace("第一行", "").replace("这一行代码", "")
                if "一行" not in tmp_chk:
                    continue
            issues.append(f"[{beat_id}] forbidden polyphone phrase {bad_p!r}: {reason}")

    # Verify every occurrence of every tracked polyphone char sits inside an audited safe word
    for ch, safe_list in POLYPHONE_SAFE_WORDS.items():
        if ch not in t:
            continue
        covered = [False] * len(t)
        for sw in safe_list:
            start = 0
            while True:
                pos = t.find(sw, start)
                if pos == -1:
                    break
                for k in range(pos, pos + len(sw)):
                    covered[k] = True
                start = pos + 1
        for idx, c in enumerate(t):
            if c == ch and not covered[idx]:
                ctx = t[max(0, idx - 4) : min(len(t), idx + 5)]
                issues.append(
                    f"[{beat_id}] unaudited polyphone {ch!r} in context {ctx!r} — rewrite to unambiguous phrasing or verify audio & whitelist!"
                )
    return issues


def audit_vibe_document(doc: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    lessons = doc.get("lessons") or {}
    for code, les in lessons.items():
        for sc in les.get("scenes") or []:
            beats = sc.get("beats") or []
            if not beats:
                issues.append(f"[{code}.{sc.get('id')}] scene has no beats[]")
                continue
            for b in beats:
                bid = f"{code}.{b.get('id')}"
                sub = str(b.get("subtitle") or "").strip()
                tts = str(b.get("tts_text") or "").strip()
                if not sub:
                    issues.append(f"[{bid}] empty subtitle")
                for bw in BANNED_AI_MARKETING:
                    if bw in sub.lower():
                        issues.append(f"[{bid}] banned word {bw!r} in subtitle")
                issues.extend(audit_tts_text(tts, bid))
    return issues


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python scripts/tts_pronunciation_guard.py <vibe_samples_2.json>")
        sys.exit(2)
    path = Path(sys.argv[1])
    doc = json.loads(path.read_text(encoding="utf-8"))
    issues = audit_vibe_document(doc)
    print(f"[TTS GUARD] Audited {path.name} -> {len(issues)} issues")
    for it in issues:
        print("  ERR:", it)
    sys.exit(1 if issues else 0)


if __name__ == "__main__":
    main()

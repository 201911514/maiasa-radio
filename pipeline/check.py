"""事後チェック：作った音声を文字に起こし、台本の読みと照らし合わせる。

合格の条件（すべて満たすこと）
1. 用語：読み辞書に登録した言葉の読みが、聞き取り結果に含まれている
2. 数字：台本の数字（2桁以上か、万・億・兆付き）の読みが、すべて含まれている
   数字のすぐ後ろに単位（ドル・円など）があれば、数字と単位の組み合わせで含まれている
3. 全体：台本と聞き取り結果の読みの一致率が、設定値（標準 0.93）以上

億・兆の扱い：Google の文字起こしは「1158億ドル」を「1158ドル」のように億・兆を落として返すことがある
（2026-11-19 の本番で確認。速さや方式を変えても同じ）。そのため億・兆の付く数字は、
・音声には事前チェックでカタカナの読み（センヒャクゴジュウハチオクドル）を渡して、確実に読ませる
・聞き取り結果に億・兆がなくても、数字の部分と単位（1158・ドル）が合っていれば合格とする
数字そのものの読み間違い（1158→1185）や単位の取り違え（ドル→円）は、これまでどおり不合格になる。

行ごとに読みを指定した言葉・読み辞書の言葉に含まれる数字（2026-12-18 に修正）：
「44年（よんじゅうよねん）」「30分」「12月14日」「G20」などは、数字だけの読み（ヨンジュウヨン、ニジュウ）では
聞き取り結果と照合できず、正しく聞き取れていても不合格になっていた（12-05・08・14・16・17 の本番で確認）。
そのため、これらの数字は数字の確認から外し、代わりに
・読みを指定した言葉：聞き取り結果に同じ数字（5,400 と 5400 は同じとみなす）か、指定した読みがあること
・読み辞書の言葉：用語の確認（聞き取り結果が同じ書き方か、同じ読み）
で確かめる。数字と単位の組み合わせ（円の聞き落としなど）は、これまでどおり台本全体で確かめる。
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from .yomi import (BIG_RE, ReadingDict, drop_big_units, hira_to_kata, kata_to_hira, nfkc, numbers_in, to_kana,
                   tokens)

# 数字のすぐ後ろの単位。ドルと円の取り違えなどは、数字だけを見ていると見逃すため、組み合わせで照合する
UNIT_RE = re.compile(r"\d[\d,]*(?:\.\d+)?[万億兆]?\s*(?:ドル|円|ユーロ|元|ポンド|ウォン|パーセント|%)")


def check_line(script_text: str, tts_text: str, heard: str, rd: ReadingDict, min_ratio: float = 0.93,
               yomi: dict[str, str] | None = None) -> dict:
    """yomi: その行で指定した読み。文字起こしが同じ漢字で返したときは、指定した読みで聞こえたとみなす
    （漢字からはどちらの読みで話したか分からないため。ひらがなや別の漢字で返れば食い違いとして検出できる）。"""
    expected = to_kana(tts_text, rd)
    script_yomi = nfkc(script_text)
    heard_raw = nfkc(heard)
    yomi_sorted = sorted((yomi or {}).items(), key=lambda p: -len(p[0]))
    for word, reading in yomi_sorted:
        heard = heard.replace(word, kata_to_hira(reading))
        script_yomi = script_yomi.replace(word, kata_to_hira(reading))
    got = to_kana(heard, rd)
    sm = SequenceMatcher(None, expected, got, autojunk=False)
    ratio = sm.ratio()
    notes: list[str] = []
    if BIG_RE.search(script_yomi):  # 億・兆を落とした聞き取りも正解の一つとして比べる
        alt_ratio = SequenceMatcher(None, to_kana(drop_big_units(script_yomi), rd), got, autojunk=False).ratio()
        if alt_ratio > ratio:
            ratio = alt_ratio
    issues: list[dict] = []
    heard_terms = rd.find(heard_raw)
    for e in rd.find(script_text):
        # 文字起こしが辞書の書き方（G20 など）で返したなら、正しく聞き取れている。
        # 読みで比べるときは、形態素解析で読みが少し変わる（ジートゥエンティ→ジイトゥエンティ）ことがあるので両方を見る
        if e in heard_terms or e.reading in got or to_kana(e.reading) in got:
            continue
        issues.append({"type": "用語", "word": e.forms[0], "expected": e.reading})
    # 行ごとに読みを指定した言葉（44年・30分・12月14日 など）と、読み辞書の言葉（G20 など）に含まれる数字は、
    # 数字だけの読み（ヨンジュウヨン）では照合できない。これらは言葉ごと確かめ、数字の確認からは外す
    masked = nfkc(script_text)
    heard_digits = re.sub(r"[,\s]", "", heard_raw)
    for word, reading in yomi_sorted:
        w = nfkc(word)
        if w not in masked:
            continue
        masked = masked.replace(w, "・")
        # 言葉の中の数字（2桁以上か、万・億・兆付き）が、聞き取り結果に数字か読みで含まれているかを確かめる
        for raw, num_reading in numbers_in(w):
            digits = re.sub(r"[,\s]", "", re.sub(r"[万億兆]", "", raw))
            if digits in heard_digits or hira_to_kata(reading) in got or num_reading in got:
                continue
            issues.append({"type": "数字", "word": w, "expected": hira_to_kata(reading)})
    masked = rd.apply(masked)
    for raw, reading in numbers_in(masked):
        if reading in got:
            continue
        if BIG_RE.search(raw) and to_kana(drop_big_units(raw), rd) in got:
            notes.append(f"{raw}：億・兆は文字起こしで落ちたため、数字の部分で確認")
            continue
        issues.append({"type": "数字", "word": raw, "expected": reading})
    # 数字と単位の組み合わせ（ドルと円の取り違え、円の聞き落とし）は、読みを指定した言葉も含めて台本全体で確かめる
    for m in UNIT_RE.finditer(rd.apply(nfkc(script_text))):
        raw = m.group(0)
        reading = to_kana(raw, rd)
        if reading in got or (BIG_RE.search(raw) and to_kana(drop_big_units(raw), rd) in got):
            continue
        issues.append({"type": "数字と単位", "word": raw, "expected": reading})
    if ratio < min_ratio:
        issues.append({"type": "全体", "ratio": round(ratio, 3), "min": min_ratio})
    diff = [
        {"expected": expected[i1:i2], "heard": got[j1:j2], "range": [i1, i2]}
        for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal"
    ]
    return {"ok": not issues, "ratio": round(ratio, 3), "issues": issues, "diff": diff, "notes": notes,
            "expected_kana": expected, "heard_kana": got}


def fix_text(tts_text: str, result: dict, rd: ReadingDict) -> str:
    """作り直し用：食い違った部分の漢字を、正しい読み（ひらがな）に置き換えた文を返す。"""
    ranges = [d["range"] for d in result["diff"]]
    out, pos = [], 0
    for surface, kana, _ in tokens(tts_text, rd):
        start, end = pos, pos + len(hira_to_kata(kana))
        pos = end
        hit = any(start < r[1] and r[0] < end for r in ranges) or any(r[0] == r[1] == start for r in ranges)
        if hit and kana and any("一" <= c <= "龥" or c.isdigit() for c in surface):
            out.append(kata_to_hira(kana))
        else:
            out.append(surface)
    return "".join(out)

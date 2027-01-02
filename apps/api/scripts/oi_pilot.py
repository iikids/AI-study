"""Analyse an anonymous OI pilot CSV offline. See docs/oi_pilot.md for the protocol."""

from __future__ import annotations

import argparse
import csv
import math
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, quantiles

BANDS = ("小学一二", "小学三至六", "初中", "高中")
ARMS = ("原流程", "新流程")
LEVELS = ("新手", "基础", "进阶")
PASS = "独立通过"
ATTEMPTS = (PASS, "独立未过", "有帮助")
CATEGORIES = {
    "学段": BANDS, "起点": LEVELS, "流程": ARMS, "用途": ("拟合", "验证"),
    "近况": ("常规", "连胜", "连错"), "难度": ("易", "中", "难"),
    "题型": ("客观", "编程", "推演"),
    "首答": (*ATTEMPTS, "无题", "缺测", "已见"),
    "迁移": (*ATTEMPTS, "无题", "缺测", "已见", "未到期"),
    "安全复核": ("无异常", "待核", "有风险"),
    "来源": ("常规", "考后补题"),
    "估分依据": ("无", "仅免修", "独立模考"),
    "基线首答": (*ATTEMPTS, "无题", "缺测", "已见"),
}
FLAGS = "退出 活跃 自主开始 设备代操作 求助".split()
COUNTS = "已答到期 回测有结果 回测通过 未过重开 未回复 已超时".split()
TIMES = "人周 基线人周 基线非答疑 选派批催跟 重讲代操作 答疑 备课 陪学".split()
EXAM = "满分 估分 下界 上界 实测".split()
FIELDS = [
    "匿名号", "分配单位", "学段", "起点", "流程", "用途", *FLAGS,
    "节点", "技能", "近况", "难度", "题型", "来源", "预计概率", "基线首答", "首答", "迁移", "相隔天数",
    *TIMES, *COUNTS, "安全复核", "估分依据", "预测档", "实测档", *EXAM,
]
# Trial design suggestions, not validated cutoffs or substitutes for power calculations.
MIN_N = 30
MIN_UNITS = 10
MIN_QUESTIONS = 10


def parse(raw: dict) -> dict:
    if None in raw or None in raw.values():
        raise ValueError("列数与表头不一致")
    row = {k: v.strip() for k, v in raw.items()}

    def number(key, *, integer=False, optional=False):
        text = row[key]
        if optional and not text:
            row[key] = None
            return
        if not re.fullmatch(r"[0-9]{1,9}" + ("" if integer else r"(?:\.[0-9]+)?"), text):
            raise ValueError(f"请核对“{key}”，需要非负" + ("整数" if integer else "数字"))
        row[key] = int(text) if integer else float(text)

    for key, choices in CATEGORIES.items():
        if row[key] not in choices:
            raise ValueError(f"请核对“{key}”，可填 " + "、".join(choices))
    for key in ("匿名号", "分配单位", "节点", "技能", "预测档", "实测档"):
        if not row[key] and key in ("预测档", "实测档"):
            continue
        if not re.fullmatch(r"[A-Za-z0-9_\u4e00-\u9fff-]{1,32}", row[key]):
            raise ValueError(f"请核对“{key}”，只填简短代号")
    for key in FLAGS + COUNTS:
        number(key, integer=True)
    if any(row[k] > 1 for k in FLAGS):
        raise ValueError("退出、活跃、自主开始、设备代操作、求助只能填 0 或 1")
    for key in TIMES:
        number(key)
    if not row["人周"] or not row["基线人周"]:
        raise ValueError("纳入人周和基线人周均须大于零")
    if not row["已答到期"] >= row["回测有结果"] >= row["回测通过"]:
        raise ValueError("核对已答到期、回测有结果和回测通过的数量")
    if row["未过重开"] > row["回测有结果"] - row["回测通过"]:
        raise ValueError("重开的数量超过回测未通过的数量")
    number("预计概率", optional=True)
    if row["预计概率"] is not None and row["预计概率"] > 1:
        raise ValueError("预计概率用 0 到 1 表示")
    number("相隔天数", integer=True, optional=True)
    if (row["迁移"] in (*ATTEMPTS, "已见")) != (row["相隔天数"] is not None):
        raise ValueError("只有实际参加迁移时才需要填写相隔天数")
    for key in EXAM:
        number(key, optional=True)
    if row["预测档"]:
        if row["估分依据"] != "独立模考":
            raise ValueError("缺少独立模考依据，不能用免修记录估分")
        if any(row[k] is None for k in EXAM[:-1]) or not row["满分"]:
            raise ValueError("有预测时须同时填写满分、估分、下界、上界")
        if not row["下界"] <= row["估分"] <= row["上界"] <= row["满分"]:
            raise ValueError("估分必须落在区间内，区间不能超过满分")
        if bool(row["实测档"]) != (row["实测"] is not None):
            raise ValueError("有实测成绩时要同时填写实测档")
        if row["实测档"] == row["预测档"] and row["实测"] > row["满分"]:
            raise ValueError("同档实测成绩不能超过满分")
    elif row["实测档"] or any(row[k] is not None for k in EXAM):
        raise ValueError("没有赛前预测时，考试栏都留空")
    return row


def load(path: Path) -> list[dict]:
    rows, ids, assignments = [], set(), {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        if reader.fieldnames != FIELDS:
            raise ValueError("表头与 docs/oi_pilot_template.csv 不一致")
        for raw in reader:
            try:
                row = parse(raw)
                if row["匿名号"] in ids:
                    raise ValueError("匿名号重复，每人只保留预先指定的一个观察目标")
                ids.add(row["匿名号"])
                group = (row["流程"], row["用途"])
                if assignments.setdefault(row["分配单位"], group) != group:
                    raise ValueError("同一分配单位不能跨流程或同时用于拟合和验证")
            except ValueError as error:
                raise ValueError(f"第 {reader.line_num} 行，{error}") from error
            rows.append(row)
    return rows


def ratio(a, b):
    return a / b if b else None


def transfer_status(row):
    days = row["相隔天数"]
    if days is not None and not 5 <= days <= 9:
        return "窗外"
    return row["迁移"]


def metrics(rows):
    def total(key):
        return sum(r[key] for r in rows)

    transfer = Counter(transfer_status(r) for r in rows)
    first = Counter(r["首答"] for r in rows)
    initial = Counter(r["基线首答"] for r in rows)
    paired = [r for r in rows if r["首答"] in ATTEMPTS and r["基线首答"] in ATTEMPTS]
    n = len(rows)
    due = n - transfer["未到期"]
    attempted = sum(transfer[k] for k in ATTEMPTS)
    other = total("选派批催跟") + total("重讲代操作")
    direct = total("答疑") + total("重讲代操作")
    baseline = ratio(total("基线非答疑"), total("基线人周"))
    minutes = ratio(other, total("人周"))
    return {
        "样本": n,
        "到期单位": len({r["分配单位"] for r in rows if r["迁移"] != "未到期"}),
        "基线首答数": sum(initial[k] for k in ATTEMPTS),
        "基线首过率": ratio(initial[PASS], sum(initial[k] for k in ATTEMPTS)),
        "前后配对": len(paired),
        "配对基线": ratio(sum(r["基线首答"] == PASS for r in paired), len(paired)),
        "配对本次": ratio(sum(r["首答"] == PASS for r in paired), len(paired)),
        "退出": total("退出"), "活跃率": ratio(total("活跃"), n),
        "自主开始率": ratio(total("自主开始"), n), "设备代操作": total("设备代操作"),
        "首答人数": sum(first[k] for k in ATTEMPTS), "首答通过": first[PASS],
        "无提示首过率": ratio(first[PASS], sum(first[k] for k in ATTEMPTS)),
        "首答有帮助": first["有帮助"], "首答已见": first["已见"], "首答缺测": first["缺测"],
        "求助率": ratio(total("求助"), n), "无题率": ratio(first["无题"], n),
        "到期": due, "未到期": transfer["未到期"], "有效参加": attempted,
        "缺测": transfer["缺测"], "已见": transfer["已见"], "窗外": transfer["窗外"],
        "无题": transfer["无题"], "迁移通过": transfer[PASS],
        "迁移率": ratio(transfer[PASS], due), "参加率": ratio(attempted, due),
        "参加者通过率": ratio(transfer[PASS], attempted),
        "人周": total("人周"), "基线非答疑": baseline, "非答疑": minutes,
        "降幅": 1 - minutes / baseline if baseline else None,
        "答疑占比": ratio(total("答疑"), direct), "备课": total("备课"),
        "总工时": other + total("答疑") + total("备课"),
        "陪学": ratio(total("陪学"), total("人周")),
        "答后回测率": ratio(total("回测有结果"), total("已答到期")),
        "解决率": ratio(total("回测通过"), total("已答到期")),
        "应重开未重开": total("回测有结果") - total("回测通过") - total("未过重开"),
        "安全待查": sum(r["安全复核"] != "无异常" for r in rows),
        **{k: total(k) for k in COUNTS},
    }


def interval(groups):
    """95% interval for change, resampling entire allocation units in each arm."""
    samples = []
    for rows in groups:
        units = defaultdict(Counter)
        for row in rows:
            status = transfer_status(row)
            if status != "未到期":
                units[row["分配单位"]][status == PASS] += 1
        if len(units) < MIN_UNITS or sum(c.total() for c in units.values()) < MIN_N:
            return None
        samples.append([(c[True], c.total()) for c in units.values()])
    if all(n == 1 for arm in samples for _, n in arm):
        # Newcombe score interval for two independent proportions, including 0 and 1.
        def wilson(arm):
            p, n, z = mean(a for a, _ in arm), len(arm), 1.95996398454
            center = (p + z * z / (2 * n)) / (1 + z * z / n)
            radius = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / (1 + z * z / n)
            return p, center - radius, center + radius

        a, al, au = wilson(samples[0])
        b, bl, bu = wilson(samples[1])
        return b - a - math.hypot(b - bl, au - a), b - a + math.hypot(bu - b, a - al)
    if any(len({x / n for x, n in arm}) < 2 for arm in samples):
        return None  # A constant cluster rate gives a misleadingly narrow bootstrap interval.
    rng = random.Random(2027)

    def draw(arm):
        counts = rng.choices(arm, k=len(arm))
        return sum(x for x, _ in counts) / sum(n for _, n in counts)

    cuts = quantiles((draw(samples[1]) - draw(samples[0]) for _ in range(2000)), n=40, method="inclusive")
    return cuts[0], cuts[-1]


def calibrate(rows):
    """Estimate coarse rates on fit units, compare against held-out predictions only."""
    cells = defaultdict(lambda: defaultdict(list))
    for row in rows:
        p = row["预计概率"]
        if p is None or row["首答"] not in ATTEMPTS:
            continue
        band = "低于50%" if p < 0.5 else ("50%至不足80%" if p < 0.8 else "80%及以上")
        key = tuple(row[k] for k in ("流程", "学段", "起点", "节点", "技能", "题型", "难度", "近况")) + (band,)
        cells[key][row["用途"]].append((p, int(row["首答"] == PASS)))
    results = []
    for key, groups in sorted(cells.items()):
        fit, test = groups["拟合"], groups["验证"]
        result = {"分组": " / ".join(key), "拟合": len(fit), "验证": len(test)}
        if min(len(fit), len(test)) >= MIN_N:
            estimate = mean(y for _, y in fit)
            result.update({
                "原预测": mean(p for p, _ in test), "验证首过": mean(y for _, y in test),
                "拟合首过": estimate,
                "原差": mean(p - y for p, y in test),
                "校准后差": estimate - mean(y for _, y in test),
                "原均方误差": mean((p - y) ** 2 for p, y in test),
                "校准后均方误差": mean((estimate - y) ** 2 for _, y in test),
            })
        results.append(result)
    return results


def exams(rows):
    cells = defaultdict(list)
    for row in rows:
        if row["预测档"] and row["用途"] == "验证":
            cells[row["流程"], row["学段"], row["预测档"], row["满分"]].append(row)
    results = []
    for key, group in sorted(cells.items()):
        matched = [r for r in group if r["实测档"] == r["预测档"]]
        result = {
            "分组": " / ".join(key[:3]) + f" / {key[3]:g} 分",
            "已预测": len(group), "同档实测": len(matched),
            "待测": sum(not r["实测档"] for r in group),
            "不同档": sum(bool(r["实测档"]) and r["实测档"] != r["预测档"] for r in group),
        }
        if len(matched) >= MIN_N:
            result.update({
                "平均绝对误差": mean(abs(r["实测"] - r["估分"]) for r in matched),
                "覆盖率": mean(r["下界"] <= r["实测"] <= r["上界"] for r in matched),
                "平均区间宽度": mean(r["上界"] - r["下界"] for r in matched),
            })
        results.append(result)
    return results


def compare(rows):
    arms = [[r for r in rows if r["流程"] == arm] for arm in ARMS]
    control, trial = (metrics(group) for group in arms)
    ci = interval(arms)
    change = None
    if control["到期"] and trial["到期"]:
        change = trial["迁移率"] - control["迁移率"]
    flags = []
    if ci is None:
        flags.append("样本不足或单位间无变异")
    elif change < 0.10 - 1e-12 or ci[0] <= 0:
        flags.append("迁移差或区间下界未达要求")
    if change is not None and change < 0:
        flags.append("迁移下降，先暂停扩展并查原因")
    if trial["样本"]:
        for key, target in (("自主开始率", 0.8), ("降幅", 0.3), ("答疑占比", 0.8), ("答后回测率", 0.9)):
            if trial[key] is None:
                flags.append(f"{key}待测")
            elif trial[key] < target - 1e-12:
                flags.append(f"{key}不足")
        if 0 < trial["已答到期"] < MIN_QUESTIONS:
            flags.append("回测问题数偏少")
        if trial["应重开未重开"]:
            flags.append("有回测未过且未重开")
        if trial["未回复"] or trial["已超时"]:
            flags.append("核查等待与积压")
        if control["样本"]:
            if trial["陪学"] > control["陪学"]:
                flags.append("陪学增加")
            if trial["非答疑"] > control["非答疑"]:
                flags.append("非答疑高于同期对照")
    if control["未到期"] or trial["未到期"]:
        flags.append("尚未收齐到期结果")
    if control["安全待查"] or trial["安全待查"]:
        flags.append("暂停推广并核查安全风险")
    return {
        "迁移差": change,
        "95%区间": f"{ci[0] * 100:+.1f} 至 {ci[1] * 100:+.1f}" if ci else None,
        "需核查": "、".join(flags) or "交教研复核分层、退出与负担",
    }


PERCENT = {
    "活跃率", "自主开始率", "无提示首过率", "求助率", "无题率", "迁移率", "参加率", "参加者通过率",
    "降幅", "答疑占比", "答后回测率", "解决率", "基线首过率", "配对基线", "配对本次", "原预测", "验证首过", "拟合首过", "覆盖率",
}


def display(key, value):
    if value is None:
        return "待测"
    if key in PERCENT:
        return f"{value:.1%}"
    if key in {"迁移差", "原差", "校准后差"}:
        return f"{100 * value:+.1f}"
    if isinstance(value, float):
        return f"{value:.4f}" if "均方误差" in key else f"{value:.2f}"
    return str(value)


def report(rows):
    lines = [
        "# 信奥学生端试点核对表", "",
        "按原分组保留退出和缺测。每人只统计事先指定的一个目标。"
        "样本不足时仅作观察，表内数字不能单独证明教学有效或支持推广。", "",
    ]
    if not rows:
        return "\n".join(lines + ["模板为空，尚无观察数据。", ""])

    def table(title, records, fields):
        lines.extend([f"## {title}", ""])
        if not records:
            lines.extend(["没有可用记录。", ""])
            return
        keys = fields.split()
        lines.extend(["| " + " | ".join(keys) + " |", "| " + " | ".join(["---"] * len(keys)) + " |"])
        for record in records:
            lines.append("| " + " | ".join(display(k, record.get(k)) for k in keys) + " |")
        lines.append("")

    strata = {band: [r for r in rows if r["学段"] == band] for band in BANDS}
    for band in BANDS:
        for level in LEVELS:
            group = [r for r in strata[band] if r["起点"] == level]
            if group:
                strata[band + " / " + level] = group
    for node in sorted({r["节点"] for r in rows}):
        strata["节点 / " + node] = [r for r in rows if r["节点"] == node]
    by_arm, comparisons = [], []
    for label, group in strata.items():
        comparisons.append({"分层": label, **compare(group)})
        for arm in ARMS:
            items = [r for r in group if r["流程"] == arm]
            by_arm.append({"分层": label, "流程": arm, **metrics(items)})
    lines.extend([
        "迁移差和区间以百分点表示，方向为新流程减原流程。目标为至少提高 10 个百分点，"
        "且 95% 区间下界大于零。学段汇总是未调整值，先核对各起点人数和差异。", "",
        f"建议每组至少 {MIN_N} 人到期、{MIN_UNITS} 个独立分配单位，"
        f"回测至少 {MIN_QUESTIONS} 个到期问题。这些数量只用于提示，不替代样本量设计。", "",
    ])
    table("分层比较", comparisons, "分层 迁移差 95%区间 需核查")
    table("自主开始目标为每学段至少 80%", by_arm, "分层 流程 样本 退出 活跃率 自主开始率 设备代操作 安全待查")
    table(
        "同等难度未见题的前后比较", by_arm,
        "分层 流程 基线首答数 基线首过率 前后配对 配对基线 配对本次",
    )
    table(
        "首次作答和求助", by_arm,
        "分层 流程 首答人数 首答通过 无提示首过率 首答有帮助 首答缺测 首答已见 求助率 无题率",
    )
    table(
        "第 5 至 9 天的未见题", by_arm,
        "分层 流程 到期单位 到期 未到期 有效参加 缺测 已见 窗外 无题 迁移通过 迁移率 参加率 参加者通过率",
    )
    followup = []
    for label, group in strata.items():
        if not label.startswith("节点 / "):
            continue
        for arm in ARMS:
            items = [r for r in group if r["流程"] == arm and r["来源"] == "考后补题"]
            if items:
                followup.append({"分层": label, "流程": arm, **metrics(items)})
    table(
        "考后补题学生下周换题表现", followup,
        "分层 流程 到期 有效参加 已见 迁移通过 迁移率 参加者通过率",
    )
    table(
        "非答疑时间目标为每人周减少至少 30%，直接教学中答疑占比至少 80%", by_arm,
        "分层 流程 人周 基线非答疑 非答疑 降幅 答疑占比 备课 总工时 陪学",
    )
    lines.extend(["时间单位为分钟。基线非答疑、非答疑、陪学按人周计算，备课和总工时为整组累计。", ""])
    table(
        "答后回测目标为至少 90% 有结果", by_arm,
        "分层 流程 已答到期 回测有结果 回测通过 答后回测率 解决率 应重开未重开 未回复 已超时",
    )
    eligible = sum(r["首答"] in ATTEMPTS for r in rows)
    predicted = sum(r["首答"] in ATTEMPTS and r["预计概率"] is not None for r in rows)
    lines.extend([
        f"{eligible} 次符合条件的首答中，{predicted} 次有事先预测。"
        f"建议拟合、验证各有 {MIN_N} 人再列校准值。同档模考建议有 {MIN_N} 份配对成绩再列误差。", "",
    ])
    table(
        "无提示首过预测的离线校准", calibrate(rows),
        "分组 拟合 验证 原预测 验证首过 拟合首过 原差 校准后差 原均方误差 校准后均方误差",
    )
    lines.extend([
        "原差、校准后差为预测减实际的百分点。正数表示高估。均方误差越小越好。", "",
        f"验证组中仅有免修依据的学生共 {sum(r['估分依据'] == '仅免修' and r['用途'] == '验证' for r in rows)} 人，"
        "不依据免修给出精确估分。", "",
    ])
    table(
        "下一次同档模考的估分核对", exams(rows),
        "分组 已预测 同档实测 待测 不同档 平均绝对误差 覆盖率 平均区间宽度",
    )
    lines.append("先由负责老师核对退出、任务是否等难、答疑等待和家长负担，再逐学段记录处置。")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="只读本地匿名 CSV，输出信奥试点统计。")
    parser.add_argument("csv", type=Path, help="按 docs/oi_pilot_template.csv 填写")
    parser.add_argument("--output", type=Path, help="新建 Markdown 文件，默认写入标准输出")
    args = parser.parse_args()
    try:
        text = report(load(args.csv))
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\n") as file:
                file.write(text)
        else:
            sys.stdout.buffer.write(text.encode("utf-8"))
    except FileExistsError:
        parser.error("输出文件已存在，请另选文件名")
    except (OSError, ValueError, csv.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

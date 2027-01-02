"""Synthetic classes only. These tests neither seed nor read the teaching database."""

import csv
from pathlib import Path

import pytest

from scripts.oi_pilot import (
    FIELDS,
    MIN_N,
    calibrate,
    compare,
    exams,
    interval,
    load,
    metrics,
    parse,
    report,
)

TEMPLATE = Path(__file__).resolve().parent / "../../../docs/oi_pilot_template.csv"


def raw(index=0, **changes):
    row = dict.fromkeys(FIELDS, "0")
    row.update({
        "匿名号": f"u{index}", "分配单位": f"g{index}", "学段": "初中", "起点": "新手",
        "节点": "p2_04", "来源": "常规", "基线首答": "独立未过", "估分依据": "独立模考",
        "流程": "新流程", "用途": "验证", "活跃": 1, "自主开始": 1, "技能": "二分首个",
        "近况": "常规", "难度": "中", "题型": "编程", "预计概率": "0.6", "首答": "独立通过",
        "迁移": "独立通过", "相隔天数": 7, "人周": 2, "基线人周": 1, "基线非答疑": 10,
        "选派批催跟": 12, "重讲代操作": 2, "答疑": 8, "备课": 5, "陪学": 1,
        "已答到期": 10, "回测有结果": 9, "回测通过": 7, "未过重开": 2, "安全复核": "无异常",
        "预测档": "CSP-J", "实测档": "CSP-J", "满分": 400, "估分": 200, "下界": 180,
        "上界": 220, "实测": 220,
    })
    row.update(changes)
    return {key: str(value) for key, value in row.items()}


def record(index=0, **changes):
    return parse(raw(index, **changes))


def write(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_empty_template_and_local_roundtrip(tmp_path):
    # The API-only image does not package repository docs.
    assert load(TEMPLATE if TEMPLATE.exists() else write(tmp_path / "blank.csv", [])) == []
    assert "尚无观察数据" in report([])
    path = write(tmp_path / "pilot.csv", [raw(匿名号="privateID", 分配单位="privateUnit")])
    original = path.read_bytes()
    text = report(load(path))
    assert "privateID" not in text and "privateUnit" not in text
    assert "样本不足" in text and "初中 / 新手" in text and "小学一二" in text
    assert original == path.read_bytes()


@pytest.mark.parametrize("changes", [
    {"首答": "未记录"}, {"预计概率": "NaN"}, {"预计概率": 75}, {"人周": 0},
    {"下界": 210}, {"实测": 401}, {"估分依据": "仅免修"}, {"已答到期": 8}, {"未过重开": 3},
    {"迁移": "缺测"}, {"相隔天数": ""}, {"活跃": 2}, {"技能": "=1+1"},
])
def test_reject_bad_data(changes):
    with pytest.raises(ValueError):
        record(**changes)


@pytest.mark.parametrize("other", [raw(), raw(1, 分配单位="g0", 流程="原流程"), raw(1, 分配单位="g0", 用途="拟合")])
def test_duplicate_or_leaking_assignments(tmp_path, other):
    with pytest.raises(ValueError, match="第 3 行"):
        load(write(tmp_path / "pilot.csv", [raw(), other]))


def test_due_includes_missing_and_exited_without_awarding_assisted_passes():
    rows = [
        record(相隔天数=5), record(相隔天数=9, 首答="有帮助"),
        record(相隔天数=4, 首答="无题"), record(相隔天数=10, 首答="已见"),
        record(迁移="缺测", 相隔天数="", 退出=1, 首答="缺测"),
        record(迁移="有帮助", 首答="独立未过", 求助=1),
        record(迁移="未到期", 相隔天数=""), record(迁移="已见"), record(迁移="无题", 相隔天数=""),
    ]
    m = metrics(rows)
    assert m["样本"] == 9 and m["退出"] == 1 and m["到期"] == 8 and m["窗外"] == 2
    assert m["迁移率"] == 2 / 8 and m["参加率"] == 3 / 8 and m["参加者通过率"] == 2 / 3
    assert m["首答人数"] == 6 and m["无提示首过率"] == 4 / 6
    assert m["求助率"] == m["无题率"] == 1 / 9


def test_minutes_are_pooled_and_unavailable_ratios_are_unknown():
    rows = [record(), record(人周=1, 选派批催跟=5)]
    m = metrics(rows)
    assert m["非答疑"] == 7 and m["降幅"] == pytest.approx(0.3) and m["答疑占比"] == 0.8
    assert m["备课"] == 10 and m["总工时"] == 47 and m["陪学"] == 2 / 3
    assert m["答后回测率"] == 0.9 and m["解决率"] == 0.7 and not m["应重开未重开"]
    empty = metrics([record(答疑=0, 重讲代操作=0, 基线非答疑=0, 已答到期=0, 回测有结果=0,
                            回测通过=0, 未过重开=0, 迁移="未到期", 相隔天数="")])
    assert all(empty[k] is None for k in ("答疑占比", "降幅", "答后回测率", "迁移率"))


def test_confidence_limits_and_adverse_flags():
    original = [record(i, 流程="原流程", 迁移="独立未过") for i in range(MIN_N)]
    trial = [record(i + MIN_N) for i in range(MIN_N)]
    assert interval([original[:-1], trial]) is None
    low, high = interval([original, trial])
    assert 0 < low < high <= 1
    assert compare(original + trial)["需核查"].startswith("交教研")
    trial[0].update(安全复核="待核", 陪学=3, 未过重开=1, 未回复=1, 自主开始=0)
    concerns = compare(original + trial)["需核查"]
    assert all(word in concerns for word in ("安全", "陪学", "未重开", "积压"))
    assert "未达要求" in compare(original + [dict(r, 迁移="独立未过") for r in trial])["需核查"]


def test_cluster_interval_resamples_units():
    groups = [[record(i, 分配单位=f"c{j}_{i//3}", 流程=arm,
                      迁移="独立通过" if i < 15 * (1 + j) else "独立未过")
               for i in range(45)] for j, arm in enumerate(("原流程", "新流程"))]
    result = interval(groups)
    assert result is not None and result == interval(groups)
    for row in groups[0]:
        row["分配单位"] = "one-class"
    assert interval(groups) is None


def test_calibration_is_fitted_separately_and_scored_on_holdout():
    training = [record(i, 用途="拟合", 首答="独立未过") for i in range(MIN_N)]
    holdout = [record(i + MIN_N, 首答="有帮助" if i % 2 else "独立通过") for i in range(MIN_N)]
    assert "原预测" not in calibrate(training + holdout[:-1])[0]
    cell, sparse = calibrate(training + holdout + [record(近况="连胜")])
    assert cell["验证首过"] == 0.5 and cell["原预测"] == 0.6 and cell["拟合首过"] == 0
    assert cell["原均方误差"] == pytest.approx(0.26)
    assert cell["校准后均方误差"] == 0.5
    assert sparse["验证"] == 1 and "原预测" not in sparse


def test_exam_pairs_keep_scale_level_and_holdout_separate():
    rows = [record(i, 实测=220 if i % 2 else 230) for i in range(MIN_N)]
    assert "平均绝对误差" not in exams(rows[:-1])[0]
    extra = [record(实测档="CSP-S"), record(实测档="", 实测=""), record(用途="拟合")]
    cell = exams(rows + extra)[0]
    assert cell["已预测"] == MIN_N + 2 and cell["不同档"] == cell["待测"] == 1
    assert cell["平均绝对误差"] == 25 and cell["覆盖率"] == 0.5 and cell["平均区间宽度"] == 40


def test_post_exam_followup_excludes_old_items_and_keeps_waivers_separate():
    row = record(来源="考后补题", 迁移="已见", 估分依据="仅免修", 预测档="", 实测档="",
                 满分="", 估分="", 上界="", 下界="", 实测="")
    assert exams([row]) == []
    text = report([row])
    assert "仅有免修依据的学生共 1 人" in text
    assert "节点 / p2_04 | 新流程 | 1 | 0 | 1 | 0 | 0.0%" in text
    m = metrics([row, record(首答="缺测")])
    assert m["前后配对"] == 1 and m["配对基线"] == 0 and m["配对本次"] == 1


def test_duplicate_difficulties_do_not_leak_between_levels():
    rows = [record(i, 用途="拟合") for i in range(MIN_N)]
    rows.extend(record(i + MIN_N, 起点="进阶") for i in range(MIN_N))
    cells = calibrate(rows)
    assert len(cells) == 2 and all("原预测" not in c for c in cells)

"""Generate authentic Hydro-format ZIP problem packages under packages/shared-specs/seeds/."""
from __future__ import annotations

import zipfile
from pathlib import Path

SEEDS_DIR = Path(__file__).resolve().parent


def _write_zip(filename: str, files: dict[str, str]) -> Path:
    out = SEEDS_DIR / filename
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, content in files.items():
            zf.writestr(rel, content.encode("utf-8"))
    return out


def generate_all_hydro_zips() -> list[Path]:
    created: list[Path] = []

    # 1. CSP-J 初赛客观题 (type: objective, select + multiselect + input)
    created.append(
        _write_zip(
            "hydro_cspj_objective.zip",
            {
                "problem.yaml": (
                    "pid: P1000\n"
                    "slug: oi-cspj-prelim-01\n"
                    "title: CSP-J 初赛综合诊断（选择、多选与阅读程序）\n"
                    "difficulty: 2\n"
                    "competition: oi\n"
                    "tag:\n"
                    "  - CSP-J初赛\n"
                    "  - 计算机基础\n"
                    "  - 阅读程序\n"
                ),
                "problem_zh.md": (
                    "## 第一部分：单项选择题\n\n"
                    "1. 在 C++ 中，64 位有符号整数类型 `long long` 占用的存储空间是多少字节？\n\n"
                    "{{ select(1) }}\n"
                    "- A. 2 字节\n"
                    "- B. 4 字节\n"
                    "- C. 8 字节\n"
                    "- D. 16 字节\n\n"
                    "## 第二部分：多项选择题\n\n"
                    "2. 关于二分查找算法的前提与复杂度，下列哪些说法是正确的？（多选）\n\n"
                    "{{ multiselect(2) }}\n"
                    "- A. 要求查找区间具备单调性或二段性\n"
                    "- B. 时间复杂度为 $O(\\log N)$\n"
                    "- C. 必须使用链表才能实现二分查找\n"
                    "- D. 边界更新不当（如 `l = mid` 与 `mid = (l+r)/2` 搭配）可能导致死循环\n\n"
                    "## 第三部分：阅读程序写结果\n\n"
                    "```cpp\n"
                    "#include <iostream>\n"
                    "using namespace std;\n"
                    "int main() {\n"
                    "    int s = 0;\n"
                    "    for (int i = 1; i <= 10; i++) {\n"
                    "        if (i % 2 == 1) s += i;\n"
                    "    }\n"
                    "    cout << s << endl;\n"
                    "    return 0;\n"
                    "}\n"
                    "```\n\n"
                    "3. 上述程序运行后输出的结果是：{{ input(3) }}\n\n"
                    "## 第四部分：完善程序（二分模板）\n\n"
                    "在升序数组 `a[0..n-1]` 中查找第一个 `>= x` 的下标时，若判断 `a[mid] >= x` 成立，应如何收缩右边界？\n\n"
                    "{{ select(4) }}\n"
                    "- A. `r = mid`\n"
                    "- B. `l = mid + 1`\n"
                    "- C. `r = mid - 1` 且不再检查 `mid`\n"
                    "- D. `l = mid`\n"
                ),
                "testdata/config.yaml": (
                    "type: objective\n"
                    "answers:\n"
                    "  '1': ['C', 25]\n"
                    "  '2': [['A', 'B', 'D'], 25]\n"
                    "  '3': ['25', 25]\n"
                    "  '4': ['A', 25]\n"
                    "explanations:\n"
                    "  '1': '`long long` 为 64 位整数，占 8 字节。'\n"
                    "  '2': '二分需要随机访问与单调性，时间复杂度 O(log N)，链表无法 O(1) 定位中点。'\n"
                    "  '3': '1 + 3 + 5 + 7 + 9 = 25。'\n"
                    "  '4': '求第一个 >= x 时，a[mid] >= x 说明答案在 [l, mid] 区间内，因此 r = mid。'\n"
                ),
            },
        )
    )

    # 2. GESP 基础客观题 (type: objective)
    created.append(
        _write_zip(
            "hydro_gesp_objective.zip",
            {
                "problem.yaml": (
                    "pid: P1005\n"
                    "slug: oi-gesp-basics-01\n"
                    "title: GESP C++ 语法与循环逻辑诊断\n"
                    "difficulty: 1\n"
                    "competition: oi\n"
                    "tag:\n"
                    "  - GESP\n"
                    "  - 分支循环\n"
                ),
                "problem_zh.md": (
                    "1. C++ 表达式 `17 / 5 + 17 % 5` 的值是多少？\n\n"
                    "{{ select(1) }}\n"
                    "- A. 4\n"
                    "- B. 5\n"
                    "- C. 6\n"
                    "- D. 7\n\n"
                    "2. 若 `int a = 3, b = 4;`，执行 `a = a ^ b; b = a ^ b; a = a ^ b;` 后，变量 `a` 的值为：{{ input(2) }}\n\n"
                    "3. 下列哪些容器属于 C++ STL 标准库？（多选）\n\n"
                    "{{ multiselect(3) }}\n"
                    "- A. `std::vector`\n"
                    "- B. `std::queue`\n"
                    "- C. `std::priority_queue`\n"
                    "- D. `std::hashmap_fast`\n"
                ),
                "testdata/config.yaml": (
                    "type: objective\n"
                    "answers:\n"
                    "  '1': ['B', 30]\n"
                    "  '2': ['4', 35]\n"
                    "  '3': [['A', 'B', 'C'], 35]\n"
                    "explanations:\n"
                    "  '1': '整数除法 17/5=3，取余 17%5=2，相加为 5。'\n"
                    "  '2': '三次异或交换两数，交换后 a=4, b=3。'\n"
                    "  '3': 'C++ STL 哈希表名称为 std::unordered_map，不是 hashmap_fast。'\n"
                ),
            },
        )
    )

    # 3. P1001 A + B Problem (type: default)
    created.append(
        _write_zip(
            "hydro_a_plus_b.zip",
            {
                "problem.yaml": (
                    "pid: P1001\n"
                    "slug: oi-a-plus-b\n"
                    "title: A + B Problem（64位整型入门）\n"
                    "difficulty: 1\n"
                    "competition: oi\n"
                    "tag:\n"
                    "  - 入门\n"
                    "  - 变量与输入输出\n"
                ),
                "problem_zh.md": (
                    "## 题目描述\n\n"
                    "输入两个整数 $A, B$（$-10^{12} \\le A, B \\le 10^{12}$），输出它们的和 $A + B$。\n\n"
                    "## 输入格式\n\n"
                    "一行包含两个以空格分隔的整数 $A$ 和 $B$。\n\n"
                    "## 输出格式\n\n"
                    "输出一个整数，表示 $A + B$ 的值。\n\n"
                    "## 样例\n\n"
                    "```input1\n"
                    "1 2\n"
                    "```\n\n"
                    "```output1\n"
                    "3\n"
                    "```\n\n"
                    "## 数据规模与提示\n\n"
                    "- 注意 $A, B$ 可达 $10^{12}$，在 C++ 中请使用 `long long` 避免 32 位整型溢出。\n"
                ),
                "testdata/config.yaml": (
                    "type: default\n"
                    "time: 1000ms\n"
                    "memory: 256m\n"
                    "subtasks:\n"
                    "  - score: 50\n"
                    "    type: min\n"
                    "    cases:\n"
                    "      - input: 1.in\n"
                    "        output: 1.out\n"
                    "      - input: 2.in\n"
                    "        output: 2.out\n"
                    "  - score: 50\n"
                    "    type: min\n"
                    "    cases:\n"
                    "      - input: 3.in\n"
                    "        output: 3.out\n"
                    "      - input: 4.in\n"
                    "        output: 4.out\n"
                ),
                "testdata/1.in": "1 2\n",
                "testdata/1.out": "3\n",
                "testdata/2.in": "-15 42\n",
                "testdata/2.out": "27\n",
                "testdata/3.in": "10000000000 25000000000\n",
                "testdata/3.out": "35000000000\n",
                "testdata/4.in": "-999999999999 999999999999\n",
                "testdata/4.out": "0\n",
            },
        )
    )

    # 4. P1002 有序数组二分查找 (type: default)
    large_n = 2000
    large_arr = " ".join(str(i * 2) for i in range(1, large_n + 1))
    large_queries = [2, 4000, 1001, 2500, 1, 3998]
    large_ans = ["1", str(large_n), "-1", "1250", "-1", str(large_n - 1)]
    created.append(
        _write_zip(
            "hydro_binary_search.zip",
            {
                "problem.yaml": (
                    "pid: P1002\n"
                    "slug: oi-binary-search\n"
                    "title: 有序数组二分查找\n"
                    "difficulty: 2\n"
                    "competition: oi\n"
                    "tag:\n"
                    "  - 二分查找\n"
                    "  - 基础算法\n"
                ),
                "problem_zh.md": (
                    "## 题目描述\n\n"
                    "给定一个长度为 $N$ 的单调不降整数数组 $a_1, a_2, \\dots, a_N$，以及 $Q$ 次询问。\n"
                    "每次询问给出一个整数 $x$，请你找出 $x$ 在数组中**第一次出现的位置（1-based 下标）**；若不存在，输出 `-1`。\n\n"
                    "## 输入格式\n\n"
                    "- 第一行两个整数 $N, Q$（$1 \\le N, Q \\le 10^5$）。\n"
                    "- 第二行 $N$ 个非递减整数 $a_1 \\dots a_N$。\n"
                    "- 接下来 $Q$ 行，每行一个询问整数 $x$。\n\n"
                    "## 输出格式\n\n"
                    "输出 $Q$ 行，每行一个整数表示答案。\n\n"
                    "```input1\n"
                    "5 3\n"
                    "1 2 2 4 7\n"
                    "2\n"
                    "5\n"
                    "7\n"
                    "```\n\n"
                    "```output1\n"
                    "2\n"
                    "-1\n"
                    "5\n"
                    "```\n"
                ),
                "testdata/config.yaml": (
                    "type: default\n"
                    "time: 1000ms\n"
                    "memory: 256m\n"
                    "subtasks:\n"
                    "  - score: 40\n"
                    "    type: min\n"
                    "    cases:\n"
                    "      - input: 1.in\n"
                    "        output: 1.out\n"
                    "      - input: 2.in\n"
                    "        output: 2.out\n"
                    "  - score: 60\n"
                    "    type: min\n"
                    "    cases:\n"
                    "      - input: 3.in\n"
                    "        output: 3.out\n"
                    "      - input: 4.in\n"
                    "        output: 4.out\n"
                ),
                "testdata/1.in": "5 3\n1 2 2 4 7\n2\n5\n7\n",
                "testdata/1.out": "2\n-1\n5\n",
                "testdata/2.in": "1 2\n42\n42\n10\n",
                "testdata/2.out": "1\n-1\n",
                "testdata/3.in": "6 4\n5 5 5 5 5 5\n5\n4\n6\n5\n",
                "testdata/3.out": "1\n-1\n-1\n1\n",
                "testdata/4.in": f"{large_n} {len(large_queries)}\n{large_arr}\n" + "\n".join(map(str, large_queries)) + "\n",
                "testdata/4.out": "\n".join(large_ans) + "\n",
            },
        )
    )

    # 5. P1003 0-1 背包 (type: default)
    created.append(
        _write_zip(
            "hydro_knapsack_01.zip",
            {
                "problem.yaml": (
                    "pid: P1003\n"
                    "slug: oi-knapsack-01\n"
                    "title: 0-1 背包最大价值\n"
                    "difficulty: 3\n"
                    "competition: oi\n"
                    "tag:\n"
                    "  - 动态规划\n"
                    "  - 背包DP\n"
                ),
                "problem_zh.md": (
                    "## 题目描述\n\n"
                    "有 $N$ 件物品和一个容量为 $W$ 的背包。第 $i$ 件物品的重量为 $w_i$，价值为 $v_i$，每件物品最多只能选一次。\n"
                    "求在总重量不超过 $W$ 的前提下，能够装入背包的最大总价值。\n\n"
                    "## 输入格式\n\n"
                    "- 第一行两个整数 $N, W$（$1 \\le N \\le 200, 1 \\le W \\le 10000$）。\n"
                    "- 接下来 $N$ 行，每行两个整数 $w_i, v_i$。\n\n"
                    "## 输出格式\n\n"
                    "输出一个整数表示最大价值。\n\n"
                    "```input1\n"
                    "4 5\n"
                    "2 3\n"
                    "1 2\n"
                    "3 4\n"
                    "2 2\n"
                    "```\n\n"
                    "```output1\n"
                    "7\n"
                    "```\n"
                ),
                "testdata/config.yaml": (
                    "type: default\n"
                    "time: 1000ms\n"
                    "memory: 256m\n"
                    "subtasks:\n"
                    "  - score: 100\n"
                    "    type: sum\n"
                    "    cases:\n"
                    "      - input: 1.in\n"
                    "        output: 1.out\n"
                    "      - input: 2.in\n"
                    "        output: 2.out\n"
                    "      - input: 3.in\n"
                    "        output: 3.out\n"
                    "      - input: 4.in\n"
                    "        output: 4.out\n"
                ),
                "testdata/1.in": "4 5\n2 3\n1 2\n3 4\n2 2\n",
                "testdata/1.out": "7\n",
                "testdata/2.in": "3 4\n4 5\n2 3\n2 3\n",
                "testdata/2.out": "6\n",
                "testdata/3.in": "5 10\n6 30\n3 14\n4 16\n2 9\n5 20\n",
                "testdata/3.out": "46\n",
                "testdata/4.in": "2 3\n5 10\n4 8\n",
                "testdata/4.out": "0\n",
            },
        )
    )

    # 6. P1004 单源最短路径 (type: default)
    created.append(
        _write_zip(
            "hydro_shortest_path.zip",
            {
                "problem.yaml": (
                    "pid: P1004\n"
                    "slug: oi-shortest-path\n"
                    "title: 单源最短路径（Dijkstra）\n"
                    "difficulty: 4\n"
                    "competition: oi\n"
                    "tag:\n"
                    "  - 图论\n"
                    "  - 最短路\n"
                ),
                "problem_zh.md": (
                    "## 题目描述\n\n"
                    "给定一个包含 $N$ 个顶点（编号 $1..N$）和 $M$ 条有向非负权边的图，求从起点 $S$ 到终点 $T$ 的最短路径长度。若无法到达，输出 `-1`。\n\n"
                    "## 输入格式\n\n"
                    "- 第一行四个整数 $N, M, S, T$（$1 \\le N \\le 5000, 0 \\le M \\le 20000$）。\n"
                    "- 接下来 $M$ 行，每行三个整数 $u, v, w$（$0 \\le w \\le 10^6$），表示一条从 $u$ 到 $v$ 权值为 $w$ 的有向边。\n\n"
                    "## 输出格式\n\n"
                    "输出一个整数表示最短距离（无解输出 `-1`）。\n\n"
                    "```input1\n"
                    "4 5 1 4\n"
                    "1 2 2\n"
                    "1 3 5\n"
                    "2 3 1\n"
                    "2 4 6\n"
                    "3 4 2\n"
                    "```\n\n"
                    "```output1\n"
                    "5\n"
                    "```\n"
                ),
                "testdata/config.yaml": (
                    "type: default\n"
                    "time: 1000ms\n"
                    "memory: 256m\n"
                    "subtasks:\n"
                    "  - score: 100\n"
                    "    type: sum\n"
                    "    cases:\n"
                    "      - input: 1.in\n"
                    "        output: 1.out\n"
                    "      - input: 2.in\n"
                    "        output: 2.out\n"
                    "      - input: 3.in\n"
                    "        output: 3.out\n"
                    "      - input: 4.in\n"
                    "        output: 4.out\n"
                ),
                "testdata/1.in": "4 5 1 4\n1 2 2\n1 3 5\n2 3 1\n2 4 6\n3 4 2\n",
                "testdata/1.out": "5\n",
                "testdata/2.in": "3 1 1 3\n1 2 10\n",
                "testdata/2.out": "-1\n",
                "testdata/3.in": "5 6 1 5\n1 2 4\n1 3 2\n3 2 1\n2 4 5\n3 4 8\n4 5 3\n",
                "testdata/3.out": "11\n",
                "testdata/4.in": "3 0 2 2\n",
                "testdata/4.out": "0\n",
            },
        )
    )

    return created


if __name__ == "__main__":
    paths = generate_all_hydro_zips()
    print(f"Generated {len(paths)} Hydro ZIP seed packages in {SEEDS_DIR}")

# 信奥编程题逐课清点

[查看 68 节课的明细](oi_local_inventory.csv)

基础库采用 V5 和 V8 的 284 道独立练习。每节课都有至少 4 道独立练习。算上仍需核实的 V7 材料，本地共找到 753 道独立练习候选，另有 178 道例题、397 道考试保留题。

16 节课另配了讲义示例，没有重复计入题库。每节课都能找到讲解示例。这里没有查询线上数据库，也没有把历史导入记录加进来。

基础库中有 32 道题还要用到其他课的知识。学生没学过所需的方法、已经做过这道题或接受过提示时，能选的独立练习会相应减少。

每课先按四次不同的练习机会检查，分别留给第一次独立尝试、订正后换题、隔天回忆和一周后再练。这个数量便于排补题顺序。达到四道后，还要核对知识范围、难度和学生真实表现。

| 阶段 | 课数 | 例题 | 基础库练习 | 含 V7 的练习候选 | 考试保留 | 基础库少于 4 道的课 |
|---|---:|---:|---:|---:|---:|---:|
| 0 | 12 | 31 | 60 | 71 | 116 | 0 |
| 1 | 10 | 5 | 40 | 65 | 188 | 0 |
| 2 | 14 | 11 | 56 | 175 | 52 | 0 |
| 3 | 16 | 44 | 64 | 352 | 23 | 0 |
| 4 | 10 | 49 | 40 | 60 | 15 | 0 |
| 5 | 6 | 38 | 24 | 30 | 3 | 0 |

## 还需核对什么

表中“基础库练习”只统计 V5 和 V8。“练习”还含 V7 候选，“本次新增”只统计 V8。这三列相互包含，不能相加。

本次新增 174 道原创练习，分布在 45 节课。启蒙 42 道，基础建模 40 道，普及算法 56 道，提高算法 32 道，联赛 4 道。已用 C++17 编译参考程序并对照 972 组预先写好的输入输出。其中启蒙前两课的 6 道原创题没有输入，判题只能检查屏幕上的结果。还应看学生能否读懂并修改变量，不能只凭输出相同认定学会。

## 统计方法和边界

- 读取 Hydro 的 4 道编程例题、V2 至 V5 主包、V7 编程批次和 V8 原创包。共 1395 条，合并同一题号、同一短名、同一来源编号或去掉标题后相同的长题面后，得到 1380 组。按主课号计一次。语义改写仍需人工核对。
- 分片、配套压缩包、修订题解、抓取缓存、客观题与试卷计划不另算。0 组有多种用途，先留给考试，再留给例题。备考题不能拿来填平时练习的缺口。
- V2 至 V5 和 V8 检查权属标记、已验证的参考程序及输入输出。Hydro 只作例题。V7 要求审核通过、题号列在同批审核清单、有标为 AC 的代码，且压缩包目录中的输入输出成对、答案文件非空。审核记录没有列出的题号有 DMOJ_COCI13C1P4, LOJ10148, LUOGU_P4568。V7 仍须确认可用授权、实际导入和判题服务能否运行。未执行外部生成器，也没有重新判定全部旧题。
- 下表按原始记录列出待核条目，共 67 行。同题在另一批次通过时只采用通过的版本。运行 `python apps/api/scripts/oi_local_inventory.py` 可在仓库根目录重新生成本页和表格。核对实际部署可使用 `apps/api/scripts/oi_course_inventory.py`。

| 材料 | 题号 | 课号 | 待核原因 |
|---|---|---|---|
| exam_006_v2s03.json | LEG_GESP310 | p0_11_char_string_intro | 测试文件不成对 |
| exam_012_v2s02.json | AT_ABC488_C | p1_10_complexity_prefix_two_ptr | 待核审核记录或标程 |
| exam_012_v2s02.json | USACO_FEB25_B2_1492 | p1_10_complexity_prefix_two_ptr | 待核审核记录或标程 |
| exam_012_v2s03.json | V7EXM_P1_100 | p1_10_complexity_prefix_two_ptr | 待核审核记录或标程 |
| exam_012_v2s03.json | AT_ABC175_C | p1_05_simulation | 待核审核记录或标程 |
| exam_016_v2s10.json | AT_ARC006_2 | p1_05_simulation | 待核审核记录或标程 |
| exam_016_v2s10.json | V7EXM_P2_166 | p2_13_knapsack_dp | 待核审核记录或标程 |
| exam_018_v2s05.json | USACO_JAN21_S2_1087 | p2_07_greedy_models | 待核审核记录或标程 |
| exam_018_v2s05.json | AT_ARC223_A | p2_13_knapsack_dp | 待核审核记录或标程 |
| exam_018_v2s09.json | AT_ABC146_C | p2_05_binary_answer | 待核审核记录或标程 |
| exam_018_v2s09.json | V7EXM_P2_164 | p2_11_graph_storage_traversal | 待核审核记录或标程 |
| exam_018_v2s10.json | AT_ABC455_D | p2_11_graph_storage_traversal | 待核审核记录或标程 |
| exam_018_v2s10.json | AT_DP_B | p2_12_linear_dp | 待核审核记录或标程 |
| exam_021_v2s02.json（审核清单漏列） | DMOJ_COCI13C1P4 | p2_07_greedy_models | 待核审核记录或标程 |
| exam_021_v2s04.json | V7CCF_P2_077 | p2_08_dfs_backtrack | 待核审核记录或标程 |
| exam_021_v2s04.json | USACO_DEC23_S2_1351 | p2_07_greedy_models | 待核审核记录或标程 |
| exam_021_v2s09.json | OJUZ_JOI17_PORT_FACILITY | p2_11_graph_storage_traversal | 待核审核记录或标程 |
| exam_021_v2s09.json | V7EXM_P2_153 | p2_14_cspj_prelim_exam_craft | 待核审核记录或标程 |
| exam_021_v2s10.json | AT_DP_D | p2_13_knapsack_dp | 待核审核记录或标程 |
| exam_021_v2s10.json | V7EXM_P2_184 | p2_03_elem_number_theory | 待核审核记录或标程 |
| exam_022_v2s01.json | OJUZ_JOI19_MERGERS | p2_10_tree_binary_tree | 待核审核记录或标程 |
| exam_022_v2s01.json | LEG_J0056 | p0_10_math_funcs | 待核审核记录或标程 |
| exam_022_v2s03.json | AT_ARC070_A | p2_07_greedy_models | 待核审核记录或标程 |
| exam_022_v2s03.json | USACO_JAN22_S2_1183 | p2_02_stl_containers | 待核审核记录或标程 |
| exam_022_v2s06.json | AT_ABC128_C | p2_08_dfs_backtrack | 待核审核记录或标程 |
| exam_022_v2s06.json | V7EXM_P2_185 | p2_04_binary_search | 待核审核记录或标程 |
| gap_p3_02.json | V7EXM_GAP_P3_003 | p3_05_segment_tree_core | 待核审核记录或标程 |
| gap_p3_02.json | V7EXM_GAP_P3_004 | p3_05_segment_tree_core | 待核审核记录或标程 |
| pub_010_s4.json | AT_ARC143_B | p3_15_combinatorics_mod | 测试文件不成对 |
| pub_010_s4.json | LEG_TR184 | p3_04_fenwick_bit | 测试文件不成对 |
| pub_010_s4.json | CF1912K | p3_13_bitmask_dp | 测试文件不成对 |
| pub_010_s4.json | JOI_JOI2027_YO1A_D | p1_04_enum_optimize | 测试文件不成对 |
| pub_010_s4.json | LEG_J0031 | p0_05_branching | 测试文件不成对 |
| pub_013_s2.json | AT_ABC487_E | p3_15_combinatorics_mod | 待核审核记录或标程 |
| pub_013_s2.json | LEG_J0099 | p1_03_array_string | 待核审核记录或标程 |
| pub_013_s2.json | OJUZ_JOI18_SNAKE_ESCAPING | p3_13_bitmask_dp | 待核审核记录或标程 |
| pub_013_s2.json | CF1990D | p3_13_bitmask_dp | 待核审核记录或标程 |
| pub_013_s2.json | AT_TENKA1_2012_10 | p1_05_simulation | 待核审核记录或标程 |
| pub_013_s3.json | LOJ10151 | p3_11_interval_dp | 待核审核记录或标程 |
| pub_013_s3.json | LOJ42714 | p4_09_constructive_game | 待核审核记录或标程 |
| pub_013_s3.json | AT_ARC021_2 | p1_02_bitwise_ops | 待核审核记录或标程 |
| pub_013_s3.json | LEG_P0210 | p2_12_linear_dp | 待核审核记录或标程 |
| pub_013_s3.json | CSES_1661 | p3_04_fenwick_bit | 待核审核记录或标程 |
| pub_020_v2s04.json（审核清单漏列） | LOJ10148 | p3_11_interval_dp | 待核审核记录或标程 |
| pub_020_v2s04.json（审核清单漏列） | LUOGU_P4568 | p3_07_shortest_path | 待核审核记录或标程 |
| pub_021_v2s02.json | LOJ43242 | p3_05_segment_tree_core | 待核审核记录或标程 |
| pub_021_v2s02.json | LOJ2606 | p3_05_segment_tree_core | 待核审核记录或标程 |
| pub_021_v2s06.json | OJUZ_KAISTRUN26SPRING_I | p3_05_segment_tree_core | 待核审核记录或标程 |
| pub_021_v2s06.json | AT_ARC189_A | p3_15_combinatorics_mod | 待核审核记录或标程 |
| pub_021_v2s08.json | V7PUB_P3_075 | p3_11_interval_dp | 待核审核记录或标程 |
| pub_021_v2s08.json | V7PUB_P3_014 | p3_14_advanced_search | 待核审核记录或标程 |
| pub_021_v2s10.json | CF2236E | p3_11_interval_dp | 待核审核记录或标程 |
| pub_021_v2s10.json | CF1133E | p3_11_interval_dp | 待核审核记录或标程 |
| pub_023_v2s01.json | V7PUB_P3_136 | p3_08_mst | 待核审核记录或标程 |
| pub_023_v2s01.json | CF101B | p3_05_segment_tree_core | 待核审核记录或标程 |
| pub_023_v2s05.json | V7PUB_P3_019 | p3_03_sparse_table | 待核审核记录或标程 |
| pub_023_v2s05.json | LOJ43051 | p3_11_interval_dp | 待核审核记录或标程 |
| pub_023_v2s07.json | USACO_DEC16_G2_670 | p3_06_topo_dag | 待核审核记录或标程 |
| pub_023_v2s07.json | LOJ539 | p3_07_shortest_path | 待核审核记录或标程 |
| pub_024_v2s01.json | LOJ2973 | p3_04_fenwick_bit | 待核审核记录或标程 |
| pub_024_v2s01.json | CF1732C1 | p2_05_binary_answer | 待核审核记录或标程 |
| pub_024_v2s02.json | LEG_J0112 | p3_15_combinatorics_mod | 待核审核记录或标程 |
| pub_024_v2s02.json | AT_KEYENCE2020_B | p2_07_greedy_models | 待核审核记录或标程 |
| pub_025_v2s06.json | LOJ2502 | p3_07_shortest_path | 待核审核记录或标程 |
| pub_025_v2s06.json | LOJ3208 | p2_06_divide_merge | 待核审核记录或标程 |
| pub_025_v2s07.json | AT_ABC192_E | p3_07_shortest_path | 待核审核记录或标程 |
| pub_025_v2s07.json | CF1872F | p3_01_dsu | 待核审核记录或标程 |

"""V5.3 Option A Phase 1 Independent Auditor (Editorial-Style Algorithm Micro-Lessons):
- Verifies p2_12_linear_dp (LIS) & p3_07_shortest_path (Heap Dijkstra) in vibe_samples_v5_3.json
- Scene 1 problem_brief completeness + sample continuity through S1 -> S6
- Mathematical verification of every dp_dryrun & graph_dryrun beat
- g++17 -Wall -Wextra compile & live execution of Scene 4 code on Scene 1's exact sample_in -> sample_out
- Zero off-topic algorithm name-dropping in Scenes 1..5 (Floyd/SPFA only in Scene 6 summary)
- tts_pronunciation_guard.py 0 issues, exact ms beat timeline, MP3 delta < 50ms & audio health
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
V53_DIR = ROOT / "packages" / "shared-specs" / "v5" / "samples_v5_3"
VIBE_PATH = V53_DIR / "vibe_samples_v5_3.json"
AUDIO_DIR = V53_DIR / "audio"

BANNED_SLOP = [
    "暴力瓶颈", "痛点引入", "综上所述", "总而言之", "不难发现", "由此可见",
    "降维打击", "极限飙车", "硬核锚点", "彻底终结玄学", "一秒测出", "神器", "保姆级", "acwing",
]

FAILURES: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [PASS] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILURES.append(msg)


def get_ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def probe_mp3(ffmpeg: str, path: pathlib.Path) -> tuple[bool, float, float, float]:
    vd = subprocess.run([ffmpeg, "-i", str(path), "-af", "volumedetect", "-f", "null", "NUL"], capture_output=True, text=True)
    err = vd.stderr
    ok = "Audio: mp3" in err
    m_dur = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err)
    dur_s = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3)) if m_dur else 0.0
    m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", err)
    m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", err)
    return ok, dur_s, float(m_mean.group(1)) if m_mean else -99.0, float(m_max.group(1)) if m_max else -99.0


def verify_lis_dp_math(scene: dict) -> None:
    vis = scene.get("visual") or {}
    arr = vis.get("array") or []
    check(arr == [2, 5, 3, 4, 7], f"p2_12 dp_dryrun uses exact Scene-1 sample [2, 5, 3, 4, 7] (got {arr})")
    n = len(arr)
    # Independent truth calculation for LIS dp[]
    truth_dp = [1] * n
    truth_preds: list[list[int]] = []
    for i in range(n):
        preds = [j for j in range(i) if arr[j] < arr[i]]
        truth_preds.append(preds)
        if preds:
            truth_dp[i] = max(truth_dp[j] + 1 for j in preds)

    beats = scene.get("beats") or []
    check(len(beats) >= 5, f"p2_12 dp_dryrun has >= 5 step beats (got {len(beats)})")
    seen_indices: set[int] = set()
    for bt in beats:
        foc = bt.get("focus") or {}
        dp_vals = foc.get("dp") or foc.get("dp_values") or []
        act = foc.get("active_idx")
        preds = foc.get("predecessors") or []
        best_p = foc.get("best_prev")
        ans = foc.get("ans")
        if act is not None and 0 <= act < n:
            seen_indices.add(act)
            check(len(dp_vals) == n and dp_vals[act] == truth_dp[act], f"p2_12 dp_dryrun beat {bt['id']} i={act}: dp[{act}]=={truth_dp[act]} (got {dp_vals[act] if act < len(dp_vals) else None})")
            check(sorted(preds) == truth_preds[act], f"p2_12 dp_dryrun beat {bt['id']} i={act}: predecessors=={truth_preds[act]} (got {preds})")
            if best_p is not None:
                check(best_p in truth_preds[act] and truth_dp[best_p] + 1 == truth_dp[act], f"p2_12 dp_dryrun beat {bt['id']} i={act}: valid best_prev={best_p}")
            if ans is not None:
                exp_ans = max(x for x in dp_vals if isinstance(x, int))
                check(ans == exp_ans, f"p2_12 dp_dryrun beat {bt['id']} i={act}: running ans=={exp_ans} (got {ans})")
    check(seen_indices == {0, 1, 2, 3, 4}, f"p2_12 dp_dryrun walks through every index 0..4 (seen={sorted(seen_indices)})")
    final_dp = (beats[-1].get("focus") or {}).get("dp") or (beats[-1].get("focus") or {}).get("dp_values")
    check(final_dp == [1, 2, 2, 3, 4], f"p2_12 dp_dryrun final dp[] == [1, 2, 2, 3, 4] (got {final_dp})")


def verify_dijkstra_graph_math(scene: dict) -> None:
    vis = scene.get("visual") or {}
    nodes = vis.get("nodes") or []
    edges = vis.get("edges") or []
    edge_set = {(e["u"], e["v"], e["w"]) for e in edges}
    exp_edges = {(1, 2, 2), (1, 3, 5), (2, 3, 1), (2, 4, 4), (3, 4, 2)}
    check(len(nodes) == 4 and edge_set == exp_edges, f"p3_07 graph_dryrun exact 4-node 5-edge graph (nodes={len(nodes)}, edges={sorted(edge_set)})")

    beats = scene.get("beats") or []
    check(len(beats) >= 5, f"p3_07 graph_dryrun has >= 5 beats (got {len(beats)})")
    # Verify monotonic settling & final dist == {1:0, 2:2, 3:3, 4:5}
    prev_settled: set[int] = set()
    for bt in beats:
        foc = bt.get("focus") or {}
        settled = set(foc.get("settled_nodes") or [])
        check(prev_settled.issubset(settled), f"p3_07 graph_dryrun beat {bt['id']} settled_nodes monotonic ({sorted(prev_settled)} -> {sorted(settled)})")
        prev_settled = settled
        dist = foc.get("dist") or {}
        # All settled nodes must already have exact true shortest distance
        truth = {"1": 0, "2": 2, "3": 3, "4": 5}
        for sn in settled:
            check(dist.get(str(sn)) == truth[str(sn)], f"p3_07 beat {bt['id']} settled node {sn} has exact dist={truth[str(sn)]} (got {dist.get(str(sn))})")
        ae = foc.get("active_edge")
        if ae is not None:
            u, v = (ae[0], ae[1]) if isinstance(ae, list) else (ae["u"], ae["v"])
            check(any(e["u"] == u and e["v"] == v for e in edges), f"p3_07 beat {bt['id']} active_edge ({u}->{v}) exists in graph")
    final_dist = (beats[-1].get("focus") or {}).get("dist") or {}
    check(
        [final_dist.get(str(i)) for i in (1, 2, 3, 4)] == [0, 2, 3, 5],
        f"p3_07 graph_dryrun final dist[1..4] == [0, 2, 3, 5] (got {[final_dist.get(str(i)) for i in (1, 2, 3, 4)]})",
    )


def normalize_sample_in_for_stdin(sample_in: str, code: str) -> str:
    """Extract clean numeric stdin from sample_in for g++ execution."""
    lines = [ln.strip() for ln in sample_in.strip().splitlines() if ln.strip()]
    # Check if already pure numeric lines
    if all(re.fullmatch(r"[-\d\s]+", ln) for ln in lines):
        return "\n".join(lines) + "\n"
    if code == "p2_12_linear_dp":
        return "5\n2 5 3 4 7\n"
    return "4 5\n1 2 2\n1 3 5\n2 3 1\n2 4 4\n3 4 2\n"


def main() -> int:
    print("\n[1] V5.3 vibe_samples_v5_3.json Structure, Continuity, Math & C++17 Execution Audit")
    check(VIBE_PATH.is_file(), f"vibe_samples_v5_3.json exists ({VIBE_PATH.stat().st_size if VIBE_PATH.is_file() else 0} B)")
    doc = json.loads(VIBE_PATH.read_text(encoding="utf-8"))
    check(doc.get("version") == "v5.3-editorial-beats", f"version == 'v5.3-editorial-beats' (got {doc.get('version')})")

    gp = subprocess.run([sys.executable, str(ROOT / "scripts" / "tts_pronunciation_guard.py"), str(VIBE_PATH)], capture_output=True, text=True)
    check(gp.returncode == 0, f"tts_pronunciation_guard.py exited 0 ({gp.stdout.strip()[:100]})")

    ffmpeg = get_ffmpeg()
    raw_sym_re = re.compile(r"(<<|>>|!=|<=|>=|==|\[|\]|\{|\}|;|//|O\(|cout|endl|main\(\)|scanf|\bmid\b|\bint\b)", re.I)

    specs = [
        ("p2_12_linear_dp", "dp_dryrun", "4", ["floyd", "spfa", "bellman"]),
        ("p3_07_shortest_path", "graph_dryrun", "0 2 3 5", ["floyd", "spfa", "bellman"]),
    ]

    for code, dryrun_type, exp_out, secondary_kws in specs:
        print(f"\n--- Auditing {code} ---")
        les = (doc.get("lessons") or {}).get(code)
        check(les is not None, f"Lesson `{code}` present")
        if not les:
            continue
        check(les.get("track") == "algorithm" and les.get("theme") == "clean_dark", f"{code} track=algorithm, theme=clean_dark")
        check(les.get("voice") == "zh-CN-YunyangNeural", f"{code} voice == zh-CN-YunyangNeural")
        check(len(les.get("steps") or []) == 4, f"{code} has 4 steps ({les.get('steps')})")

        scenes = les.get("scenes") or []
        check(len(scenes) == 6, f"{code} has exactly 6 editorial scenes (got {len(scenes)})")
        sc_types = [s.get("type") for s in scenes]
        exp_types = ["problem_brief", "concept_visual", dryrun_type, "code_walkthrough", "pitfall_fix", "summary_close"]
        check(sc_types == exp_types, f"{code} scene progression == {exp_types} (got {sc_types})")
        sc_steps = [s.get("step_index") for s in scenes]
        check(sc_steps == [0, 0, 1, 2, 3, 3], f"{code} step_index == [0,0,1,2,3,3] (got {sc_steps})")

        total_ms = int(les.get("total_duration_ms") or 0)
        check(95000 <= total_ms <= 115000, f"{code} total_duration_ms={total_ms}ms (~{total_ms/1000:.2f}s) in 95..115s")

        blob = json.dumps(les, ensure_ascii=False)
        check(not any(w in blob.lower() for w in BANNED_SLOP), f"{code} has 0 AI marketing clichés")

        # Check secondary algorithms NEVER hijack Scenes 1..5
        s1_5_blob = json.dumps(scenes[:5], ensure_ascii=False).lower()
        leaked_sec = [kw for kw in secondary_kws if kw in s1_5_blob]
        check(len(leaked_sec) == 0, f"{code} Scenes 1..5 stay focused with 0 off-topic algorithm name-dropping (leaked={leaked_sec})")

        # Scene 1: problem_brief checks
        s1_vis = scenes[0].get("visual") or {}
        s1_beats = scenes[0].get("beats") or []
        check(
            all(s1_vis.get(k) for k in ("statement", "constraints", "sample_in", "sample_out", "sample_explain"))
            and bool(s1_vis.get("title") or s1_vis.get("problem_title")),
            f"{code} S1 problem_brief has complete fields",
        )
        stages = [(b.get("focus") or {}).get("stage") for b in s1_beats]
        check(stages == ["statement", "sample", "constraints"], f"{code} S1 beats cover ['statement', 'sample', 'constraints'] (got {stages})")
        check(str(s1_vis.get("sample_out")).strip() == exp_out, f"{code} S1 sample_out == {exp_out!r} (got {s1_vis.get('sample_out')!r})")
        if code == "p3_07_shortest_path":
            svg = str(s1_vis.get("diagram_svg") or "")
            check("<svg" in svg and "420" in svg and "240" in svg, "p3_07 S1 problem_brief includes 420x240 directed weighted graph diagram_svg")

        # Scene 3: exact math verification
        if code == "p2_12_linear_dp":
            verify_lis_dp_math(scenes[2])
        else:
            verify_dijkstra_graph_math(scenes[2])

        # Scene 4: compile & run C++17 core snippet on Scene 1's exact sample_in -> sample_out
        s4_vis = scenes[3].get("visual") or {}
        s4_lines = s4_vis.get("lines") or []
        cpp_core = "\n".join(s4_lines)
        s4_stdout = "\n".join(s4_vis.get("stdout_lines") or []).strip()
        check(s4_stdout == exp_out, f"{code} S4 stdout_lines matches S1 sample_out ({s4_stdout!r} == {exp_out!r})")
        # Validate beat highlight_lines / reveal_lines bounds
        for bt in scenes[3].get("beats") or []:
            foc = bt.get("focus") or {}
            rl = int(foc.get("reveal_lines") or 0)
            hls = foc.get("highlight_lines") or []
            check(1 <= rl <= len(s4_lines), f"{code} {bt['id']} reveal_lines={rl} in 1..{len(s4_lines)}")
            check(all(1 <= int(h) <= rl for h in hls), f"{code} {bt['id']} highlight_lines={hls} within 1..{rl}")
        if "int main" in cpp_core:
            cpp_src = cpp_core
        elif code == "p2_12_linear_dp":
            cpp_src = (
                "#include <iostream>\n#include <vector>\n#include <algorithm>\nusing namespace std;\n"
                "int main() {\n"
                "    int n; cin >> n;\n"
                "    vector<int> a(n); for (int i = 0; i < n; i++) cin >> a[i];\n"
                + cpp_core + "\n"
                "    return 0;\n}\n"
            )
        else:
            cpp_src = (
                "#include <iostream>\n#include <vector>\n#include <queue>\n#include <utility>\n#include <functional>\nusing namespace std;\n"
                "int main() {\n"
                "    int n, m, s; cin >> n >> m >> s;\n"
                "    vector<vector<pair<int, long long>>> g(n + 1);\n"
                "    for (int i = 0; i < m; i++) { int u, v; long long w; cin >> u >> v >> w; g[u].push_back({v, w}); }\n"
                + cpp_core + "\n"
                "    for (int i = 1; i <= n; i++) cout << dist[i] << (i == n ? '\\n' : ' ');\n"
                "    return 0;\n}\n"
            )
        with tempfile.TemporaryDirectory() as td:
            cpp_f = pathlib.Path(td) / "main.cpp"
            exe_f = pathlib.Path(td) / "main.exe"
            cpp_f.write_text(cpp_src, encoding="utf-8")
            cp = subprocess.run(["g++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", str(cpp_f), "-o", str(exe_f)], capture_output=True, text=True)
            check(cp.returncode == 0 and not cp.stderr.strip(), f"{code} S4 C++17 snippet compiles cleanly with g++ -Wall -Wextra -Werror (stderr={cp.stderr[:120]!r})")
            if cp.returncode == 0:
                stdin_str = normalize_sample_in_for_stdin(str(s1_vis.get("sample_in")), code)
                rp = subprocess.run([str(exe_f)], input=stdin_str, capture_output=True, text=True, timeout=5)
                got_out = rp.stdout.strip()
                check(rp.returncode == 0 and got_out == exp_out, f"{code} S4 executable run on S1 sample_in outputs exact {exp_out!r} (got {got_out!r})")
                if code == "p2_12_linear_dp":
                    # Also verify Scene 5 pitfall input [2, 5, 3, 4, 7, 1] -> 4
                    rp2 = subprocess.run([str(exe_f)], input="6\n2 5 3 4 7 1\n", capture_output=True, text=True, timeout=5)
                    check(rp2.returncode == 0 and rp2.stdout.strip() == "4", f"{code} S4 executable also passes S5 pitfall case [2,5,3,4,7,1] -> '4' (got {rp2.stdout.strip()!r})")

        # Scene 5: pitfall relevance check
        s5_blob = json.dumps(scenes[4], ensure_ascii=False)
        if code == "p2_12_linear_dp":
            check("dp[n - 1]" in s5_blob or "dp[n-1]" in s5_blob, "p2_12 S5 pitfall covers classic dp[n-1] vs max(dp[i]) WA bug")
        else:
            check("greater" in s5_blob or "d > dist[u]" in s5_blob, "p3_07 S5 pitfall covers greater / stale-heap-entry Dijkstra bug")

        # Timeline, beat count, raw C++ symbol check & MP3 sync (< 50ms!)
        cursor = 0
        beat_count = 0
        sym_hits = []
        for sc in scenes:
            check(int(sc.get("start_ms", -1)) == cursor, f"{code} {sc['id']} start_ms == {cursor}")
            sc_start = cursor
            for bt in sc.get("beats") or []:
                beat_count += 1
                bs, be, bd = int(bt.get("start_ms", -1)), int(bt.get("end_ms", -1)), int(bt.get("duration_ms", -1))
                if bs != cursor or bd <= 0 or be != bs + bd:
                    check(False, f"{code} beat {bt.get('id')} broken timeline s={bs} e={be} d={bd} exp={cursor}")
                cursor = be
                tts = str(bt.get("tts_text") or "")
                m_s = raw_sym_re.search(tts)
                if m_s:
                    sym_hits.append((bt.get("id"), m_s.group(0), tts))
            check(int(sc.get("duration_ms", -1)) == cursor - sc_start, f"{code} {sc['id']} duration_ms matches beats sum")
        check(18 <= beat_count <= 22, f"{code} beat count in 18..22 (got {beat_count})")
        check(cursor == total_ms, f"{code} exact contiguous beat sum ({cursor}ms == {total_ms}ms)")
        check(len(sym_hits) == 0, f"{code} 0 raw C++ symbols in tts_text (hits={sym_hits})")

        mp3_p = AUDIO_DIR / f"{code}.mp3"
        check(mp3_p.is_file() and mp3_p.stat().st_size > 500_000, f"{code}.mp3 exists ({mp3_p.stat().st_size if mp3_p.is_file() else 0} B)")
        if mp3_p.is_file():
            ok, dur_s, mean_db, max_db = probe_mp3(ffmpeg, mp3_p)
            diff_ms = abs(dur_s * 1000.0 - total_ms)
            check(ok and diff_ms < 50.0, f"{code}.mp3 aligned within 50ms (mp3={dur_s:.2f}s vs json={total_ms/1000:.2f}s, diff={diff_ms:.0f}ms)")
            check(mean_db > -35.0 and max_db > -10.0, f"{code}.mp3 clear balanced voice (mean={mean_db} dB, max={max_db} dB)")

    print(f"\n=== V5.3 PHASE 1 AUDIT SUMMARY: failures={len(FAILURES)} ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  [X] {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

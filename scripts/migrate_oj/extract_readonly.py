"""100% READ-ONLY metadata & content extractor for qycode and truing-code.

SECURITY & SAFETY INVARIANTS:
- NEVER writes, modifies, or restarts anything on qycode or truing-code.
- NEVER hardcodes credentials; reads strictly from environment variables:
  QYCODE_HOST / QYCODE_USER / QYCODE_PASS
  TRUING_HOST / TRUING_USER / TRUING_PASS
"""
from __future__ import annotations

import base64
import gzip
import io
import json
import os
import re
import tarfile
from pathlib import Path
from typing import Any

import paramiko
import yaml

from scripts.migrate_oj.auto_tagger import CanonicalAutoTagger, QYCODE_YFJC_OVERLAY_MAP
from scripts.migrate_oj.disk_guard import (
    build_clean_config_yaml,
    decode_hydro_etag_path,
    safe_slug,
    select_representative_testdata,
)

OBJECTIVE_MARKER_RE = re.compile(r"\{\{\s*(select|multiselect|input)\(\s*([A-Za-z0-9_-]+)\s*\)\s*\}\}")
SAMPLE_IN_RE = re.compile(r"```(?:input\d*|text)?\s*\n(.*?)```", re.DOTALL)
HYDRO_SAMPLE_IN_RE = re.compile(r"```input(\d*)\s*\n(.*?)```", re.DOTALL)
HYDRO_SAMPLE_OUT_RE = re.compile(r"```output(\d*)\s*\n(.*?)```", re.DOTALL)
CF_SAMPLE_PAIR_RE = re.compile(
    r"(?:输入|Input)[：:]?\s*\n+```[^\n]*\n(.*?)```\s*\n+(?:输出|Output)[：:]?\s*\n+```[^\n]*\n(.*?)```",
    re.DOTALL,
)


def extract_markdown_zh(raw_content: Any) -> str:
    if raw_content is None:
        return ""
    if isinstance(raw_content, dict):
        for k in ("zh", "zh_CN", "zh-CN", "en"):
            if raw_content.get(k):
                return str(raw_content[k])
        for v in raw_content.values():
            if isinstance(v, str) and v.strip():
                return v
        return ""
    s = str(raw_content)
    if s.startswith("{") and s.endswith("}"):
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                return extract_markdown_zh(obj)
        except Exception:
            pass
    return s


def extract_samples(content_md: str) -> list[dict[str, str]]:
    ins = {m.group(1) or str(i + 1): m.group(2) for i, m in enumerate(HYDRO_SAMPLE_IN_RE.finditer(content_md))}
    outs = {m.group(1) or str(i + 1): m.group(2) for i, m in enumerate(HYDRO_SAMPLE_OUT_RE.finditer(content_md))}
    samples: list[dict[str, str]] = []
    for k in sorted(ins.keys(), key=lambda x: (len(x), x)):
        if k in outs:
            samples.append({"input": ins[k], "output": outs[k]})
    if not samples:
        for m in CF_SAMPLE_PAIR_RE.finditer(content_md):
            samples.append({"input": m.group(1), "output": m.group(2)})
            if len(samples) >= 3:
                break
    return samples


def normalize_objective_eval_spec(config_yaml_str: str, content_md: str) -> dict[str, Any]:
    """Mirror `apps/api/app/services/hydro_parser.py` objective answer parsing."""
    parsed = {}
    if config_yaml_str.strip():
        try:
            loaded = yaml.safe_load(config_yaml_str)
            if isinstance(loaded, dict):
                parsed = loaded
        except Exception:
            parsed = {}
    raw_answers = parsed.get("answers") or {}
    explanations = parsed.get("explanations") or {}
    markers = []
    seen = set()
    for m in OBJECTIVE_MARKER_RE.finditer(content_md):
        qid = str(m.group(2))
        if qid not in seen:
            seen.add(qid)
            markers.append((qid, m.group(1)))
    mtype = dict(markers)
    ordered_ids = [qid for qid, _ in markers]
    for k in raw_answers.keys():
        sk = str(k)
        if sk not in ordered_ids:
            ordered_ids.append(sk)

    questions: list[dict[str, Any]] = []
    for qid in ordered_ids:
        raw_val = raw_answers.get(qid)
        if raw_val is None and qid.isdigit():
            raw_val = raw_answers.get(int(qid))
        q_type = mtype.get(qid, "select")
        expected: Any = ""
        score = 2
        explanation = str(
            explanations.get(qid, explanations.get(int(qid), "")) if qid.isdigit() else explanations.get(qid, "")
        )
        choices = ["A", "B", "C", "D"] if q_type in ("select", "multiselect") else []
        if isinstance(raw_val, list):
            if len(raw_val) >= 2 and isinstance(raw_val[1], (int, float)):
                expected, score = raw_val[0], int(raw_val[1])
            elif len(raw_val) >= 1:
                expected = raw_val[0]
        elif isinstance(raw_val, dict):
            expected = raw_val.get("answer", raw_val.get("expected", ""))
            score = int(raw_val.get("score", 2))
            if raw_val.get("type"):
                q_type = str(raw_val["type"])
            if raw_val.get("explanation"):
                explanation = str(raw_val["explanation"])
            if raw_val.get("choices"):
                choices = [str(c) for c in raw_val["choices"]]
        elif raw_val is not None:
            expected = str(raw_val)
        if q_type == "multiselect" and isinstance(expected, str):
            expected = [c.strip() for c in re.split(r"[,\s]+", expected) if c.strip()]
        questions.append(
            {
                "id": qid,
                "type": q_type,
                "expected": expected,
                "max_score": score,
                "choices": choices,
                "explanation": explanation,
            }
        )
    return {"type": "objective", "questions": questions}


def _ssh_connect(host: str, user: str, pwd: str) -> paramiko.SSHClient:
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cli.connect(host, username=user, password=pwd, timeout=20, look_for_keys=False, allow_agent=False)
    return cli


def _read_remote_files_batch(
    cli: paramiko.SSHClient,
    remote_paths: list[str],
    *,
    use_sudo: bool = False,
    sudo_pass: str = "",
) -> dict[str, bytes]:
    """Read a batch of small remote files 100% read-only via deadlock-free `tar -czf -`.

    CRITICAL: Remote script reads ALL stdin paths BEFORE writing to stdout so SSH pipe
    buffers can never deadlock even with 10,000+ file paths.
    """
    uniq = sorted({p for p in remote_paths if p and p.startswith("/data/file/hydro/") and ".." not in p})
    if not uniq:
        return {}
    result: dict[str, bytes] = {}
    chunk_size = 3000
    for i in range(0, len(uniq), chunk_size):
        batch = uniq[i : i + chunk_size]
        py_stream = (
            "import os, sys, tarfile\n"
            "paths = [line.strip() for line in sys.stdin if line.strip()]\n"
            "with tarfile.open(fileobj=sys.stdout.buffer, mode='w|gz') as tf:\n"
            "    for p in paths:\n"
            "        if p.startswith('/data/file/hydro/') and '..' not in p and os.path.isfile(p):\n"
            "            if os.path.getsize(p) <= 4 * 1024 * 1024:\n"
            "                tf.add(p, arcname=p.lstrip('/'))\n"
        )
        b64 = base64.b64encode(py_stream.encode()).decode()
        if use_sudo:
            cmd = f"sudo -S -p '' python3 -c 'import base64; exec(base64.b64decode(\"{b64}\").decode())'"
        else:
            cmd = f"python3 -c 'import base64; exec(base64.b64decode(\"{b64}\").decode())'"
        stdin, stdout, stderr = cli.exec_command(cmd, timeout=240)
        if use_sudo:
            stdin.write(sudo_pass + "\n")
        stdin.write("\n".join(batch) + "\n")
        stdin.flush()
        stdin.channel.shutdown_write()
        raw_tar = stdout.read()
        if not raw_tar:
            continue
        try:
            with tarfile.open(fileobj=io.BytesIO(raw_tar), mode="r:gz") as tf:
                for member in tf.getmembers():
                    if member.isfile():
                        fobj = tf.extractfile(member)
                        if fobj is not None:
                            result["/" + member.name.lstrip("/")] = fobj.read()
        except Exception:
            pass
    return result


QY_DUMP_JS = r"""
const dbh = db.getSiblingDB('hydro');
const courses = {};
dbh.course.find({}, {title: 1, name: 1}).forEach(c => { courses[String(c._id)] = c.title || c.name || ''; });
const docCourses = {};
dbh.getCollection('course.content').find({contentType: 'problem'}, {courseId: 1, refId: 1}).forEach(cc => {
  const cname = courses[String(cc.courseId)] || '';
  if (!cname || !cc.refId) return;
  const k = String(cc.refId);
  if (!docCourses[k]) docCourses[k] = [];
  if (!docCourses[k].includes(cname)) docCourses[k].push(cname);
});
const contests = dbh.document.find({docType: 30}, {docId: 1, title: 1, pids: 1, duration: 1}).toArray();
const problems = dbh.document.find(
  {docType: 10},
  {docId: 1, pid: 1, sort: 1, title: 1, tag: 1, content: 1, data: 1, additional_file: 1, hidden: 1}
).toArray();
print(JSON.stringify({courses, docCourses, contests, problems}));
"""

TR_DUMP_JS = r"""
const dbh = db.getSiblingDB('hydro');
const targetDomains = ['ceshi', 'xinceshijuan', 'chusai', 'tigaoyijie', 'sijie', 'GESP', 'xinyijie', 'sanjie', 'siweixunlian', 'system'];
const allDocs = dbh.document.find(
  {domainId: {$in: targetDomains.concat(['erjie'])}, docType: 10},
  {domainId: 1, docId: 1, pid: 1, sort: 1, title: 1, tag: 1, content: 1, data: 1, additional_file: 1, reference: 1}
).toArray();
const solutions = dbh.document.find(
  {docType: 11},
  {domainId: 1, parentId: 1, docId: 1, content: 1}
).toArray();
const contests = dbh.document.find(
  {domainId: {$in: ['ceshi', 'xinceshijuan', 'GESP', 'tigaoyijie', 'sijie']}, docType: 30},
  {domainId: 1, docId: 1, title: 1, pids: 1}
).toArray();
const trainings = dbh.document.find(
  {docType: 40},
  {domainId: 1, title: 1, dag: 1}
).toArray();
print(JSON.stringify({allDocs, solutions, contests, trainings}));
"""


def _norm_title_key(title: str) -> str:
    s = re.sub(r"^\[[^\]]+\]\s*", "", title or "")
    s = re.sub(r"^【[^】]+】\s*", "", s)
    s = re.sub(r"^\d+-\d+\s*", "", s)
    s = re.sub(r"[\s\-_:,.;!?，。！？（）()]+", "", s).lower()
    return s


def extract_all_readonly(
    work_dir: Path,
    *,
    cf_cache_path: Path | None = None,
    max_file_bytes_core: int = 524_288,
    max_file_bytes_bulk: int = 262_144,
    max_cases_core: int = 10,
    max_cases_bulk: int = 6,
) -> dict[str, Any]:
    """Extract normalized problems, solutions, exams, Phase 0/1 overlays, and file transfer plans."""
    work_dir.mkdir(parents=True, exist_ok=True)
    tagger = CanonicalAutoTagger(cf_cache_path=cf_cache_path or (work_dir / "cf_problemset.json"))

    problems_out: list[dict[str, Any]] = []
    lesson_overlays: list[dict[str, Any]] = []
    exams_out: list[dict[str, Any]] = []
    testdata_plan: list[dict[str, Any]] = []
    pptx_plan: list[dict[str, Any]] = []

    seen_cf_keys: set[str] = set()
    seen_title_keys: set[str] = set()
    slug_set: set[str] = set()

    # =========================================================================
    # 1. Extract qycode (100% READ-ONLY)
    # =========================================================================
    qy_host = os.environ["QYCODE_HOST"]
    qy_user = os.environ.get("QYCODE_USER", "ubuntu")
    qy_pass = os.environ["QYCODE_PASS"]
    print(f"[1/2] Reading qycode ({qy_host}) read-only...", flush=True)
    qy_cli = _ssh_connect(qy_host, qy_user, qy_pass)
    try:
        stdin, stdout, stderr = qy_cli.exec_command(
            "docker exec -i oj-mongo mongosh --quiet --file /dev/stdin | gzip -1",
            timeout=180,
        )
        stdin.write(QY_DUMP_JS)
        stdin.flush()
        stdin.channel.shutdown_write()
        qy_raw = gzip.decompress(stdout.read()).decode("utf-8", errors="replace")
        qy_data = json.loads(qy_raw)

        # Collect mock contest docIds -> exam_reserved anti-leakage set
        qy_exam_doc_ids: set[int] = set()
        for c in qy_data.get("contests") or []:
            for pid_num in c.get("pids") or []:
                try:
                    qy_exam_doc_ids.add(int(pid_num))
                except Exception:
                    pass

        # Collect small files to read right now:
        # - config.yaml for ALL problems (tiny ~0.5-1 KB each, needed for time/mem/objective answers!)
        # - solution_zh.md & std.cpp from additional_file
        # - Phase 0/1 YFJCT* story.md, knowledge.md, slides.md (NEVER J3*!)
        small_paths: list[str] = []
        for p in qy_data.get("problems") or []:
            for f in p.get("data") or []:
                nm = str(f.get("name") or f.get("_id") or "").lower()
                if nm in ("config.yaml", "config.yml"):
                    rp = decode_hydro_etag_path(f.get("etag"))
                    if rp:
                        small_paths.append(rp)
            pid_str = str(p.get("pid") or f"QY{p.get('docId')}")
            is_yfjc_overlay = pid_str in QYCODE_YFJC_OVERLAY_MAP
            for f in p.get("additional_file") or []:
                nm = str(f.get("name") or "").lower()
                rp = decode_hydro_etag_path(f.get("etag"))
                if not rp:
                    continue
                if nm in ("solution_zh.md", "std.cpp"):
                    small_paths.append(rp)
                elif is_yfjc_overlay and nm in ("story.md", "knowledge.md", "slides.md"):
                    small_paths.append(rp)

        print(f"  Streaming {len(set(small_paths))} small editorial/config/courseware files from qycode...", flush=True)
        qy_small_blobs = _read_remote_files_batch(qy_cli, small_paths, use_sudo=False)
        print(f"  Fetched {len(qy_small_blobs)} files read-only from qycode.", flush=True)

        doc_courses: dict[str, list[str]] = qy_data.get("docCourses") or {}
        qy_docid_to_slug: dict[int, str] = {}
        overlay_by_node: dict[str, dict[str, Any]] = {}

        for p in qy_data.get("problems") or []:
            doc_id = int(p.get("docId") or 0)
            pid_str = str(p.get("pid") or f"QY{doc_id}").strip()
            title = str(p.get("title") or pid_str).strip()
            content_md = extract_markdown_zh(p.get("content"))
            tags = [str(t) for t in (p.get("tag") or []) if str(t).strip()]
            is_obj = bool(OBJECTIVE_MARKER_RE.search(content_md))

            # Inspect config.yaml if present
            raw_cfg_bytes = b""
            cfg_remote_path = None
            for f in p.get("data") or []:
                if str(f.get("name") or f.get("_id") or "").lower() in ("config.yaml", "config.yml"):
                    cfg_remote_path = decode_hydro_etag_path(f.get("etag"))
                    if cfg_remote_path and cfg_remote_path in qy_small_blobs:
                        raw_cfg_bytes = qy_small_blobs[cfg_remote_path]
                    break
            raw_cfg_str = raw_cfg_bytes.decode("utf-8", errors="replace")
            if "type: objective" in raw_cfg_str.lower():
                is_obj = True

            # Skip completely empty non-objective stubs with no data files
            raw_data_list = p.get("data") or []
            has_io = any(re.search(r"\.(in|out|ans)$", str(f.get("name") or ""), re.I) for f in raw_data_list)
            if not is_obj and not has_io:
                continue

            # Editorial / std.cpp from additional_file
            sol_md = ""
            std_cpp = ""
            yf_story = ""
            yf_know = ""
            yf_slides = ""
            yf_pptx_remote = None
            is_yfjc_overlay = pid_str in QYCODE_YFJC_OVERLAY_MAP

            for f in p.get("additional_file") or []:
                nm = str(f.get("name") or "").lower()
                rp = decode_hydro_etag_path(f.get("etag"))
                if not rp:
                    continue
                if nm == "solution_zh.md" and rp in qy_small_blobs:
                    sol_md = qy_small_blobs[rp].decode("utf-8", errors="replace").strip()
                elif nm == "std.cpp" and rp in qy_small_blobs:
                    std_cpp = qy_small_blobs[rp].decode("utf-8", errors="replace").strip()
                elif is_yfjc_overlay:
                    if nm == "story.md" and rp in qy_small_blobs:
                        yf_story = qy_small_blobs[rp].decode("utf-8", errors="replace").strip()
                    elif nm == "knowledge.md" and rp in qy_small_blobs:
                        yf_know = qy_small_blobs[rp].decode("utf-8", errors="replace").strip()
                    elif nm == "slides.md" and rp in qy_small_blobs:
                        yf_slides = qy_small_blobs[rp].decode("utf-8", errors="replace").strip()
                    elif nm == "lecture.pptx":
                        yf_pptx_remote = rp

            # Collect Phase 0/1 self-authored overlay (NEVER Phase 2-5!)
            if is_yfjc_overlay:
                target_node = QYCODE_YFJC_OVERLAY_MAP[pid_str]
                if target_node not in overlay_by_node:
                    pptx_target_path = f"/data/uploads/pptx/{target_node}.pptx" if yf_pptx_remote else None
                    ov: dict[str, Any] = {"node_code": target_node}
                    if yf_story:
                        ov["story_md"] = yf_story
                    if yf_know:
                        ov["knowledge_md"] = yf_know
                    if yf_slides:
                        ov["slides_md"] = yf_slides
                    if pptx_target_path:
                        ov["pptx_path"] = pptx_target_path
                        pptx_plan.append({"server": "qycode", "remote_path": yf_pptx_remote, "target_path": pptx_target_path})
                    overlay_by_node[target_node] = ov

            is_exam = doc_id in qy_exam_doc_ids
            c_titles = doc_courses.get(str(doc_id), [])
            meta = tagger.enrich_and_tag(
                source_oj="qycode",
                pid=pid_str,
                title=title,
                tags=tags,
                content_md=content_md,
                is_objective=is_obj,
                is_exam_reserved=is_exam,
                has_editorial=bool(sol_md),
                has_std_cpp=bool(std_cpp),
                sort_key=str(p.get("sort") or ""),
                course_titles=c_titles,
                domain_id="system",
            )

            slug = safe_slug(f"qy-{pid_str}-{doc_id}")
            while slug in slug_set:
                slug = f"{slug}-x"
            slug_set.add(slug)
            qy_docid_to_slug[doc_id] = slug

            # Smart Disk Guard selection
            is_core = (
                is_exam
                or meta["quality_tier"] == "A"
                or meta["source_series"] in ("ccf_gesp", "ccf_csp_j", "ccf_csp_s", "ccf_noip", "qycode_course")
            )
            sel_files, _, was_pruned = select_representative_testdata(
                raw_data_list,
                max_file_bytes=max_file_bytes_core if is_core else max_file_bytes_bulk,
                max_cases=max_cases_core if is_core else max_cases_bulk,
                max_problem_bytes=4_194_304 if is_core else 1_572_864,
            )
            if not is_obj and not any(f.name.endswith(".in") for f in sel_files):
                continue

            clean_cfg, time_ms, mem_mb = build_clean_config_yaml(
                raw_cfg_str,
                is_objective=is_obj,
                was_pruned=was_pruned,
                retained_files=[f.name for f in sel_files],
            )
            eval_spec = normalize_objective_eval_spec(raw_cfg_str, content_md) if is_obj else {
                "type": "default",
                "testcase_count": sum(1 for f in sel_files if f.name.endswith(".in")),
            }

            solutions: list[dict[str, Any]] = []
            if sol_md or std_cpp:
                solutions.append(
                    {
                        "approach_name": "官方题解与标程",
                        "time_complexity": "",
                        "space_complexity": "",
                        "target_stage": f"Phase {tagger.nodes_by_code[meta['primary_node_code']]['phase']}",
                        "required_node_codes": [meta["primary_node_code"]],
                        "six_part_analysis": {
                            "problem_breakdown": sol_md[:4000] if sol_md else "参见官方参考标程与题面分析。",
                            "brute_force_bottleneck": "",
                            "core_insight_walkthrough": sol_md if sol_md else "",
                            "pitfalls": [],
                            "annotated_code_notes": "",
                            "pattern_mantra": "",
                            "editorial_md": sol_md,
                        },
                        "std_code": std_cpp,
                        "is_verified": bool(std_cpp),
                    }
                )

            if meta["cf_key"]:
                seen_cf_keys.add(meta["cf_key"])
            tkey = _norm_title_key(title)
            if len(tkey) >= 4:
                seen_title_keys.add(tkey)

            prob_entry = {
                "slug": slug,
                "pid": pid_str[:40],
                "title": title[:200],
                "competition": "oi",
                "kind": "oi_objective" if is_obj else "oi_code",
                "track_code": meta["track_code"],
                "primary_node_code": meta["primary_node_code"],
                "node_codes": meta["node_codes"],
                "difficulty": meta["difficulty"],
                "difficulty_rating": meta["difficulty_rating"],
                "cognitive_level": meta["cognitive_level"],
                "source_series": meta["source_series"],
                "quality_tier": meta["quality_tier"],
                "usage_pools": meta["usage_pools"],
                "copyright_status": meta["copyright_status"],
                "dimension_weights": meta["dimension_weights"],
                "content_md": content_md,
                "tags": meta["enriched_tags"],
                "time_limit_ms": time_ms,
                "memory_limit_mb": mem_mb,
                "config_yaml": clean_cfg,
                "eval_spec": eval_spec,
                "testdata_path": None if is_obj else f"/data/testdata/{slug}",
                "samples": extract_samples(content_md),
                "solutions": solutions,
                "_cf_matched_api": meta["cf_matched_api"],
                "_source_oj": "qycode",
            }
            problems_out.append(prob_entry)
            if not is_obj:
                testdata_plan.append(
                    {
                        "server": "qycode",
                        "slug": slug,
                        "config_yaml": clean_cfg,
                        "files": [
                            {"name": sf.name, "remote_path": sf.remote_path, "size": sf.size}
                            for sf in sel_files
                        ],
                    }
                )

        # Build qycode mock exams list
        for c in qy_data.get("contests") or []:
            pslugs = [qy_docid_to_slug[int(x)] for x in (c.get("pids") or []) if str(x).isdigit() and int(x) in qy_docid_to_slug]
            if not pslugs:
                continue
            ctitle = str(c.get("title") or "模拟赛").strip()
            tcode = "oi_csp_s" if ("csp-s" in ctitle.lower() or "提高" in ctitle) else "oi_csp_j"
            exams_out.append(
                {
                    "title": ctitle[:200],
                    "competition": "oi",
                    "track_code": tcode,
                    "duration_minutes": int(c.get("duration") or 180) if isinstance(c.get("duration"), (int, float)) else 180,
                    "problem_slugs": pslugs,
                }
            )
        lesson_overlays.extend(overlay_by_node.values())
    finally:
        qy_cli.close()

    qy_count = len(problems_out)
    print(f"  qycode extracted: {qy_count} problems, {len(exams_out)} exams, {len(lesson_overlays)} Phase 0/1 overlays.")

    # =========================================================================
    # 2. Extract truing-code (100% READ-ONLY, resolving cross-domain references)
    # =========================================================================
    tr_host = os.environ["TRUING_HOST"]
    tr_user = os.environ.get("TRUING_USER", "ubuntu")
    tr_pass = os.environ["TRUING_PASS"]
    print(f"[2/2] Reading truing-code ({tr_host}) read-only...", flush=True)
    tr_cli = _ssh_connect(tr_host, tr_user, tr_pass)
    try:
        tr_runner = (
            "import gzip, subprocess, json, sys\n"
            "pw = sys.stdin.readline().rstrip('\\r\\n')\n"
            "js = sys.stdin.read()\n"
            "probe = subprocess.run(['sudo', '-S', '-p', '', 'bash', '-lc', 'cat /root/.hydro/config.json 2>/dev/null || cat /root/.hydro/db.json'], input=pw+'\\n', text=True, capture_output=True)\n"
            "cfg = json.loads(probe.stdout)\n"
            "db = cfg.get('db', cfg)\n"
            "uri = db.get('uri') or (f\"mongodb://{db['username']}:{db['password']}@{db.get('host','127.0.0.1')}:{db.get('port',27017)}/{db.get('name','hydro')}?authSource=admin\" if db.get('username') else 'mongodb://127.0.0.1:27017/hydro')\n"
            "p = subprocess.run(['sudo', '-S', '-p', '', '/root/.nix-profile/bin/mongosh', '--quiet', uri, '--eval', js], input=pw+'\\n', text=True, capture_output=True)\n"
            "sys.stdout.buffer.write(gzip.compress(p.stdout.encode('utf-8'), compresslevel=1))\n"
        )
        b64_tr = base64.b64encode(tr_runner.encode()).decode()
        stdin, stdout, stderr = tr_cli.exec_command(
            f"python3 -c 'import base64; exec(base64.b64decode(\"{b64_tr}\").decode())'",
            timeout=240,
        )
        stdin.write(tr_pass + "\n" + TR_DUMP_JS)
        stdin.flush()
        stdin.channel.shutdown_write()
        tr_raw = gzip.decompress(stdout.read()).decode("utf-8", errors="replace")
        tr_data = json.loads(tr_raw)

        # Index all truing docs by (domainId, docId) for resolving references
        doc_by_key: dict[tuple[str, int], dict[str, Any]] = {}
        for d in tr_data.get("allDocs") or []:
            doc_by_key[(str(d.get("domainId")), int(d.get("docId") or 0))] = d

        # Index docType: 11 solutions by (domainId, parentId)
        sols_by_key: dict[tuple[str, int], list[str]] = {}
        for s in tr_data.get("solutions") or []:
            key = (str(s.get("domainId")), int(s.get("parentId") or 0))
            txt = extract_markdown_zh(s.get("content"))
            if txt.strip():
                sols_by_key.setdefault(key, []).append(txt.strip())

        # Index 48 training plan tags by (domainId, docId)
        train_tags_by_key: dict[tuple[str, int], list[str]] = {}
        for trn in tr_data.get("trainings") or []:
            dom = str(trn.get("domainId") or "")
            ttitle = str(trn.get("title") or "")
            for node in trn.get("dag") or []:
                ntitle = str(node.get("title") or "")
                for pid_num in node.get("pids") or []:
                    if str(pid_num).isdigit():
                        k = (dom, int(pid_num))
                        train_tags_by_key.setdefault(k, []).append(f"{ttitle} {ntitle}".strip())

        # Collect diagnostic / mock exam problem keys on truing-code
        tr_exam_keys: set[tuple[str, int]] = set()
        for c in tr_data.get("contests") or []:
            dom = str(c.get("domainId") or "")
            for pid_num in c.get("pids") or []:
                if str(pid_num).isdigit():
                    tr_exam_keys.add((dom, int(pid_num)))

        # Priority order of truing domains to harvest unique local-testdata problems
        domain_priority = [
            "ceshi", "xinceshijuan", "chusai", "GESP", "tigaoyijie", "sijie",
            "sanjie", "siweixunlian", "xinyijie", "system",
        ]
        resolved_targets_seen: set[tuple[str, int]] = set()
        tr_candidates: list[tuple[str, dict[str, Any], dict[str, Any], bool]] = []
        tr_cfg_paths: list[str] = []

        for dom in domain_priority:
            for d in tr_data.get("allDocs") or []:
                if d.get("domainId") != dom:
                    continue
                doc_id = int(d.get("docId") or 0)
                is_exam = (dom, doc_id) in tr_exam_keys or dom in ("ceshi", "xinceshijuan")
                # Resolve Hydro cross-domain reference if present
                ref = d.get("reference")
                target_doc = d
                target_key = (dom, doc_id)
                if isinstance(ref, dict) and ref.get("domainId") and ref.get("pid") is not None:
                    rk = (str(ref["domainId"]), int(ref["pid"]))
                    if rk in doc_by_key:
                        target_doc = doc_by_key[rk]
                        target_key = rk
                if target_key in resolved_targets_seen:
                    # Keep exam link mapping even if already queued
                    continue
                # Must have local IO data OR objective markers (skip ALL remote_judge & no-data stubs!)
                c_md = extract_markdown_zh(target_doc.get("content") or d.get("content"))
                is_obj = bool(OBJECTIVE_MARKER_RE.search(c_md))
                raw_data = target_doc.get("data") or []
                has_io = any(re.search(r"\.(in|out|ans)$", str(f.get("name") or ""), re.I) for f in raw_data)
                if not is_obj and not has_io:
                    continue
                # Deduplicate against qycode (except ceshi/chusai diagnostic papers which we always keep!)
                title = str(d.get("title") or target_doc.get("title") or "").strip()
                tkey = _norm_title_key(title)
                pid_raw = str(d.get("pid") or target_doc.get("pid") or f"TR{dom}_{doc_id}")
                cf_key, _ = tagger.lookup_cf_meta(pid_raw, str(target_doc.get("sort") or ""), title)
                if dom not in ("ceshi", "xinceshijuan", "chusai"):
                    if cf_key and cf_key in seen_cf_keys:
                        continue
                    if len(tkey) >= 4 and tkey in seen_title_keys:
                        continue

                resolved_targets_seen.add(target_key)
                if cf_key:
                    seen_cf_keys.add(cf_key)
                if len(tkey) >= 4:
                    seen_title_keys.add(tkey)

                for f in raw_data:
                    if str(f.get("name") or f.get("_id") or "").lower() in ("config.yaml", "config.yml"):
                        rp = decode_hydro_etag_path(f.get("etag"))
                        if rp:
                            tr_cfg_paths.append(rp)
                tr_candidates.append((dom, d, target_doc, is_exam))

        print(f"  Selected {len(tr_candidates)} unique local-testdata truing-code problems; reading {len(set(tr_cfg_paths))} config.yaml files...")
        tr_cfg_blobs = _read_remote_files_batch(tr_cli, tr_cfg_paths, use_sudo=True, sudo_pass=tr_pass)

        tr_key_to_slug: dict[tuple[str, int], str] = {}
        for dom, d, target_doc, is_exam in tr_candidates:
            doc_id = int(d.get("docId") or 0)
            t_dom = str(target_doc.get("domainId") or dom)
            t_id = int(target_doc.get("docId") or doc_id)
            pid_str = str(d.get("pid") or target_doc.get("pid") or f"TR{dom[:3].upper()}{doc_id}").strip()
            title = str(d.get("title") or target_doc.get("title") or pid_str).strip()
            content_md = extract_markdown_zh(target_doc.get("content") or d.get("content"))
            tags = list(dict.fromkeys([str(t) for t in (d.get("tag") or []) + (target_doc.get("tag") or []) if str(t).strip()]))
            train_hints = train_tags_by_key.get((dom, doc_id), []) + train_tags_by_key.get((t_dom, t_id), [])
            raw_data_list = target_doc.get("data") or []

            raw_cfg_str = ""
            for f in raw_data_list:
                if str(f.get("name") or f.get("_id") or "").lower() in ("config.yaml", "config.yml"):
                    rp = decode_hydro_etag_path(f.get("etag"))
                    if rp and rp in tr_cfg_blobs:
                        raw_cfg_str = tr_cfg_blobs[rp].decode("utf-8", errors="replace")
                    break
            is_obj = bool(OBJECTIVE_MARKER_RE.search(content_md)) or ("type: objective" in raw_cfg_str.lower())

            # Attach matching docType: 11 solutions
            sol_texts = sols_by_key.get((dom, doc_id), []) or sols_by_key.get((t_dom, t_id), [])
            sol_md = sol_texts[0] if sol_texts else ""
            std_cpp = ""
            if sol_md:
                m_cpp = re.search(r"```(?:cpp|c\+\+)\s*\n(.*?)```", sol_md, re.DOTALL | re.I)
                if m_cpp:
                    std_cpp = m_cpp.group(1).strip()

            meta = tagger.enrich_and_tag(
                source_oj="truing",
                pid=pid_str,
                title=title,
                tags=tags,
                content_md=content_md,
                is_objective=is_obj,
                is_exam_reserved=is_exam,
                has_editorial=bool(sol_md),
                has_std_cpp=bool(std_cpp),
                sort_key=str(target_doc.get("sort") or ""),
                course_titles=train_hints,
                domain_id=dom,
            )

            slug = safe_slug(f"tr-{dom}-{doc_id}")
            while slug in slug_set:
                slug = f"{slug}-x"
            slug_set.add(slug)
            tr_key_to_slug[(dom, doc_id)] = slug
            tr_key_to_slug[(t_dom, t_id)] = slug

            is_core = is_exam or dom in ("ceshi", "xinceshijuan", "GESP", "tigaoyijie", "sijie")
            sel_files, _, was_pruned = select_representative_testdata(
                raw_data_list,
                max_file_bytes=max_file_bytes_core if is_core else max_file_bytes_bulk,
                max_cases=max_cases_core if is_core else max_cases_bulk,
                max_problem_bytes=3_145_728 if is_core else 1_048_576,
            )
            if not is_obj and not any(f.name.endswith(".in") for f in sel_files):
                continue

            clean_cfg, time_ms, mem_mb = build_clean_config_yaml(
                raw_cfg_str,
                is_objective=is_obj,
                was_pruned=was_pruned,
                retained_files=[f.name for f in sel_files],
            )
            eval_spec = normalize_objective_eval_spec(raw_cfg_str, content_md) if is_obj else {
                "type": "default",
                "testcase_count": sum(1 for f in sel_files if f.name.endswith(".in")),
            }

            solutions = []
            if sol_md:
                solutions.append(
                    {
                        "approach_name": "教研参考题解",
                        "time_complexity": "",
                        "space_complexity": "",
                        "target_stage": f"Phase {tagger.nodes_by_code[meta['primary_node_code']]['phase']}",
                        "required_node_codes": [meta["primary_node_code"]],
                        "six_part_analysis": {
                            "problem_breakdown": sol_md[:4000],
                            "brute_force_bottleneck": "",
                            "core_insight_walkthrough": sol_md,
                            "pitfalls": [],
                            "annotated_code_notes": "",
                            "pattern_mantra": "",
                            "editorial_md": sol_md,
                        },
                        "std_code": std_cpp,
                        "is_verified": bool(std_cpp),
                    }
                )

            problems_out.append(
                {
                    "slug": slug,
                    "pid": pid_str[:40],
                    "title": title[:200],
                    "competition": "oi",
                    "kind": "oi_objective" if is_obj else "oi_code",
                    "track_code": meta["track_code"],
                    "primary_node_code": meta["primary_node_code"],
                    "node_codes": meta["node_codes"],
                    "difficulty": meta["difficulty"],
                    "difficulty_rating": meta["difficulty_rating"],
                    "cognitive_level": meta["cognitive_level"],
                    "source_series": meta["source_series"],
                    "quality_tier": meta["quality_tier"],
                    "usage_pools": meta["usage_pools"],
                    "copyright_status": meta["copyright_status"],
                    "dimension_weights": meta["dimension_weights"],
                    "content_md": content_md,
                    "tags": meta["enriched_tags"],
                    "time_limit_ms": time_ms,
                    "memory_limit_mb": mem_mb,
                    "config_yaml": clean_cfg,
                    "eval_spec": eval_spec,
                    "testdata_path": None if is_obj else f"/data/testdata/{slug}",
                    "samples": extract_samples(content_md),
                    "solutions": solutions,
                    "_cf_matched_api": meta["cf_matched_api"],
                    "_source_oj": "truing",
                }
            )
            if not is_obj:
                testdata_plan.append(
                    {
                        "server": "truing",
                        "slug": slug,
                        "config_yaml": clean_cfg,
                        "files": [
                            {"name": sf.name, "remote_path": sf.remote_path, "size": sf.size}
                            for sf in sel_files
                        ],
                    }
                )

        # Build truing diagnostic exams (ceshi / xinceshijuan)
        for c in tr_data.get("contests") or []:
            dom = str(c.get("domainId") or "")
            if dom not in ("ceshi", "xinceshijuan"):
                continue
            pslugs = []
            for x in c.get("pids") or []:
                if str(x).isdigit() and (dom, int(x)) in tr_key_to_slug:
                    pslugs.append(tr_key_to_slug[(dom, int(x))])
            if pslugs:
                exams_out.append(
                    {
                        "title": f"[摸底卷] {str(c.get('title') or dom).strip()}"[:200],
                        "competition": "oi",
                        "track_code": "oi_gesp",
                        "duration_minutes": 90,
                        "problem_slugs": pslugs,
                    }
                )
    finally:
        tr_cli.close()

    tr_count = len(problems_out) - qy_count
    projected_bytes = sum(sum(f["size"] for f in item["files"]) for item in testdata_plan)
    print(f"  truing-code extracted: {tr_count} unique local problems.")
    print(f"  TOTAL: {len(problems_out)} problems, {len(exams_out)} exams, {len(lesson_overlays)} Phase 0/1 overlays, projected raw testdata={projected_bytes / (1024**3):.2f} GB (before SHA-256 hardlink dedup).")

    manifest = {
        "stats": {
            "qycode_problems": qy_count,
            "truing_problems": tr_count,
            "total_problems": len(problems_out),
            "exams_count": len(exams_out),
            "lesson_overlays_count": len(lesson_overlays),
            "projected_testdata_bytes": projected_bytes,
            "projected_testdata_gb": round(projected_bytes / (1024 ** 3), 3),
        },
        "problems": problems_out,
        "lesson_overlays": lesson_overlays,
        "exams": exams_out,
        "testdata_plan": testdata_plan,
        "pptx_plan": pptx_plan,
    }
    manifest_path = work_dir / "migration_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return manifest

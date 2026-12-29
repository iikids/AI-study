from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LanguageSpec:
    canonical: str
    compiled: bool
    source_filename: str
    compile_args: list[str] | None
    run_args: list[str]
    run_env: list[str]


_BASE_ENV = [
    "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
    "LANG=C.UTF-8",
    "LC_ALL=C.UTF-8",
]

_COMPILE_ENV = _BASE_ENV + ["TMPDIR=/w"]

LANGUAGES: dict[str, LanguageSpec] = {
    "cpp14": LanguageSpec(
        canonical="cpp14",
        compiled=True,
        source_filename="main.cpp",
        compile_args=[
            "/usr/bin/g++",
            "-O2",
            "-std=c++14",
            "-DONLINE_JUDGE",
            "-pipe",
            "-fdiagnostics-color=never",
            "-o",
            "main",
            "main.cpp",
        ],
        run_args=["./main"],
        run_env=_BASE_ENV,
    ),
    "cpp17": LanguageSpec(
        canonical="cpp17",
        compiled=True,
        source_filename="main.cpp",
        compile_args=[
            "/usr/bin/g++",
            "-O2",
            "-std=c++17",
            "-DONLINE_JUDGE",
            "-pipe",
            "-fdiagnostics-color=never",
            "-o",
            "main",
            "main.cpp",
        ],
        run_args=["./main"],
        run_env=_BASE_ENV,
    ),
    "cpp20": LanguageSpec(
        canonical="cpp20",
        compiled=True,
        source_filename="main.cpp",
        compile_args=[
            "/usr/bin/g++",
            "-O2",
            "-std=c++20",
            "-DONLINE_JUDGE",
            "-pipe",
            "-fdiagnostics-color=never",
            "-o",
            "main",
            "main.cpp",
        ],
        run_args=["./main"],
        run_env=_BASE_ENV,
    ),
    "c": LanguageSpec(
        canonical="c",
        compiled=True,
        source_filename="main.c",
        compile_args=[
            "/usr/bin/gcc",
            "-O2",
            "-std=c11",
            "-DONLINE_JUDGE",
            "-pipe",
            "-fdiagnostics-color=never",
            "-o",
            "main",
            "main.c",
            "-lm",
        ],
        run_args=["./main"],
        run_env=_BASE_ENV,
    ),
    "python3": LanguageSpec(
        canonical="python3",
        compiled=False,
        source_filename="main.py",
        compile_args=["/usr/bin/python3", "-B", "-m", "py_compile", "main.py"],
        run_args=["/usr/bin/python3", "-B", "main.py"],
        run_env=_BASE_ENV + ["PYTHONIOENCODING=utf-8"],
    ),
}

LANGUAGE_ALIASES: dict[str, str] = {
    "cpp": "cpp17",
    "c++": "cpp17",
    "c++14": "cpp14",
    "c++17": "cpp17",
    "c++20": "cpp20",
    "cc": "cpp17",
    "cc.cc14": "cpp14",
    "cc.cc14o2": "cpp14",
    "cc.cc17": "cpp17",
    "cc.cc17o2": "cpp17",
    "cc.cc20": "cpp20",
    "cc.cc20o2": "cpp20",
    "gcc": "c",
    "c11": "c",
    "py": "python3",
    "python": "python3",
    "py3": "python3",
    "py.py3": "python3",
}


def resolve_language(name: str) -> LanguageSpec:
    key = (name or "").strip().lower()
    canonical = LANGUAGE_ALIASES.get(key, key)
    spec = LANGUAGES.get(canonical)
    if spec is None:
        supported = ", ".join(sorted(LANGUAGES.keys()))
        raise ValueError(f"Unsupported language '{name}'. Supported: {supported}")
    return spec


def build_asan_compile_args(
    spec: LanguageSpec, *, mode: str = "asan_ubsan"
) -> list[str] | None:
    """Build C/C++ debug sanitizer compile args replacing -O2 with -O1 -g -Wall -Wextra + sanitizer."""
    if not spec.compiled or not spec.compile_args:
        return None
    if mode == "asan_ubsan":
        flags = ["-O1", "-g", "-Wall", "-Wextra", "-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
    elif mode == "ubsan_glibcxx":
        flags = ["-O1", "-g", "-Wall", "-Wextra", "-D_GLIBCXX_DEBUG", "-fsanitize=undefined", "-fno-omit-frame-pointer"]
    else:
        flags = ["-O1", "-g", "-Wall", "-Wextra", "-D_GLIBCXX_DEBUG", "-fno-omit-frame-pointer"]

    out: list[str] = []
    inserted = False
    for a in spec.compile_args:
        if a == "-O2":
            out.extend(flags)
            inserted = True
        else:
            out.append(a)
    if not inserted:
        out = [spec.compile_args[0], *flags, *spec.compile_args[1:]]
    return out


@dataclass
class CompileResult:
    ok: bool
    file_id: str | None = None
    compile_output: str = ""
    system_error: bool = False


@dataclass
class ExecResult:
    status: str  # OK | TLE | MLE | RE | OLE | SE
    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0
    time_ms: int = 0
    memory_kb: int = 0
    message: str = ""


class GoJudgeClient:
    """Async client for criyle/go-judge REST API."""

    def __init__(
        self,
        base_url: str,
        *,
        compile_timeout_ms: int = 15000,
        compile_memory_mb: int = 768,
        max_output_bytes: int = 16 * 1024 * 1024,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.compile_timeout_ms = compile_timeout_ms
        self.compile_memory_mb = compile_memory_mb
        self.max_output_bytes = max_output_bytes
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(connect=5.0, read=45.0, write=15.0, pool=10.0),
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def health(self) -> tuple[bool, str]:
        try:
            resp = await self._client.get("/version", timeout=3.0)
            if resp.status_code == 200:
                data = resp.json()
                return True, str(data.get("buildVersion") or data.get("version") or "ok")
            return False, f"HTTP {resp.status_code}"
        except Exception as exc:
            return False, str(exc)

    async def delete_file(self, file_id: str | None) -> None:
        if not file_id:
            return
        try:
            await self._client.delete(f"/file/{file_id}", timeout=5.0)
        except Exception as exc:
            logger.debug("Failed to delete cached go-judge file %s: %s", file_id, exc)

    async def _post_run(self, cmd: dict[str, Any]) -> dict[str, Any]:
        resp = await self._client.post("/run", json={"cmd": [cmd]})
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, list) or not payload:
            raise RuntimeError(f"Unexpected go-judge response: {payload!r}")
        return payload[0]

    async def compile_source(
        self,
        spec: LanguageSpec,
        code: str,
        *,
        binary_name: str = "main",
        extra_args: list[str] | None = None,
        compile_args_override: list[str] | None = None,
    ) -> CompileResult:
        base_args = compile_args_override if compile_args_override is not None else spec.compile_args
        if not base_args:
            return CompileResult(ok=True)

        args = list(base_args)
        if binary_name != "main" and "main" in args:
            args = [binary_name if a == "main" else a for a in args]
        if extra_args:
            args.extend(extra_args)

        cpu_limit_ns = self.compile_timeout_ms * 1_000_000
        clock_limit_ns = max(cpu_limit_ns * 2, 25_000_000_000)
        mem_limit_bytes = self.compile_memory_mb * 1024 * 1024

        cmd: dict[str, Any] = {
            "args": args,
            "env": _COMPILE_ENV,
            "files": [
                {"content": ""},
                {"name": "stdout", "max": 131072},
                {"name": "stderr", "max": 131072},
            ],
            "cpuLimit": cpu_limit_ns,
            "clockLimit": clock_limit_ns,
            "memoryLimit": mem_limit_bytes,
            "procLimit": 64,
            "copyIn": {
                spec.source_filename: {"content": code},
            },
            "copyOut": ["stdout", "stderr"],
        }
        if spec.compiled:
            cmd["copyOutCached"] = [binary_name]

        try:
            res = await self._post_run(cmd)
        except Exception as exc:
            logger.exception("go-judge compile request failed")
            return CompileResult(ok=False, compile_output=f"Judge sandbox error: {exc}", system_error=True)

        status = str(res.get("status", ""))
        files = res.get("files") or {}
        output = ((files.get("stderr") or "") + (files.get("stdout") or "")).strip()

        if status != "Accepted" or int(res.get("exitStatus", -1)) != 0:
            if status == "Internal Error":
                return CompileResult(
                    ok=False,
                    compile_output=output or str(res.get("error") or "Internal compile error"),
                    system_error=True,
                )
            msg = output or f"Compilation failed ({status}, exit={res.get('exitStatus')})"
            return CompileResult(ok=False, compile_output=msg[:8192])

        file_id = (res.get("fileIds") or {}).get(binary_name)
        if spec.compiled and not file_id:
            return CompileResult(
                ok=False,
                compile_output="Compiler succeeded but produced no executable binary.",
                system_error=True,
            )
        return CompileResult(ok=True, file_id=file_id, compile_output=output[:4096])

    async def compile_testlib_checker(self, checker_code: str) -> CompileResult:
        checker_spec = LanguageSpec(
            canonical="cpp17",
            compiled=True,
            source_filename="checker.cpp",
            compile_args=[
                "/usr/bin/g++",
                "-O2",
                "-std=c++17",
                "-pipe",
                "-fdiagnostics-color=never",
                "-o",
                "checker",
                "checker.cpp",
            ],
            run_args=["./checker"],
            run_env=_BASE_ENV,
        )
        return await self.compile_source(checker_spec, checker_code, binary_name="checker")

    async def execute(
        self,
        spec: LanguageSpec,
        *,
        stdin: str,
        time_limit_ms: int,
        memory_limit_mb: int,
        binary_file_id: str | None = None,
        source_code: str | None = None,
        max_output_bytes: int | None = None,
        extra_env: list[str] | None = None,
        cli_args: list[str] | None = None,
        proc_limit: int = 32,
    ) -> ExecResult:
        cpu_limit_ns = time_limit_ms * 1_000_000
        # Wall-clock guard ensures sleep()/blocking IO also hits TLE cleanly without hanging
        clock_limit_ns = max(cpu_limit_ns * 2 + 1_000_000_000, 3_000_000_000)
        mem_limit_bytes = memory_limit_mb * 1024 * 1024
        out_cap = max_output_bytes if max_output_bytes is not None else self.max_output_bytes

        copy_in: dict[str, Any] = {}
        if spec.compiled:
            if not binary_file_id:
                return ExecResult(status="SE", message="Missing compiled binary fileId")
            copy_in["main"] = {"fileId": binary_file_id}
        else:
            if source_code is None:
                return ExecResult(status="SE", message="Missing source code")
            copy_in[spec.source_filename] = {"content": source_code}

        run_args = list(spec.run_args)
        if cli_args:
            run_args.extend(cli_args)
        run_env = list(spec.run_env)
        if extra_env:
            run_env.extend(extra_env)

        cmd: dict[str, Any] = {
            "args": run_args,
            "env": run_env,
            "files": [
                {"content": stdin},
                {"name": "stdout", "max": out_cap},
                {"name": "stderr", "max": 65536},
            ],
            "cpuLimit": cpu_limit_ns,
            "clockLimit": clock_limit_ns,
            "memoryLimit": mem_limit_bytes,
            "stackLimit": mem_limit_bytes,
            "procLimit": max(16, proc_limit),
            "copyIn": copy_in,
            "copyOut": ["stdout", "stderr"],
        }

        try:
            res = await self._post_run(cmd)
        except Exception as exc:
            logger.exception("go-judge execute request failed")
            return ExecResult(status="SE", message=f"Sandbox execution error: {exc}")

        raw_status = str(res.get("status", ""))
        exit_code = int(res.get("exitStatus", 0))
        time_ns = int(res.get("time", 0))
        run_time_ns = int(res.get("runTime", 0))
        mem_bytes = int(res.get("memory", 0))
        files = res.get("files") or {}
        stdout = str(files.get("stdout") or "")
        stderr = str(files.get("stderr") or "")

        time_ms = int(round(time_ns / 1_000_000))
        # When wall-clock TLE triggers (e.g. sleep), report wall time if CPU time was tiny
        if raw_status == "Time Limit Exceeded" and time_ms < time_limit_ms:
            time_ms = max(time_ms, min(int(round(run_time_ns / 1_000_000)), time_limit_ms))
        memory_kb = int(round(mem_bytes / 1024))

        if raw_status == "Time Limit Exceeded" or time_ns > cpu_limit_ns:
            return ExecResult(
                status="TLE",
                stdout=stdout,
                stderr=stderr,
                exit_code=exit_code,
                time_ms=max(time_ms, time_limit_ms),
                memory_kb=memory_kb,
                message=f"Time Limit Exceeded ({time_limit_ms}ms)",
            )

        if raw_status == "Memory Limit Exceeded" or mem_bytes > mem_limit_bytes:
            return ExecResult(
                status="MLE",
                stdout=stdout,
                stderr=stderr,
                exit_code=exit_code,
                time_ms=time_ms,
                memory_kb=memory_kb,
                message=f"Memory Limit Exceeded ({memory_limit_mb}MB)",
            )

        if raw_status == "Output Limit Exceeded":
            return ExecResult(
                status="OLE",
                stdout=stdout[:4096],
                stderr=stderr,
                exit_code=exit_code,
                time_ms=time_ms,
                memory_kb=memory_kb,
                message="Output Limit Exceeded",
            )

        if raw_status == "Accepted" and exit_code == 0:
            return ExecResult(
                status="OK",
                stdout=stdout,
                stderr=stderr,
                exit_code=0,
                time_ms=time_ms,
                memory_kb=memory_kb,
                message="ok",
            )

        if raw_status in ("Nonzero Exit Status", "Signalled"):
            msg = f"Runtime Error ({raw_status}, exit={exit_code})"
            if stderr.strip():
                msg = f"{msg}: {stderr.strip()[:200]}"
            return ExecResult(
                status="RE",
                stdout=stdout,
                stderr=stderr,
                exit_code=exit_code,
                time_ms=time_ms,
                memory_kb=memory_kb,
                message=msg,
            )

        return ExecResult(
            status="SE",
            stdout=stdout,
            stderr=stderr,
            exit_code=exit_code,
            time_ms=time_ms,
            memory_kb=memory_kb,
            message=str(res.get("error") or raw_status or "System Error"),
        )

    async def run_testlib_checker(
        self,
        checker_file_id: str,
        *,
        input_text: str,
        actual_output: str,
        expected_output: str,
    ) -> tuple[str, str]:
        """Run compiled testlib checker. Returns (verdict 'AC'|'WA'|'SE', message)."""
        cmd: dict[str, Any] = {
            "args": ["./checker", "inf", "ouf", "ans"],
            "env": _BASE_ENV,
            "files": [
                {"content": ""},
                {"name": "stdout", "max": 65536},
                {"name": "stderr", "max": 65536},
            ],
            "cpuLimit": 5_000_000_000,
            "clockLimit": 10_000_000_000,
            "memoryLimit": 256 * 1024 * 1024,
            "procLimit": 16,
            "copyIn": {
                "checker": {"fileId": checker_file_id},
                "inf": {"content": input_text},
                "ouf": {"content": actual_output},
                "ans": {"content": expected_output},
            },
            "copyOut": ["stdout", "stderr"],
        }
        try:
            res = await self._post_run(cmd)
        except Exception as exc:
            return "SE", f"Checker sandbox error: {exc}"

        raw_status = str(res.get("status", ""))
        exit_code = int(res.get("exitStatus", -1))
        files = res.get("files") or {}
        msg = ((files.get("stderr") or "") + (files.get("stdout") or "")).strip()[:256]

        if raw_status == "Accepted" and exit_code == 0:
            return "AC", msg or "ok"
        if raw_status == "Nonzero Exit Status" and exit_code in (1, 2):
            return "WA", msg or "Wrong Answer"
        return "SE", msg or f"Checker failed ({raw_status}, exit={exit_code})"

    async def run_python_script(
        self,
        script_code: str,
        *,
        filename: str = "script.py",
        cli_args: list[str] | None = None,
        extra_env: list[str] | None = None,
        stdin: str = "",
        time_limit_ms: int = 5000,
        memory_limit_mb: int = 256,
        max_output_bytes: int = 2 * 1024 * 1024,
    ) -> ExecResult:
        """Run a bounded Python3 script (generator / validator) inside go-judge sandbox."""
        cpu_limit_ns = time_limit_ms * 1_000_000
        clock_limit_ns = max(cpu_limit_ns * 2, 10_000_000_000)
        mem_limit_bytes = memory_limit_mb * 1024 * 1024

        args = ["/usr/bin/python3", "-B", filename]
        if cli_args:
            args.extend(cli_args)
        env = list(_BASE_ENV) + ["PYTHONIOENCODING=utf-8"]
        if extra_env:
            env.extend(extra_env)

        cmd: dict[str, Any] = {
            "args": args,
            "env": env,
            "files": [
                {"content": stdin},
                {"name": "stdout", "max": max_output_bytes},
                {"name": "stderr", "max": 65536},
            ],
            "cpuLimit": cpu_limit_ns,
            "clockLimit": clock_limit_ns,
            "memoryLimit": mem_limit_bytes,
            "stackLimit": mem_limit_bytes,
            "procLimit": 16,
            "copyIn": {
                filename: {"content": script_code},
            },
            "copyOut": ["stdout", "stderr"],
        }

        try:
            res = await self._post_run(cmd)
        except Exception as exc:
            logger.exception("go-judge python script request failed")
            return ExecResult(status="SE", message=f"Sandbox script error: {exc}")

        raw_status = str(res.get("status", ""))
        exit_code = int(res.get("exitStatus", 0))
        time_ns = int(res.get("time", 0))
        mem_bytes = int(res.get("memory", 0))
        files = res.get("files") or {}
        stdout = str(files.get("stdout") or "")
        stderr = str(files.get("stderr") or "")
        time_ms = int(round(time_ns / 1_000_000))
        memory_kb = int(round(mem_bytes / 1024))

        if raw_status == "Time Limit Exceeded" or time_ns > cpu_limit_ns:
            return ExecResult(
                status="TLE",
                stdout=stdout,
                stderr=stderr,
                exit_code=exit_code,
                time_ms=max(time_ms, time_limit_ms),
                memory_kb=memory_kb,
                message=f"Script Time Limit Exceeded ({time_limit_ms}ms)",
            )
        if raw_status == "Memory Limit Exceeded" or mem_bytes > mem_limit_bytes:
            return ExecResult(
                status="MLE",
                stdout=stdout,
                stderr=stderr,
                exit_code=exit_code,
                time_ms=time_ms,
                memory_kb=memory_kb,
                message=f"Script Memory Limit Exceeded ({memory_limit_mb}MB)",
            )
        if raw_status == "Output Limit Exceeded":
            return ExecResult(
                status="OLE",
                stdout=stdout[:4096],
                stderr=stderr,
                exit_code=exit_code,
                time_ms=time_ms,
                memory_kb=memory_kb,
                message=f"Script output exceeded {max_output_bytes} bytes",
            )
        if raw_status == "Accepted" and exit_code == 0:
            return ExecResult(
                status="OK",
                stdout=stdout,
                stderr=stderr,
                exit_code=0,
                time_ms=time_ms,
                memory_kb=memory_kb,
                message="ok",
            )
        err_msg = stderr.strip()[:300] or f"{raw_status} (exit={exit_code})"
        return ExecResult(
            status="RE",
            stdout=stdout,
            stderr=stderr,
            exit_code=exit_code,
            time_ms=time_ms,
            memory_kb=memory_kb,
            message=err_msg,
        )

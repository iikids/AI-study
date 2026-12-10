"""Live WebSocket Authorization/IDOR + Nginx Compression/Caching/Security Headers Audit.

Usage:
    python tests/audit_ws_and_security_live.py http://127.0.0.1:18080
"""
from __future__ import annotations

import asyncio
import json
import re
import sys

import httpx
import websockets


BASE_URL = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:18080").rstrip("/")
WS_BASE = BASE_URL.replace("https://", "wss://").replace("http://", "ws://")


async def main() -> int:
    failures: list[str] = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        tag = "PASS" if cond else "FAIL"
        line = f"[{tag}] {name}" + (f" — {detail}" if detail else "")
        print(line, flush=True)
        if not cond:
            failures.append(line)

    async with httpx.AsyncClient(timeout=20.0, trust_env=False) as client:
        # 1. Nginx Headers, Gzip, Cache-Control
        r_html = await client.get(f"{BASE_URL}/", headers={"Accept-Encoding": "gzip"})
        cc_html = r_html.headers.get("cache-control", "")
        check(
            "Nginx /index.html Cache-Control no-cache & security headers",
            r_html.status_code == 200
            and "no-cache" in cc_html
            and r_html.headers.get("x-content-type-options") == "nosniff"
            and r_html.headers.get("x-frame-options") == "SAMEORIGIN",
            f"cache-control={cc_html!r}, xcto={r_html.headers.get('x-content-type-options')!r}, xfo={r_html.headers.get('x-frame-options')!r}",
        )

        m = re.search(r'src="(/assets/index-[^"]+\.js)"', r_html.text)
        check("Entry JS bundle found in HTML", m is not None, m.group(1) if m else "missing")
        if m:
            r_js = await client.get(f"{BASE_URL}{m.group(1)}", headers={"Accept-Encoding": "gzip"})
            cc_js = r_js.headers.get("cache-control", "")
            check(
                "Nginx /assets/*.js immutable cache + gzip",
                r_js.status_code == 200 and "immutable" in cc_js and r_js.headers.get("content-encoding") == "gzip",
                f"cache-control={cc_js!r}, encoding={r_js.headers.get('content-encoding')!r}",
            )

        # 2. Login student + admin & create/fetch a submission
        r_stu = await client.post(f"{BASE_URL}/api/v1/auth/login", json={"username": "student", "password": "Student123!"})
        stu_token = r_stu.json()["access_token"]
        r_adm = await client.post(f"{BASE_URL}/api/v1/auth/login", json={"username": "admin", "password": "Admin123!"})
        adm_token = r_adm.json()["access_token"]

        # Register a second student or use existing student2 to test cross-student WS IDOR!
        r_stu2 = await client.post(f"{BASE_URL}/api/v1/auth/login", json={"username": "student2", "password": "Student123!"})
        stu2_token = r_stu2.json()["access_token"] if r_stu2.status_code == 200 else None

        r_subs = await client.get(f"{BASE_URL}/api/v1/submissions?limit=1", headers={"Authorization": f"Bearer {stu_token}"})
        subs = r_subs.json()
        check("Student has at least 1 submission for WS verification", len(subs) >= 1)
        if subs:
            sub_id = subs[0]["id"]

            # Owner connects via WS -> receives initial submission JSON frame!
            try:
                async with websockets.connect(
                    f"{WS_BASE}/ws/submissions/{sub_id}?token={stu_token}",
                    open_timeout=5,
                ) as ws:
                    raw = await asyncio.wait_for(ws.recv(), timeout=5)
                    msg = json.loads(raw)
                    check(
                        "Live WS /ws/submissions/{id} delivers submission result to owner",
                        msg.get("type") in ("status", "result") and msg.get("submission", {}).get("id") == sub_id,
                        f"type={msg.get('type')}, verdict={msg.get('submission', {}).get('verdict')}",
                    )
            except Exception as exc:
                check("Live WS /ws/submissions/{id} delivers submission result to owner", False, str(exc))

            # Unauthenticated WS rejected (4401)
            rejected_unauth = False
            try:
                async with websockets.connect(f"{WS_BASE}/ws/submissions/{sub_id}", open_timeout=5) as ws:
                    await asyncio.wait_for(ws.recv(), timeout=3)
            except Exception as exc:
                rejected_unauth = "403" in str(exc) or "4401" in str(exc) or isinstance(exc, websockets.exceptions.ConnectionClosed)
            check("Live WS rejects missing token (HTTP 403 / 4401)", rejected_unauth)

            # Cross-student IDOR WS rejected (4403)!
            if stu2_token:
                rejected_idor = False
                detail_idor = ""
                try:
                    async with websockets.connect(
                        f"{WS_BASE}/ws/submissions/{sub_id}?token={stu2_token}",
                        open_timeout=5,
                    ) as ws:
                        await asyncio.wait_for(ws.recv(), timeout=3)
                        detail_idor = "unexpectedly received message!"
                except Exception as exc:
                    detail_idor = str(exc)
                    rejected_idor = "403" in str(exc) or "4403" in str(exc) or isinstance(exc, websockets.exceptions.ConnectionClosed)
                check("Live WS blocks cross-student IDOR (HTTP 403 / 4403)", rejected_idor, detail_idor)

            # Admin can inspect submission over WS
            try:
                async with websockets.connect(
                    f"{WS_BASE}/ws/submissions/{sub_id}?token={adm_token}",
                    open_timeout=5,
                ) as ws:
                    raw = await asyncio.wait_for(ws.recv(), timeout=5)
                    msg = json.loads(raw)
                    check("Live WS allows admin inspection", msg.get("submission", {}).get("id") == sub_id)
            except Exception as exc:
                check("Live WS allows admin inspection", False, str(exc))

    print(f"\nWS/Nginx Security Failures: {len(failures)}", flush=True)
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

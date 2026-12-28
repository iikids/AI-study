"""V5.2 Atomic Beat-Synced Edge-TTS Synthesizer (0ms Alignment + 6-Way Concurrent Batch + Resume).

Modes:
  1. Sample mode (default):
       python scripts/generate_vibe_audio.py [optional_node_code ...]
     Reads `packages/shared-specs/v5/samples/vibe_samples_2.json`, writes MP3s to
     `packages/shared-specs/v5/samples/audio/` and `apps/web/public/v5-samples/audio/`.

  2. Full 68-lesson batch mode (`--batch`):
       python scripts/generate_vibe_audio.py --batch [--concurrency 6] [--force] [node_code ...]
     Reads `packages/shared-specs/v5/vibe_scripts_68_v5.json`, runs mandatory
     `tts_pronunciation_guard.py` pre-flight check, synthesizes all 68 lessons with 6-way
     concurrency & automatic checkpoint resume (skips any lesson whose MP3 already exists AND
     whose `total_duration_ms` matches MP3 within 150ms unless `--force`), outputs to
     `packages/shared-specs/v5/audio_68/{node_code}.mp3`, and atomically checkpoints exact
     0ms beat timestamps back into `vibe_scripts_68_v5.json` after every completed lesson!
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import edge_tts
import imageio_ffmpeg
from mutagen.mp3 import MP3

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import tts_pronunciation_guard as guard  # noqa: E402

SAMPLES_DIR = ROOT / "packages" / "shared-specs" / "v5" / "samples"
VIBE_SAMPLE_JSON = SAMPLES_DIR / "vibe_samples_2.json"
SAMPLE_AUDIO_DIR = SAMPLES_DIR / "audio"
WEB_PUBLIC_AUDIO_DIR = ROOT / "apps" / "web" / "public" / "v5-samples" / "audio"

BATCH_VIBE_JSON = ROOT / "packages" / "shared-specs" / "v5" / "vibe_scripts_68_v5.json"
BATCH_AUDIO_DIR = ROOT / "packages" / "shared-specs" / "v5" / "audio_68"

BEAT_GAP_MS = 180
SCENE_GAP_MS = 340
TAIL_PAD_MS = 450
SILENCE_TRIM_AF = (
    "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-48dB,"
    "areverse,"
    "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-48dB,"
    "areverse"
)


def _measure_mp3_ms(path: Path) -> int:
    info = MP3(str(path)).info
    return max(300, int(round(info.length * 1000)))


def _make_silence_wav(ffmpeg_exe: str, ms: int, out_wav: Path) -> None:
    subprocess.run(
        [
            ffmpeg_exe, "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-t", f"{ms / 1000.0:.3f}", "-c:a", "pcm_s16le", str(out_wav),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


async def _synth_beat(text: str, voice: str, rate: str, pitch: str, out_mp3: Path) -> None:
    last_err: Exception | None = None
    for attempt in range(1, 7):
        try:
            comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
            await comm.save(str(out_mp3))
            if out_mp3.exists() and out_mp3.stat().st_size > 800:
                await asyncio.sleep(0.18)
                return
        except Exception as exc:
            last_err = exc
            wait_s = min(10.0, attempt * 1.5)
            print(f"    [TTS retry {attempt}/6] {exc!s:.95s} -> {wait_s:.1f}s", flush=True)
            await asyncio.sleep(wait_s)
    raise RuntimeError(f"Edge-TTS failed after 6 attempts: {last_err}")


def _decode_trim_wav(ffmpeg_exe: str, raw_mp3: Path, seg_wav: Path) -> int:
    subprocess.run(
        [
            ffmpeg_exe, "-y", "-i", str(raw_mp3),
            "-af", SILENCE_TRIM_AF,
            "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(seg_wav),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    pcm_bytes = max(0, seg_wav.stat().st_size - 44)
    if pcm_bytes < 17640:  # < 100ms fallback: untrimmed
        subprocess.run(
            [
                ffmpeg_exe, "-y", "-i", str(raw_mp3),
                "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(seg_wav),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        pcm_bytes = max(0, seg_wav.stat().st_size - 44)
    return int(round(pcm_bytes / 176.4))


def _stitch_mp3(ffmpeg_exe: str, seg_wavs: list[Path], concat_list: Path, final_mp3: Path) -> None:
    concat_list.write_text(
        "\n".join(f"file '{p.as_posix()}'" for p in seg_wavs) + "\n",
        encoding="utf-8",
    )
    subprocess.run(
        [
            ffmpeg_exe, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c:a", "libmp3lame", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            str(final_mp3),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


async def _process_one_lesson(
    node_code: str,
    lesson: dict[str, Any],
    ffmpeg_exe: str,
    audio_out_dir: Path,
    sync_web_dir: Path | None,
    audio_url_prefix: str,
    force: bool,
    sem: asyncio.Semaphore,
    save_cb: Any,
) -> tuple[str, int, int, bool]:
    final_mp3 = audio_out_dir / f"{node_code}.mp3"
    # Resume check: skip if valid MP3 & synced beat timestamps (including V5.3 speech_end_ms) already exist
    if not force and final_mp3.exists() and final_mp3.stat().st_size > 20000:
        existing_ms = int(lesson.get("total_duration_ms") or 0)
        has_all_speech_end = all(
            "speech_end_ms" in b
            for sc in lesson.get("scenes", [])
            for b in sc.get("beats", [])
        )
        if existing_ms > 20000 and has_all_speech_end:
            try:
                mp3_ms = _measure_mp3_ms(final_mp3)
                if abs(mp3_ms - existing_ms) <= 150:
                    lesson["audio_url"] = f"{audio_url_prefix}/{node_code}.mp3"
                    if sync_web_dir is not None:
                        shutil.copy2(final_mp3, sync_web_dir / f"{node_code}.mp3")
                    return node_code, existing_ms, mp3_ms, True
            except Exception:
                pass

    async with sem:
        voice = lesson.get("voice") or "zh-CN-YunyangNeural"
        default_rate = "+6%" if lesson.get("track") == "grammar" else "+13%"
        rate = lesson.get("voice_rate") or default_rate
        pitch = lesson.get("voice_pitch") or "+1Hz"
        scenes = lesson["scenes"]
        total_beats = sum(len(sc["beats"]) for sc in scenes)
        print(f"[TTS START] {node_code} ({len(scenes)} scenes, {total_beats} beats | {voice} {rate} {pitch})", flush=True)

        with tempfile.TemporaryDirectory(prefix=f"v52_tts_{node_code}_") as tmp:
            tdir = Path(tmp)
            beat_gap_wav = tdir / "beat_gap.wav"
            scene_gap_wav = tdir / "scene_gap.wav"
            tail_wav = tdir / "tail.wav"
            await asyncio.to_thread(_make_silence_wav, ffmpeg_exe, BEAT_GAP_MS, beat_gap_wav)
            await asyncio.to_thread(_make_silence_wav, ffmpeg_exe, SCENE_GAP_MS, scene_gap_wav)
            await asyncio.to_thread(_make_silence_wav, ffmpeg_exe, TAIL_PAD_MS, tail_wav)
            think_wav_cache: dict[int, Path] = {}

            seg_wavs: list[Path] = []
            cursor_ms = 0
            beat_seq = 0

            for s_idx, sc in enumerate(scenes):
                sc_start = cursor_ms
                beats = sc["beats"]
                for b_idx, beat in enumerate(beats):
                    beat_seq += 1
                    raw_mp3 = tdir / f"b_{beat_seq:03d}.mp3"
                    seg_wav = tdir / f"b_{beat_seq:03d}.wav"
                    await _synth_beat(str(beat["tts_text"]).strip(), voice, rate, pitch, raw_mp3)
                    speech_ms = await asyncio.to_thread(_decode_trim_wav, ffmpeg_exe, raw_mp3, seg_wav)

                    is_last_overall = (s_idx == len(scenes) - 1 and b_idx == len(beats) - 1)
                    is_last_in_scene = (b_idx == len(beats) - 1)
                    think_pause_ms = max(0, int(beat.get("think_pause_ms") or 0))

                    if think_pause_ms > 0:
                        pad_ms = max(think_pause_ms, TAIL_PAD_MS) if is_last_overall else think_pause_ms
                        pad_wav = think_wav_cache.get(pad_ms)
                        if pad_wav is None:
                            pad_wav = tdir / f"think_{pad_ms}.wav"
                            await asyncio.to_thread(_make_silence_wav, ffmpeg_exe, pad_ms, pad_wav)
                            think_wav_cache[pad_ms] = pad_wav
                    elif is_last_overall:
                        pad_ms, pad_wav = TAIL_PAD_MS, tail_wav
                    elif is_last_in_scene:
                        pad_ms, pad_wav = SCENE_GAP_MS, scene_gap_wav
                    else:
                        pad_ms, pad_wav = BEAT_GAP_MS, beat_gap_wav

                    beat["start_ms"] = cursor_ms
                    beat["speech_end_ms"] = cursor_ms + speech_ms
                    beat["duration_ms"] = speech_ms + pad_ms
                    beat["end_ms"] = cursor_ms + beat["duration_ms"]
                    cursor_ms = beat["end_ms"]
                    seg_wavs.append(seg_wav)
                    seg_wavs.append(pad_wav)

                sc["start_ms"] = sc_start
                sc["duration_ms"] = cursor_ms - sc_start

            tmp_mp3 = tdir / f"{node_code}.mp3"
            await asyncio.to_thread(_stitch_mp3, ffmpeg_exe, seg_wavs, tdir / "concat.txt", tmp_mp3)
            shutil.copy2(tmp_mp3, final_mp3)
            if sync_web_dir is not None:
                shutil.copy2(final_mp3, sync_web_dir / f"{node_code}.mp3")

            actual_mp3_ms = _measure_mp3_ms(final_mp3)
            lesson["total_duration_ms"] = cursor_ms
            lesson["audio_url"] = f"{audio_url_prefix}/{node_code}.mp3"
            save_cb()
            print(
                f"[TTS DONE]  {node_code}: {cursor_ms/1000:.2f}s (mp3={actual_mp3_ms/1000:.2f}s, {final_mp3.stat().st_size:,} B)",
                flush=True,
            )
            return node_code, cursor_ms, actual_mp3_ms, False


async def generate_all(args: argparse.Namespace) -> None:
    if args.input:
        json_path = Path(args.input).resolve()
        audio_out_dir = Path(args.audio_dir).resolve() if args.audio_dir else json_path.parent / "audio"
        sync_web_dir = None
        audio_url_prefix = args.url_prefix or "/uploads/audio/vibe"
    elif args.batch:
        json_path = BATCH_VIBE_JSON
        audio_out_dir = BATCH_AUDIO_DIR
        sync_web_dir = None
        audio_url_prefix = "/uploads/audio/vibe"
    else:
        json_path = VIBE_SAMPLE_JSON
        audio_out_dir = SAMPLE_AUDIO_DIR
        sync_web_dir = WEB_PUBLIC_AUDIO_DIR
        audio_url_prefix = "/v5-samples/audio"

    doc = json.loads(json_path.read_text(encoding="utf-8"))
    issues = guard.audit_vibe_document(doc)
    if issues:
        print(f"[TTS GUARD BLOCKED SYNTHESIS] {len(issues)} issues:", flush=True)
        for it in issues[:30]:
            print("  ERR:", it, flush=True)
        sys.exit(1)
    print(f"[TTS GUARD] 0 pronunciation/polyphone/AI-slop issues across {len(doc['lessons'])} lessons!", flush=True)

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    audio_out_dir.mkdir(parents=True, exist_ok=True)
    if sync_web_dir is not None:
        sync_web_dir.mkdir(parents=True, exist_ok=True)

    only_codes = set(args.codes or [])
    lessons_dict: dict[str, Any] = doc["lessons"]
    target_items = [
        (code, les) for code, les in lessons_dict.items()
        if not only_codes or code in only_codes
    ]

    def checkpoint_save() -> None:
        tmp_json = json_path.with_suffix(".json.tmp")
        tmp_json.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_json.replace(json_path)

    sem = asyncio.Semaphore(max(1, int(args.concurrency)))
    tasks = [
        _process_one_lesson(
            code, les, ffmpeg_exe, audio_out_dir, sync_web_dir, audio_url_prefix,
            args.force, sem, checkpoint_save,
        )
        for code, les in target_items
    ]
    results = await asyncio.gather(*tasks)
    checkpoint_save()

    skipped = sum(1 for _, _, _, sk in results if sk)
    built = len(results) - skipped
    print(f"\n[SAVED] {json_path} | total={len(results)} built={built} resumed/skipped={skipped}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="V5.2 Atomic Beat-Synced Edge-TTS Synthesizer")
    ap.add_argument("--batch", action="store_true", help="Batch synthesize all 68 lessons from vibe_scripts_68_v5.json")
    ap.add_argument("--input", type=str, default=None, help="Custom vibe JSON path")
    ap.add_argument("--audio-dir", type=str, default=None, help="Custom output audio dir (used with --input)")
    ap.add_argument("--url-prefix", type=str, default=None, help="Custom audio_url prefix (used with --input)")
    ap.add_argument("--concurrency", type=int, default=6, help="Max concurrent lessons (default 6)")
    ap.add_argument("--force", action="store_true", help="Re-synthesize even if valid MP3 already exists")
    ap.add_argument("codes", nargs="*", help="Optional node_code filter")
    args = ap.parse_args()
    asyncio.run(generate_all(args))


if __name__ == "__main__":
    main()

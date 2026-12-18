"""Shorten a short video (2-3 min) to a target length by keeping its best parts.

Two steps, with Claude choosing in between:

  analyze  probe the video, transcribe the speech, detect silences and scene
           cuts, measure loudness, and write candidate segments plus
           contact sheets for Claude to read.
  render   cut the segments listed in selection.json and join them.

Other voices (an interviewer, a bystander) are found in analyze as spans that
are much louder than the main speech and differ in pitch.  render keeps cuts
away from them, mutes them when they fall inside a kept piece, and can remove
steady noise (--denoise) and even out the volume (--normalize).

Usage:
  python video_highlight.py analyze <video> --out <dir> [--model medium] [--lang ja]
  python video_highlight.py render <video> --out <dir> [--selection <json>] [--target 60]
                            [--denoise light|medium|strong] [--normalize]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

SR = 16000            # sample rate for analysis audio
FRAME = 0.5           # seconds per loudness frame
MAX_SEG = 8.0         # split long silent/visual spans into pieces of this length
PAD = 0.15            # seconds added around each kept segment when cutting
FADE = 0.04           # audio fade at each cut, to avoid clicks
WIN = 0.05            # pitch/level window for finding other voices (seconds)
HOP = 0.025           # step between windows
LOUD_DB = 8.0         # a voice this much above the quiet side of the voiced level is "loud"
OCTAVE = 0.3          # pitch this far (octaves) from the median pitch is "another voice"
MIN_BURST = 0.15      # shorter loud bursts are ignored (a stressed syllable)
NEAR = 4.0            # seconds around a burst whose quiet speech gives the reference pitch
MUTE_RAMP = 0.02      # seconds of fade at each edge of a muted span
DENOISE = {           # afftdn settings: reduction (dB), noise floor (dB)
    "light": "highpass=f=80,afftdn=nr=8:nf=-50",
    "medium": "highpass=f=80,afftdn=nr=14:nf=-45:tn=1",
    "strong": "highpass=f=90,lowpass=f=9000,afftdn=nr=22:nf=-40:tn=1",
}


# ---------------------------------------------------------------- helpers

def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", **kw)


def need(tool: str) -> None:
    if shutil.which(tool) is None:
        sys.exit(f"error: {tool} not found on PATH")


def probe(video: Path) -> dict:
    r = run(["ffprobe", "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", str(video)])
    if r.returncode != 0:
        sys.exit(f"error: ffprobe failed: {r.stderr.strip()}")
    info = json.loads(r.stdout)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    fps = 30.0
    if v and v.get("avg_frame_rate", "0/0") != "0/0":
        n, d = v["avg_frame_rate"].split("/")
        fps = float(n) / float(d) if float(d) else 30.0
    return {
        "duration": float(info["format"]["duration"]),
        "has_video": v is not None,
        "has_audio": a is not None,
        "width": int(v["width"]) if v else 0,
        "height": int(v["height"]) if v else 0,
        "fps": round(fps, 3),
    }


def fmt(t: float) -> str:
    m, s = divmod(max(t, 0.0), 60)
    return f"{int(m)}:{s:04.1f}"


# ---------------------------------------------------------------- analyze

def load_audio(video: Path) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vn",
                        "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                       capture_output=True)
    if r.returncode != 0:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


def loudness(audio: np.ndarray, duration: float) -> np.ndarray:
    """RMS level in dBFS per FRAME seconds."""
    n = int(math.ceil(duration / FRAME))
    hop = int(SR * FRAME)
    out = np.full(n, -90.0)
    for i in range(n):
        chunk = audio[i * hop:(i + 1) * hop]
        if chunk.size:
            rms = float(np.sqrt(np.mean(chunk.astype(np.float64) ** 2)))
            out[i] = 20 * math.log10(rms) if rms > 1e-9 else -90.0
    return out


def silences(audio: np.ndarray, level: np.ndarray, min_len: float = 0.4) -> list[tuple[float, float]]:
    """Silent spans: frames more than 25 dB below the loud end (95th pct)."""
    if level.size == 0 or audio.size == 0:
        return []
    thr = max(np.percentile(level, 95) - 25, -60)
    quiet = level < thr
    spans, start = [], None
    for i, q in enumerate(quiet):
        if q and start is None:
            start = i
        if not q and start is not None:
            spans.append((start * FRAME, i * FRAME))
            start = None
    if start is not None:
        spans.append((start * FRAME, len(quiet) * FRAME))
    return [(a, b) for a, b in spans if b - a >= min_len]


def pitch_track(audio: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per WIN window every HOP: level (dBFS), pitch (Hz) and how voiced it is (0-1),
    by autocorrelation (FFT).  Windows are returned in time order; window i
    starts at i * HOP."""
    win, hop = int(SR * WIN), int(SR * HOP)
    n = (audio.size - win) // hop + 1 if audio.size >= win else 0
    if n <= 0:
        return np.zeros(0), np.zeros(0), np.zeros(0)
    lo, hi = int(SR / 450), int(SR / 80)
    db, f0, voiced = np.zeros(n), np.zeros(n), np.zeros(n)
    nfft = 1 << (2 * win - 1).bit_length()
    for a in range(0, n, 2000):                      # chunks keep memory small
        b = min(n, a + 2000)
        idx = np.arange(win)[None, :] + hop * np.arange(a, b)[:, None]
        fr = audio[idx].astype(np.float64)
        fr -= fr.mean(axis=1, keepdims=True)
        e = np.mean(fr ** 2, axis=1)
        db[a:b] = 10 * np.log10(e + 1e-12)
        spec = np.fft.rfft(fr, nfft, axis=1)
        ac = np.fft.irfft(spec * np.conj(spec), nfft, axis=1)[:, :win]
        k = lo + np.argmax(ac[:, lo:hi], axis=1)
        f0[a:b] = SR / k
        voiced[a:b] = ac[np.arange(b - a), k] / (ac[:, 0] + 1e-12)
    return db, f0, voiced


def find_intruders(audio: np.ndarray) -> list[dict]:
    """Spans of a voice that is much louder than the main speech (LOUD_DB above the
    quiet side of the voiced windows, at least MIN_BURST long).  `kind` is "other" when
    its pitch differs from the median pitch by OCTAVE or more (a different person, e.g.
    an interviewer), else "loud" (the main speaker raising the voice, a cough).
    The pitch is compared with the quiet voiced audio within NEAR seconds, so that a
    video with several speakers of different pitch is not misjudged as a whole.
    A heuristic: it assumes the main speech is what most of the voiced audio is, and
    that the other person is closer to the microphone (louder) and of a different pitch."""
    db, f0, v = pitch_track(audio)
    ok = (v > 0.45) & (db > -60)
    if ok.sum() < 20:
        return []
    # The reference level is the quiet side (30th percentile) of the voiced windows, not the
    # median: a loud interviewer who talks a lot would pull the median up to his own level.
    ref_db, med_f0 = float(np.percentile(db[ok], 30)), float(np.median(f0[ok]))
    seed = ok & (db >= ref_db + LOUD_DB)
    keep = db >= ref_db + LOUD_DB / 2          # a burst reaches as far as it stays this loud
    quiet = ok & ~seed
    out, i, n = [], 0, len(seed)
    gap, near = int(round(0.15 / HOP)), int(round(NEAR / HOP))
    while i < n:
        if not seed[i]:
            i += 1
            continue
        j, last = i, i
        while j < n and j - last <= gap:
            if seed[j]:
                last = j
            j += 1
        lo_i, hi_i = i, last                    # widen over the weaker edges of the burst
        while lo_i > 0 and keep[lo_i - 1] and i - lo_i < gap:
            lo_i -= 1
        while hi_i + 1 < n and keep[hi_i + 1] and hi_i - last < gap:
            hi_i += 1
        sel = np.arange(i, last + 1)
        sel = sel[seed[sel]]
        start, end = lo_i * HOP, hi_i * HOP + WIN
        if end - start >= MIN_BURST:
            f = float(np.median(f0[sel]))
            around = quiet[max(0, lo_i - near):hi_i + near]
            nb = f0[max(0, lo_i - near):hi_i + near][around]
            ref_f0 = float(np.median(nb)) if nb.size >= 10 else med_f0
            octs = math.log2(f / ref_f0)
            out.append({"start": round(start, 2), "end": round(end, 2),
                        "peak_db": round(float(db[sel].max()), 1), "f0": round(f),
                        "median_f0": round(ref_f0),
                        "kind": "other" if abs(octs) >= OCTAVE else "loud"})
        i = max(last, hi_i) + 1
    return out


def overlap(a: float, b: float, spans: list[dict]) -> float:
    """Seconds of [a, b] covered by `spans`."""
    return sum(max(0.0, min(b, s["end"]) - max(a, s["start"])) for s in spans)


def scene_cuts(video: Path, thr: float = 0.1) -> list[float]:
    """0.1 catches slide changes in talks; 0.3 (the usual value) missed them."""
    r = run(["ffmpeg", "-hide_banner", "-i", str(video), "-an",
             "-vf", f"select='gt(scene,{thr})',showinfo", "-f", "null", "-"])
    cuts = []
    for line in r.stderr.splitlines():
        if "showinfo" in line and "pts_time:" in line:
            try:
                cuts.append(round(float(line.split("pts_time:")[1].split()[0]), 2))
            except ValueError:
                pass
    return cuts


def add_cuda_dlls() -> None:
    """On Windows, let ctranslate2 find cuBLAS/cuDNN installed as pip wheels
    (python -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12)."""
    if os.name != "nt":
        return
    import importlib.util
    for pkg in ("nvidia.cublas", "nvidia.cudnn"):
        try:
            spec = importlib.util.find_spec(pkg)
        except ModuleNotFoundError:
            continue
        for base in (spec.submodule_search_locations or []) if spec else []:
            d = os.path.join(base, "bin")
            if os.path.isdir(d):
                os.add_dll_directory(d)
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


def transcribe(audio: np.ndarray, model: str, lang: str | None) -> tuple[list[dict], str]:
    if audio.size == 0:
        return [], "no audio"
    add_cuda_dlls()
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return [], "faster-whisper not installed (python -m pip install faster-whisper)"
    last = ""
    for device, ctype in (("cuda", "float16"), ("cpu", "int8")):
        try:
            m = WhisperModel(model, device=device, compute_type=ctype)
            segs, info = m.transcribe(audio, language=lang, vad_filter=True,
                                      word_timestamps=False, beam_size=5)
            out = [{"start": round(s.start, 2), "end": round(s.end, 2),
                    "text": s.text.strip(), "no_speech": round(s.no_speech_prob, 2)}
                   for s in segs]
            return out, f"{model} on {device} (language: {info.language})"
        except Exception as e:  # CUDA libraries missing etc. -> fall back to CPU
            last = f"{device}: {e}"
            print(f"  {device} failed, trying next: {str(e)[:120]}", flush=True)
    return [], f"transcription failed ({last})"


def build_segments(duration: float, speech: list[dict], cuts: list[float],
                   level: np.ndarray) -> list[dict]:
    """Candidate units: speech segments, plus the gaps between them split at
    scene cuts and at MAX_SEG seconds."""
    spans: list[tuple[float, float, str, str]] = []
    t = 0.0
    for s in speech:
        if s["start"] - t > 0.3:
            spans.append((t, s["start"], "", "gap"))
        spans.append((s["start"], s["end"], s["text"], "speech"))
        t = max(t, s["end"])
    if duration - t > 0.3:
        spans.append((t, duration, "", "gap"))

    pieces = []
    for a, b, text, kind in spans:
        if kind == "speech":
            pieces.append((a, b, text, kind))
            continue
        bounds = [a] + [c for c in cuts if a + 1.0 < c < b - 1.0] + [b]
        for x, y in zip(bounds, bounds[1:]):
            n = max(1, int(math.ceil((y - x) / MAX_SEG)))
            step = (y - x) / n
            for k in range(n):
                pieces.append((x + k * step, x + (k + 1) * step, "", kind))

    segs = []
    for i, (a, b, text, kind) in enumerate(pieces, 1):
        lo, hi = int(a / FRAME), max(int(a / FRAME) + 1, int(math.ceil(b / FRAME)))
        lv = level[lo:hi] if level.size else np.array([-90.0])
        segs.append({
            "id": i, "start": round(a, 2), "end": round(b, 2),
            "dur": round(b - a, 2), "kind": kind, "text": text,
            "db": round(float(np.mean(lv)), 1) if lv.size else -90.0,
            "scene_cut": any(a - 0.25 <= c <= b for c in cuts),
        })
    return segs


def contact_sheets(video: Path, out: Path, duration: float, step: float) -> list[Path]:
    """One thumbnail per `step` seconds, 5 x 4 per sheet, labelled with time."""
    from PIL import Image, ImageDraw, ImageFont
    tmp = Path(tempfile.mkdtemp(prefix="vh_frames_"))   # outside the work dir: sync tools (Dropbox etc.) lock files there
    run(["ffmpeg", "-v", "error", "-i", str(video), "-vf",
         f"fps=1/{step},scale=320:-2", str(tmp / "f%04d.jpg")])
    frames = sorted(tmp.glob("f*.jpg"))
    if not frames:
        return []
    try:
        font = ImageFont.truetype("arial.ttf", 18)
    except OSError:
        font = ImageFont.load_default()
    cols, rows = 5, 4
    with Image.open(frames[0]) as im:
        w, h = im.size
    sheets = []
    for si in range(0, len(frames), cols * rows):
        sheet = Image.new("RGB", (cols * w, rows * (h + 24)), "white")
        d = ImageDraw.Draw(sheet)
        for k, f in enumerate(frames[si:si + cols * rows]):
            x, y = (k % cols) * w, (k // cols) * (h + 24)
            with Image.open(f) as im:
                sheet.paste(im, (x, y + 24))
            d.text((x + 4, y + 2), fmt((si + k) * step + step / 2), fill="black", font=font)
        p = out / f"sheet_{si // (cols * rows) + 1:02d}.jpg"
        sheet.save(p, quality=85)
        sheets.append(p)
    shutil.rmtree(tmp, ignore_errors=True)
    return sheets


def cmd_analyze(a: argparse.Namespace) -> None:
    need("ffmpeg"); need("ffprobe")
    video, out = Path(a.video), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    info = probe(video)
    dur = info["duration"]
    print(f"probe: {fmt(dur)} {info['width']}x{info['height']} {info['fps']} fps "
          f"audio={info['has_audio']}", flush=True)

    audio = load_audio(video) if info["has_audio"] else np.zeros(0, np.float32)
    level = loudness(audio, dur) if audio.size else np.zeros(0)
    sil = silences(audio, level)
    cuts = scene_cuts(video, a.scene) if info["has_video"] else []
    print(f"silences: {len(sil)}  scene cuts: {len(cuts)}", flush=True)

    cache = out / "transcript.json"
    if a.no_transcribe:
        speech, note = [], "skipped (--no-transcribe)"
    elif cache.exists() and not a.retranscribe:
        c = json.loads(cache.read_text(encoding="utf-8"))
        speech, note = c["speech"], c["note"] + " (cached; --retranscribe to redo)"
    else:
        speech, note = transcribe(audio, a.model, a.lang)
        if speech:
            cache.write_text(json.dumps({"note": note, "speech": speech},
                                        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"transcribe: {note}, {len(speech)} segments", flush=True)

    segs = build_segments(dur, speech, cuts, level)
    intruders = find_intruders(audio) if audio.size else []
    others = [x for x in intruders if x["kind"] == "other"]
    for s in segs:
        s["other_s"] = round(overlap(s["start"], s["end"], others), 2)
    print(f"other voices: {len(others)} (loud bursts of another pitch)", flush=True)
    step = a.sheet_step or max(1.0, round(dur / 60, 1))
    sheets = contact_sheets(video, out, dur, step) if info["has_video"] else []

    data = {"video": str(video.resolve()), "info": info, "transcriber": note,
            "silences": sil, "scene_cuts": cuts, "segments": segs, "intruders": intruders,
            "sheet_step": step, "sheets": [p.name for p in sheets]}
    (out / "segments.json").write_text(json.dumps(data, ensure_ascii=False, indent=1),
                                       encoding="utf-8")

    speech_dur = sum(s["dur"] for s in segs if s["kind"] == "speech")
    lines = [f"# {video.name}", "",
             f"- length {fmt(dur)} ({dur:.1f} s), {info['width']}x{info['height']}, audio={info['has_audio']}",
             f"- speech {speech_dur:.1f} s in {sum(s['kind'] == 'speech' for s in segs)} segments; transcriber: {note}",
             f"- scene cuts at: {', '.join(fmt(c) for c in cuts) or 'none'}",
             f"- contact sheets: {', '.join(p.name for p in sheets) or 'none'} (one frame per {step} s, label = time)",
             f"- other voices (louder than the main speech, different pitch; `oth` column = seconds in the "
             f"segment; render avoids/mutes them): "
             + (", ".join(f"{fmt(x['start'])}-{fmt(x['end'])} ({x['peak_db']:.0f} dB, {x['f0']} Hz vs {x['median_f0']} Hz)"
                          for x in others[:30]) + (f" ... (+{len(others) - 30} more in segments.json)"
                                                   if len(others) > 30 else "") if others else "none"),
             "", "| id | start | end | dur | kind | dB | cut | oth | text |",
             "|---:|---:|---:|---:|---|---:|:-:|---:|---|"]
    for s in segs:
        lines.append(f"| {s['id']} | {fmt(s['start'])} | {fmt(s['end'])} | {s['dur']:.1f} | "
                     f"{s['kind']} | {s['db']:.0f} | {'*' if s['scene_cut'] else ''} | "
                     f"{s['other_s']:.1f} | {s['text'].replace('|', '/')} |"
                     if s["other_s"] else
                     f"| {s['id']} | {fmt(s['start'])} | {fmt(s['end'])} | {s['dur']:.1f} | "
                     f"{s['kind']} | {s['db']:.0f} | {'*' if s['scene_cut'] else ''} |  | "
                     f"{s['text'].replace('|', '/')} |")
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {out / 'summary.md'}, {out / 'segments.json'}, {len(sheets)} sheets")


# ---------------------------------------------------------------- render

def snap(t: float, sil: list[list[float]], is_start: bool) -> float:
    """Move a cut point into a nearby silence, so words are not clipped.
    Keeps 0.25 s of the silence next to the kept side."""
    for a, b in sil:
        if is_start and a <= t <= b + 0.6:      # silence covers t or ends just before it
            return max(a, b - 0.25)
        if not is_start and a - 0.6 <= t <= b:  # silence covers t or starts just after it
            return min(b, a + 0.25)
    return max(0.0, t - PAD) if is_start else t + PAD


def resolve(selection: dict, segs: dict[int, dict], dur: float,
            sil: list[list[float]]) -> list[tuple[float, float]]:
    spans = []
    for item in selection["keep"]:
        if isinstance(item, int):
            s = segs[item]; spans.append((s["start"], s["end"]))
        elif "id" in item:
            s = segs[item["id"]]
            spans.append((item.get("start", s["start"]), item.get("end", s["end"])))
        else:
            spans.append((float(item["start"]), float(item["end"])))
    spans.sort()
    merged: list[list[float]] = []
    for a, b in spans:
        a, b = snap(a, sil, True), min(dur, snap(b, sil, False))
        if merged and a <= merged[-1][1] + 0.3:     # join touching pieces
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(round(a, 3), round(b, 3)) for a, b in merged if b - a > 0.2]


AVOID_PAD = (0.03, 0.05)   # margin kept before / after another voice when cutting around it
EDGE = 0.4                 # another voice this close to a piece's start/end is cut off, not muted


def avoid_intruders(spans: list[tuple[float, float]], intruders: list[dict],
                    kinds: tuple[str, ...] = ("other",), mute_inside: bool = False
                    ) -> tuple[list[tuple[float, float]], list[tuple[float, float]], list[str]]:
    """Keep other voices out of the kept pieces.  One at the start/end of a piece
    (within EDGE s) is cut off by moving that edge.  One in the middle is muted only when
    mute_inside is set (a false alarm there would silence the speaker); otherwise it is
    just reported.  Returns (spans, mutes, log lines)."""
    out, mutes, log = [], [], []
    for s, e in spans:
        for x in sorted(intruders, key=lambda x: x["start"]):
            if x["kind"] not in kinds:
                continue
            a, b = x["start"] - AVOID_PAD[0], x["end"] + AVOID_PAD[1]
            if b <= s or a >= e:
                continue
            if a <= s + EDGE:
                log.append(f"start {fmt(s)} -> {fmt(max(s, b))} (other voice {fmt(x['start'])}-{fmt(x['end'])})")
                s = max(s, b)
            elif b >= e - EDGE:
                log.append(f"end {fmt(e)} -> {fmt(min(e, a))} (other voice {fmt(x['start'])}-{fmt(x['end'])})")
                e = min(e, a)
            elif mute_inside:
                log.append(f"mute {fmt(a)}-{fmt(b)} (other voice inside a piece)")
                mutes.append((a, b))
            else:
                log.append(f"NOT muted {fmt(x['start'])}-{fmt(x['end'])} ({x['peak_db']:.0f} dB, {x['f0']} Hz vs "
                           f"{x['median_f0']} Hz): inside a piece; if it is another person, add it to \"mute\"")
        if e - s > 0.2:
            out.append((round(s, 3), round(e, 3)))
    return out, mutes, log


def mute_gain(a: float, b: float) -> str:
    """Gain expression: 0 between a and b (piece time), ramping back over MUTE_RAMP on each side."""
    return f"clip(max({a:.3f}-t,t-{b:.3f})/{MUTE_RAMP},0,1)"


def audio_filter(d: float, mutes: list[tuple[float, float]], denoise: str | None) -> str:
    parts = []
    if denoise:
        parts.append(DENOISE[denoise])
    if mutes:   # aeval works per sample (the volume filter only per 1024-sample frame, which leaks)
        g = "*".join(mute_gain(a, b) for a, b in mutes)
        parts.append(f"aformat=channel_layouts=stereo,aeval='val(0)*{g}|val(1)*{g}':c=same")
    f = min(FADE, d / 4)
    parts += [f"afade=t=in:d={f:.3f}", f"afade=t=out:st={d - f:.3f}:d={f:.3f}"]
    return ",".join(parts)


def cmd_render(a: argparse.Namespace) -> None:
    need("ffmpeg"); need("ffprobe")
    out = Path(a.out)
    data = json.loads((out / "segments.json").read_text(encoding="utf-8"))
    video = Path(a.video or data["video"])
    info = data["info"]
    sel_path = Path(a.selection) if a.selection else out / "selection.json"
    sel = json.loads(sel_path.read_text(encoding="utf-8"))
    spans = resolve(sel, {s["id"]: s for s in data["segments"]}, info["duration"],
                    data.get("silences", []))
    mutes_abs = [(float(x[0]), float(x[1])) for x in sel.get("mute", [])]
    mode = sel.get("intruders", "auto")                  # auto | mute | all | off
    if mode not in ("auto", "mute", "all", "off"):
        sys.exit('error: "intruders" must be auto, mute, all or off')
    if mode != "off" and info["has_audio"]:
        kinds = ("other", "loud") if mode == "all" else ("other",)
        spans, auto_mutes, log = avoid_intruders(spans, data.get("intruders", []), kinds,
                                                 mute_inside=mode in ("mute", "all"))
        mutes_abs += auto_mutes
        for line in log:
            print(f"  avoid: {line}")
    denoise = a.denoise or sel.get("denoise")
    if denoise and denoise not in DENOISE:
        sys.exit(f"error: --denoise must be one of {', '.join(DENOISE)}")
    normalize = a.normalize or bool(sel.get("normalize"))
    total = sum(b - a for a, b in spans)
    target = a.target or sel.get("target")
    print(f"{len(spans)} pieces, total {total:.1f} s" +
          (f" (target {target} s, diff {total - target:+.1f} s)" if target else ""))
    if target and abs(total - target) > max(2.0, 0.05 * target):
        print("warning: total is off the target by more than 5% (or 2 s)")

    parts = Path(tempfile.mkdtemp(prefix="vh_parts_"))   # outside the work dir (see above)
    listing = []
    for i, (s, e) in enumerate(spans, 1):
        d = e - s
        p = parts / f"p{i:03d}.mp4"
        cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{s:.3f}", "-t", f"{d:.3f}",
               "-i", str(video)]
        if info["has_video"]:
            cmd += ["-c:v", "libx264", "-preset", "fast", "-crf", str(a.crf),
                    "-pix_fmt", "yuv420p", "-r", str(info["fps"])]
        else:
            cmd += ["-vn"]
        if info["has_audio"]:
            local = [(max(x, s) - s, min(y, e) - s) for x, y in mutes_abs if x < e and y > s]
            cmd += ["-af", audio_filter(d, local, denoise),
                    "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]
        else:
            cmd += ["-an"]
        cmd += [str(p)]
        r = run(cmd)
        if r.returncode != 0:
            sys.exit(f"error: cutting piece {i} failed: {r.stderr.strip()}")
        listing.append(f"file '{p.resolve().as_posix()}'")
        print(f"  piece {i}: {fmt(s)}-{fmt(e)} ({d:.1f} s)", flush=True)
    (parts / "list.txt").write_text("\n".join(listing) + "\n", encoding="utf-8")

    dst = out / (a.name or f"{video.stem}_{int(round(target or total))}s.mp4")
    r = run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0",
             "-i", str(parts / "list.txt"), "-c", "copy", "-movflags", "+faststart", str(dst)])
    if r.returncode != 0:
        sys.exit(f"error: joining failed: {r.stderr.strip()}")
    shutil.rmtree(parts, ignore_errors=True)
    if normalize and info["has_audio"]:
        tmp = dst.with_name(dst.stem + "_norm" + dst.suffix)
        r = run(["ffmpeg", "-v", "error", "-y", "-i", str(dst), "-c:v", "copy",
                 "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k",
                 "-ar", "48000", "-movflags", "+faststart", str(tmp)])
        if r.returncode != 0:
            sys.exit(f"error: normalizing failed: {r.stderr.strip()}")
        tmp.replace(dst)
    got = probe(dst)["duration"]
    print(f"wrote {dst} ({got:.1f} s)")


def cmd_check(a: argparse.Namespace) -> None:
    """Transcribe the finished video so cut words or broken sentences show up."""
    need("ffmpeg"); need("ffprobe")
    video = Path(a.video)
    info = probe(video)
    print(f"{video.name}: {info['duration']:.1f} s")
    speech, note = transcribe(load_audio(video), a.model, a.lang)
    print(f"transcribe: {note}")
    for s in speech:
        print(f"  {fmt(s['start'])}-{fmt(s['end'])}  {s['text']}")


# ---------------------------------------------------------------- main

def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    q = sub.add_parser("analyze", help="transcribe and segment the video")
    q.add_argument("video")
    q.add_argument("--out", required=True, help="working directory for outputs")
    q.add_argument("--model", default="medium", help="faster-whisper model (default: medium)")
    q.add_argument("--lang", default="ja", help="speech language; 'auto' to detect (default: ja)")
    q.add_argument("--no-transcribe", action="store_true", help="skip speech recognition")
    q.add_argument("--retranscribe", action="store_true", help="ignore <out>/transcript.json")
    q.add_argument("--scene", type=float, default=0.1,
                   help="scene-change threshold 0-1; lower finds more cuts (default: 0.1)")
    q.add_argument("--sheet-step", type=float, default=0, help="seconds per thumbnail (default: length/60)")
    q.set_defaults(func=cmd_analyze)

    r = sub.add_parser("render", help="cut and join the selected segments")
    r.add_argument("video", nargs="?", help="source video (default: the one analyzed)")
    r.add_argument("--out", required=True, help="the same directory given to analyze")
    r.add_argument("--selection", help="selection JSON (default: <out>/selection.json)")
    r.add_argument("--target", type=float, help="target length in seconds, for the check")
    r.add_argument("--name", help="output file name (default: <stem>_<target>s.mp4)")
    r.add_argument("--crf", type=int, default=20, help="x264 quality (default: 20)")
    r.add_argument("--denoise", choices=list(DENOISE),
                   help="remove steady background noise (afftdn); also settable as \"denoise\" in selection.json")
    r.add_argument("--normalize", action="store_true",
                   help="even out the volume of the whole result (loudnorm, -16 LUFS); or \"normalize\": true")
    r.set_defaults(func=cmd_render)

    c = sub.add_parser("check", help="transcribe the finished video to check the cuts")
    c.add_argument("video")
    c.add_argument("--model", default="medium")
    c.add_argument("--lang", default="ja")
    c.set_defaults(func=cmd_check)

    a = p.parse_args()
    if getattr(a, "lang", None) == "auto":
        a.lang = None
    a.func(a)


if __name__ == "__main__":
    main()

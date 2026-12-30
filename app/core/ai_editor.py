from __future__ import annotations

import array
import math
import os
import re
import subprocess
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal

from . import ffmpeg as fx

# Common Chinese & English filler words / verbal tics
FILLER_WORDS = {
    "嗯", "呃", "啊", "哦", "噢", "喔", "哎", "唉", "欸", "诶",
    "那個", "那个", "就是", "就是說", "就是说", "然後呢", "然后呢",
    "怎麼說", "怎么说", "對對對", "对对对",
    "um", "uh", "er", "ah", "hmm", "hm", "umm", "uhh",
}


@dataclass
class EditSegment:
    start: float
    end: float
    kind: str          # "cut" | "split" | "keep"
    reason: str = ""
    score: float = 1.0
    selected: bool = True

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


@dataclass
class AIAnalysisResult:
    mode: str
    total_duration: float
    cut_segments: list[EditSegment] = field(default_factory=list)
    split_points: list[EditSegment] = field(default_factory=list)
    keep_segments: list[EditSegment] = field(default_factory=list)
    summary: str = ""


def _read_wav_rms_frames(wav_path: str, frame_sec: float = 0.02) -> tuple[list[float], float]:
    """Read a 16-bit mono PCM WAV file and return (list of RMS dB per frame, total_sec)."""
    with wave.open(wav_path, "rb") as wf:
        sr = wf.getframerate() or 16000
        n_channels = wf.getnchannels() or 1
        sampwidth = wf.getsampwidth()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    if sampwidth != 2 or not raw:
        return [], 0.0

    samples = array.array("h")
    samples.frombytes(raw)
    if n_channels > 1:
        samples = samples[::n_channels]

    total_samples = len(samples)
    total_sec = total_samples / float(sr)
    hop = max(1, int(round(sr * frame_sec)))
    db_frames: list[float] = []

    for i in range(0, total_samples, hop):
        chunk = samples[i : i + hop]
        if not chunk:
            break
        sq_sum = 0.0
        for s in chunk:
            sq_sum += s * s
        rms = math.sqrt(sq_sum / len(chunk)) / 32768.0
        db = 20.0 * math.log10(max(rms, 1e-6))
        db_frames.append(db)

    return db_frames, total_sec


def detect_silence_cuts(
    wav_path: str,
    total_dur: float,
    threshold_db: float = -35.0,
    min_silence: float = 0.6,
    padding: float = 0.15,
    frame_sec: float = 0.02,
) -> list[EditSegment]:
    """Detect silent / dead-air intervals in `wav_path` and return cuttable EditSegments."""
    db_frames, wav_dur = _read_wav_rms_frames(wav_path, frame_sec=frame_sec)
    if not db_frames:
        return []
    dur_limit = total_dur if total_dur > 0 else wav_dur

    segments: list[EditSegment] = []
    sil_start_idx: int | None = None

    for idx, db in enumerate(db_frames):
        is_silent = db < threshold_db
        if is_silent and sil_start_idx is None:
            sil_start_idx = idx
        elif not is_silent and sil_start_idx is not None:
            raw_s = sil_start_idx * frame_sec
            raw_e = idx * frame_sec
            if (raw_e - raw_s) >= min_silence:
                # Keep small speech padding at edges (unless at very start of timeline)
                pad_l = 0.0 if sil_start_idx == 0 else padding
                pad_r = padding
                cs = max(0.0, raw_s + pad_l)
                ce = min(dur_limit, raw_e - pad_r)
                if ce - cs >= 0.15:
                    segments.append(
                        EditSegment(
                            start=round(cs, 3),
                            end=round(ce, 3),
                            kind="cut",
                            reason="Silence / Pause",
                        )
                    )
            sil_start_idx = None

    # Trailing silence at end of video
    if sil_start_idx is not None:
        raw_s = sil_start_idx * frame_sec
        raw_e = min(dur_limit, len(db_frames) * frame_sec)
        if (raw_e - raw_s) >= min_silence:
            cs = max(0.0, raw_s + padding)
            ce = min(dur_limit, raw_e)
            if ce - cs >= 0.15:
                segments.append(
                    EditSegment(
                        start=round(cs, 3),
                        end=round(ce, 3),
                        kind="cut",
                        reason="Trailing Silence",
                    )
                )

    return segments


def detect_scene_changes(
    project,
    threshold: float = 0.30,
    min_gap: float = 1.0,
) -> list[EditSegment]:
    """Detect visual scene/camera cuts across active video tracks using FFmpeg."""
    media_by_id = {m.id: m for m in project.media}
    points: list[tuple[float, float]] = []  # (timeline_sec, scene_score)

    for tr in project.video_tracks:
        if not tr.enabled:
            continue
        for c in tr.sorted_clips():
            m = media_by_id.get(c.media_id)
            if m is None or not m.has_video or getattr(m, "is_image", False):
                continue
            speed = max(0.1, float(getattr(c, "speed", 1.0)))
            src_dur = c.duration * speed
            if src_dur < 0.5:
                continue
            args = [
                fx.FFMPEG, "-v", "info",
                "-ss", f"{c.trim_in:.4f}",
                "-t", f"{src_dur:.4f}",
                "-i", m.path,
                "-vf", f"select='gt(scene,{threshold:.2f})',showinfo",
                "-an", "-f", "null", "-",
            ]
            try:
                proc = subprocess.run(args, capture_output=True, text=True, timeout=90)
                stderr = proc.stderr or ""
            except Exception:
                continue
            for line in stderr.splitlines():
                if "pts_time:" not in line:
                    continue
                m_pts = re.search(r"pts_time:\s*([\d.]+)", line)
                if not m_pts:
                    continue
                rel_src = float(m_pts.group(1))
                tl_t = c.position + rel_src / speed
                if c.position + 0.3 < tl_t < c.end - 0.3:
                    points.append((round(tl_t, 3), threshold))

    points.sort(key=lambda x: x[0])
    out: list[EditSegment] = []
    for t, sc in points:
        if out and (t - out[-1].start) < min_gap:
            continue
        out.append(
            EditSegment(
                start=t,
                end=t,
                kind="split",
                reason="Scene Cut",
                score=sc,
            )
        )
    return out


def detect_highlight_cuts(
    project,
    wav_path: str | None,
    total_dur: float,
    target_duration: float = 30.0,
    clip_len: float = 4.0,
) -> tuple[list[EditSegment], list[EditSegment]]:
    """Score timeline windows by audio energy + visual scene changes, select top highlights,
    and return (cut_segments, keep_segments)."""
    if total_dur <= 0.5:
        return [], []

    win_sec = 0.5
    n_bins = max(1, int(math.ceil(total_dur / win_sec)))
    scores = [0.0] * n_bins

    # 1. Audio energy + excitement dynamics
    if wav_path and os.path.exists(wav_path):
        db_frames, _ = _read_wav_rms_frames(wav_path, frame_sec=0.05)
        frames_per_bin = max(1, int(round(win_sec / 0.05)))
        for b in range(n_bins):
            chunk = db_frames[b * frames_per_bin : (b + 1) * frames_per_bin]
            if not chunk:
                continue
            avg_db = sum(chunk) / len(chunk)
            peak_db = max(chunk)
            # Normalize -60dB..0dB -> 0..1
            avg_norm = max(0.0, min(1.0, (avg_db + 60.0) / 60.0))
            peak_norm = max(0.0, min(1.0, (peak_db + 60.0) / 60.0))
            variance = max(0.0, peak_norm - avg_norm)
            scores[b] += avg_norm * 0.55 + peak_norm * 0.30 + variance * 0.35

    # 2. Visual scene-change bonus
    scene_pts = detect_scene_changes(project, threshold=0.28, min_gap=0.8)
    for sp in scene_pts:
        b = min(n_bins - 1, max(0, int(sp.start / win_sec)))
        scores[b] += 0.35
        if b + 1 < n_bins:
            scores[b + 1] += 0.20

    # Slight preference for non-zero base so silent-only videos still pick distributed clips
    for b in range(n_bins):
        if scores[b] <= 1e-6:
            scores[b] = 0.05

    target_dur = max(2.0, min(target_duration, total_dur * 0.95))
    seg_bins = max(2, int(round(clip_len / win_sec)))
    if seg_bins >= n_bins:
        return [], [EditSegment(0.0, total_dur, kind="keep", reason="Highlight", score=1.0)]

    # Sliding window average score
    cand_windows: list[tuple[float, int, int]] = []
    for start_b in range(0, n_bins - seg_bins + 1):
        end_b = start_b + seg_bins
        sc = sum(scores[start_b:end_b]) / seg_bins
        cand_windows.append((sc, start_b, end_b))
    cand_windows.sort(key=lambda x: x[0], reverse=True)

    chosen: list[tuple[int, int, float]] = []
    used = [False] * n_bins
    accum_dur = 0.0

    for sc, sb, eb in cand_windows:
        if accum_dur >= target_dur:
            break
        if any(used[i] for i in range(sb, eb)):
            continue
        for i in range(sb, eb):
            used[i] = True
        chosen.append((sb, eb, sc))
        accum_dur += (eb - sb) * win_sec

    chosen.sort(key=lambda x: x[0])

    # Merge adjacent chosen windows into keep_segments
    keep_segments: list[EditSegment] = []
    for sb, eb, sc in chosen:
        t0 = round(sb * win_sec, 3)
        t1 = round(min(total_dur, eb * win_sec), 3)
        if keep_segments and t0 <= keep_segments[-1].end + 0.15:
            keep_segments[-1].end = max(keep_segments[-1].end, t1)
            keep_segments[-1].score = max(keep_segments[-1].score, sc)
        else:
            keep_segments.append(
                EditSegment(start=t0, end=t1, kind="keep", reason="AI Highlight", score=round(sc, 2))
            )

    # Complement of keep_segments -> cut_segments
    cut_segments: list[EditSegment] = []
    cursor = 0.0
    for ks in keep_segments:
        if ks.start - cursor >= 0.2:
            cut_segments.append(
                EditSegment(
                    start=round(cursor, 3),
                    end=round(ks.start, 3),
                    kind="cut",
                    reason="Non-Highlight",
                )
            )
        cursor = max(cursor, ks.end)
    if total_dur - cursor >= 0.2:
        cut_segments.append(
            EditSegment(
                start=round(cursor, 3),
                end=round(total_dur, 3),
                kind="cut",
                reason="Non-Highlight",
            )
        )

    return cut_segments, keep_segments


def detect_speech_filler_cuts(
    wav_path: str,
    total_dur: float,
    model_name: str = "base",
    language: str = "zh_TW",
    min_pause: float = 0.8,
    padding: float = 0.12,
    progress_cb=None,
) -> list[EditSegment]:
    """Use Whisper word-level timestamps to detect filler words and long spoken pauses."""
    from .asr import _load_whisper_module

    if progress_cb:
        progress_cb(30, f"Loading AI Speech Model '{model_name}'...")
    whisper = _load_whisper_module()
    model = whisper.load_model(model_name)

    if progress_cb:
        progress_cb(55, "Analyzing speech for filler words & pauses...")

    transcribe_kwargs: dict = {
        "word_timestamps": True,
        "condition_on_previous_text": False,
    }
    if language in ("zh_TW", "zh_CN", "zh"):
        transcribe_kwargs["language"] = "zh"
        transcribe_kwargs["initial_prompt"] = "以下是繁體中文的口語逐字稿，請保留語氣詞如嗯、呃、那個。"
    elif language and language != "auto":
        transcribe_kwargs["language"] = language

    try:
        result = model.transcribe(wav_path, **transcribe_kwargs)
    except TypeError:
        transcribe_kwargs.pop("word_timestamps", None)
        result = model.transcribe(wav_path, **transcribe_kwargs)

    if progress_cb:
        progress_cb(85, "Building smart cut list...")

    all_words: list[tuple[str, float, float]] = []
    for seg in result.get("segments", []):
        for w in seg.get("words") or []:
            wt = str(w.get("word", "")).strip()
            ws = float(w.get("start", 0.0))
            we = float(w.get("end", ws))
            if wt and we > ws:
                all_words.append((wt, ws, we))

    cuts: list[EditSegment] = []
    prev_end = 0.0
    for wt, ws, we in all_words:
        # 1. Long dead-air pause before this word
        if ws - prev_end >= min_pause:
            cs = max(0.0, prev_end + (0.0 if prev_end == 0.0 else padding))
            ce = min(total_dur, ws - padding)
            if ce - cs >= 0.2:
                cuts.append(
                    EditSegment(
                        start=round(cs, 3),
                        end=round(ce, 3),
                        kind="cut",
                        reason="Speech Pause",
                    )
                )

        # 2. Filler word detection
        norm = re.sub(r"[，,。\.！？!\?、；;\s]+", "", wt).lower()
        if norm in FILLER_WORDS and (we - ws) >= 0.15:
            cuts.append(
                EditSegment(
                    start=round(max(0.0, ws), 3),
                    end=round(min(total_dur, we), 3),
                    kind="cut",
                    reason=f"Filler: {norm}",
                )
            )
        prev_end = max(prev_end, we)

    if total_dur - prev_end >= min_pause:
        cs = max(0.0, prev_end + padding)
        if total_dur - cs >= 0.2:
            cuts.append(
                EditSegment(
                    start=round(cs, 3),
                    end=round(total_dur, 3),
                    kind="cut",
                    reason="Trailing Pause",
                )
            )

    # Merge overlapping or touching cuts
    cuts.sort(key=lambda s: s.start)
    merged: list[EditSegment] = []
    for seg in cuts:
        if merged and seg.start <= merged[-1].end + 0.05:
            merged[-1].end = max(merged[-1].end, seg.end)
            if seg.reason not in merged[-1].reason:
                merged[-1].reason = f"{merged[-1].reason} / {seg.reason}"
        else:
            merged.append(seg)
    return merged


class AIAutoEditWorker(QThread):
    progress_changed = pyqtSignal(int, str)
    finished_result = pyqtSignal(object)   # AIAnalysisResult
    failed_error = pyqtSignal(str)

    def __init__(self, project, mode: str, options: dict, parent=None):
        super().__init__(parent)
        self.project = project
        self.mode = mode
        self.options = dict(options or {})
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        wav_path = ""
        try:
            total_dur = float(self.project.duration() or 0.0)
            if total_dur <= 0.1:
                raise ValueError("Timeline has no clips to analyze.")

            needs_audio = self.mode in ("silence", "highlight", "speech_filler")
            if needs_audio:
                self.progress_changed.emit(15, "Extracting timeline audio for AI analysis...")
                tmp_dir = Path(tempfile.gettempdir()) / "baize_ai_edit"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                wav_path = str(tmp_dir / f"ai_{os.getpid()}_{id(self)}.wav")
                try:
                    fx.extract_audio_for_asr(self.project, wav_path, start=0.0, end=total_dur)
                except Exception:
                    if self.mode == "highlight":
                        wav_path = ""
                    else:
                        raise

            if self._cancelled:
                return

            result = AIAnalysisResult(mode=self.mode, total_duration=total_dur)

            if self.mode == "silence":
                self.progress_changed.emit(55, "Detecting silent pauses & dead air...")
                result.cut_segments = detect_silence_cuts(
                    wav_path,
                    total_dur=total_dur,
                    threshold_db=float(self.options.get("threshold_db", -35.0)),
                    min_silence=float(self.options.get("min_silence", 0.6)),
                    padding=float(self.options.get("padding", 0.15)),
                )
            elif self.mode == "highlight":
                self.progress_changed.emit(45, "Scoring audio energy & visual scenes for highlights...")
                cuts, keeps = detect_highlight_cuts(
                    self.project,
                    wav_path=wav_path or None,
                    total_dur=total_dur,
                    target_duration=float(self.options.get("target_duration", 30.0)),
                    clip_len=float(self.options.get("clip_len", 4.0)),
                )
                result.cut_segments = cuts
                result.keep_segments = keeps
            elif self.mode == "scene_split":
                self.progress_changed.emit(45, "Detecting visual scene changes...")
                result.split_points = detect_scene_changes(
                    self.project,
                    threshold=float(self.options.get("scene_threshold", 0.30)),
                )
            elif self.mode == "speech_filler":
                result.cut_segments = detect_speech_filler_cuts(
                    wav_path,
                    total_dur=total_dur,
                    model_name=str(self.options.get("model_name", "base")),
                    language=str(self.options.get("language", "zh_TW")),
                    min_pause=float(self.options.get("min_pause", 0.8)),
                    padding=float(self.options.get("padding", 0.12)),
                    progress_cb=lambda p, m: self.progress_changed.emit(p, m),
                )
            else:
                raise ValueError(f"Unknown AI edit mode: {self.mode}")

            if self._cancelled:
                return

            self.progress_changed.emit(100, "AI analysis complete!")
            self.finished_result.emit(result)

        except Exception as exc:
            self.failed_error.emit(str(exc))
        finally:
            if wav_path and os.path.exists(wav_path):
                try:
                    os.remove(wav_path)
                except OSError:
                    pass

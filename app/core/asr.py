from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal

import sys
from ..models.media import SubtitleClip
from . import ffmpeg as fx

_OPENCC_CONVERTER = None
_OPENCC_TRIED = False

# Fallback high-frequency Simplified -> Traditional character map when opencc/zhconv is offline/unavailable
_S2T_FALLBACK_TABLE = str.maketrans(
    "万与专业丛东丝丢两严丧个丰临为丽举么义乌乐乔习乡书买乱争于亏云亚产亩亲亵亿仅从仑仓仪们价众优会伞伟传伤伦伪伫体余佣佩佳使侄侦侧侨侣保信修俯俱俩仓个倍倒候借倦值倾假伟偏做停健偶偷偿储催傲傻像儿允元兄充先光克免兑党兰关兴养兼兽内冈册写军农冠冢冬冯冰冲决况冷冻净凄准凉凌减凑凝几凡凤凭凯击凿划刘则刚创初删判别刨利刮到制刷券刹刺刻剂剃削前剑剔剖剥剧剩剪副割劝办功加务劣动助努励劲劳势勃勇勉勋勒勘募勤劝匀包化北汇匮匹区医华协单卖卫印却卷厂厅历厉压厌厕厘厚原厢去县参又双发变叙叠口古另只叫召可台史右叶号司叹吃各合同名后向吓吕吗君吝吞吟否吧含听启吴吸吹吻吼呀呆呈告呐呕员呛呜呢周味呵呼命咀咏咒咖响哑哒哔哗哟哥哦哪哭哲哺哼唁唆唇唉唐唤唬售唯唱唾啃商啊啡啤啥啦啪啬啮啸啼喀喂善喇喊喔喘喜喝喧喻丧吃乔单嗅呛嗑嗓嗔嗜嗡嗣嗤嗷呕啧嘛嘟嘀嘶嘲嘴嘻嘿器噩噪噬噱严囊囚四回因团园困围固国图圆圈圣在场坏块坚坛坝坞坟坠坡坤坦坪垂型垒垢垦垫垮埃埋城域埠培基堂堆堕堡堤堪堰报场堵块塑塔涂塘塞填尘境墓墙增墨墩壁坛压坏垄垒垦垫",
    "萬與專業叢東絲丟兩嚴喪個豐臨為麗舉麼義烏樂喬習鄉書買亂爭於虧雲亞產畝親褻億僅從侖倉儀們價眾優會傘偉傳傷倫偽佇體餘傭佩佳使侄偵側僑侶保信修俯俱倆倉個倍倒候借倦值傾假偉偏做停健偶偷償儲催傲傻像兒允元兄充先光克免兌黨蘭關興養兼獸內岡冊寫軍農冠冢冬馮冰沖決況冷凍淨淒準涼凌減湊凝幾凡鳳憑凱擊鑿劃劉則剛創初刪判別刨利刮到制刷券剎刺刻劑剃削前劍剔剖剝劇剩剪副割勸辦功加務劣動助努勵勁勞勢勃勇勉勳勒勘募勤勸勻包化北匯匱匹區醫華協單賣衛印卻卷廠廳歷厲壓厭廁厘厚原廂去縣參又雙發變敘疊口古另只叫召可台史右葉號司嘆吃各合同名後向嚇呂嗎君吝吞吟否吧含聽啟吳吸吹吻吼呀呆呈告吶嘔員嗆嗚呢周味呵呼命咀詠咒咖響啞噠嗶嘩喲哥哦哪哭哲哺哼唁唆唇唉唐喚唬售唯唱唾啃商啊啡啤啥啦啪嗇嚙嘯啼喀餵善喇喊喔喘喜喝喧喻喪吃喬單嗅嗆嗑嗓嗔嗜嗡嗣嗤嗷嘔嘖嘛嘟嘀嘶嘲嘴嘻嘿器噩噪噬噱嚴囊囚四回因團園困圍固國圖圓圈聖在場壞塊堅壇壩塢墳墜坡坤坦坪垂型壘垢墾墊垮埃埋城域埠培基堂堆墮堡堤堪堰報場堵塊塑塔塗塘塞填塵境墓牆增墨墩壁壇壓壞壟壘墾墊"
)


def _get_opencc_converter():
    global _OPENCC_CONVERTER, _OPENCC_TRIED
    if _OPENCC_TRIED:
        return _OPENCC_CONVERTER
    _OPENCC_TRIED = True
    for mod_name in ("opencc",):
        try:
            opencc = __import__(mod_name)
            for cfg in ("s2twp", "s2tw", "s2t"):
                try:
                    _OPENCC_CONVERTER = opencc.OpenCC(cfg)
                    return _OPENCC_CONVERTER
                except Exception:
                    continue
        except ImportError:
            pass
    try:
        import subprocess
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "--break-system-packages", "-q", "opencc-python-reimplemented"],
            timeout=60,
        )
        import opencc
        for cfg in ("s2twp", "s2tw", "s2t"):
            try:
                _OPENCC_CONVERTER = opencc.OpenCC(cfg)
                return _OPENCC_CONVERTER
            except Exception:
                continue
    except Exception:
        pass
    return None


def to_traditional_chinese(text: str) -> str:
    """Convert Simplified Chinese text to Traditional Chinese (Taiwan standard)."""
    if not text:
        return text
    conv = _get_opencc_converter()
    if conv is not None:
        try:
            return conv.convert(text)
        except Exception:
            pass
    try:
        import zhconv
        return zhconv.convert(text, "zh-tw")
    except Exception:
        pass
    return text.translate(_S2T_FALLBACK_TABLE)


_STRONG_PUNCT = set("。！？!?；;")
_SOFT_PUNCT = set("，,、：:")


def _visual_len(text: str) -> float:
    """Approximate visual width in CJK character units (CJK=1.0, ASCII=0.5)."""
    total = 0.0
    for ch in text:
        if ch.isspace():
            total += 0.25
        elif ord(ch) > 127:
            total += 1.0
        else:
            total += 0.5
    return total


def _clean_sub_text(text: str, should_convert_tw: bool) -> str:
    t = re.sub(r"\s+", " ", text).strip()
    t = t.strip("，,、。；; ")
    if should_convert_tw and t:
        t = to_traditional_chinese(t)
    return t


def _split_text_fallback(text: str, max_units: float = 15.0) -> list[str]:
    """Split a long subtitle string into short natural phrases by punctuation and max width."""
    raw = re.sub(r"\s+", " ", text).strip()
    if not raw:
        return []

    parts = re.split(r"([。！？!?；;，,、\n]+)", raw)
    clauses: list[str] = []
    cur = ""
    for p in parts:
        if not p:
            continue
        if all(ch in _STRONG_PUNCT or ch in _SOFT_PUNCT or ch == "\n" for ch in p):
            cur += p
            if cur.strip():
                clauses.append(cur.strip())
            cur = ""
        else:
            cur += p
    if cur.strip():
        clauses.append(cur.strip())

    out: list[str] = []
    for clause in clauses:
        if _visual_len(clause) <= max_units:
            out.append(clause)
        else:
            # Break long unpunctuated clause into balanced chunks
            buf = ""
            for ch in clause:
                buf += ch
                if _visual_len(buf) >= max_units:
                    out.append(buf.strip())
                    buf = ""
            if buf.strip():
                if out and _visual_len(buf) < 4.0:
                    out[-1] = out[-1] + buf.strip()
                else:
                    out.append(buf.strip())
    return [c for c in out if c.strip()]


def _segment_to_subtitle_clips(
    seg: dict,
    offset: float,
    should_convert_tw: bool,
    max_units: float = 15.0,
) -> list[SubtitleClip]:
    """Convert a Whisper segment into one or more short, accurately timed SubtitleClips."""
    seg_start = float(seg.get("start", 0.0)) + offset
    seg_end = float(seg.get("end", 0.0)) + offset
    words = seg.get("words") or []
    clips: list[SubtitleClip] = []

    if words:
        buf_text = ""
        buf_start: float | None = None
        buf_end: float = seg_start

        def _flush():
            nonlocal buf_text, buf_start, buf_end
            if buf_start is not None:
                cleaned = _clean_sub_text(buf_text, should_convert_tw)
                if cleaned:
                    dur = max(0.3, buf_end - buf_start)
                    clips.append(
                        SubtitleClip(text=cleaned, position=buf_start, duration=dur)
                    )
            buf_text = ""
            buf_start = None

        for w in words:
            w_str = str(w.get("word", ""))
            if not w_str.strip():
                continue
            w_s = float(w.get("start", buf_end - offset)) + offset
            w_e = float(w.get("end", w_s - offset + 0.2)) + offset
            if w_e < w_s:
                w_e = w_s + 0.15

            # Flush on noticeable speech pause
            if buf_start is not None and (w_s - buf_end) >= 0.45:
                _flush()

            if buf_start is None:
                buf_start = w_s
            buf_text += w_str
            buf_end = max(buf_end, w_e)

            stripped = buf_text.rstrip()
            last_ch = stripped[-1] if stripped else ""
            vlen = _visual_len(stripped)

            if last_ch in _STRONG_PUNCT:
                _flush()
            elif last_ch in _SOFT_PUNCT and vlen >= 5.0:
                _flush()
            elif vlen >= max_units:
                _flush()

        _flush()
        if clips:
            return clips

    # Fallback when word_timestamps are unavailable: split by punctuation & distribute time
    raw_text = str(seg.get("text", "")).strip()
    if not raw_text or seg_end <= seg_start:
        return []
    pieces = _split_text_fallback(raw_text, max_units=max_units)
    if not pieces:
        return []

    total_len = sum(max(_visual_len(p), 1.0) for p in pieces)
    total_dur = max(0.3, seg_end - seg_start)
    cursor = seg_start
    for idx, piece in enumerate(pieces):
        frac = max(_visual_len(piece), 1.0) / total_len
        p_dur = (seg_end - cursor) if idx == len(pieces) - 1 else max(0.25, total_dur * frac)
        cleaned = _clean_sub_text(piece, should_convert_tw)
        if cleaned:
            clips.append(
                SubtitleClip(text=cleaned, position=cursor, duration=max(0.25, p_dur))
            )
        cursor += p_dur
    return clips


def _load_whisper_module():
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    os.environ.setdefault("NUMBA_THREADING_LAYER", "workqueue")
    try:
        import whisper
        return whisper
    except ImportError:
        pass

    extra_paths = [
        "/Users/james/anaconda3/lib/python3.13/site-packages",
        "/Users/james/anaconda3/lib/python3.12/site-packages",
        "/Users/james/anaconda3/lib/python3.11/site-packages",
        "/opt/homebrew/lib/python3.14/site-packages",
        "/opt/homebrew/lib/python3.13/site-packages",
        "/opt/homebrew/lib/python3.12/site-packages",
    ]
    for p in extra_paths:
        if os.path.exists(p) and p not in sys.path:
            sys.path.insert(0, p)
            try:
                import whisper
                return whisper
            except ImportError:
                pass

    import subprocess
    cmd = [sys.executable, "-m", "pip", "install", "--break-system-packages", "openai-whisper", "SpeechRecognition"]
    subprocess.check_call(cmd)
    import whisper
    return whisper


class AutoSubtitleThread(QThread):
    progress_changed = pyqtSignal(int, str)  # (percent 0-100, message)
    finished_success = pyqtSignal(list)       # list of SubtitleClip
    failed_error = pyqtSignal(str)           # error message

    def __init__(
        self,
        project,
        model_name: str = "base",
        language: str = "zh_TW",
        start_time: float = 0.0,
        end_time: float | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.project = project
        self.model_name = model_name
        self.raw_language = language or "zh_TW"
        if self.raw_language in ("zh_TW", "zh_CN", "zh"):
            self.language = "zh"
        elif self.raw_language == "auto":
            self.language = None
        else:
            self.language = self.raw_language
        self.want_traditional = self.raw_language in ("zh_TW", "zh", "auto")
        self.start_time = start_time
        self.end_time = end_time
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        wav_path = ""
        try:
            self.progress_changed.emit(10, "Extracting audio from timeline...")
            tmp_dir = Path(tempfile.gettempdir()) / "baize_asr"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            wav_path = str(tmp_dir / f"asr_{os.getpid()}_{id(self)}.wav")

            fx.extract_audio_for_asr(
                self.project, wav_path, start=self.start_time, end=self.end_time
            )

            if self._cancelled:
                return

            self.progress_changed.emit(30, f"Loading AI Speech Model '{self.model_name}'...")
            whisper = _load_whisper_module()

            model = whisper.load_model(self.model_name)

            if self._cancelled:
                return

            self.progress_changed.emit(60, "Transcribing speech into text...")
            transcribe_kwargs = {
                "word_timestamps": True,
                "condition_on_previous_text": False,
            }
            if self.language:
                transcribe_kwargs["language"] = self.language
            if self.want_traditional:
                transcribe_kwargs["initial_prompt"] = "以下是繁體中文的句子，請使用臺灣繁體中文並加上標點符號。"

            try:
                result = model.transcribe(wav_path, **transcribe_kwargs)
            except TypeError:
                transcribe_kwargs.pop("word_timestamps", None)
                result = model.transcribe(wav_path, **transcribe_kwargs)

            if self._cancelled:
                return

            detected_lang = str(result.get("language") or "").lower()
            should_convert_tw = self.raw_language in ("zh_TW", "zh") or (
                self.raw_language == "auto" and detected_lang.startswith("zh")
            )

            self.progress_changed.emit(90, "Processing subtitle timing...")
            segments = result.get("segments", [])
            clips: list[SubtitleClip] = []

            for seg in segments:
                clips.extend(
                    _segment_to_subtitle_clips(
                        seg,
                        offset=self.start_time,
                        should_convert_tw=should_convert_tw,
                        max_units=15.0,
                    )
                )

            # Ensure strictly sequential, non-overlapping timeline placement
            clips.sort(key=lambda c: c.position)
            for i in range(len(clips) - 1):
                nxt = clips[i + 1]
                if clips[i].end > nxt.position:
                    clips[i].duration = max(0.2, nxt.position - clips[i].position)

            self.progress_changed.emit(100, f"Done! Generated {len(clips)} subtitles.")
            self.finished_success.emit(clips)

        except Exception as exc:
            self.failed_error.emit(str(exc))
        finally:
            if wav_path and os.path.exists(wav_path):
                try:
                    os.remove(wav_path)
                except OSError:
                    pass

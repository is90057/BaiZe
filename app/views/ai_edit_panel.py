from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QGroupBox, QFormLayout, QDoubleSpinBox, QSpinBox, QCheckBox,
    QListWidget, QListWidgetItem, QMessageBox, QProgressDialog, QStackedWidget,
)

from ..core.ai_editor import AIAnalysisResult, AIAutoEditWorker, EditSegment
from ..core.utils import fmt_timecode
from ..i18n import tr


class AIEditPanel(QWidget):
    seek_requested = pyqtSignal(float)

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self._worker: AIAutoEditWorker | None = None
        self._progress_dlg: QProgressDialog | None = None
        self._last_result: AIAnalysisResult | None = None
        self._segments: list[EditSegment] = []
        self._setup_ui()

    def _setup_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        self._title = QLabel(f"✨ {tr('AI Auto-Edit')}")
        self._title.setStyleSheet("font-weight: bold; color: #d6e4ff; font-size: 13px;")
        lay.addWidget(self._title)

        # Mode selector
        self.mode_group = QGroupBox(tr("AI Editing Mode"))
        mode_lay = QVBoxLayout(self.mode_group)
        mode_lay.setContentsMargins(6, 6, 6, 6)
        mode_lay.setSpacing(6)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem(f"🔇 {tr('Smart Silence & Pause Removal')}", "silence")
        self.mode_combo.addItem(f"🔥 {tr('AI Auto-Highlight Reel')}", "highlight")
        self.mode_combo.addItem(f"🗣️ {tr('AI Filler Words & Speech Pause Cut')}", "speech_filler")
        self.mode_combo.addItem(f"🎬 {tr('AI Scene Detection & Auto-Split')}", "scene_split")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mode_lay.addWidget(self.mode_combo)

        self._mode_desc = QLabel()
        self._mode_desc.setWordWrap(True)
        self._mode_desc.setStyleSheet("color: #9aa5b8; font-size: 11px;")
        mode_lay.addWidget(self._mode_desc)

        # Stacked parameter pages per mode
        self.params_stack = QStackedWidget()

        # Page 0: Silence removal params
        p_sil = QWidget()
        f_sil = QFormLayout(p_sil)
        f_sil.setContentsMargins(0, 2, 0, 2)
        self.sil_thresh_spin = QDoubleSpinBox()
        self.sil_thresh_spin.setRange(-60.0, -10.0)
        self.sil_thresh_spin.setSingleStep(1.0)
        self.sil_thresh_spin.setDecimals(0)
        self.sil_thresh_spin.setValue(-35.0)
        self.sil_thresh_spin.setSuffix(" dB")
        self._lbl_sil_thresh = QLabel(tr("Silence Threshold"))
        f_sil.addRow(self._lbl_sil_thresh, self.sil_thresh_spin)

        self.sil_min_spin = QDoubleSpinBox()
        self.sil_min_spin.setRange(0.2, 5.0)
        self.sil_min_spin.setSingleStep(0.1)
        self.sil_min_spin.setDecimals(2)
        self.sil_min_spin.setValue(0.60)
        self.sil_min_spin.setSuffix(" s")
        self._lbl_sil_min = QLabel(tr("Min Silence Duration"))
        f_sil.addRow(self._lbl_sil_min, self.sil_min_spin)

        self.sil_pad_spin = QDoubleSpinBox()
        self.sil_pad_spin.setRange(0.0, 0.5)
        self.sil_pad_spin.setSingleStep(0.05)
        self.sil_pad_spin.setDecimals(2)
        self.sil_pad_spin.setValue(0.15)
        self.sil_pad_spin.setSuffix(" s")
        self._lbl_sil_pad = QLabel(tr("Keep Speech Padding"))
        f_sil.addRow(self._lbl_sil_pad, self.sil_pad_spin)
        self.params_stack.addWidget(p_sil)

        # Page 1: Highlight reel params
        p_hl = QWidget()
        f_hl = QFormLayout(p_hl)
        f_hl.setContentsMargins(0, 2, 0, 2)
        self.hl_target_spin = QSpinBox()
        self.hl_target_spin.setRange(5, 600)
        self.hl_target_spin.setSingleStep(5)
        self.hl_target_spin.setValue(30)
        self.hl_target_spin.setSuffix(" s")
        self._lbl_hl_target = QLabel(tr("Target Highlight Duration"))
        f_hl.addRow(self._lbl_hl_target, self.hl_target_spin)

        self.hl_clip_len_spin = QDoubleSpinBox()
        self.hl_clip_len_spin.setRange(2.0, 15.0)
        self.hl_clip_len_spin.setSingleStep(0.5)
        self.hl_clip_len_spin.setDecimals(1)
        self.hl_clip_len_spin.setValue(4.0)
        self.hl_clip_len_spin.setSuffix(" s")
        self._lbl_hl_clip = QLabel(tr("Highlight Clip Length"))
        f_hl.addRow(self._lbl_hl_clip, self.hl_clip_len_spin)

        self.hl_fade_chk = QCheckBox(tr("Auto-add Smooth Transitions"))
        self.hl_fade_chk.setChecked(True)
        f_hl.addRow(self.hl_fade_chk)
        self.params_stack.addWidget(p_hl)

        # Page 2: Speech filler & pause cut params
        p_sp = QWidget()
        f_sp = QFormLayout(p_sp)
        f_sp.setContentsMargins(0, 2, 0, 2)
        self.sp_model_combo = QComboBox()
        self.sp_model_combo.addItem(tr("base (Recommended)"), "base")
        self.sp_model_combo.addItem(tr("tiny (Fastest)"), "tiny")
        self.sp_model_combo.addItem(tr("small (High Accuracy)"), "small")
        self._lbl_sp_model = QLabel(tr("AI Model:"))
        f_sp.addRow(self._lbl_sp_model, self.sp_model_combo)

        self.sp_lang_combo = QComboBox()
        self.sp_lang_combo.addItem(tr("Traditional Chinese (zh_TW)"), "zh_TW")
        self.sp_lang_combo.addItem(tr("Auto Detect (Traditional Chinese)"), "auto")
        self.sp_lang_combo.addItem(tr("English (en)"), "en")
        self._lbl_sp_lang = QLabel(tr("Language:"))
        f_sp.addRow(self._lbl_sp_lang, self.sp_lang_combo)

        self.sp_pause_spin = QDoubleSpinBox()
        self.sp_pause_spin.setRange(0.4, 3.0)
        self.sp_pause_spin.setSingleStep(0.1)
        self.sp_pause_spin.setDecimals(2)
        self.sp_pause_spin.setValue(0.80)
        self.sp_pause_spin.setSuffix(" s")
        self._lbl_sp_pause = QLabel(tr("Min Pause to Cut"))
        f_sp.addRow(self._lbl_sp_pause, self.sp_pause_spin)
        self.params_stack.addWidget(p_sp)

        # Page 3: Scene detection params
        p_sc = QWidget()
        f_sc = QFormLayout(p_sc)
        f_sc.setContentsMargins(0, 2, 0, 2)
        self.sc_thresh_spin = QDoubleSpinBox()
        self.sc_thresh_spin.setRange(0.10, 0.70)
        self.sc_thresh_spin.setSingleStep(0.05)
        self.sc_thresh_spin.setDecimals(2)
        self.sc_thresh_spin.setValue(0.30)
        self._lbl_sc_thresh = QLabel(tr("Scene Sensitivity"))
        f_sc.addRow(self._lbl_sc_thresh, self.sc_thresh_spin)
        self.params_stack.addWidget(p_sc)

        mode_lay.addWidget(self.params_stack)

        self.analyze_btn = QPushButton(f"✨ {tr('Analyze Timeline with AI')}")
        self.analyze_btn.setStyleSheet(
            "QPushButton { background: #6b3fa0; color: #ffffff; font-weight: bold; "
            "padding: 7px 10px; border-radius: 4px; }"
            "QPushButton:hover { background: #7f4ec0; }"
            "QPushButton:pressed { background: #563282; }"
        )
        self.analyze_btn.clicked.connect(self._on_analyze_clicked)
        mode_lay.addWidget(self.analyze_btn)
        lay.addWidget(self.mode_group)

        # Results preview group
        self.res_group = QGroupBox(tr("AI Detection Results"))
        res_lay = QVBoxLayout(self.res_group)
        res_lay.setContentsMargins(6, 6, 6, 6)
        res_lay.setSpacing(4)

        self.summary_lbl = QLabel(tr("Click 'Analyze Timeline with AI' to detect segments."))
        self.summary_lbl.setWordWrap(True)
        self.summary_lbl.setStyleSheet("color: #9ec5ff; font-size: 11px;")
        res_lay.addWidget(self.summary_lbl)

        sel_row = QHBoxLayout()
        self.btn_sel_all = QPushButton(tr("Select All"))
        self.btn_sel_all.clicked.connect(lambda: self._set_all_checked(True))
        sel_row.addWidget(self.btn_sel_all)
        self.btn_sel_none = QPushButton(tr("Deselect All"))
        self.btn_sel_none.clicked.connect(lambda: self._set_all_checked(False))
        sel_row.addWidget(self.btn_sel_none)
        res_lay.addLayout(sel_row)

        self.seg_list = QListWidget()
        self.seg_list.itemClicked.connect(self._on_item_clicked)
        self.seg_list.itemChanged.connect(self._on_item_checked_changed)
        res_lay.addWidget(self.seg_list, 1)

        self.apply_btn = QPushButton(f"✂️ {tr('Apply AI Auto-Edit (Video & Audio)')}")
        self.apply_btn.setEnabled(False)
        self.apply_btn.setStyleSheet(
            "QPushButton { background: #1e7a56; color: #ffffff; font-weight: bold; "
            "padding: 7px 10px; border-radius: 4px; }"
            "QPushButton:hover { background: #26966a; }"
            "QPushButton:disabled { background: #343842; color: #7a8090; }"
        )
        self.apply_btn.clicked.connect(self._on_apply_clicked)
        res_lay.addWidget(self.apply_btn)

        lay.addWidget(self.res_group, 1)
        self._on_mode_changed(0)

    def _mode_description(self, mode: str) -> str:
        descs = {
            "silence": tr("Automatically detects silent pauses and dead air in your video, removing both video and audio cleanly."),
            "highlight": tr("Scores audio excitement and visual scene changes to condense a long video into a punchy highlight reel."),
            "speech_filler": tr("Uses AI Whisper speech recognition to detect and remove filler words (um/uh/嗯/呃) and awkward pauses."),
            "scene_split": tr("Detects visual camera cuts across your timeline and automatically splits clips at each scene boundary."),
        }
        return descs.get(mode, "")

    def _on_mode_changed(self, idx: int):
        self.params_stack.setCurrentIndex(idx)
        mode = self.mode_combo.currentData() or "silence"
        self._mode_desc.setText(self._mode_description(mode))

    def retranslate(self):
        self._title.setText(f"✨ {tr('AI Auto-Edit')}")
        self.mode_group.setTitle(tr("AI Editing Mode"))
        self.mode_combo.setItemText(0, f"🔇 {tr('Smart Silence & Pause Removal')}")
        self.mode_combo.setItemText(1, f"🔥 {tr('AI Auto-Highlight Reel')}")
        self.mode_combo.setItemText(2, f"🗣️ {tr('AI Filler Words & Speech Pause Cut')}")
        self.mode_combo.setItemText(3, f"🎬 {tr('AI Scene Detection & Auto-Split')}")
        self._mode_desc.setText(self._mode_description(self.mode_combo.currentData() or "silence"))

        self._lbl_sil_thresh.setText(tr("Silence Threshold"))
        self._lbl_sil_min.setText(tr("Min Silence Duration"))
        self._lbl_sil_pad.setText(tr("Keep Speech Padding"))
        self._lbl_hl_target.setText(tr("Target Highlight Duration"))
        self._lbl_hl_clip.setText(tr("Highlight Clip Length"))
        self.hl_fade_chk.setText(tr("Auto-add Smooth Transitions"))
        self._lbl_sp_model.setText(tr("AI Model:"))
        self._lbl_sp_lang.setText(tr("Language:"))
        self._lbl_sp_pause.setText(tr("Min Pause to Cut"))
        self._lbl_sc_thresh.setText(tr("Scene Sensitivity"))

        self.analyze_btn.setText(f"✨ {tr('Analyze Timeline with AI')}")
        self.res_group.setTitle(tr("AI Detection Results"))
        self.btn_sel_all.setText(tr("Select All"))
        self.btn_sel_none.setText(tr("Deselect All"))
        self.apply_btn.setText(f"✂️ {tr('Apply AI Auto-Edit (Video & Audio)')}")
        self._update_summary()

    # ---------------- Analysis ----------------
    def _on_analyze_clicked(self):
        if self.controller.project.duration() <= 0.1:
            QMessageBox.information(
                self,
                tr("AI Auto-Edit"),
                tr("Please add at least one video or audio clip to the timeline first."),
            )
            return

        mode = self.mode_combo.currentData() or "silence"
        opts = {
            "threshold_db": float(self.sil_thresh_spin.value()),
            "min_silence": float(self.sil_min_spin.value()),
            "padding": float(self.sil_pad_spin.value()),
            "target_duration": float(self.hl_target_spin.value()),
            "clip_len": float(self.hl_clip_len_spin.value()),
            "model_name": self.sp_model_combo.currentData() or "base",
            "language": self.sp_lang_combo.currentData() or "zh_TW",
            "min_pause": float(self.sp_pause_spin.value()),
            "scene_threshold": float(self.sc_thresh_spin.value()),
        }

        self._progress_dlg = QProgressDialog(
            tr("Starting AI analysis…"), tr("Cancel"), 0, 100, self
        )
        self._progress_dlg.setWindowTitle(tr("AI Auto-Edit"))
        self._progress_dlg.setWindowModality(Qt.WindowModality.WindowModal)
        self._progress_dlg.setAutoReset(False)
        self._progress_dlg.setAutoClose(False)
        self._progress_dlg.setValue(5)
        self._progress_dlg.canceled.connect(self._on_canceled)
        self._progress_dlg.show()

        self._worker = AIAutoEditWorker(self.controller.project, mode, opts, self)
        self._worker.progress_changed.connect(self._on_progress)
        self._worker.finished_result.connect(self._on_finished)
        self._worker.failed_error.connect(self._on_failed)
        self._worker.start()

    def _on_progress(self, val: int, msg: str):
        if self._progress_dlg:
            self._progress_dlg.setLabelText(msg)
            self._progress_dlg.setValue(val)

    def _on_canceled(self):
        if self._worker:
            self._worker.cancel()
            self._worker.quit()
            self._worker = None
        if self._progress_dlg:
            self._progress_dlg.close()
            self._progress_dlg = None

    def _on_failed(self, err: str):
        if self._progress_dlg:
            self._progress_dlg.close()
            self._progress_dlg = None
        self._worker = None
        QMessageBox.critical(
            self,
            tr("AI Auto-Edit"),
            f"{tr('AI analysis failed')}:\n{err}",
        )

    def _on_finished(self, result: AIAnalysisResult):
        if self._progress_dlg:
            self._progress_dlg.close()
            self._progress_dlg = None
        self._worker = None
        self._last_result = result
        self._populate_results(result)

    def _populate_results(self, result: AIAnalysisResult):
        self.seg_list.blockSignals(True)
        self.seg_list.clear()
        fps = self.controller.project.fps or 30.0

        if result.mode == "scene_split":
            self._segments = list(result.split_points)
            for idx, seg in enumerate(self._segments):
                tc = fmt_timecode(seg.start, fps, compact=True)
                it = QListWidgetItem(f"🎬 [{tc}] {tr('Scene Cut')}")
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if seg.selected else Qt.CheckState.Unchecked)
                it.setData(Qt.ItemDataRole.UserRole, idx)
                self.seg_list.addItem(it)
        else:
            self._segments = list(result.cut_segments)
            for idx, seg in enumerate(self._segments):
                tc0 = fmt_timecode(seg.start, fps, compact=True)
                tc1 = fmt_timecode(seg.end, fps, compact=True)
                reason_txt = tr(seg.reason)
                it = QListWidgetItem(f"✂️ [{tc0} → {tc1}] ({seg.duration:.2f}s) {reason_txt}")
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if seg.selected else Qt.CheckState.Unchecked)
                it.setData(Qt.ItemDataRole.UserRole, idx)
                self.seg_list.addItem(it)

        self.seg_list.blockSignals(False)
        self._update_summary()

    def _set_all_checked(self, checked: bool):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.seg_list.blockSignals(True)
        for i in range(self.seg_list.count()):
            it = self.seg_list.item(i)
            it.setCheckState(state)
            idx = it.data(Qt.ItemDataRole.UserRole)
            if isinstance(idx, int) and 0 <= idx < len(self._segments):
                self._segments[idx].selected = checked
        self.seg_list.blockSignals(False)
        self._update_summary()

    def _on_item_clicked(self, item: QListWidgetItem):
        idx = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(idx, int) and 0 <= idx < len(self._segments):
            self.seek_requested.emit(self._segments[idx].start)

    def _on_item_checked_changed(self, item: QListWidgetItem):
        idx = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(idx, int) and 0 <= idx < len(self._segments):
            self._segments[idx].selected = (item.checkState() == Qt.CheckState.Checked)
            self._update_summary()

    def _update_summary(self):
        if self._last_result is None:
            self.summary_lbl.setText(tr("Click 'Analyze Timeline with AI' to detect segments."))
            self.apply_btn.setEnabled(False)
            return

        selected = [s for s in self._segments if s.selected]
        self.apply_btn.setEnabled(len(selected) > 0)

        if self._last_result.mode == "scene_split":
            if not self._segments:
                self.summary_lbl.setText(tr("No scene changes detected. Try lowering Scene Sensitivity."))
            else:
                self.summary_lbl.setText(
                    tr("Detected {total} scene cuts ({sel} selected to split).").format(
                        total=len(self._segments), sel=len(selected)
                    )
                )
        else:
            if not self._segments:
                self.summary_lbl.setText(tr("No segments to cut were detected with current settings."))
            else:
                cut_total = sum(s.duration for s in selected)
                remain = max(0.0, self._last_result.total_duration - cut_total)
                self.summary_lbl.setText(
                    tr("Selected {sel}/{total} segments to cut: -{cut:.1f}s (Result: ~{rem:.1f}s)").format(
                        sel=len(selected),
                        total=len(self._segments),
                        cut=cut_total,
                        rem=remain,
                    )
                )

    # ---------------- Apply AI Edit ----------------
    def _on_apply_clicked(self):
        if self._last_result is None:
            return
        selected = [s for s in self._segments if s.selected]
        if not selected:
            return

        mode = self._last_result.mode
        if mode == "scene_split":
            split_times = sorted((s.start for s in selected), reverse=True)
            total_splits = 0
            self.controller.undo_stack.beginMacro("AI Scene Auto-Split")
            for t in split_times:
                total_splits += self.controller.split_at_time(t)
            self.controller.undo_stack.endMacro()
            self.seg_list.clear()
            self._segments = []
            self._last_result = None
            self._update_summary()
            QMessageBox.information(
                self,
                tr("AI Auto-Edit"),
                tr("AI split completed at {count} scene boundaries! (Press Ctrl+Z to undo)").format(
                    count=len(split_times)
                ),
            )
            return

        intervals = [(s.start, s.end) for s in selected if s.end - s.start > 1e-3]
        if not intervals:
            return

        add_fades = (mode == "highlight" and self.hl_fade_chk.isChecked())
        if add_fades:
            self.controller.undo_stack.beginMacro("AI Auto-Highlight Edit")

        cut_dur = self.controller.cut_time_intervals(intervals, ripple=True)

        if add_fades and cut_dur > 0:
            for trk in self.controller.project.video_tracks:
                if not trk.enabled:
                    continue
                for c in trk.clips:
                    if c.duration >= 1.0:
                        self.controller.set_clip_transition(
                            c.id,
                            fade_in_dur=0.25, fade_in_type="fade",
                            fade_out_dur=0.25, fade_out_type="fade",
                        )
            self.controller.undo_stack.endMacro()

        if cut_dur > 0:
            self.seek_requested.emit(0.0)
            self.seg_list.clear()
            self._segments = []
            self._last_result = None
            self._update_summary()
            QMessageBox.information(
                self,
                tr("AI Auto-Edit"),
                tr("AI Auto-Edit complete! Cut {dur:.2f}s of video & audio. (Press Ctrl+Z to undo)").format(
                    dur=cut_dur
                ),
            )

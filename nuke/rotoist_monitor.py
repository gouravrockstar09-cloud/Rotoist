"""Rotoist Progress tab widget (embedded in the Rotoist node properties, pure PySide6, lazy-imported in GUI).

Displayed as the 'Progress' tab next to 'How to use'. It polls the node's hidden `progress_json` snapshot (built by
rotoist_simple._progress_snapshot) plus `job_running` / `status`, so headless runs never import this module.
"""
import json
import time

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except Exception:  # pragma: no cover - imported only in a Qt environment
    QtCore = QtGui = QtWidgets = None

COLORS = {
    "running": ((224, 138, 46), (255, 183, 90), "#e08a2e"),
    "autotune": ((74, 144, 226), (120, 190, 255), "#4a90e2"),
    "done": ((53, 179, 107), (120, 220, 150), "#35b36b"),
    "error": ((224, 85, 77), (255, 130, 120), "#e0554d"),
    "cancelled": ((211, 154, 46), (240, 200, 110), "#d39a2e"),
    "idle": ((120, 124, 130), (150, 154, 160), "#8f949a"),
}


class _Bar(QtWidgets.QWidget if QtWidgets else object):
    """Custom painted rounded progress bar with subtle moving sweep while running."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(14)
        self.value = 0.0
        self.state = "idle"
        self._phase = 0.0
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _tick(self):
        if self.state in ("running", "autotune") and self.isVisible():
            self._phase = (self._phase + 0.025) % 1.0
            self.update()

    def set_value(self, v, state):
        try:
            self.value = max(0.0, min(1.0, float(v or 0.0)))
        except Exception:
            self.value = 0.0
        self.state = state if state in COLORS else "running"
        self.update()

    def paintEvent(self, ev):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        r = QtCore.QRectF(0.0, 0.0, float(max(1, self.width())), float(self.height()))
        rad = r.height() * 0.5
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(58, 61, 66))
        p.drawRoundedRect(r, rad, rad)
        c1, c2, _ = COLORS.get(self.state, COLORS["idle"])
        w = max(0.0, min(1.0, self.value)) * r.width()
        if w > 0.5:
            fr = QtCore.QRectF(0.0, 0.0, max(w, r.height()), r.height())
            g = QtGui.QLinearGradient(fr.topLeft(), fr.topRight())
            g.setColorAt(0.0, QtGui.QColor(*c1))
            g.setColorAt(1.0, QtGui.QColor(*c2))
            p.setBrush(QtGui.QBrush(g))
            p.save()
            p.setClipRect(fr)
            p.drawRoundedRect(r, rad, rad)
            if self.state in ("running", "autotune"):
                sx = (self._phase * (r.width() + 120.0)) - 60.0
                sg = QtGui.QLinearGradient(sx, 0.0, sx + 60.0, 0.0)
                sg.setColorAt(0.0, QtGui.QColor(255, 255, 255, 0))
                sg.setColorAt(0.5, QtGui.QColor(255, 255, 255, 55))
                sg.setColorAt(1.0, QtGui.QColor(255, 255, 255, 0))
                p.setBrush(QtGui.QBrush(sg))
                p.drawRoundedRect(fr, rad, rad)
            p.restore()


class _Rows(QtWidgets.QWidget if QtWidgets else object):
    """Painted per-object / phase rows (done / active / queued / error)."""

    ROW_H = 24

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []
        self.setMinimumHeight(self.ROW_H)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)

    def set_rows(self, rows):
        self.rows = list(rows or [])
        if self.rows:
            h = max(self.ROW_H, min(8, len(self.rows)) * self.ROW_H + 4)
        else:
            h = 0
        self.setFixedHeight(h)
        self.setVisible(bool(self.rows))
        self.update()

    def paintEvent(self, ev):
        if not self.rows:
            return
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        fm = p.fontMetrics()
        w = self.width()
        for i, row in enumerate(self.rows[:8]):
            y = i * self.ROW_H
            cy = y + self.ROW_H * 0.5
            state = row.get("state", "queued")
            if state == "active":
                p.setPen(QtCore.Qt.NoPen)
                p.setBrush(QtGui.QColor(255, 255, 255, 14))
                p.drawRoundedRect(QtCore.QRectF(0, y + 1, w, self.ROW_H - 2), 4, 4)
            cx = 10.0
            col_done = QtGui.QColor(53, 179, 107)
            col_act = QtGui.QColor(224, 138, 46) if row.get("kind") != "tune" else QtGui.QColor(74, 144, 226)
            col_wait = QtGui.QColor(120, 124, 130)
            col_err = QtGui.QColor(224, 85, 77)
            if state == "done":
                p.setPen(QtCore.Qt.NoPen); p.setBrush(col_done)
                p.drawEllipse(QtCore.QPointF(cx, cy), 6.0, 6.0)
                p.setPen(QtGui.QPen(QtGui.QColor(20, 22, 24), 1.6))
                p.drawLine(QtCore.QPointF(cx - 3, cy), QtCore.QPointF(cx - 0.8, cy + 2.4))
                p.drawLine(QtCore.QPointF(cx - 0.8, cy + 2.4), QtCore.QPointF(cx + 3.2, cy - 2.4))
            elif state == "active":
                p.setPen(QtCore.Qt.NoPen); p.setBrush(col_act)
                p.drawEllipse(QtCore.QPointF(cx, cy), 5.5, 5.5)
                p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 190), 1.2))
                p.setBrush(QtCore.Qt.NoBrush)
                p.drawEllipse(QtCore.QPointF(cx, cy), 2.2, 2.2)
            elif state in ("error", "cancelled"):
                p.setPen(QtCore.Qt.NoPen)
                p.setBrush(col_err if state == "error" else QtGui.QColor(211, 154, 46))
                p.drawEllipse(QtCore.QPointF(cx, cy), 6.0, 6.0)
                p.setPen(QtGui.QPen(QtGui.QColor(20, 22, 24), 1.6))
                p.drawLine(QtCore.QPointF(cx - 2.5, cy - 2.5), QtCore.QPointF(cx + 2.5, cy + 2.5))
                p.drawLine(QtCore.QPointF(cx + 2.5, cy - 2.5), QtCore.QPointF(cx - 2.5, cy + 2.5))
            else:
                p.setPen(QtGui.QPen(col_wait, 1.4))
                p.setBrush(QtCore.Qt.NoBrush)
                p.drawEllipse(QtCore.QPointF(cx, cy), 5.2, 5.2)
            label = str(row.get("label", ""))
            detail = str(row.get("detail", ""))
            right = str(row.get("right", ""))
            pct = row.get("pct")
            if state == "active" and pct is not None:
                try:
                    right = "%d%%" % int(round(100.0 * max(0.0, min(1.0, float(pct)))))
                except Exception:
                    pass
            rw = fm.horizontalAdvance(right) if right else 0
            right_col = QtGui.QColor(210, 210, 210) if state in ("active", "done") else QtGui.QColor(140, 143, 148)
            if right:
                p.setPen(right_col)
                p.drawText(QtCore.QRectF(w - rw - 8, y, rw + 4, self.ROW_H), QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, right)
            avail = w - 26 - (rw + 18 if right else 8)
            p.setPen(QtGui.QColor(235, 235, 235) if state in ("active", "done", "error", "cancelled") else QtGui.QColor(160, 163, 168))
            ltxt = fm.elidedText(label, QtCore.Qt.ElideRight, int(avail))
            p.drawText(QtCore.QRectF(24, y, avail, self.ROW_H), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, ltxt)
            if detail and state in ("active", "done"):
                dw = fm.horizontalAdvance(ltxt) + 12
                if avail - dw > 40:
                    p.setPen(QtGui.QColor(150, 154, 160))
                    p.drawText(QtCore.QRectF(24 + dw, y, avail - dw, self.ROW_H), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
                               fm.elidedText(detail, QtCore.Qt.ElideRight, int(avail - dw)))


def _fmt_time(sec):
    try:
        s = max(0, int(round(float(sec))))
    except Exception:
        return "--:--"
    return "%02d:%02d" % (s // 60, s % 60)


class ProgressTabWidget(QtWidgets.QWidget if QtWidgets else object):
    """Embedded 'Progress' tab: live Bake Monitor inside the Rotoist node properties."""

    def __init__(self, node=None, poll_ms=200, auto_poll=True, parent=None):
        super().__init__(parent)
        self.setObjectName("RotoistProgressTab")
        self._node_ref = node
        self.node_name = ""
        try:
            self.node_name = str(node.fullName()) if node is not None else ""
        except Exception:
            self.node_name = ""
        self._state = "idle"
        self.last_snap = {}
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(int(poll_ms))
        self._timer.timeout.connect(self._tick)
        # ---- UI
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 6, 0, 6)
        card = QtWidgets.QFrame(self)
        card.setObjectName("progressCard")
        card.setStyleSheet("""
            QFrame#progressCard { background: #202124; border: 1px solid #3a3d42; border-radius: 6px; }
            QLabel { color: #e6e6e6; }
            QLabel#pTitle { font-weight: 600; font-size: 13px; }
            QLabel#pNode { color: #9aa0a6; font-size: 11px; }
            QLabel#pPct { font-size: 26px; font-weight: 700; }
            QLabel#pPhase { font-weight: 600; font-size: 12px; }
            QLabel#pDetail { color: #c6c9cd; font-size: 11px; }
            QLabel#pEta { color: #8f949a; font-size: 11px; }
            QLabel#pHead { color: #b8bcc2; font-size: 11px; }
            QPushButton { background: #34373c; color: #e6e6e6; border: 1px solid #464a50; border-radius: 4px; padding: 4px 9px; }
            QPushButton:hover { background: #3f4349; }
            QPushButton#pCancel { background: #5a2d2a; border-color: #7a3a35; }
            QPushButton#pCancel:hover { background: #6d3530; }
            QPushButton:disabled { color: #777b80; background: #2b2d31; border-color: #36393e; }
        """)
        outer.addWidget(card)
        v = QtWidgets.QVBoxLayout(card)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(6)
        h = QtWidgets.QHBoxLayout()
        self.dot = QtWidgets.QLabel("●")
        self.dot.setStyleSheet("color: #8f949a; font-size: 11px;")
        h.addWidget(self.dot)
        self.title = QtWidgets.QLabel("Bake progress")
        self.title.setObjectName("pTitle")
        h.addWidget(self.title)
        h.addStretch(1)
        self.node_lbl = QtWidgets.QLabel(self.node_name)
        self.node_lbl.setObjectName("pNode")
        h.addWidget(self.node_lbl)
        v.addLayout(h)
        top = QtWidgets.QHBoxLayout()
        self.pct_lbl = QtWidgets.QLabel("—")
        self.pct_lbl.setObjectName("pPct")
        self.pct_lbl.setFixedWidth(88)
        top.addWidget(self.pct_lbl)
        pv = QtWidgets.QVBoxLayout()
        pv.setSpacing(1)
        self.phase_lbl = QtWidgets.QLabel("Ready")
        self.phase_lbl.setObjectName("pPhase")
        self.phase_lbl.setWordWrap(True)
        self.pipeline_lbl = QtWidgets.QLabel("")
        self.pipeline_lbl.setObjectName("pHead")
        self.pipeline_lbl.setWordWrap(True)
        pv.addWidget(self.phase_lbl)
        pv.addWidget(self.pipeline_lbl)
        top.addLayout(pv, 1)
        v.addLayout(top)
        self.bar = _Bar(card)
        v.addWidget(self.bar)
        self.headline_lbl = QtWidgets.QLabel("")
        self.headline_lbl.setObjectName("pHead")
        self.headline_lbl.setWordWrap(True)
        v.addWidget(self.headline_lbl)
        self.detail_lbl = QtWidgets.QLabel("")
        self.detail_lbl.setObjectName("pDetail")
        self.detail_lbl.setWordWrap(True)
        v.addWidget(self.detail_lbl)
        self.eta_lbl = QtWidgets.QLabel("")
        self.eta_lbl.setObjectName("pEta")
        v.addWidget(self.eta_lbl)
        self.rows = _Rows(card)
        self.rows.setVisible(False)
        v.addWidget(self.rows)
        self.msg_lbl = QtWidgets.QLabel("")
        self.msg_lbl.setObjectName("pDetail")
        self.msg_lbl.setWordWrap(True)
        self.msg_lbl.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.msg_lbl.setVisible(False)
        v.addWidget(self.msg_lbl)
        f = QtWidgets.QHBoxLayout()
        self.btn_cache = QtWidgets.QPushButton("Open cache")
        self.btn_logs = QtWidgets.QPushButton("Open logs")
        self.btn_viewer = QtWidgets.QPushButton("Open in Viewer")
        self.btn_viewer.setVisible(False)
        self.btn_cancel = QtWidgets.QPushButton("Cancel")
        self.btn_cancel.setObjectName("pCancel")
        self.btn_cache.clicked.connect(lambda: self._invoke("open_cache"))
        self.btn_logs.clicked.connect(lambda: self._invoke("open_logs"))
        self.btn_viewer.clicked.connect(lambda: self._invoke("open_viewer"))
        self.btn_cancel.clicked.connect(self._cancel_clicked)
        f.addWidget(self.btn_cache)
        f.addWidget(self.btn_logs)
        f.addWidget(self.btn_viewer)
        f.addStretch(1)
        f.addWidget(self.btn_cancel)
        v.addLayout(f)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Minimum)
        self._tick()
        if auto_poll:
            self._timer.start()

    # ------------------------------------------------------------ node / actions
    def _resolve_node(self):
        n = None
        try:
            ref = self._node_ref
            if ref is not None and ref.knob("job_running") is not None:
                n = ref
        except Exception:
            n = None
        if n is None and self.node_name:
            try:
                import nuke
                n = nuke.toNode(self.node_name)
            except Exception:
                n = None
        return n

    def _invoke(self, key):
        node = self._resolve_node()
        if node is None:
            return
        try:
            import rotoist_simple
            if key == "cancel":
                rotoist_simple.cancel(node)
            elif key == "open_cache":
                rotoist_simple.open_cache(node)
            elif key == "open_logs":
                rotoist_simple._open_logs(node)
            elif key == "open_viewer":
                rotoist_simple.show_in_viewer(node)
        except Exception:
            pass

    def _cancel_clicked(self):
        if self._state not in ("running",):
            return
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.setText("Cancelling…")
        self._invoke("cancel")

    def _read_node_snapshot(self, node):
        raw = ""
        try:
            raw = str(node["progress_json"].value() or "")
        except Exception:
            raw = ""
        snap = None
        if raw:
            try:
                snap = json.loads(raw)
            except Exception:
                snap = None
        running = False
        try:
            running = int(node["job_running"].value()) == 1
        except Exception:
            pass
        if isinstance(snap, dict) and snap.get("state") == "running" and not running:
            snap = None          # stale running snapshot after cancel/crash: fall back to status text
        if not isinstance(snap, dict):
            try:
                status = str(node["status"].value() or "")
            except Exception:
                status = ""
            low = status.lower().strip()
            if low.startswith("done:"):
                snap = {"state": "done", "pct": 1.0, "phase_text": "Done", "detail": status, "rows": [], "elapsed": None, "eta": None}
            elif low.startswith("error"):
                snap = {"state": "error", "pct": 0.0, "phase_text": "Bake failed", "detail": status, "error": status, "rows": []}
            elif low.startswith("cancel"):
                snap = {"state": "cancelled", "pct": 0.0, "phase_text": "Cancelled", "detail": status, "rows": []}
            else:
                snap = {"state": "idle", "pct": 0.0, "phase_text": "Ready",
                        "detail": status or "Set up the cache folder / selection and press Run Rotoist.", "rows": []}
        snap["_running"] = bool(running)
        return snap

    def _tick(self):
        try:
            node = self._resolve_node()
            if node is None:
                return
            snap = self._read_node_snapshot(node)
            self.apply(snap)
        except Exception:
            pass

    # ------------------------------------------------------------ rendering
    def apply(self, snap):
        try:
            self.last_snap = dict(snap or {})
            state = str(snap.get("state", "idle"))
            running = bool(snap.get("_running", state == "running"))
            if state not in ("done", "error", "cancelled", "idle"):
                state = "running"
            vis = "autotune" if state == "running" and snap.get("phase_kind") == "autotune" else state
            col = COLORS.get(vis, COLORS["idle"])
            self._state = state
            self.dot.setStyleSheet("color: %s; font-size: 11px;" % col[2])
            pv = max(0.0, min(1.0, float(snap.get("pct", 0.0) or 0.0)))
            if state == "idle":
                self.pct_lbl.setText("—")
            elif state == "error":
                self.pct_lbl.setText("!")
            else:
                self.pct_lbl.setText("%d%%" % int(round(pv * 100.0)))
            self.bar.set_value(pv, vis)
            self.phase_lbl.setText(str(snap.get("phase_text") or ("Ready" if state == "idle" else "")))
            self.pipeline_lbl.setText(str(snap.get("pipeline") or ""))
            self.pipeline_lbl.setVisible(bool(self.pipeline_lbl.text()))
            self.headline_lbl.setText(str(snap.get("headline") or ""))
            self.headline_lbl.setVisible(bool(self.headline_lbl.text()))
            self.detail_lbl.setText(str(snap.get("detail") or ""))
            self.detail_lbl.setVisible(bool(self.detail_lbl.text()))
            el = snap.get("elapsed")
            eta = snap.get("eta")
            bits = []
            if state not in ("idle",) and el is not None:
                bits.append("elapsed %s" % _fmt_time(el))
            if eta is not None and state == "running":
                bits.append("ETA ~%s" % _fmt_time(eta))
            self.eta_lbl.setText("  ·  ".join(bits))
            self.eta_lbl.setVisible(bool(bits))
            self.rows.set_rows(snap.get("rows") or [])
            if state == "idle":
                self.title.setText("Bake progress")
                self.msg_lbl.setVisible(False)
                self.btn_cancel.setEnabled(False)
                self.btn_cancel.setText("Cancel")
                self.btn_viewer.setVisible(False)
            elif state == "running":
                self.title.setText("Baking mattes")
                self.btn_cancel.setEnabled(bool(snap.get("can_cancel", True)) and running)
                self.btn_cancel.setText("Cancel" if self.btn_cancel.isEnabled() else "Cancelling…")
                self.btn_viewer.setVisible(False)
                self.msg_lbl.setVisible(False)
            elif state == "done":
                self.title.setText("Bake complete")
                self.btn_cancel.setEnabled(False)
                self.btn_cancel.setText("Cancel")
                self.btn_viewer.setVisible(True)
                self.msg_lbl.setVisible(False)
            elif state == "cancelled":
                self.title.setText("Cancelled")
                self.btn_cancel.setEnabled(False)
                self.btn_cancel.setText("Cancel")
                self.btn_viewer.setVisible(False)
                self.msg_lbl.setVisible(False)
            else:
                self.title.setText("Bake failed")
                self.btn_cancel.setEnabled(False)
                self.btn_cancel.setText("Cancel")
                self.btn_viewer.setVisible(False)
                msg = str(snap.get("error") or snap.get("detail") or "Error")
                self.msg_lbl.setText(msg)
                self.msg_lbl.setVisible(True)
            self.updateGeometry()
        except Exception:
            pass


class ProgressKnob(object):
    """Object returned by the PyCustom_Knob expression; Nuke calls makeUI() to build the tab widget."""

    def __init__(self, node=None):
        self._node = node

    def makeUI(self):
        return ProgressTabWidget(self._node)


def progress_knob(node=None):
    return ProgressKnob(node)


def progress_tab(node=None):
    """Direct helper (tests): return the embedded Progress tab widget for the node."""
    return ProgressTabWidget(node)

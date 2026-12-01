import base64
import json
import tempfile
from array import array
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, Qt, QThread, QThreadPool, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import (QColor, QDesktopServices, QFontMetrics, QIcon, QPainterPath, QPen, QPixmap,
                           QPolygonF, QTransform)
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
                               QGraphicsEllipseItem, QGraphicsItem, QGraphicsPathItem, QGraphicsPixmapItem,
                               QGraphicsScene, QGraphicsView,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy,
                               QSplitter, QVBoxLayout, QWidget)

import settings
import transport

STYLE = """
* { font-family: "Aptos", "Segoe UI", "Helvetica Neue", sans-serif; }
QWidget { background: #fafbf8; color: #10242e; font-size: 14px; }
QLabel { background: transparent; }
QLabel#title { font-size: 21px; font-weight: 600; }
QLabel#how, QLabel#muted { color: #7d939d; font-size: 13px; }
QLabel#hint { color: #7d939d; font-size: 12px; }
QLabel#paneLabel { font-size: 13px; font-weight: 600; }
QLabel#gaugeName { color: #4a6270; font-size: 13px; }
QLabel#gaugeValue { font-size: 16px; }
QLabel#progress { color: #4a6270; font-size: 13px; }
QPushButton { background: #fafbf8; border: 1px solid #c7d1cc; padding: 6px 12px; color: #10242e; }
QPushButton:hover { border-color: #7d939d; }
QPushButton:disabled { color: #a9b7bd; border-color: #dde4df; }
QPushButton#go { background: #1f6273; border: 1px solid #1f6273; color: #ffffff;
                 font-weight: 600; padding: 9px 20px; }
QPushButton#go:hover { background: #17505f; }
QPushButton#go:disabled { background: #b9c6ca; border-color: #b9c6ca; color: #eef2f0; }
QPushButton#quiet { background: transparent; border: none; color: #1f6273;
                    text-decoration: underline; padding: 6px 2px; }
QPushButton#quiet:disabled { color: #a9b7bd; }
QWidget#rail { background: #f3f5f1; }
QWidget#row:hover { background: #e9ede8; }
QWidget#rowActive { background: #e1e9ea; }
QLabel#folderName { font-size: 14px; font-weight: 600; }
QLabel#folderDim { font-size: 14px; color: #4a6270; }
QLabel#stepName { font-size: 13.5px; color: #4a6270; }
QLabel#stepDone { font-size: 13.5px; color: #93a5ac; }
QLabel#stepActive { font-size: 13.5px; color: #10242e; font-weight: 600; }
QLabel#flag { color: #ab1f68; }
QLabel#ok { color: #2f7d4f; }
QLabel#fileName { font-size: 13.5px; }
QLabel#railHead { color: #7d939d; font-size: 12px; padding: 4px 12px 6px 12px; }
QWidget#files { background: #f7f8f5; }
QPushButton#tab, QPushButton#tabDone, QPushButton#tabFlag, QPushButton#tabActive {
    background: transparent; border: none; border-bottom: 2px solid transparent;
    padding: 9px 10px 7px 10px; font-size: 13.5px; }
QPushButton#tab { color: #4a6270; }
QPushButton#tabDone { color: #93a5ac; }
QPushButton#tabFlag { color: #ab1f68; }
QPushButton#tabActive { color: #10242e; font-weight: 600; border-bottom-color: #1f6273; }
QPushButton#markOk { background: #e3f0e7; border-color: #2f7d4f; color: #2f7d4f; font-weight: 600; }
QPushButton#markBad { background: #f6e4ec; border-color: #ab1f68; color: #ab1f68; font-weight: 600; }
QLineEdit { border: 1px solid #c7d1cc; padding: 5px; background: #ffffff; }
QGraphicsView { border: none; background: #eef1ed; }
QFrame#sep { background: #dde4df; }
QLabel#size { color: #7d939d; font-size: 12.5px; }
QLabel#advice { color: #1f6273; font-size: 13px; }
QLineEdit#small { padding: 3px 5px; }
QSplitter::handle:horizontal { background: transparent; border-left: 1px solid #dde4df; }
"""

LINE_STYLES = {"before": ("#10242e", 2, Qt.SolidLine, 3),
               "after": ("#1f6273", 2, Qt.SolidLine, 3),
               "ghost": ("#10242e", 1, Qt.DashLine, 2),
               "trial": ("#d2691e", 2, Qt.DashLine, 4)}
MARKER = "#ab1f68"
SPOT_VIEW = 40
PICK_STEPS = ("grey", "mask")
SIDES = ("before", "after")
DETAIL_MS = 400
RAIL_MIN = 140
HANDLE = 5


class ElidedLabel(QLabel):
    def __init__(self, text=""):
        super().__init__(text)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.set_full(text)

    def set_full(self, text):
        self.full = text
        self.setToolTip(text)
        self.elide()

    def elide(self):
        self.setText(QFontMetrics(self.font()).elidedText(self.full, Qt.ElideMiddle, self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.elide()


class Row(QWidget):
    clicked = Signal()

    def __init__(self, left, left_style, rights):
        super().__init__()
        self.setObjectName("row")
        self.setAttribute(Qt.WA_StyledBackground)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 5, 12, 5)
        lay.setSpacing(8)
        a = ElidedLabel(left)
        a.setObjectName(left_style)
        lay.addWidget(a, 1)
        for text, style in rights:
            b = QLabel(text)
            b.setObjectName(style)
            lay.addWidget(b)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, event):
        self.clicked.emit()


class Pane(QGraphicsView):
    moved = Signal()
    picked = Signal(QPointF)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.base = QGraphicsPixmapItem()
        self.detail = QGraphicsPixmapItem()
        self.detail.setZValue(1)
        self.scene().addItem(self.base)
        self.scene().addItem(self.detail)
        self.lines = {"base": [], "detail": [], "trial": []}
        self.marker = QGraphicsEllipseItem(-14, -14, 28, 28)
        pen = QPen(QColor(MARKER), 2)
        pen.setCosmetic(True)
        self.marker.setPen(pen)
        self.marker.setFlag(QGraphicsItem.ItemIgnoresTransformations)
        self.marker.setZValue(5)
        self.marker.hide()
        self.scene().addItem(self.marker)
        self.picking = False
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setMinimumHeight(300)
        for bar in (self.horizontalScrollBar(), self.verticalScrollBar()):
            bar.valueChanged.connect(lambda _: self.moved.emit())

    def has_image(self):
        return not self.base.pixmap().isNull()

    def show_base(self, pix):
        self.base.setPixmap(pix)
        self.show_detail(QPixmap(), QRectF())
        self.set_lines("base", [])
        self.setSceneRect(self.base.boundingRect())

    def show_detail(self, pix, rect):
        self.detail.setPixmap(pix)
        self.set_lines("detail", [])
        if not pix.isNull():
            self.detail.setPos(rect.topLeft())
            self.detail.setTransform(QTransform.fromScale(rect.width() / pix.width(),
                                                          rect.height() / pix.height()))

    def set_lines(self, which, items):
        for item in self.lines[which]:
            self.scene().removeItem(item)
        self.lines[which] = items
        for item in items:
            self.scene().addItem(item)
        if which != "trial":
            self.use_detail(True)

    def set_marker(self, pos):
        if pos is None:
            self.marker.hide()
        else:
            self.marker.setPos(pos)
            self.marker.show()

    def use_detail(self, on):
        on = on and bool(self.lines["detail"])
        for item in self.lines["base"]:
            item.setVisible(not on)
        for item in self.lines["detail"]:
            item.setVisible(on)

    def fit(self):
        if self.has_image():
            self.fitInView(self.base, Qt.KeepAspectRatio)

    def visible(self):
        return self.mapToScene(self.viewport().rect()).boundingRect().intersected(self.sceneRect())

    def set_picking(self, on):
        self.picking = on
        if on:
            self.setDragMode(QGraphicsView.NoDrag)
            self.viewport().setCursor(Qt.CrossCursor)
        else:
            self.viewport().unsetCursor()
            self.setDragMode(QGraphicsView.ScrollHandDrag)

    def mousePressEvent(self, event):
        if self.picking and self.has_image() and event.button() == Qt.LeftButton:
            self.picked.emit(self.mapToScene(event.position().toPoint()))
            return
        super().mousePressEvent(event)

    def wheelEvent(self, event):
        if not self.has_image():
            return
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)
        self.moved.emit()

    def mouseDoubleClickEvent(self, event):
        if not self.has_image():
            return
        target = self.mapToScene(event.position().toPoint())
        self.scale(3, 3)
        self.centerOn(target)
        self.moved.emit()


class CallSignals(QObject):
    done = Signal(int, str, object, str)


class CallJob(QRunnable):
    def __init__(self, token, kind, cfg, command, signals, **extra):
        super().__init__()
        self.token, self.kind, self.cfg = token, kind, cfg
        self.command, self.signals, self.extra = command, signals, extra

    @Slot()
    def run(self):
        try:
            self.signals.done.emit(self.token, self.kind,
                                   transport.call(self.cfg, self.command, **self.extra), "")
        except Exception as exc:
            self.signals.done.emit(self.token, self.kind, None, str(exc))


POLL_MS = 3000


class Worker(QObject):
    step_done = Signal(str, str, bool)
    folder_done = Signal(str, object)
    progress = Signal(str)
    failed = Signal(str, str)
    finished = Signal()

    def __init__(self, cfg, folders, steps, labels, fresh, attach, batch=False):
        super().__init__()
        self.cfg, self.folders, self.steps, self.labels = cfg, folders, steps, labels
        self.fresh, self.attach, self.batch = fresh, attach, batch
        self.folder = folders[0]
        self.cancelled = False
        self.error_folders = []

    def open_steps(self, folder):
        states = transport.call(self.cfg, "state", folder=folder)["steps"]
        return [k for k in self.steps if states.get(k) == "offen"]

    def run_folder(self, folder, steps, prefix):
        if not self.attach:
            transport.call(self.cfg, "start", folder=folder, step=",".join(steps),
                           fresh=self.fresh, through=self.batch)
        seen = 0
        while True:
            job = transport.call(self.cfg, "status", folder=folder)["job"]
            for step in job["done"][seen:]:
                self.step_done.emit(folder, step, step == job["flag"])
            seen = len(job["done"])
            if job["running"] and job["step"] and job["total"]:
                left = f" · noch etwa {duration(job['eta'])}" if job.get("eta") else ""
                self.progress.emit(f"{prefix}{self.labels[job['step']]}: {job['stem']} "
                                   f"({job['index']} von {job['total']}){left}")
            if job["error"]:
                text = "\n\n".join(t for t in (job["error"], job.get("trace")) if t)
                settings.log(f"{folder} {job['step']}: {text}")
                if self.batch:
                    self.error_folders.append(folder)
                    return True
                self.failed.emit(job["step"] or "", text)
                return False
            if job["broken"]:
                settings.log(f"{folder} {job['step']}: Rechnung auf dem Server abgebrochen "
                             f"(Ausgabe in polyqa_work/{folder}/job.log)")
                self.failed.emit("" if self.batch else (job["step"] or ""),
                                 f"{prefix}angehalten oder abgebrochen – „Ordner rechnen“ "
                                 "macht beim nächsten offenen Raster weiter")
                return False
            if not job["running"]:
                return True
            QThread.msleep(POLL_MS)

    @Slot()
    def run(self):
        try:
            for n, folder in enumerate(self.folders, 1):
                if self.cancelled:
                    break
                self.folder = folder
                prefix = f"Ordner {n}/{len(self.folders)} · {folder} · " if self.batch else ""
                steps = self.open_steps(folder) if self.batch and not self.fresh else self.steps
                if steps and not self.run_folder(folder, steps, prefix):
                    return
                if self.batch:
                    self.folder_done.emit(folder, transport.call(self.cfg, "state", folder=folder)["summary"])
        except Exception as exc:
            self.failed.emit("", str(exc))
            return
        self.finished.emit()


def add_field(form, label, text, hint, width, pick=False):
    edit = QLineEdit(text)
    edit.setMinimumWidth(width)
    line = edit
    if pick:
        edit.pick = QPushButton("wählen …")
        edit.pick.clicked.connect(lambda: pick_folder(edit))
        line = QWidget()
        row = QHBoxLayout(line)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(edit, 1)
        row.addWidget(edit.pick)
    note = QLabel(hint)
    note.setObjectName("hint")
    note.setWordWrap(True)
    note.setFixedWidth(width)
    note.setFixedHeight(note.heightForWidth(width))
    box = QVBoxLayout()
    box.setContentsMargins(0, 0, 0, 6)
    box.setSpacing(2)
    box.addWidget(line)
    box.addWidget(note)
    holder = QWidget()
    holder.setLayout(box)
    form.addRow(label, holder)
    return edit


def pick_folder(edit):
    chosen = QFileDialog.getExistingDirectory(edit, "Ordner wählen", edit.text())
    if chosen:
        edit.setText(chosen)


class Connection(QDialog):
    FIELDS = [("ssh_host", "Server",
               "benutzer@host oder ein Name aus ~/.ssh/config. Leer: polyqa läuft selbst auf dem "
               "Server und rechnet ohne ssh."),
              ("ssh_port", "Port", "Leer für 22."),
              ("ssh_key", "Schlüsseldatei",
               "Leer: ssh nimmt ~/.ssh/id_ed25519, id_rsa oder id_ecdsa. Heißt der Schlüssel anders, "
               "hier den vollen Pfad eintragen. Der Schlüssel darf keine Passphrase haben."),
              ("ssh_program", "ssh-Programm",
               "Leer: das ssh von Windows, fehlt es, das mitgelieferte im Ordner openssh. "
               "Sonst vollen Pfad zu ssh.exe eintragen."),
              ("server_python", "Python auf dem Server",
               "python3, wenn die Pakete installiert sind. Ohne Installation: "
               "/opt/polyqa/server/python3-polyqa."),
              ("server_script", "polyqa_server.py",
               "Pfad auf dem Server, z. B. /opt/polyqa/polyqa_server.py."),
              ("data_root", "Datenordner",
               "Auf dem Server. Jeder Unterordner mit .tif-Dateien wird links ein Eintrag."),
              ("out_root", "Ausgabeordner",
               "Auf dem Server. Leer für polyqa_out im Datenordner.")]
    PICK = ("data_root", "out_root")

    def __init__(self, cfg, parent):
        super().__init__(parent)
        self.setWindowTitle("Verbindung")
        self.cfg = cfg
        form = QFormLayout(self)
        self.edits = {}
        for key, label, hint in self.FIELDS:
            self.edits[key] = add_field(form, label, str(cfg[key] or ""), hint, 420,
                                        pick=key in self.PICK)
        self.edits["ssh_host"].textChanged.connect(self.local_changed)
        self.local_changed()
        self.note = QLabel("")
        self.note.setObjectName("muted")
        self.note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form.addRow(self.note)
        test = QPushButton("Verbindung testen")
        test.clicked.connect(self.test)
        form.addRow(test)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def local_changed(self):
        local = not self.edits["ssh_host"].text().strip()
        for key in self.PICK:
            self.edits[key].pick.setEnabled(local)

    def values(self):
        return {**self.cfg, **{key: self.edits[key].text().strip() for key, _, _ in self.FIELDS}}

    def test(self):
        self.note.setText("verbinde …")
        QApplication.processEvents()
        try:
            found = transport.call(self.values(), "discover")["folders"]
            self.note.setText(f"Verbindung steht, {len(found)} Ordner gefunden")
        except Exception as exc:
            self.note.setText(f"{first_line(str(exc))}\nganzer Fehler in {settings.log_path()}")


class Parameters(QDialog):
    FIELDS = [("target_res", "Zielauflösung in Meter",
               "Pixelgröße nach dem Downscale. Bisher 1 m. Gröber rechnet schneller, macht die "
               "Umrisse aber stufiger. Feinere Raster werden nie hochgerechnet."),
              ("min_hole_area", "Löcher schließen unter … m²",
               "Kleinere Löcher werden zugemacht, 4000 m² sind etwa 63 × 63 m. Prüfen bei "
               "„Löcher schließen“: Bleiben pixelige Mini-Löcher, Wert erhöhen; verschwinden echte "
               "Lücken, Wert senken."),
              ("max_deviation", "Größte Abweichung in Meter",
               "Wie weit die geglättete Linie höchstens vom Pixelumriss abweichen darf, bisher 3 m. "
               "Gilt für 99 % der Linie. Der Douglas-Wert wird je Ring automatisch in diesem Rahmen "
               "gesucht, aber nie kleiner als ein Pixel."),
              ("max_deviation_peak", "Ausreißer-Grenze in Meter",
               "So weit dürfen einzelne Stellen abweichen, etwa schmale Nadeln oder tiefe Kerben, ohne "
               "dass der ganze Ring ungeglättet bleibt. Standard 9 m, das Dreifache der Abweichung."),
              ("segment_length", "Stützpunktabstand in Meter",
               "Lange Kanten werden vor Chaikin in Stücke dieser Länge geteilt. Kürzer gibt engere "
               "Rundungen, länger weitere Bögen. Standard 6 m, das Doppelte der Abweichung."),
              ("chaikin_iterations", "Chaikin-Durchläufe",
               "Wie rund die Ecken werden. Bisher 2, mehr als 3 bringt laut alten Messungen nichts. "
               "Passt ein Ring nicht ins Budget, wird er mit weniger Durchläufen geglättet."),
              ("connectivity", "Connectedness",
               "4: Pixel hängen nur über Kanten zusammen (Standard). 8: auch über Ecken, das ergibt "
               "weniger, größere Teile."),
              ("nodata_fallback", "NoData-Ersatz",
               "Gilt nur für Raster ohne eingetragenen NoData-Wert und ohne Alphakanal. "
               "Leer: alle Pixel zählen als gültig."),
              ("crs_fallback", "CRS-Ersatz",
               "Gilt nur für Raster ohne Koordinatensystem, z. B. PNG mit nur einer World-Datei. "
               "Etwa EPSG:25832. Leer: solche Raster brechen beim Downscale mit Hinweis ab."),
              ("ram_limit_gb", "RAM-Grenze in GB",
               "Mehr Arbeitsspeicher bekommt die Rechnung auf dem Server nicht, sie bricht dann mit "
               "Meldung ab statt anderen Prozessen Speicher wegzunehmen. Leer: keine Grenze."),
              ("blacklist", "Ausschließen",
               "Reguläre Ausdrücke auf den Pfad im Datenordner, mit ; getrennt. Passende Dateien "
               "werden nicht gerechnet."),
              ("folder_pattern", "Muster für den Ordnernamen",
               "Regulärer Ausdruck. Jede Gruppe (?P<name>…) wird ein Attribut im GPKG."),
              ("preview_px", "Vorschau in Pixel",
               "Kantenlänge der Vorschaubilder. Größer ist schärfer, aber langsamer über die Leitung.")]

    def __init__(self, cfg, parent):
        super().__init__(parent)
        self.setWindowTitle("Parameter")
        self.cfg = cfg
        form = QFormLayout(self)
        self.edits = {}
        for key, label, hint in self.FIELDS:
            self.edits[key] = add_field(form, label, self.text(cfg[key]), hint, 420)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        reset = buttons.addButton("Standard", QDialogButtonBox.ResetRole)
        reset.clicked.connect(self.reset)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    @staticmethod
    def text(value):
        if isinstance(value, list):
            return "; ".join(value)
        return "" if value is None else str(value)

    def reset(self):
        for key, _, _ in self.FIELDS:
            self.edits[key].setText(self.text(settings.DEFAULTS[key]))

    def values(self):
        out = dict(self.cfg)
        for key, _, _ in self.FIELDS:
            text = self.edits[key].text().strip()
            if key in settings.NUMERIC:
                out[key] = float(text.replace(",", "."))
            elif key in settings.INTEGER:
                out[key] = int(text)
            elif key in ("nodata_fallback", "ram_limit_gb"):
                out[key] = float(text.replace(",", ".")) if text else None
            elif key == "blacklist":
                out[key] = [part.strip() for part in text.split(";") if part.strip()]
            else:
                out[key] = text
        return out


class Window(QWidget):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.steps = []
        self.labels = {}
        self.folders = []
        self.folder_stem = "_ordner"
        self.state = None
        self.folder_index = 0
        self.step_index = 0
        self.raster_index = 0
        self.token = 0
        self.thread = None
        self.error = ""
        self.logged = set()
        self.view = None
        self.view_key = None
        self.side_notes = {}
        self.syncing = False
        self.detail_token = 0
        self.detail_window = None
        self.detail_timer = QTimer(self)
        self.detail_timer.setSingleShot(True)
        self.detail_timer.setInterval(DETAIL_MS)
        self.detail_timer.timeout.connect(self.request_detail)
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(500)
        self.save_timer.timeout.connect(self.save_rails)
        self.cache = Path(tempfile.gettempdir()) / "polyqa_cache"
        self.cache.mkdir(exist_ok=True)
        self.rails = {}
        self.spot_index = -1
        self.trial_token = 0
        self.pick_token = 0
        self.pick_values = None
        self.pool = QThreadPool.globalInstance()
        self.signals = CallSignals()
        self.signals.done.connect(self.call_done)
        self.setWindowTitle("polyqa")
        self.resize(1360, 880)
        self.build()
        self.connect_server()
        if not settings.configured(self.cfg):
            QTimer.singleShot(0, self.edit_connection)

    def build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(16, 12, 16, 12)
        self.head_label = QLabel()
        self.head_label.setObjectName("muted")
        connection = QPushButton("Verbindung")
        connection.clicked.connect(self.edit_connection)
        params = QPushButton("Parameter")
        params.clicked.connect(self.edit_parameters)
        log = QPushButton("Log öffnen")
        log.setObjectName("quiet")
        log.clicked.connect(self.open_log)
        self.all_btn = QPushButton("alle Ordner rechnen")
        self.all_btn.clicked.connect(self.run_all)
        self.all_fresh = QCheckBox("neu rechnen")
        self.all_fresh.setToolTip("Aus: nur offene Schritte, fertige Ordner werden übersprungen. "
                                  "An: alle Ordner komplett neu.")
        head.addWidget(self.head_label)
        head.addStretch(1)
        head.addWidget(self.all_btn)
        head.addWidget(self.all_fresh)
        head.addSpacing(18)
        head.addWidget(log)
        head.addWidget(connection)
        head.addWidget(params)
        outer.addLayout(head)
        outer.addWidget(self.line())

        body = QSplitter(Qt.Horizontal)
        body.setHandleWidth(HANDLE)
        body.setChildrenCollapsible(False)
        self.splitter = body
        self.folder_layout = self.column(body, "rail", "Ordner")
        self.file_layout = self.column(body, "files", "Dateien")

        stage = QVBoxLayout()
        stage.setContentsMargins(0, 0, 0, 0)
        stage.setSpacing(0)
        self.tabs = QHBoxLayout()
        self.tabs.setContentsMargins(8, 0, 8, 0)
        self.tabs.setSpacing(0)
        stage.addLayout(self.tabs)
        stage.addWidget(self.line())
        title_row = QVBoxLayout()
        title_row.setContentsMargins(16, 14, 16, 10)
        title_row.setSpacing(2)
        self.title = QLabel()
        self.title.setObjectName("title")
        self.how = QLabel()
        self.how.setObjectName("how")
        title_row.addWidget(self.title)
        title_row.addWidget(self.how)
        stage.addLayout(title_row)

        pick_row = QHBoxLayout()
        pick_row.setContentsMargins(16, 0, 16, 12)
        self.raster_label = QLabel()
        self.raster_label.setObjectName("muted")
        self.prev_btn = QPushButton("‹")
        self.next_btn = QPushButton("›")
        self.prev_btn.setFixedWidth(34)
        self.next_btn.setFixedWidth(34)
        self.prev_btn.clicked.connect(lambda: self.step_raster(-1))
        self.next_btn.clicked.connect(lambda: self.step_raster(1))
        self.counter = QLabel()
        self.counter.setObjectName("muted")
        self.counter.setAlignment(Qt.AlignCenter)
        self.counter.setFixedWidth(64)
        self.mark_ok = QPushButton("✓ passt")
        self.mark_bad = QPushButton("✗ passt nicht")
        self.mark_ok.clicked.connect(lambda: self.mark("ok"))
        self.mark_bad.clicked.connect(lambda: self.mark("bad"))
        pick_row.addWidget(self.raster_label)
        pick_row.addStretch(1)
        pick_row.addWidget(self.mark_ok)
        pick_row.addWidget(self.mark_bad)
        pick_row.addSpacing(18)
        pick_row.addWidget(self.prev_btn)
        pick_row.addWidget(self.counter)
        pick_row.addWidget(self.next_btn)
        stage.addLayout(pick_row)

        spots = QHBoxLayout()
        spots.setContentsMargins(16, 0, 16, 10)
        spots.setSpacing(8)
        spot_prev = QPushButton("◀")
        spot_next = QPushButton("▶")
        for button, delta in ((spot_prev, -1), (spot_next, 1)):
            button.setFixedWidth(34)
            button.clicked.connect(lambda _=False, d=delta: self.step_spot(d))
        self.spot_label = QLabel()
        corner = QPushButton("eckigste Stelle")
        corner.clicked.connect(self.corner_spot)
        hint = QLabel("Doppelklick ins Bild zoomt dorthin")
        hint.setObjectName("muted")
        spots.addWidget(QLabel("Stellen:"))
        spots.addWidget(spot_prev)
        spots.addWidget(self.spot_label)
        spots.addWidget(spot_next)
        spots.addSpacing(10)
        spots.addWidget(corner)
        spots.addStretch(1)
        spots.addWidget(hint)
        self.spots_row = QWidget()
        self.spots_row.setLayout(spots)
        stage.addWidget(self.spots_row)

        twin = QHBoxLayout()
        twin.setContentsMargins(0, 0, 0, 0)
        twin.setSpacing(1)
        self.panes, self.pane_notes = {}, {}
        for side, caption in (("before", "vorher"), ("after", "nachher")):
            column = QVBoxLayout()
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(0)
            header = QHBoxLayout()
            header.setContentsMargins(14, 8, 14, 8)
            label = QLabel(caption)
            label.setObjectName("paneLabel")
            note = ElidedLabel()
            note.setObjectName("muted")
            note.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            header.addWidget(label)
            header.addSpacing(12)
            header.addWidget(note, 1)
            pane = Pane()
            pane.moved.connect(lambda p=pane: self.view_moved(p))
            pane.picked.connect(self.pick_pixel)
            column.addLayout(header)
            column.addWidget(pane, 1)
            holder = QWidget()
            holder.setLayout(column)
            twin.addWidget(holder, 1)
            self.panes[side], self.pane_notes[side] = pane, note
        stage.addLayout(twin, 1)
        stage.addWidget(self.line())

        self.gauges = QHBoxLayout()
        self.gauges.setContentsMargins(0, 0, 0, 0)
        self.gauges.setSpacing(1)
        holder = QWidget()
        holder.setLayout(self.gauges)
        stage.addWidget(holder)
        stage.addWidget(self.line())

        info = QHBoxLayout()
        info.setContentsMargins(16, 8, 16, 0)
        self.advice = QLabel()
        self.advice.setObjectName("advice")
        self.meta = QLabel()
        self.meta.setObjectName("muted")
        info.addWidget(self.advice)
        info.addStretch(1)
        info.addWidget(self.meta)
        stage.addLayout(info)

        trial = QHBoxLayout()
        trial.setContentsMargins(16, 8, 16, 0)
        trial.setSpacing(8)
        self.try_dev = QLineEdit()
        self.try_its = QLineEdit()
        for edit in (self.try_dev, self.try_its):
            edit.setObjectName("small")
            edit.setFixedWidth(56)
        try_btn = QPushButton("im Ausschnitt probieren")
        try_btn.clicked.connect(self.request_trial)
        self.trial_result = QLabel()
        self.trial_result.setObjectName("muted")
        self.adopt_btn = QPushButton("übernehmen")
        self.adopt_btn.setToolTip("Werte in die Parameter schreiben, Glätten und Merge für den Ordner neu rechnen")
        self.adopt_btn.clicked.connect(self.adopt_trial)
        trial.addWidget(QLabel("Probe:  Abweichung"))
        trial.addWidget(self.try_dev)
        trial.addWidget(QLabel("m   Chaikin-Durchläufe"))
        trial.addWidget(self.try_its)
        trial.addWidget(try_btn)
        trial.addWidget(self.trial_result, 1)
        trial.addWidget(self.adopt_btn)
        self.trial_row = QWidget()
        self.trial_row.setLayout(trial)
        stage.addWidget(self.trial_row)

        pick = QHBoxLayout()
        pick.setContentsMargins(16, 8, 16, 0)
        pick.setSpacing(8)
        self.pick_btn = QPushButton("NoData per Klick")
        self.pick_btn.setToolTip("Auf eine leere Stelle im Bild klicken; der Wert kommt aus der Originaldatei")
        self.pick_btn.clicked.connect(self.start_pick)
        self.pick_label = QLabel()
        self.pick_label.setObjectName("muted")
        self.pick_raster = QPushButton("diesen Raster")
        self.pick_raster.clicked.connect(lambda: self.set_nodata(False))
        self.pick_folder = QPushButton("ganzen Ordner")
        self.pick_folder.clicked.connect(lambda: self.set_nodata(True))
        self.pick_cancel = QPushButton("abbrechen")
        self.pick_cancel.clicked.connect(self.end_pick)
        self.pick_unset = QPushButton("Klick-Wert löschen")
        self.pick_unset.clicked.connect(self.unset_nodata)
        for widget in (self.pick_btn, self.pick_label, self.pick_raster, self.pick_folder, self.pick_cancel):
            pick.addWidget(widget)
        pick.addStretch(1)
        pick.addWidget(self.pick_unset)
        self.pick_row = QWidget()
        self.pick_row.setLayout(pick)
        stage.addWidget(self.pick_row)

        actions = QHBoxLayout()
        actions.setContentsMargins(16, 12, 16, 14)
        self.go = QPushButton("Ordner rechnen")
        self.go.setObjectName("go")
        self.go.clicked.connect(self.go_clicked)
        self.single = QPushButton("nur diesen Schritt")
        self.single.setObjectName("quiet")
        self.single.clicked.connect(self.run_single)
        self.progress = QLabel()
        self.progress.setObjectName("progress")
        self.progress.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.copy_btn = QPushButton("Fehler kopieren")
        self.copy_btn.setObjectName("quiet")
        self.copy_btn.setToolTip(f"Alle Fehler stehen auch in {settings.log_path()}")
        self.copy_btn.clicked.connect(self.copy_error)
        self.copy_btn.hide()
        actions.addWidget(self.go)
        actions.addWidget(self.single)
        actions.addStretch(1)
        actions.addWidget(self.progress)
        actions.addWidget(self.copy_btn)
        stage.addLayout(actions)

        holder = QWidget()
        holder.setLayout(stage)
        body.addWidget(holder)
        body.setStretchFactor(0, 0)
        body.setStretchFactor(1, 0)
        body.setStretchFactor(2, 1)
        rails = list(self.cfg.get("rail_widths") or settings.DEFAULTS["rail_widths"])
        body.setSizes(rails + [max(400, self.width() - sum(rails))])
        body.splitterMoved.connect(lambda *_: self.save_timer.start())
        outer.addWidget(body, 1)

    def save_rails(self):
        self.cfg["rail_widths"] = self.splitter.sizes()[:2]
        settings.save(self.cfg)

    def column(self, body, name, caption):
        inner = QWidget()
        inner.setObjectName(name)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(0)
        head = QLabel(caption)
        head.setObjectName("railHead")
        lay.addWidget(head)
        lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidget(inner)
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(RAIL_MIN)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body.addWidget(scroll)
        return lay

    def open_log(self):
        path = settings.log_path()
        path.touch()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def mark(self, value):
        current = self.state["review"].get(self.stem) if self.state else None
        self.pool.start(CallJob(0, "mark", self.cfg, "mark", self.signals, folder=self.folder["name"],
                                stem=self.stem, value="" if current == value else value))

    def set_status(self, text, full=""):
        self.progress.setText(text)
        self.error = full
        self.update_copy()

    def show_error(self, full):
        self.set_status(first_line(full), full)

    def error_detail(self):
        if self.error:
            return self.error
        payload = self.payload() if self.folders and self.steps else None
        if payload and payload.get("trace"):
            stem = self.folder_stem if self.step == "merge" else self.stem
            return f"{self.folder['name']} / {stem} / {self.labels[self.step]}\n\n{payload['trace']}"
        return ""

    def update_copy(self):
        self.copy_btn.setVisible(bool(self.error_detail()))

    def copy_error(self):
        QApplication.clipboard().setText(self.error_detail())

    def log_step_errors(self):
        for stem, by_step in self.state["metrics"].items():
            for step, payload in by_step.items():
                key = (self.folder["name"], stem, step, payload.get("trace"))
                if payload.get("trace") and key not in self.logged:
                    self.logged.add(key)
                    settings.log(f"{self.folder['name']} / {stem} / {step}\n{payload['trace']}")

    def line(self):
        frame = QFrame()
        frame.setObjectName("sep")
        frame.setFixedHeight(1)
        return frame

    @property
    def folder(self):
        return self.folders[self.folder_index] if self.folders else None

    @property
    def step(self):
        return self.steps[self.step_index][0] if self.steps else ""

    @property
    def stem(self):
        return self.folder["stems"][self.raster_index]

    def edit_connection(self):
        dialog = Connection(self.cfg, self)
        if dialog.exec() == QDialog.Accepted:
            self.cfg = dialog.values()
            settings.save(self.cfg)
            self.connect_server()

    def edit_parameters(self):
        dialog = Parameters(self.cfg, self)
        if dialog.exec() == QDialog.Accepted:
            self.cfg = dialog.values()
            settings.save(self.cfg)
            self.refresh()

    def ask(self, kind, command, **extra):
        self.token += 1
        self.pool.start(CallJob(self.token, kind, self.cfg, command, self.signals, **extra))
        return self.token

    def connect_server(self):
        out = self.cfg["out_root"] or "polyqa_out im Datenordner"
        host = self.cfg["ssh_host"] or "lokal"
        self.head_label.setText(f"{host}:{self.cfg['data_root']}   →   {out}"
                                if settings.configured(self.cfg) else "keine Verbindung eingerichtet")
        self.folders, self.state = [], None
        self.refresh()
        if settings.configured(self.cfg):
            self.set_status("verbinde …")
            self.ask("discover", "discover")

    def request_state(self):
        self.ask("state", "state", folder=self.folder["name"])

    def ask_state(self):
        self.state = None
        self.refresh()
        self.request_state()

    @Slot(int, str, object, str)
    def call_done(self, token, kind, payload, error):
        if kind == "detail":
            if token == self.detail_token and not error:
                self.show_detail(payload)
            return
        if kind == "trial":
            if token == self.trial_token:
                self.show_trial(payload, error)
            return
        if kind in ("pixel", "nodata"):
            if token == self.pick_token:
                self.show_pixel(payload, error) if kind == "pixel" else self.nodata_done(payload, error)
            return
        if token != self.token and kind != "mark":
            return
        if error:
            self.show_error(error)
            return
        if kind == "discover":
            self.set_status("")
            self.steps = payload["steps"]
            self.labels = {k: label for k, label, _ in payload["steps"]}
            self.folders = payload["folders"]
            self.folder_stem = payload["folder_stem"]
            self.folder_index = self.raster_index = 0
            if self.folders:
                self.ask_state()
            else:
                self.refresh()
        elif kind == "state":
            self.state = payload
            self.folder["summary"] = payload["summary"]
            self.log_step_errors()
            job = payload.get("job")
            if job and job["running"] and self.thread is None:
                self.start(job["steps"], fresh=False, attach=True)
                return
            if self.thread is None:
                self.step_index = self.first_open_step()
            self.refresh()
            self.load_previews()
        elif kind == "mark":
            if self.state:
                self.state["review"] = payload["review"]
                self.state["summary"] = payload["summary"]
                self.folder["summary"] = payload["summary"]
            self.refresh()
        elif kind == "stop":
            self.set_status("wird angehalten …")
        elif kind == "preview":
            if all(payload[side].get("png") for side in SIDES):
                self.preview_cache().write_text(json.dumps(payload))
            self.show_view(payload)

    def step_states(self):
        return self.state["steps"] if self.state else {}

    def open_steps(self):
        return [k for k, _, _ in self.steps if self.step_states().get(k) == "offen"]

    def first_open_step(self):
        for i, (key, _, _) in enumerate(self.steps):
            if self.step_states().get(key) != "fertig":
                return i
        return len(self.steps) - 1

    def payload(self):
        if not self.state:
            return None
        stem = self.folder_stem if self.step == "merge" else self.stem
        return self.state["metrics"].get(stem, {}).get(self.step)

    def pick_folder(self, index):
        self.folder_index = index
        self.spot_index = -1
        self.raster_index = 0
        self.set_status("")
        self.ask_state()

    def pick_step(self, index):
        self.step_index = index
        self.spot_index = -1
        self.refresh()
        self.load_previews()

    def step_raster(self, delta):
        self.pick_raster((self.raster_index + delta) % len(self.folder["stems"]))

    def pick_raster(self, index):
        self.raster_index = index
        self.spot_index = -1
        self.refresh()
        self.load_previews()

    def view_moved(self, source):
        if self.syncing or not self.view or not self.view.get("extent"):
            return
        self.syncing = True
        self.copy_view(source)
        self.syncing = False
        for pane in self.panes.values():
            pane.use_detail(False)
        self.detail_timer.start()

    def copy_view(self, source):
        center = source.mapToScene(source.viewport().rect().center())
        for pane in self.panes.values():
            if pane is not source:
                pane.setTransform(source.transform())
                pane.centerOn(center)

    def fit_panes(self):
        self.syncing = True
        for pane in self.panes.values():
            pane.fit()
        if self.view and self.view.get("extent"):
            self.copy_view(min(self.panes.values(), key=lambda pane: pane.transform().m11()))
        self.syncing = False

    def view_key_now(self):
        return (self.folder["name"], self.stem, self.step, int(self.cfg["preview_px"]))

    def preview_cache(self):
        name, stem, step, px = self.view_key_now()
        return self.cache / f"{name}_{stem}_{step}_{px}.json"

    def to_scene(self, x, y):
        left, bottom, right, top = self.view["extent"]
        w, h = self.view["size"]
        return (x - left) / (right - left) * w, (top - y) / (top - bottom) * h

    def to_geo(self, rect):
        left, bottom, right, top = self.view["extent"]
        w, h = self.view["size"]
        sx, sy = (right - left) / w, (top - bottom) / h
        return [left + rect.left() * sx, top - rect.bottom() * sy, left + rect.right() * sx, top - rect.top() * sy]

    def line_items(self, layers):
        items = []
        if not self.view or not self.view.get("extent"):
            return items
        left, bottom, right, top = self.view["extent"]
        w, h = self.view["size"]
        sx, sy = w / (right - left), h / (top - bottom)
        for layer in layers:
            xy = array("f")
            xy.frombytes(base64.b64decode(layer["xy"]))
            ox, oy = self.to_scene(*layer["origin"])
            path = QPainterPath()
            i = 0
            for n in layer["sizes"]:
                # one call per ring: thousands of lineTo calls corrupt None's refcount in PySide6 6.12 on Python 3.11
                path.addPolygon(QPolygonF([QPointF(ox + xy[2 * k] * sx, oy + xy[2 * k + 1] * sy)
                                           for k in range(i, i + n)]))
                i += n
            color, width, dash, z = LINE_STYLES[layer["style"]]
            pen = QPen(QColor(color), width, dash)
            pen.setCosmetic(True)
            item = QGraphicsPathItem(path)
            item.setPen(pen)
            item.setZValue(z)
            items.append(item)
        return items

    def show_view(self, view):
        key = self.view_key_now()
        had = any(pane.has_image() for pane in self.panes.values())
        fresh = key != self.view_key or not had
        if fresh:
            self.clear_trial()
            self.end_pick()
            self.spot_index = -1
            self.update_extras()
        self.view, self.view_key = view, key
        self.detail_token += 1
        self.detail_window = None
        self.side_notes = {}
        self.syncing = True
        for side in SIDES:
            pix = QPixmap()
            if view[side].get("png"):
                pix.loadFromData(base64.b64decode(view[side]["png"]))
            self.panes[side].show_base(pix)
            if not pix.isNull():
                view["size"] = (pix.width(), pix.height())
            self.side_notes[side] = view[side].get("note", "")
        for side in SIDES:
            self.panes[side].set_lines("base", self.line_items(view[side].get("lines", [])))
        self.syncing = False
        if fresh:
            self.fit_panes()
        self.update_notes()
        self.detail_timer.start()

    def request_detail(self):
        pane = self.panes["before"] if self.panes["before"].has_image() else self.panes["after"]
        if not self.view or not self.view.get("extent") or not pane.has_image():
            return
        if pane.transform().m11() <= 1.0:
            if self.detail_window:
                self.detail_window = None
                for p in self.panes.values():
                    p.show_detail(QPixmap(), QRectF())
            return
        rect = pane.visible()
        if rect.isEmpty():
            return
        window = [round(v, 3) for v in self.to_geo(rect)]
        if window == self.detail_window:
            for p in self.panes.values():
                p.use_detail(True)
            return
        self.detail_window = window
        self.detail_token += 1
        self.pool.start(CallJob(self.detail_token, "detail", self.cfg, "preview", self.signals,
                                folder=self.folder["name"], stem=self.stem, step=self.step,
                                window=",".join(f"{v:.3f}" for v in window)))

    def show_detail(self, payload):
        if not payload.get("extent") or not self.view:
            return
        x0, y0, x1, y1 = payload["extent"]
        left, top = self.to_scene(x0, y1)
        right, bottom = self.to_scene(x1, y0)
        rect = QRectF(left, top, right - left, bottom - top)
        for side in SIDES:
            pix = QPixmap()
            if payload[side].get("png"):
                pix.loadFromData(base64.b64decode(payload[side]["png"]))
            self.panes[side].show_detail(pix, rect)
            self.panes[side].set_lines("detail", self.line_items(payload[side].get("lines", [])))

    def update_notes(self):
        payload = self.payload() if self.folders and self.steps else None
        for side in SIDES:
            note = self.side_notes.get(side) or (payload[side] if payload else "")
            self.pane_notes[side].set_full(note)

    def clear(self, layout, keep):
        while layout.count() > keep:
            item = layout.takeAt(keep - 1 if keep else 0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()

    def fill_rail(self, layout, specs, active, on_pick):
        built = self.rails.get(id(layout))
        if built is None or built[0] != specs:
            self.clear(layout, 2)
            rows = []
            for index, (left, style, rights) in enumerate(specs):
                row = Row(left, style, rights)
                row.clicked.connect(lambda i=index: on_pick(i))
                layout.insertWidget(layout.count() - 1, row)
                rows.append(row)
            built = self.rails[id(layout)] = (specs, rows)
        for index, row in enumerate(built[1]):
            name = "rowActive" if index == active else "row"
            if row.objectName() != name:
                row.setObjectName(name)
                row.style().unpolish(row)
                row.style().polish(row)

    def build_folders(self):
        specs = []
        for folder in self.folders:
            s = folder["summary"]
            rights = [(f"{s['done']}/{s['total']}", "ok" if s["done"] == s["total"] else "folderDim")]
            if s["issues"]:
                rights.append((f"{s['issues']} !", "flag"))
            if s["bad"]:
                rights.append((f"{s['bad']} ✗", "flag"))
            specs.append((folder["name"], "folderName", rights))
        self.fill_rail(self.folder_layout, specs, self.folder_index, self.pick_folder)

    def file_status(self, stem):
        found = self.state["metrics"].get(stem, {})
        keys = [k for k, _, _ in self.steps if k != "merge"]
        if any(v.get("trace") for v in found.values()):
            return "Fehler", "flag"
        if any(v.get("flag") for v in found.values()):
            return "Prüfung", "flag"
        done = sum(k in found for k in keys)
        if done == len(keys):
            return "fertig", "ok"
        return ("offen", "folderDim") if done == 0 else (f"{done}/{len(keys)}", "folderDim")

    def build_files(self):
        specs = []
        sizes = self.folder.get("sizes") if self.folder else None
        head = "Dateien"
        if sizes:
            head += f"  ·  {len(sizes)}  ·  {human_size(sum(sizes))}"
        self.file_layout.itemAt(0).widget().setText(head)
        if self.folder and self.state:
            for index, stem in enumerate(self.folder["stems"]):
                mark = self.state["review"].get(stem)
                rights = [(human_size(sizes[index]), "size")] if sizes else []
                rights.append(self.file_status(stem))
                if mark:
                    rights.append(("✓", "ok") if mark == "ok" else ("✗", "flag"))
                specs.append((self.raster_name(index), "fileName", rights))
        self.fill_rail(self.file_layout, specs, self.raster_index, self.pick_raster)

    def build_tabs(self):
        self.clear(self.tabs, 0)
        found = {}
        if self.state and self.folders:
            stem_metrics = self.state["metrics"]
            found = {k: (stem_metrics.get(self.folder_stem if k == "merge" else self.stem) or {}).get(k)
                     for k, _, _ in self.steps}
        for s, (key, label, _) in enumerate(self.steps):
            done = found.get(key)
            tab = QPushButton(f"{s + 1}  {label}")
            tab.setObjectName("tabActive" if s == self.step_index else
                              "tabFlag" if done and done.get("flag") else
                              "tabDone" if done else "tab")
            tab.setCursor(Qt.PointingHandCursor)
            tab.clicked.connect(lambda _=False, i=s: self.pick_step(i))
            self.tabs.addWidget(tab)
        self.tabs.addStretch(1)

    def raster_name(self, index):
        depth = self.folder["stems"][index].count("__") + 1
        return "/".join(Path(self.folder["rasters"][index]).parts[-depth:])

    def update_marks(self):
        mark = self.state["review"].get(self.stem) if self.state and self.folders else None
        self.mark_ok.setObjectName("markOk" if mark == "ok" else "")
        self.mark_bad.setObjectName("markBad" if mark == "bad" else "")
        for button in (self.mark_ok, self.mark_bad):
            button.setEnabled(self.state is not None and bool(self.folders))
            button.style().unpolish(button)
            button.style().polish(button)

    def build_gauges(self, payload):
        while self.gauges.count():
            item = self.gauges.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for name, value, verdict in (payload["gauges"] if payload else [["", "", ""]] * 3):
            box = QVBoxLayout()
            box.setContentsMargins(16, 10, 16, 12)
            box.setSpacing(1)
            title = QLabel(name)
            title.setObjectName("gaugeName")
            number = QLabel(value)
            number.setObjectName("gaugeValue")
            number.setTextInteractionFlags(Qt.TextSelectableByMouse)
            number.setStyleSheet("color: #ab1f68;" if verdict == "flag" else "color: #10242e;")
            box.addWidget(title)
            box.addWidget(number)
            holder = QWidget()
            holder.setLayout(box)
            self.gauges.addWidget(holder, 1)

    def refresh(self):
        self.build_folders()
        self.build_files()
        self.build_tabs()
        self.update_marks()
        running = self.thread is not None
        self.all_btn.setEnabled(not running and bool(self.folders) and bool(self.steps))
        self.all_fresh.setEnabled(not running)
        self.update_extras()
        if not self.folders or not self.steps:
            self.title.setText("Keine Verbindung" if not settings.configured(self.cfg) else "Keine Ordner")
            self.how.setText("Über „Verbindung“ Serverskript und Datenordner eintragen.")
            self.build_gauges(None)
            self.go.setEnabled(False)
            self.single.setEnabled(False)
            self.update_copy()
            return
        key, label, how = self.steps[self.step_index]
        self.title.setText(label)
        self.how.setText(how)
        self.raster_label.setText(self.raster_name(self.raster_index))
        self.counter.setText(f"{self.raster_index + 1} / {len(self.folder['rasters'])}")
        payload = self.payload()
        self.build_gauges(payload)
        self.update_notes()
        state = self.step_states().get(key)
        if running:
            self.go.setText("anhalten")
        elif state == "flag" and self.open_steps():
            self.go.setText("trotzdem weiterrechnen")
        elif self.open_steps():
            self.go.setText("Ordner rechnen")
        else:
            self.go.setText("Ordner neu rechnen")
        self.go.setEnabled(running or self.state is not None)
        self.single.setEnabled(not running and self.state is not None)
        self.update_copy()

    def update_extras(self):
        payload = self.payload() if self.folders and self.steps else None
        smooth = self.step == "smooth" and payload is not None and not payload.get("trace")
        spots = (payload or {}).get("spots") or []
        self.spots_row.setVisible(smooth and bool(spots or payload.get("corner")))
        if self.spot_index >= len(spots):
            self.spot_index = -1
        if self.spot_index < 0:
            self.spot_label.setText(f"größte Abweichungen ({len(spots)})")
        else:
            spot = spots[self.spot_index]
            self.spot_label.setText(f"größte Abweichung {self.spot_index + 1} von {len(spots)}: "
                                    f"{decimal(spot['dev'])} m")
        self.trial_row.setVisible(smooth)
        self.adopt_btn.setEnabled(self.thread is None)
        self.update_pick()
        self.advice.setText((payload or {}).get("hint", ""))
        self.meta.setText(self.run_time(payload))

    def picking(self):
        return self.panes["before"].picking

    def own_nodata(self):
        found = (self.state or {}).get("nodata") or {}
        if self.stem in found:
            return self.stem, found[self.stem], "diesen Raster"
        if self.folder_stem in found:
            return self.folder_stem, found[self.folder_stem], "den Ordner"
        return None

    def update_pick(self):
        self.pick_row.setVisible(self.step in PICK_STEPS and self.state is not None)
        idle = self.thread is None
        chosen = self.picking() and self.pick_values is not None
        own = self.own_nodata() if self.state else None
        self.pick_btn.setEnabled(idle and not self.picking())
        self.pick_raster.setVisible(chosen)
        self.pick_folder.setVisible(chosen)
        self.pick_raster.setEnabled(idle)
        self.pick_folder.setEnabled(idle)
        self.pick_cancel.setVisible(self.picking())
        self.pick_unset.setVisible(own is not None and not self.picking())
        self.pick_unset.setEnabled(idle)
        if not self.picking():
            self.pick_label.setText(f"NoData per Klick für {own[2]}: {pixel_text(own[1])}" if own else "")

    def start_pick(self):
        self.pick_values = None
        self.pick_token += 1
        for pane in self.panes.values():
            pane.set_picking(True)
        self.pick_label.setText("In eine leere Stelle klicken")
        self.update_pick()

    def end_pick(self):
        self.pick_token += 1
        self.pick_values = None
        for pane in self.panes.values():
            pane.set_picking(False)
            pane.set_marker(None)
        self.update_pick()

    def pick_pixel(self, pos):
        if not self.view or not self.view.get("extent"):
            return
        left, bottom, right, top = self.view["extent"]
        w, h = self.view["size"]
        x, y = left + pos.x() * (right - left) / w, top - pos.y() * (top - bottom) / h
        for pane in self.panes.values():
            pane.set_marker(pos)
        self.pick_values = None
        self.pick_token += 1
        self.pick_label.setText("liest …")
        self.update_pick()
        self.pool.start(CallJob(self.pick_token, "pixel", self.cfg, "pixel", self.signals,
                                folder=self.folder["name"], stem=self.stem, at=f"{x:.6f},{y:.6f}"))

    def show_pixel(self, payload, error):
        if error:
            self.pick_label.setText("Lesen fehlgeschlagen, Details im Log")
            settings.log(f"Pixel lesen: {error}")
            return
        if payload["values"] is None:
            self.pick_label.setText("außerhalb des Rasters, nochmal klicken")
            return
        self.pick_values = payload["values"]
        self.pick_label.setText(f"Pixel {pixel_text(self.pick_values)}   als NoData für")
        self.update_pick()

    def set_nodata(self, whole_folder):
        value = ",".join(f"{v:g}" for v in self.pick_values)
        self.send_nodata(self.folder_stem if whole_folder else self.stem, value)

    def unset_nodata(self):
        own = self.own_nodata()
        if own:
            self.send_nodata(own[0], "")

    def send_nodata(self, key, value):
        self.pick_token += 1
        self.pick_label.setText("speichert …")
        self.pool.start(CallJob(self.pick_token, "nodata", self.cfg, "nodata", self.signals,
                                folder=self.folder["name"], stem=key, value=value))

    def nodata_done(self, payload, error):
        if error:
            self.pick_label.setText("Speichern fehlgeschlagen, Details im Log")
            settings.log(f"NoData per Klick: {error}")
            return
        self.state["nodata"] = payload["nodata"]
        self.end_pick()
        order = [k for k, _, _ in self.steps]
        self.drop_cache(self.folder["name"], order.index("grey"))
        self.start(order[order.index("grey"):], fresh=False)

    def run_time(self, payload):
        if not payload or payload.get("seconds") is None:
            return ""
        if self.step == "merge":
            return f"Rechenzeit {duration(payload['seconds'])}"
        total = sum(m[self.step].get("seconds") or 0 for m in self.state["metrics"].values() if self.step in m)
        return (f"Rechenzeit: dieser Raster {duration(payload['seconds'])}  ·  "
                f"{self.labels[self.step]} im Ordner {duration(total)}")

    def step_spot(self, delta):
        spots = (self.payload() or {}).get("spots") or []
        if not spots:
            return
        self.spot_index = (self.spot_index + delta) % len(spots) if self.spot_index >= 0 else \
            (0 if delta > 0 else len(spots) - 1)
        self.update_extras()
        self.zoom_to(spots[self.spot_index])

    def corner_spot(self):
        corner = (self.payload() or {}).get("corner")
        if corner:
            self.zoom_to(corner)

    def zoom_to(self, spot):
        if not self.view or not self.view.get("extent"):
            return
        self.drop_trial_lines()
        sx, sy = self.to_scene(spot["x"], spot["y"])
        left, _, right, _ = self.view["extent"]
        meters_per_px = (right - left) / self.view["size"][0]
        pane = self.panes["after"]
        span = SPOT_VIEW * float(self.cfg["max_deviation"]) / meters_per_px
        scale = max(1.0, min(pane.viewport().width(), pane.viewport().height()) / span)
        self.syncing = True
        pane.setTransform(QTransform.fromScale(scale, scale))
        pane.centerOn(sx, sy)
        self.syncing = False
        for p in self.panes.values():
            p.set_marker(QPointF(sx, sy))
        self.view_moved(pane)

    def request_trial(self):
        pane = self.panes["after"]
        if not self.view or not self.view.get("extent") or pane.transform().m11() <= 1.0:
            self.trial_result.setText("erst hineinzoomen oder eine Stelle wählen")
            return
        try:
            dev, its = number(self.try_dev.text()), int(number(self.try_its.text()))
        except ValueError:
            self.trial_result.setText("Zahlen prüfen")
            return
        if dev <= 0 or its < 1:
            self.trial_result.setText("Abweichung über 0, mindestens 1 Durchlauf")
            return
        window = ",".join(f"{v:.3f}" for v in self.to_geo(pane.visible()))
        self.trial_token += 1
        self.trial_result.setText("rechnet …")
        self.pool.start(CallJob(self.trial_token, "trial", dict(self.cfg, max_deviation=dev, chaikin_iterations=its),
                                "trial", self.signals, folder=self.folder["name"], stem=self.stem, window=window))

    def show_trial(self, payload, error):
        if error:
            self.trial_result.setText("Probe fehlgeschlagen, Details im Log")
            settings.log(f"Probe: {error}")
            return
        self.panes["after"].set_lines("trial", self.line_items(payload["lines"]))
        if payload["quantile"] is None:
            self.trial_result.setText("Probe: im Ausschnitt nichts geglättet")
        else:
            self.trial_result.setText(f"Probe (orange): 99 % {decimal(payload['quantile'], 2)} m  ·  "
                                      f"Spitze {decimal(payload['peak'], 2)} m")

    def adopt_trial(self):
        try:
            dev, its = number(self.try_dev.text()), int(number(self.try_its.text()))
        except ValueError:
            self.trial_result.setText("Zahlen prüfen")
            return
        self.cfg["max_deviation"], self.cfg["chaikin_iterations"] = dev, its
        settings.save(self.cfg)
        self.clear_trial()
        self.start(["smooth", "merge"], fresh=True)

    def clear_trial(self):
        self.drop_trial_lines()
        self.try_dev.setText(decimal(float(self.cfg["max_deviation"])))
        self.try_its.setText(str(self.cfg["chaikin_iterations"]))
        for pane in self.panes.values():
            pane.set_marker(None)

    def drop_trial_lines(self):
        self.trial_token += 1
        self.trial_result.setText("")
        for pane in self.panes.values():
            pane.set_lines("trial", [])

    def load_previews(self):
        cached = self.preview_cache()
        if cached.exists():
            view = json.loads(cached.read_text())
            if view.get("stamp") == (self.payload() or {}).get("written"):
                self.token += 1
                self.show_view(view)
                return
        if self.view_key != self.view_key_now():
            self.view, self.side_notes = None, {}
            self.detail_token += 1
            for pane in self.panes.values():
                pane.show_base(QPixmap())
            self.update_notes()
        self.ask("preview", "preview", folder=self.folder["name"], stem=self.stem, step=self.step)

    def drop_cache(self, name, from_index):
        keys = [k for k, _, _ in self.steps[from_index:]]
        for path in self.cache.glob(f"{name}_*"):
            if any(f"_{key}_" in path.name for key in keys):
                path.unlink()

    def go_clicked(self):
        if self.thread:
            self.worker.cancelled = True
            self.ask("stop", "stop", folder=self.worker.folder)
        else:
            self.run_folder()

    def run_folder(self):
        if self.open_steps():
            self.start(self.open_steps(), fresh=False)
        else:
            self.start([k for k, _, _ in self.steps], fresh=True)

    def run_single(self):
        self.start([self.step], fresh=True)

    def start(self, steps, fresh, attach=False):
        order = [k for k, _, _ in self.steps]
        if fresh:
            self.drop_cache(self.folder["name"], min(order.index(s) for s in steps))
        self.launch(Worker(self.cfg, [self.folder["name"]], steps, self.labels, fresh, attach))

    def run_all(self):
        fresh = self.all_fresh.isChecked()
        names = [f["name"] for f in self.folders]
        if fresh:
            for name in names:
                self.drop_cache(name, 0)
        self.launch(Worker(self.cfg, names, [k for k, _, _ in self.steps], self.labels, fresh, False,
                           batch=True))

    def launch(self, worker):
        self.thread = QThread()
        self.worker = worker
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.set_status)
        self.worker.step_done.connect(self.on_step_done)
        self.worker.folder_done.connect(self.on_folder_done)
        self.worker.failed.connect(self.on_failed)
        self.worker.finished.connect(self.on_finished)
        self.thread.start()
        self.refresh()

    @Slot(str, str, bool)
    def on_step_done(self, folder, step, flagged):
        if not self.folder or folder != self.folder["name"]:
            return
        self.step_index = [k for k, _, _ in self.steps].index(step)
        if flagged and not self.worker.batch:
            self.set_status("Prüfung schlägt an – weiter erst nach Klärung")
        self.request_state()

    @Slot(str, object)
    def on_folder_done(self, name, summary):
        for folder in self.folders:
            if folder["name"] == name:
                folder["summary"] = summary
        self.build_folders()

    @Slot(str, str)
    def on_failed(self, step, message):
        order = [k for k, _, _ in self.steps]
        if step in order:
            self.step_index = order.index(step)
            message = f"{self.labels[step]}: {message}"
        self.show_error(message)
        self.stop(keep_message=True)

    @Slot()
    def on_finished(self):
        if self.worker.batch:
            errors = ", ".join(self.worker.error_folders)
            if self.worker.cancelled:
                self.set_status("alle Ordner: angehalten")
            else:
                self.set_status(f"alle Ordner durch, Fehler in: {errors}" if errors else "alle Ordner durch")
            self.stop(keep_message=True)
            return
        self.stop(keep_message=self.progress.text().startswith("Prüfung"))

    def stop(self, keep_message=False):
        if self.thread:
            self.thread.quit()
            self.thread.wait()
            self.thread = None
        if not keep_message:
            self.set_status("")
        self.refresh()
        if self.folders:
            self.request_state()


def first_line(text):
    return next((line for line in text.splitlines() if line.strip()), text)


def pixel_text(values):
    return f"{values[0]:g}" if len(set(values)) == 1 else " · ".join(f"{v:g}" for v in values)


def decimal(value, digits=1):
    return f"{value:.{digits}f}".replace(".", ",")


def human_size(size):
    if size >= 1e9:
        return f"{decimal(size / 1e9)} GB"
    if size >= 1e6:
        return f"{size / 1e6:.0f} MB"
    return f"{size / 1e3:.0f} kB"


def duration(seconds):
    if seconds < 10:
        return f"{decimal(seconds)} s"
    if seconds < 90:
        return f"{seconds:.0f} s"
    if seconds < 5400:
        return f"{seconds / 60:.0f} min"
    return f"{seconds // 3600:.0f} h {seconds % 3600 / 60:.0f} min"


def number(text):
    return float(text.strip().replace(",", "."))


def launch():
    app = QApplication.instance() or QApplication([])
    cfg = transport.fill_local(settings.load())
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "polyqa.svg")))
    window = Window(cfg)
    window.show()
    return app, window

#!/usr/bin/env python3
"""
Minimal desktop pet — animated GIF from ./pet, pick a pet and a motion style.
Drag the pet to move. Right-click for settings. Tray icon to quit.
"""

from __future__ import annotations

import json
import math
import os
import random
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QCloseEvent,
    QColor,
    QFont,
    QFontMetrics,
    QImageReader,
    QMouseEvent,
    QMovie,
    QPainter,
    QPainterPath,
    QPen,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QSlider,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

APP_DIR = Path(__file__).resolve().parent
PETS_DIR = APP_DIR / "pet"
CONFIG_PATH = APP_DIR / "settings.json"
DEFAULT_PET_FILE = "cheetah.gif"

BEHAVIORS: tuple[tuple[str, str], ...] = (
    ("drift", "Drift — slow glide"),
    ("wander", "Wander — hops with pauses"),
    ("float", "Float — gentle bob"),
    ("walk", "Walk — left/right, turns at edges"),
    ("random", "Random — rotates motion styles"),
)


@dataclass
class Settings:
    pet_file: str = ""
    behavior: str = "drift"
    scale_percent: int = 90
    animation_speed_percent: int = 100
    flip_horizontal: bool = True

    @classmethod
    def load(cls) -> Settings:
        if CONFIG_PATH.is_file():
            try:
                data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                return cls(
                    pet_file=str(data.get("pet_file", "")) or default_pet_file(),
                    behavior=str(data.get("behavior", "drift")),
                    scale_percent=int(data.get("scale_percent", 90)),
                    animation_speed_percent=clamp_animation_speed_percent(
                        int(data.get("animation_speed_percent", 100))
                    ),
                    flip_horizontal=bool(data.get("flip_horizontal", True)),
                )
            except (json.JSONDecodeError, OSError, TypeError, ValueError):
                pass
        return cls(pet_file=default_pet_file(), behavior="drift")

    def save(self) -> None:
        CONFIG_PATH.write_text(
            json.dumps(asdict(self), indent=2),
            encoding="utf-8",
        )


def list_pet_gifs() -> list[Path]:
    if not PETS_DIR.is_dir():
        return []
    return sorted(PETS_DIR.glob("*.gif"), key=lambda p: p.name.lower())


def default_pet_file() -> str:
    gifs = list_pet_gifs()
    if not gifs:
        return ""
    preferred = PETS_DIR / DEFAULT_PET_FILE
    if preferred.is_file():
        return DEFAULT_PET_FILE
    return gifs[0].name


def gif_native_size(path: Path) -> QSize:
    reader = QImageReader(str(path))
    size = reader.size()
    if size.isValid() and size.width() > 0 and size.height() > 0:
        return size
    return QSize(64, 64)


def clamp_animation_speed_percent(value: int) -> int:
    return max(10, min(400, int(value)))


def scaled_pet_size(native: QSize, scale_percent: int) -> QSize:
    s = max(20, min(300, scale_percent)) / 100.0
    return QSize(
        max(1, int(round(native.width() * s))),
        max(1, int(round(native.height() * s))),
    )


def _win32_set_pet_window_visuals(window: QWidget) -> None:
    """Disable Win11 DWM rounding/backdrop so the frameless pet has no visible box."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        hwnd = int(window.winId())
    except (AttributeError, TypeError, ValueError):
        return
    if not hwnd:
        return

    DWMWA_WINDOW_CORNER_PREFERENCE = 33
    DWMWCP_DONOTROUND = 1
    DWMWA_SYSTEMBACKDROP_TYPE = 38
    DWMSBT_NONE = 1

    dwm = ctypes.windll.dwmapi
    dwm.DwmSetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    dwm.DwmSetWindowAttribute.restype = wintypes.HRESULT

    def _set_int(attr: int, value: int) -> None:
        v = ctypes.c_int(value)
        dwm.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(attr),
            ctypes.byref(v),
            ctypes.sizeof(v),
        )

    for attr, value in (
        (DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_DONOTROUND),
        (DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_NONE),
    ):
        try:
            _set_int(attr, value)
        except OSError:
            pass


def clamp_top_left(pos: QPoint, screen: QRect, size: QSize) -> QPoint:
    pw = max(1, size.width())
    ph = max(1, size.height())
    max_x = screen.left() + max(0, screen.width() - pw)
    max_y = screen.top() + max(0, screen.height() - ph)
    return QPoint(
        min(max(pos.x(), screen.left()), max_x),
        min(max(pos.y(), screen.top()), max_y),
    )


def _format_display_name(name: str) -> str:
    """rekha -> Rekha, john.doe -> John Doe"""
    s = name.strip()
    if not s:
        return "Friend"
    for sep in (".", "_", "-"):
        s = s.replace(sep, " ")
    return s.title()


def windows_username() -> str:
    """Best-effort Windows / OS login name for greetings."""
    name = os.environ.get("USERNAME") or os.environ.get("USER")
    if name:
        return _format_display_name(name)
    try:
        import getpass

        return _format_display_name(getpass.getuser())
    except (OSError, KeyError):
        return "Friend"


def startup_greeting(name: str) -> str:
    hour = datetime.now().hour
    if 5 <= hour < 12:
        options = (
            f"Good morning, {name}!",
            f"Morning, {name} — your desk buddy is here.",
        )
    elif hour < 17:
        options = (
            f"Hey, {name}!",
            f"Hello, {name}! Nice to see you.",
        )
    else:
        options = (
            f"Good evening, {name}!",
            f"Hey, {name} — still going strong?",
        )
    return random.choice(options)


class SpeechBubble(QWidget):
    """Small bubble above the pet for startup greetings."""

    hidden = pyqtSignal()

    _MAX_TEXT_W = 210
    _PAD_X = 12
    _PAD_Y = 9
    _TAIL_H = 8
    _RADIUS = 10

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text = ""
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._font = QFont("Segoe UI", 9)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._expire)

    def show_message(self, text: str, duration_ms: int = 5000) -> None:
        self._text = text.strip()
        if not self._text:
            return
        self._hide_timer.stop()
        self.setFixedSize(self._measure())
        self.show()
        self.raise_()
        self.update()
        self._hide_timer.start(max(2000, duration_ms))

    def _measure(self) -> QSize:
        fm = QFontMetrics(self._font)
        text_rect = fm.boundingRect(
            QRect(0, 0, self._MAX_TEXT_W, 2000),
            int(Qt.TextFlag.TextWordWrap),
            self._text,
        )
        w = text_rect.width() + self._PAD_X * 2
        h = text_rect.height() + self._PAD_Y * 2 + self._TAIL_H
        return QSize(max(56, w + 4), max(36, h + 4))

    def _expire(self) -> None:
        self.hide()
        self.hidden.emit()

    def paintEvent(self, event) -> None:  # noqa: ANN001
        if not self._text:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setFont(self._font)

        fm = QFontMetrics(self._font)
        text_rect = fm.boundingRect(
            QRect(0, 0, self._MAX_TEXT_W, 2000),
            int(Qt.TextFlag.TextWordWrap),
            self._text,
        )
        body = QRect(
            2,
            2,
            text_rect.width() + self._PAD_X * 2,
            text_rect.height() + self._PAD_Y * 2,
        )
        tail_mid = body.center().x()
        tail_w = 12

        path = QPainterPath()
        path.addRoundedRect(QRectF(body), self._RADIUS, self._RADIUS)
        path.moveTo(tail_mid - tail_w // 2, body.bottom())
        path.lineTo(tail_mid, body.bottom() + self._TAIL_H)
        path.lineTo(tail_mid + tail_w // 2, body.bottom())
        path.closeSubpath()

        painter.setPen(QPen(QColor(0, 0, 0, 35), 1))
        painter.setBrush(QBrush(QColor(255, 255, 255, 235)))
        painter.drawPath(path)

        painter.setPen(QColor(28, 28, 32))
        painter.drawText(
            body.adjusted(self._PAD_X, self._PAD_Y, -self._PAD_X, -self._PAD_Y),
            int(Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap),
            self._text,
        )


class PetCanvas(QWidget):
    def __init__(
        self,
        gif_path: Path,
        scale_percent: int = 100,
        animation_speed_percent: int = 100,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._flip = False
        self._scale_percent = scale_percent
        self._animation_speed_percent = animation_speed_percent
        self._movie = QMovie(str(gif_path), parent=self)
        self._movie.setCacheMode(QMovie.CacheMode.CacheAll)
        self._movie.setSpeed(clamp_animation_speed_percent(animation_speed_percent))
        self._apply_size(gif_path)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setStyleSheet("background: transparent; border: none; outline: none;")
        self._movie.frameChanged.connect(self.update)
        self._movie.start()

    def _apply_size(self, gif_path: Path) -> None:
        native = gif_native_size(gif_path)
        scaled = scaled_pet_size(native, self._scale_percent)
        self._dw = scaled.width()
        self._dh = scaled.height()
        self._movie.setScaledSize(scaled)
        self.setFixedSize(self._dw, self._dh)

    def set_pet(
        self,
        gif_path: Path,
        scale_percent: int,
        animation_speed_percent: int,
    ) -> None:
        self._scale_percent = scale_percent
        self._animation_speed_percent = animation_speed_percent
        self._movie.stop()
        self._movie.setFileName(str(gif_path))
        self._movie.setCacheMode(QMovie.CacheMode.CacheAll)
        self._movie.setSpeed(clamp_animation_speed_percent(animation_speed_percent))
        self._apply_size(gif_path)
        self.setStyleSheet("background: transparent; border: none; outline: none;")
        self._movie.start()

    def set_flip_horizontal(self, flip: bool) -> None:
        if flip != self._flip:
            self._flip = flip
            self.update()

    def paintEvent(self, event) -> None:  # noqa: ANN001
        pm = self._movie.currentPixmap()
        if pm.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        if self._flip:
            painter.translate(self.width(), 0)
            painter.scale(-1, 1)
        painter.drawPixmap(0, 0, pm)


class Motion:
    def __init__(self, behavior: str) -> None:
        self.behavior = behavior
        self._sub = behavior if behavior != "random" else random.choice(
            ("drift", "wander", "float", "walk")
        )
        self._next_sub_change_ms = random.randint(55_000, 110_000)
        self._accum_sub = 0
        self._vx = random.uniform(-18, 18)
        self._vy = random.uniform(-12, 12)
        self._impulse_in = random.randint(1800, 4200)
        self._wander_phase = "idle"
        self._wander_timer = random.randint(2500, 7000)
        self._wander_tx = 0
        self._wander_ty = 0
        self._wander_sx = 0.0
        self._wander_sy = 0.0
        self._wander_progress = 0.0
        self._wander_duration_ms = 4000
        self._float_t = random.random() * math.tau
        self._float_x_anchor = 0.0
        self._bob_t = random.random() * math.tau
        self._walk_dir = random.choice([-1, 1])
        self._walk_speed = 50.0
        self._walk_base_y: int | None = None

    def _is_walk_sub(self) -> bool:
        return self._sub == "walk"

    def set_behavior(self, behavior: str) -> None:
        self.behavior = behavior
        self._sub = behavior if behavior != "random" else random.choice(
            ("drift", "wander", "float", "walk")
        )
        self._next_sub_change_ms = random.randint(55_000, 110_000)
        self._accum_sub = 0
        self._wander_phase = "idle"
        self._wander_timer = random.randint(2500, 7000)
        self._wander_progress = 0.0
        if self._is_walk_sub():
            self._walk_base_y = None
            self._walk_dir = random.choice([-1, 1])

    def sync_walk_baseline_from_pos(self, pos: QPoint) -> None:
        if self._is_walk_sub():
            self._walk_base_y = pos.y()

    def sprite_flip_for_canvas(self, base_flip: bool) -> bool:
        """Mirror when walking left so the pet appears to turn around."""
        if not self._is_walk_sub():
            return base_flip
        return base_flip != (self._walk_dir < 0)

    def tick(
        self,
        dt_ms: int,
        pos: QPoint,
        screen: QRect,
        pet: QSize,
        *,
        user_dragging: bool,
    ) -> QPoint:
        if user_dragging:
            return pos

        if self.behavior == "random":
            self._accum_sub += dt_ms
            if self._accum_sub >= self._next_sub_change_ms:
                self._accum_sub = 0
                self._next_sub_change_ms = random.randint(55_000, 110_000)
                self._sub = random.choice(("drift", "wander", "float", "walk"))
                self._wander_phase = "idle"
                self._wander_timer = random.randint(2500, 7000)
                if self._is_walk_sub():
                    self._walk_base_y = None
                    self._walk_dir = random.choice([-1, 1])

        sub = self._sub
        if sub == "walk":
            bob_y = 0
        else:
            self._bob_t += dt_ms / 2200.0 * math.tau
            bob_y = int(round(2.4 * math.sin(self._bob_t)))

        x, y = float(pos.x()), float(pos.y())
        L, T, R, B = screen.left(), screen.top(), screen.right(), screen.bottom()
        pw, ph = pet.width(), pet.height()
        max_x = R - pw + 1
        max_y = B - ph + 1

        if sub == "drift":
            self._impulse_in -= dt_ms
            if self._impulse_in <= 0:
                self._impulse_in = random.randint(2200, 5200)
                self._vx += random.uniform(-14, 14)
                self._vy += random.uniform(-10, 10)
            cap = 22.0
            self._vx = max(-cap, min(cap, self._vx))
            self._vy = max(-cap, min(cap, self._vy))
            x += self._vx * (dt_ms / 1000.0)
            y += self._vy * (dt_ms / 1000.0)
        elif sub == "wander":
            if self._wander_phase == "idle":
                self._wander_timer -= dt_ms
                if self._wander_timer <= 0:
                    if max_x >= L and max_y >= T:
                        self._wander_tx = random.randint(L, max_x)
                        self._wander_ty = random.randint(T, max_y)
                    else:
                        self._wander_tx, self._wander_ty = L, T
                    self._wander_sx, self._wander_sy = x, y
                    self._wander_phase = "move"
                    self._wander_progress = 0.0
                    self._wander_duration_ms = random.randint(5200, 11_000)
            else:
                self._wander_progress += dt_ms / float(self._wander_duration_ms)
                t = min(1.0, self._wander_progress)
                smooth = t * t * (3 - 2 * t)
                x = self._wander_sx + (self._wander_tx - self._wander_sx) * smooth
                y = self._wander_sy + (self._wander_ty - self._wander_sy) * smooth
                if self._wander_progress >= 1.0:
                    x, y = float(self._wander_tx), float(self._wander_ty)
                    self._wander_phase = "idle"
                    self._wander_timer = random.randint(4000, 12_000)
        elif sub == "walk":
            if self._walk_base_y is None:
                self._walk_base_y = int(round(y))
            self._walk_base_y = min(max(self._walk_base_y, T), max_y)
            x += self._walk_dir * self._walk_speed * (dt_ms / 1000.0)
            y = float(self._walk_base_y)
        else:
            self._float_t += dt_ms / 2800.0 * math.tau
            self._float_x_anchor += random.uniform(-3, 3) * (dt_ms / 1000.0)
            self._float_x_anchor = max(-14, min(14, self._float_x_anchor))
            x += self._float_x_anchor * (dt_ms / 1000.0)
            y += 10.0 * math.sin(self._float_t) * (dt_ms / 1000.0)

        nx = int(round(x))
        ny = int(round(y)) + bob_y

        if sub == "walk":
            if nx < L:
                nx = L
                self._walk_dir = 1
            elif nx > max_x:
                nx = max_x
                self._walk_dir = -1
            if self._walk_base_y is not None:
                ny = min(max(self._walk_base_y, T), max_y)
            else:
                ny = min(max(ny, T), max_y)
        elif sub == "drift":
            if nx < L:
                nx = L
                self._vx = abs(self._vx) * random.uniform(0.35, 0.85) + random.uniform(2, 8)
            if ny < T:
                ny = T
                self._vy = abs(self._vy) * random.uniform(0.35, 0.85) + random.uniform(2, 6)
            if nx > max_x:
                nx = max_x
                self._vx = -abs(self._vx) * random.uniform(0.35, 0.85) - random.uniform(2, 8)
            if ny > max_y:
                ny = max_y
                self._vy = -abs(self._vy) * random.uniform(0.35, 0.85) - random.uniform(2, 6)
        else:
            if nx < L:
                nx = L
            if ny < T:
                ny = T
            if nx > max_x:
                nx = max_x
            if ny > max_y:
                ny = max_y

        return clamp_top_left(QPoint(nx, ny), screen, pet)


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Desktop pet")
        self.resize(400, 250)

        self._pet = QComboBox()
        gifs = list_pet_gifs()
        for p in gifs:
            self._pet.addItem(p.name, userData=p.name)
        idx = self._pet.findData(
            settings.pet_file,
            Qt.ItemDataRole.UserRole,
            Qt.MatchFlag.MatchExactly,
        )
        self._pet.setCurrentIndex(max(0, idx))

        self._behavior = QComboBox()
        for key, label in BEHAVIORS:
            self._behavior.addItem(label, userData=key)
        bi = self._behavior.findData(
            settings.behavior,
            Qt.ItemDataRole.UserRole,
            Qt.MatchFlag.MatchExactly,
        )
        self._behavior.setCurrentIndex(max(0, bi))

        self._scale = QSlider(Qt.Orientation.Horizontal)
        self._scale.setRange(20, 200)
        self._scale.setValue(settings.scale_percent)
        self._scale_label = QLabel(f"{settings.scale_percent}%")
        self._scale.valueChanged.connect(
            lambda v: self._scale_label.setText(f"{v}%")
        )

        self._anim_speed = QSlider(Qt.Orientation.Horizontal)
        self._anim_speed.setRange(10, 400)
        self._anim_speed.setValue(
            clamp_animation_speed_percent(settings.animation_speed_percent)
        )
        self._anim_speed_label = QLabel()
        self._anim_speed.valueChanged.connect(self._update_anim_speed_label)
        self._update_anim_speed_label(self._anim_speed.value())

        self._flip = QCheckBox("Mirror pet (horizontal)")
        self._flip.setChecked(settings.flip_horizontal)

        form = QFormLayout()
        form.addRow("Pet", self._pet)
        form.addRow("Motion", self._behavior)
        form.addRow("Size", self._slider_row(self._scale, self._scale_label))
        form.addRow("Animation speed", self._slider_row(self._anim_speed, self._anim_speed_label))
        form.addRow("", self._flip)

        hint = QLabel(
            "Add .gif files to the pet/ folder.\n"
            "Use transparent GIFs for no background box."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #666;")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        root = QVBoxLayout(self)
        root.addLayout(form)
        root.addWidget(hint)
        root.addWidget(buttons)

    def _slider_row(self, slider: QSlider, label: QLabel) -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(slider, 1)
        lay.addWidget(label)
        return row

    def _update_anim_speed_label(self, value: int) -> None:
        v = int(value)
        if v < 100:
            self._anim_speed_label.setText(f"{v}% (slower)")
        elif v > 100:
            self._anim_speed_label.setText(f"{v}% (faster)")
        else:
            self._anim_speed_label.setText("100% (GIF default)")

    def result_settings(self) -> Settings:
        pet = self._pet.currentData(Qt.ItemDataRole.UserRole)
        beh = self._behavior.currentData(Qt.ItemDataRole.UserRole)
        return Settings(
            pet_file=str(pet or ""),
            behavior=str(beh or "drift"),
            scale_percent=int(self._scale.value()),
            animation_speed_percent=clamp_animation_speed_percent(
                int(self._anim_speed.value())
            ),
            flip_horizontal=self._flip.isChecked(),
        )


class PetWindow(QWidget):
    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self._settings = settings
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setObjectName("petRoot")
        self.setStyleSheet(
            "#petRoot { background: transparent; border: none; outline: none; }"
        )

        gifs = list_pet_gifs()
        if not gifs:
            QMessageBox.critical(
                None,
                "Desktop pet",
                f"No GIF files in:\n{PETS_DIR}\n\nAdd .gif pets to that folder.",
            )
            sys.exit(1)

        path = PETS_DIR / settings.pet_file
        if not path.is_file():
            path = PETS_DIR / default_pet_file()
            if not path.is_file():
                path = gifs[0]
            settings.pet_file = path.name

        self._canvas = PetCanvas(
            path,
            settings.scale_percent,
            settings.animation_speed_percent,
            parent=self,
        )
        self._bubble = SpeechBubble(self)
        self._bubble.hide()
        self._bubble.hidden.connect(self._on_bubble_hidden)
        self._greeted = False
        self._sync_layout()

        self._drag_offset: QPoint | None = None
        self._user_dragging = False
        self._motion = Motion(settings.behavior)
        self._canvas.set_flip_horizontal(
            self._motion.sprite_flip_for_canvas(settings.flip_horizontal)
        )
        self._canvas.installEventFilter(self)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start(33)

        self._place_initial()

        QTimer.singleShot(800, self._show_startup_greeting)

    def _canvas_screen_pos(self) -> QPoint:
        return self.mapToGlobal(self._canvas.pos())

    def _set_canvas_screen_pos(self, screen_pos: QPoint) -> None:
        self.move(screen_pos - self._canvas.pos())

    def _clamp_canvas_screen_pos(self, canvas_pos: QPoint) -> QPoint:
        geo = self._work_area()
        win_size = QSize(max(1, self.width()), max(1, self.height()))
        win_pos = canvas_pos - self._canvas.pos()
        clamped_win = clamp_top_left(win_pos, geo, win_size)
        return clamped_win + self._canvas.pos()

    def _sync_layout(self) -> None:
        anchor = self._canvas_screen_pos()
        cw = max(1, self._canvas.width())
        ch = max(1, self._canvas.height())
        if self._bubble.isVisible():
            bw = max(1, self._bubble.width())
            bh = max(1, self._bubble.height())
            self._bubble.move(max(0, (cw - bw) // 2), 0)
            self._canvas.move(0, bh)
            self.resize(max(cw, bw), bh + ch)
        else:
            self._canvas.move(0, 0)
            self.resize(cw, ch)
        self._set_canvas_screen_pos(anchor)

    def _show_startup_greeting(self) -> None:
        if self._greeted:
            return
        self._greeted = True
        self._bubble.show_message(startup_greeting(windows_username()))
        self._sync_layout()

    def _on_bubble_hidden(self) -> None:
        self._sync_layout()

    def showEvent(self, event) -> None:  # noqa: ANN001
        super().showEvent(event)
        _win32_set_pet_window_visuals(self)

    def _work_area(self) -> QRect:
        scr = self.screen()
        if scr is None:
            scr = QApplication.primaryScreen()
        if scr is None:
            return QRect(0, 0, 800, 600)
        return scr.availableGeometry()

    def _place_initial(self) -> None:
        geo = self._work_area()
        sz = self.size()
        max_x = geo.left() + max(0, geo.width() - sz.width())
        max_y = geo.top() + max(0, geo.height() - sz.height())
        self.move(
            random.randint(geo.left(), max(geo.left(), max_x)),
            random.randint(geo.top(), max(geo.top(), max_y)),
        )

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is not self._canvas:
            return super().eventFilter(watched, event)

        et = event.type()
        if et == QEvent.Type.MouseButtonPress:
            me = event
            if isinstance(me, QMouseEvent) and me.button() == Qt.MouseButton.LeftButton:
                self._user_dragging = True
                self._drag_offset = me.globalPosition().toPoint() - self.frameGeometry().topLeft()
                self._canvas.grabMouse()
                return True
            if isinstance(me, QMouseEvent) and me.button() == Qt.MouseButton.RightButton:
                self.contextMenuEvent(me)
                return True
        elif et == QEvent.Type.MouseMove:
            me = event
            if (
                isinstance(me, QMouseEvent)
                and self._drag_offset is not None
                and me.buttons() & Qt.MouseButton.LeftButton
            ):
                geo = self._work_area()
                p = me.globalPosition().toPoint() - self._drag_offset
                self.move(clamp_top_left(p, geo, self.size()))
                return True
        elif et == QEvent.Type.MouseButtonRelease:
            me = event
            if isinstance(me, QMouseEvent) and me.button() == Qt.MouseButton.LeftButton:
                self._user_dragging = False
                self._drag_offset = None
                if QWidget.mouseGrabber() is self._canvas:
                    self._canvas.releaseMouse()
                self._motion.sync_walk_baseline_from_pos(self._canvas_screen_pos())
                return True
        elif et == QEvent.Type.ContextMenu:
            self.contextMenuEvent(event)
            return True

        return super().eventFilter(watched, event)

    def _on_tick(self) -> None:
        geo = self._work_area()
        pet = QSize(max(1, self._canvas.width()), max(1, self._canvas.height()))
        canvas_pos = self._canvas_screen_pos()
        new_canvas_pos = self._motion.tick(
            33,
            canvas_pos,
            geo,
            pet,
            user_dragging=self._user_dragging,
        )
        self._canvas.set_flip_horizontal(
            self._motion.sprite_flip_for_canvas(self._settings.flip_horizontal)
        )
        if not self._user_dragging:
            self._set_canvas_screen_pos(self._clamp_canvas_screen_pos(new_canvas_pos))

    def apply_settings(self, s: Settings) -> None:
        path = PETS_DIR / s.pet_file
        if not path.is_file():
            return
        self._settings = s
        self._canvas.set_pet(
            path,
            s.scale_percent,
            s.animation_speed_percent,
        )
        self._sync_layout()
        self._motion.set_behavior(s.behavior)
        self._canvas.set_flip_horizontal(
            self._motion.sprite_flip_for_canvas(s.flip_horizontal)
        )
        self._set_canvas_screen_pos(
            self._clamp_canvas_screen_pos(self._canvas_screen_pos())
        )

    def open_settings(self) -> None:
        dlg = SettingsDialog(self._settings, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new_s = dlg.result_settings()
            new_s.save()
            self.apply_settings(new_s)

    def contextMenuEvent(self, event) -> None:  # noqa: ANN001
        global_pos = (
            event.globalPosition().toPoint()
            if hasattr(event, "globalPosition")
            else event.globalPos()
        )
        menu = QMenu(self)
        act_settings = QAction("Choose pet & motion…", self)
        act_settings.triggered.connect(self.open_settings)
        act_quit = QAction("Quit", self)
        act_quit.triggered.connect(QApplication.quit)
        menu.addAction(act_settings)
        menu.addSeparator()
        menu.addAction(act_quit)
        menu.exec(global_pos)

    def closeEvent(self, event: QCloseEvent) -> None:
        event.ignore()
        self.hide()


def main() -> None:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    PETS_DIR.mkdir(parents=True, exist_ok=True)
    settings = Settings.load()

    win = PetWindow(settings)

    tray = QSystemTrayIcon(app)
    tray.setToolTip("Desktop pet")
    menu = QMenu()
    act_settings = QAction("Choose pet & motion…")
    act_settings.triggered.connect(win.open_settings)
    act_show = QAction("Show pet")
    act_show.triggered.connect(win.show)
    act_quit = QAction("Quit")
    act_quit.triggered.connect(app.quit)
    menu.addAction(act_settings)
    menu.addAction(act_show)
    menu.addSeparator()
    menu.addAction(act_quit)
    tray.setContextMenu(menu)
    tray.show()

    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

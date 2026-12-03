import math
import os
import sys
import threading
import winsound
import wave
import struct
import time
import winreg
from datetime import datetime
from pathlib import Path

import psutil
from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QLockFile,
    Property,
    QPropertyAnimation,
    QSettings,
    QTimer,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGraphicsOpacityEffect,
    QLabel,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QSpinBox,
    QSystemTrayIcon,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from media_worker import MediaWorker
from notification_manager import NotificationManager
from activity_manager import ActivityManager

# Island dimensions
ISLAND_WIDTH = 400
COLLAPSED_WIDTH = 300
COLLAPSED_HEIGHT = 48
EXPANDED_HEIGHT = 270
SYSTEM_EXPANDED_HEIGHT = 180

def get_expanded_height(view_name):
    if view_name == "system":
        return SYSTEM_EXPANDED_HEIGHT
    return EXPANDED_HEIGHT

# Shared modern dark-glass island appearance

def get_island_style(expanded=False):
    corner_radius = 20 if expanded else 24
    return f"""
        IslandFrame {{
            background-color: qlineargradient(
                x1: 0, y1: 0,
                x2: 1, y2: 1,
                stop: 0 #25354A,
                stop: 0.55 #172331,
                stop: 1 #111923
            );
            border: 1px solid #40536B;
            border-radius: {corner_radius}px;
        }}
    """
settings = QSettings(
    "WindowsDynamicIsland",
    "DynamicIsland",
)

class ActivityClockLabel(QLabel):
    clicked = Signal()
    def __init__(self, parent=None):
        super().__init__(parent)
        self.normal_color = QColor("#FFFFFF")
        self.hover_color = QColor("#A9D1FF")
        self.current_color = self.normal_color
        self.hover_animation = QPropertyAnimation(
            self, b"hoverColor", self
        )
        self.hover_animation.setDuration(180)
        self.hover_animation.setEasingCurve(
            QEasingCurve.Type.OutQuad
        )
    def get_hover_color(self):
        return self.current_color
    def set_hover_color(self, color):
        self.current_color = color
        self.setStyleSheet(
            f"color: {color.name()};"
            "background-color: transparent;"
            "font-size: 16px;"
            "font-weight: bold;"
        )
    hoverColor = Property(
        QColor,
        get_hover_color,
        set_hover_color,
    )
    def enterEvent(self, event):
        self.hover_animation.stop()
        self.hover_animation.setStartValue(
            self.current_color
        )
        self.hover_animation.setEndValue(
            self.hover_color
        )
        self.hover_animation.start()
        super().enterEvent(event)
    def leaveEvent(self, event):
        self.hover_animation.stop()
        self.hover_animation.setStartValue(
            self.current_color
        )
        self.hover_animation.setEndValue(
            self.normal_color
        )
        self.hover_animation.start()
        super().leaveEvent(event)
    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

class MediaLabel(QLabel):
    @Slot(str, str, str)
    def update_media(self, title, artist, status):
        if not title:
            self.setText("No media playing")
            return
        fitted_title = self.fontMetrics().elidedText(
            title,
            Qt.TextElideMode.ElideRight,
            max(0, self.width() - 12),
        )
        self.setText(fitted_title)

class IslandFrame(QFrame):
    def __init__(self, parent):
        super().__init__(parent)
        self.is_expanded = False
        self.dashboard_labels = []
        self.active_view = "system"
        self.view_groups = {}
        self.view_tabs = []
        self.animation = QPropertyAnimation(parent, b"size", self)
        self.animation.setDuration(250)
        self.animation.setEasingCurve(QEasingCurve.Type.OutQuad)
        self.animation.valueChanged.connect(self.on_size_animation_frame)
        self.animation.finished.connect(self.on_animation_finished)
    def on_size_animation_frame(self, size):
        self.resize(size)
        window = self.parentWidget()
        screen_rect = window.screen().availableGeometry()
        # Keep the same horizontal center during resizing.
        target_x = round(
            self.animation_center_x - window.width() / 2
        )
        safe_x = max(
            screen_rect.left(),
            min(
                target_x,
                screen_rect.right() - window.width() + 1,
            ),
        )
        window.move(safe_x, window.y())
    def on_animation_finished(self):
        window = self.parentWidget()
        expected_height = (
            get_expanded_height(self.active_view)
            if self.is_expanded
            else COLLAPSED_HEIGHT
        )
        # Keep the actual window and island panel in sync.
        expected_size = window.size()
        expected_size.setWidth(ISLAND_WIDTH if self.is_expanded else COLLAPSED_WIDTH)
        expected_size.setHeight(expected_height)
        if window.size() != expected_size:
            window.resize(expected_size)
        if self.size() != expected_size:
            self.resize(expected_size)
        # Ensure the island stays inside the usable screen.
        screen_rect = window.screen().availableGeometry()
        safe_x = max(
            screen_rect.left(),
            min(
                window.x(),
                screen_rect.right() - window.width() + 1,
            ),
        )
        safe_y = max(
            screen_rect.top(),
            min(
                window.y(),
                screen_rect.bottom() - window.height() + 1,
            ),
        )
        window.move(safe_x, safe_y)
        update_clock()
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_start = event.globalPosition()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
    def toggle_expansion(self):
        if self.animation.state() == QAbstractAnimation.State.Running:
            return
        window = self.parentWidget()
        self.animation_center_x = (
            window.x() + window.width() / 2
        )
        self.animation.setStartValue(self.parentWidget().size())
        self.is_expanded = not self.is_expanded
        if self.is_expanded:
            self.resize(
                ISLAND_WIDTH,
                get_expanded_height(self.active_view),
            )
            self.setStyleSheet(get_island_style(expanded=True))
            for dashboard_label in self.dashboard_labels:
                dashboard_label.setVisible(
                    dashboard_label
                    in self.view_groups[self.active_view]
                    or dashboard_label in self.view_tabs
                )
        else:
            for dashboard_label in self.dashboard_labels:
                dashboard_label.hide()
            self.resize(COLLAPSED_WIDTH, COLLAPSED_HEIGHT)
            self.setStyleSheet(get_island_style(expanded=False))
        self.animation.setEndValue(self.size())
        window = self.parentWidget()
        screen_rect = window.screen().availableGeometry()
        window.move(
            window.x(),
            min(
                window.y(),
                screen_rect.bottom() - self.height() + 1,
            ),
        )
        self.animation.start()
    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_expansion()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            delta = event.globalPosition() - self.drag_start
            window = self.parentWidget()
            new_position = window.pos() + delta.toPoint()
            screen_rect = window.screen().availableGeometry()
            minimum_x = screen_rect.x()
            maximum_x = screen_rect.right() - window.width() + 1
            minimum_y = screen_rect.y()
            maximum_y = screen_rect.bottom() - window.height() + 1
            safe_x = max(
                minimum_x,
                min(new_position.x(), maximum_x),
            )
            safe_y = max(
                minimum_y,
                min(new_position.y(), maximum_y),
            )
            window.move(safe_x, safe_y)
            self.drag_start = event.globalPosition()

# Create the Qt application
app = QApplication(sys.argv)

# Prevent multiple Dynamic Island instances.
app_data_folder = (
    Path(os.environ.get("LOCALAPPDATA", Path.home()))
    / "WindowsDynamicIsland"
)
app_data_folder.mkdir(
    parents=True,
    exist_ok=True,
)
lock_file = QLockFile(
    str(app_data_folder / "dynamic_island.lock")
)
if not lock_file.tryLock(0):
    print(
        "Dynamic Island is already running. "
        "A second instance will not be started."
    )
    sys.exit(0)
screen = app.primaryScreen()


# Create the outer window
class IslandWindow(QWidget):
    def closeEvent(self, event):
        event.accept()
        QApplication.quit()


window = IslandWindow()

window.setWindowFlag(Qt.WindowType.Tool)
window.setWindowFlag(Qt.WindowType.FramelessWindowHint)
window.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
window.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, True)
window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
window.setWindowTitle("Windows Dynamic Island")
window.resize(COLLAPSED_WIDTH, COLLAPSED_HEIGHT)

# Create the visible island background
background = IslandFrame(window)
background.setAttribute(
    Qt.WidgetAttribute.WA_StyledBackground, True
)
background.setGeometry(
    0, 0, COLLAPSED_WIDTH, COLLAPSED_HEIGHT
)
background.setStyleSheet(
    get_island_style(expanded=False)
)
background.setCursor(Qt.CursorShape.OpenHandCursor)

# Create the clock label
label = ActivityClockLabel(background)
label.setCursor(Qt.CursorShape.PointingHandCursor)
label.setGeometry(
    24,
    0,
    ISLAND_WIDTH - 48,
    COLLAPSED_HEIGHT,
)
label.setAlignment(Qt.AlignmentFlag.AlignCenter)
label.setStyleSheet(
    "color: white; background-color: transparent;"
)
label.setAttribute(
    Qt.WidgetAttribute.WA_TransparentForMouseEvents,
    False,
)

# Small album cover for the island header
mini_artwork = QLabel(background)
mini_artwork.setGeometry(16, 8, 32, 32)
mini_artwork.setAlignment(Qt.AlignmentFlag.AlignCenter)
mini_artwork.setStyleSheet(
    "background-color: transparent;"
)

# Let mouse clicks pass through to the island background.
mini_artwork.setAttribute(
    Qt.WidgetAttribute.WA_TransparentForMouseEvents,
    True,
)
mini_artwork.hide()

# Create the system monitoring labels
cpu_label = QLabel("CPU\n--%", background)
ram_label = QLabel("RAM\n--%", background)
battery_label = QLabel("Battery\n--%", background)
dashboard_labels = [
    cpu_label,
    ram_label,
    battery_label,
]
background.dashboard_labels = dashboard_labels
for index, dashboard_label in enumerate(dashboard_labels):
    dashboard_label.setGeometry(
        20 + index * 125,
        105,
        110,
        55,
    )
    dashboard_label.setAlignment(
        Qt.AlignmentFlag.AlignCenter
    )
    dashboard_label.setStyleSheet(
        "color: white; background-color: transparent;"
    )
    dashboard_label.setAttribute(
        Qt.WidgetAttribute.WA_TransparentForMouseEvents,
        True,
    )
    dashboard_label.hide()

# Create the media label

# IMPORTANT: This section is OUTSIDE the for loop.
media_label = MediaLabel(
    "No media playing",
    background,
)

# Separate artist label for the Music view
artist_label = QLabel("", background)
artist_label.setGeometry(95, 128, ISLAND_WIDTH - 115, 24)
artist_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
artist_label.setStyleSheet("""
    QLabel {
        color: #9BAABD;
        background: transparent;
        font-size: 13px;
    }
""")
artist_label.hide()
background.dashboard_labels.append(artist_label)

# Album artwork for the Music view
artwork_label = QLabel("♫", background)
artwork_label.setGeometry(25, 97, 58, 58)
artwork_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
artwork_label.setStyleSheet("""
    color: #A9D1FF;
    background-color: #34373B;
    border-radius: 9px;
    font-size: 28px;
""")
artwork_label.hide()
background.dashboard_labels.append(artwork_label)
media_label.setGeometry(95, 97, ISLAND_WIDTH - 115, 30)
media_label.setAlignment(
    Qt.AlignmentFlag.AlignCenter
)
media_label.setStyleSheet("""
    QLabel {
        color: #FFFFFF;
        background: transparent;
        font-size: 16px;
        font-weight: bold;
    }
""")
media_label.setAttribute(
    Qt.WidgetAttribute.WA_TransparentForMouseEvents,
    True,
)
media_label.hide()

# Add the media label once, after the loop has finished.
background.dashboard_labels.append(media_label)

# Music playback progress bar

# Interactive music timeline
music_progress = QSlider(Qt.Orientation.Horizontal, background)
music_progress.setGeometry(25, 158, ISLAND_WIDTH - 50, 18)
music_progress.setRange(0, 100)
music_progress.setValue(0)
music_progress.setEnabled(False)
music_progress.setStyleSheet("""
    QSlider::groove:horizontal {
        height: 6px;
        background: #45494F;
        border-radius: 3px;
    }
    QSlider::sub-page:horizontal {
        background: #91C6FF;
        border-radius: 3px;
    }
    QSlider::handle:horizontal {
        background: white;
        width: 14px;
        margin: -5px 0;
        border-radius: 7px;
    }
""")
music_progress.hide()
background.dashboard_labels.append(music_progress)
pending_seek = None
pending_seek_deadline = 0.0
playback_position = 0.0
playback_duration = 0
playback_update_time = time.monotonic()
playback_is_playing = False
current_track_key = None

# Music timeline labels
elapsed_label = QLabel("0:00", background)
duration_label = QLabel("0:00", background)
elapsed_label.setGeometry(25, 179, 80, 22)
duration_label.setGeometry(ISLAND_WIDTH - 105, 179, 80, 22)
elapsed_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
duration_label.setAlignment(Qt.AlignmentFlag.AlignRight)
for time_label in [elapsed_label, duration_label]:
    time_label.setStyleSheet(
        "color: #BFC2C7; background-color: transparent;"
    )
    time_label.setAttribute(
        Qt.WidgetAttribute.WA_TransparentForMouseEvents,
        True,
    )
    time_label.hide()
background.dashboard_labels.extend(
    [elapsed_label, duration_label]
)

# Create playback control buttons
previous_button = QPushButton("⏮", background)
play_pause_button = QPushButton("⏯", background)
next_button = QPushButton("⏭", background)
playback_buttons = [
    previous_button,
    play_pause_button,
    next_button,
]
for index, button in enumerate(playback_buttons):
    button.setGeometry(92 + index * 72, 216, 60, 34)
    button.setStyleSheet("""
        QPushButton {
            color: white;
            background-color: #34373B;
            border: none;
            border-radius: 12px;
            font-size: 18px;
        }
        QPushButton:hover {
            background-color: #465D76;
        }
        QPushButton:pressed {
            background-color: #6085A8;
        }
    """)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setEnabled(False)
    button.hide()
background.dashboard_labels.extend(playback_buttons)

# Modern Music view slider
music_progress.setStyleSheet("""
    QSlider::groove:horizontal {
        height: 6px;
        background: #344354;
        border-radius: 3px;
    }
    QSlider::sub-page:horizontal {
        background: #91BEFA;
        border-radius: 3px;
    }
    QSlider::add-page:horizontal {
        background: #344354;
        border-radius: 3px;
    }
    QSlider::handle:horizontal {
        width: 14px;
        height: 14px;
        margin: -4px 0;
        border-radius: 7px;
        background: #DCE9FF;
        border: 1px solid #91BEFA;
    }
    QSlider::handle:horizontal:hover {
        background: white;
    }
""")

# Consistent Music playback controls
for index, button in enumerate(playback_buttons):
    is_primary = index == 1
    button.setStyleSheet(f"""
        QPushButton {{
            background-color: {
                "#405574" if is_primary else "#283342"
            };
            color: #FFFFFF;
            border: 1px solid #354559;
            border-radius: 12px;
            font-size: 19px;
            font-weight: bold;
        }}
        QPushButton:hover {{
            background-color: #52719A;
            border-color: #6285B4;
        }}
        QPushButton:pressed {{
            background-color: #324760;
        }}
        QPushButton:disabled {{
            color: #6E7C90;
            background-color: #212A35;
        }}
    """)

# View navigation buttons

# ------------------------------------------

# Modern dark-glass System dashboard

# ------------------------------------------
system_cards = [
    (cpu_label, 20, "#88BEFF"),
    (ram_label, 145, "#B9A5FF"),
    (battery_label, 270, "#89DEB7"),
]
for card_label, card_x, accent_color in system_cards:
    card_label.setGeometry(card_x, 94, 110, 72)
    card_label.setAlignment(
        Qt.AlignmentFlag.AlignCenter
    )
    card_label.setStyleSheet(f"""
        QLabel {{
            color: {accent_color};
            background-color: #242F3E;
            border: 1px solid #354559;
            border-radius: 12px;
            font-size: 15px;
            font-weight: bold;
            padding-bottom: 10px;
        }}
    """)

# Live progress bars inside System cards
cpu_bar = QProgressBar(background)
ram_bar = QProgressBar(background)
battery_bar = QProgressBar(background)
system_bars = [
    (cpu_bar, 30, "#88BEFF"),
    (ram_bar, 155, "#B9A5FF"),
    (battery_bar, 280, "#89DEB7"),
]
for bar, bar_x, accent_color in system_bars:
    bar.setRange(0, 100)
    bar.setValue(0)
    bar.setTextVisible(False)
    bar.setGeometry(bar_x, 151, 90, 5)
    bar.setStyleSheet(f"""
        QProgressBar {{
            background-color: #39485A;
            border: none;
            border-radius: 2px;
        }}
        QProgressBar::chunk {{
            background-color: {accent_color};
            border-radius: 2px;
        }}
    """)
    bar.hide()
background.dashboard_labels.extend([
    cpu_bar,
    ram_bar,
    battery_bar,
])
system_tab = QPushButton("System", background)
music_tab = QPushButton("Music", background)
timer_tab = QPushButton("Timer", background)
view_tabs = [system_tab, music_tab, timer_tab]
for index, tab in enumerate(view_tabs):
    tab.setGeometry(30 + index * 115, 52, 105, 28)
    tab.setStyleSheet("""
        QPushButton {
            color: white;
            background-color: #34373B;
            border: none;
            border-radius: 10px;
        }
        QPushButton:hover {
            background-color: #465D76;
        }
    """)
    tab.setCursor(Qt.CursorShape.PointingHandCursor)
    tab.hide()
background.view_tabs = view_tabs
background.dashboard_labels.extend(view_tabs)

# Countdown timer widgets
timer_label = QLabel("05:00", background)
timer_label.setGeometry(100, 105, 200, 70)
timer_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
timer_label.setStyleSheet(
    "color: white; background-color: transparent;"
    "font-size: 34px; font-weight: bold;"
)
timer_start_button = QPushButton("Start", background)
timer_reset_button = QPushButton("Reset", background)
timer_start_button.setGeometry(95, 223, 100, 34)
timer_reset_button.setGeometry(205, 223, 100, 34)
for button in [timer_start_button, timer_reset_button]:
    button.setStyleSheet("""
        QPushButton {
            color: white;
            background-color: #34373B;
            border: none;
            border-radius: 10px;
            font-size: 14px;
        }
        QPushButton:hover {
            background-color: #465D76;
        }
    """)
    button.setCursor(Qt.CursorShape.PointingHandCursor)

# Select countdown duration in minutes
duration_selector = QSpinBox(background)
duration_selector.setRange(0, 120)
duration_selector.setValue(
    int(settings.value("timer_minutes", 5))
)
duration_selector.setSuffix(" min")
duration_selector.setGeometry(88, 183, 105, 28)
duration_selector.setStyleSheet("""
    QSpinBox {
        color: white;
        background-color: #34373B;
        border: 1px solid #555B63;
        border-radius: 6px;
        padding-left: 8px;
    }
""")

# Allow selecting seconds as well as minutes.
seconds_selector = QSpinBox(background)
seconds_selector.setObjectName("timer_seconds")
seconds_selector.setRange(0, 59)
seconds_selector.setValue(int(settings.value("timer_seconds", 0)))
seconds_selector.setSuffix(" sec")
seconds_selector.setGeometry(207, 183, 105, 28)
timer_widgets = [
    timer_label,
    duration_selector,
    seconds_selector,
    timer_start_button,
    timer_reset_button,
]
for widget in timer_widgets:
    widget.hide()
background.dashboard_labels.extend(timer_widgets)

# Modern Timer countdown text
timer_label.setStyleSheet("""
    QLabel {
        color: #FFFFFF;
        background-color: transparent;
        font-size: 36px;
        font-weight: bold;
    }
""")

# Modern Timer Start / Pause and Reset buttons
for button, primary in [
    (timer_start_button, True),
    (timer_reset_button, False),
]:
    color = "#405574" if primary else "#283342"
    button.setStyleSheet(f"""
        QPushButton {{
            background-color: {color};
            color: #FFFFFF;
            border: 1px solid #354559;
            border-radius: 10px;
            font-size: 13px;
            font-weight: bold;
        }}
        QPushButton:hover {{
            background-color: #52719A;
            border-color: #6285B4;
        }}
        QPushButton:pressed {{
            background-color: #324760;
        }}
    """)

# Modern Timer duration selector
duration_selector.setStyleSheet("""
    QSpinBox {
        color: #DCE9FF;
        background-color: #283342;
        border: 1px solid #354559;
        border-radius: 8px;
        padding-left: 8px;
        font-size: 13px;
        font-weight: bold;
    }
    QSpinBox:hover {
        border-color: #6285B4;
    }
    QSpinBox:disabled {
        color: #738196;
        background-color: #212A35;
    }
""")
seconds_selector.setStyleSheet(duration_selector.styleSheet())
background.view_groups = {
    "system": [
        cpu_label,
        ram_label,
        battery_label,
        cpu_bar,
        ram_bar,
        battery_bar,
    ],
    "music": [
        artwork_label,
        media_label,
        artist_label,
        music_progress,
        elapsed_label,
        duration_label,
        *playback_buttons,
    ],
    "timer": timer_widgets,
}

def get_tab_style(selected):
    background_color = (
        "#405574" if selected else "#283342"
    )
    border_color = (
        "#6285B4" if selected else "#354559"
    )
    text_color = (
        "#FFFFFF" if selected else "#A9B8CB"
    )
    return f"""
        QPushButton {{
            background-color: {background_color};
            color: {text_color};
            border: 1px solid {border_color};
            border-radius: 10px;
            font-size: 12px;
            font-weight: bold;
        }}
        QPushButton:hover {{
            background-color: #34475F;
            color: white;
        }}
    """

def select_view(view_name):
    background.active_view = view_name
    settings.setValue("active_view", view_name)
    if background.is_expanded:
        # Stop an old size animation before changing views.
        if (
            background.animation.state()
            == QAbstractAnimation.State.Running
        ):
            background.animation.stop()
        for widget in background.dashboard_labels:
            widget.setVisible(
                widget in background.view_groups[view_name]
                or widget in background.view_tabs
            )
        # Resize the expanded island for the selected view.
        target_height = get_expanded_height(view_name)
        window.resize(
            ISLAND_WIDTH,
            target_height,
        )
        background.resize(
            ISLAND_WIDTH,
            target_height,
        )
        # Keep the resized island inside the usable screen.
        screen_rect = window.screen().availableGeometry()
        safe_y = max(
            screen_rect.top(),
            min(
                window.y(),
                screen_rect.bottom() - target_height + 1,
            ),
        )
        window.move(window.x(), safe_y)
    system_tab.setStyleSheet(
        get_tab_style(view_name == "system")
    )
    music_tab.setStyleSheet(
        get_tab_style(view_name == "music")
    )
    timer_tab.setStyleSheet(
        get_tab_style(view_name == "timer")
    )
system_tab.clicked.connect(lambda: select_view("system"))
music_tab.clicked.connect(lambda: select_view("music"))
timer_tab.clicked.connect(lambda: select_view("timer"))
select_view(settings.value("active_view", "system"))

def open_active_activity():
    # Clicking the clock while expanded collapses the island.
    if background.is_expanded:
        background.toggle_expansion()
        return
    # First check for a temporary notification.
    if notification_manager.message:
        if notification_manager.current_id == "timer-finished":
            target_view = "timer"
        elif notification_manager.current_id == "low-battery":
            target_view = "system"
        else:
            target_view = "system"
    else:
        # Otherwise, open the highest-priority activity.
        activity_id = activity_manager.get_active_activity_id()
        if activity_id == "music":
            target_view = "music"
        elif activity_id == "timer":
            target_view = "timer"
        else:
            # Nothing active: open the System dashboard.
            target_view = "system"
    select_view(target_view)
    background.toggle_expansion()
label.clicked.connect(open_active_activity)

# Countdown timer state

def selected_timer_seconds():
    return duration_selector.value() * 60 + seconds_selector.value()
timer_remaining = float(selected_timer_seconds())
timer_deadline = None
timer_finished = False
notification_manager = NotificationManager()
activity_manager = ActivityManager()
LOW_BATTERY_THRESHOLD = 20
LOW_BATTERY_RESET_THRESHOLD = 25
low_battery_alerted = False

def change_timer_duration(_value):
    global timer_remaining, timer_deadline, timer_finished
    timer_deadline = None
    timer_finished = False
    notification_manager.clear()
    timer_remaining = float(selected_timer_seconds())
    timer_start_button.setText("Start")
    update_timer_display()
    update_timer_activity()
    update_clock()

def update_timer_activity():
    # Timer is currently running.
    if timer_deadline is not None:
        remaining = max(
            0,
            math.ceil(timer_deadline - time.monotonic()),
        )
        minutes, seconds = divmod(remaining, 60)
        activity_manager.set_activity(
            "timer",
            f"⏱ {minutes:02d}:{seconds:02d}",
            priority=10,
        )
        return
    # Timer is paused partway through a countdown.
    selected_duration = selected_timer_seconds()
    is_paused = (
        not timer_finished
        and 0 < timer_remaining < selected_duration
    )
    if is_paused:
        remaining = math.ceil(timer_remaining)
        minutes, seconds = divmod(remaining, 60)
        activity_manager.set_activity(
            "timer",
            f"⏸ {minutes:02d}:{seconds:02d}",
            priority=3,
        )
        return
    # Timer is reset, hasn't started, or has finished.
    activity_manager.remove_activity("timer")

def update_timer_display():
    remaining = math.ceil(timer_remaining)
    minutes, seconds = divmod(remaining, 60)
    timer_label.setText(f"{minutes:02d}:{seconds:02d}")

def start_pause_timer():
    global timer_deadline, timer_remaining, timer_finished
    if timer_deadline is not None:
        timer_remaining = max(
            0.0,
            timer_deadline - time.monotonic(),
        )
        timer_deadline = None
        timer_start_button.setText("Start")
        duration_selector.setEnabled(True)
        seconds_selector.setEnabled(True)
    else:
        timer_finished = False
        notification_manager.clear()
        if timer_remaining <= 0:
            timer_remaining = float(
                selected_timer_seconds()
            )
        if timer_remaining <= 0:
            timer_remaining = 1.0
            seconds_selector.setValue(1)
        timer_deadline = time.monotonic() + timer_remaining
        timer_start_button.setText("Pause")
        duration_selector.setEnabled(False)
        seconds_selector.setEnabled(False)
    update_timer_display()
    update_timer_activity()
    update_clock()

def reset_timer():
    global timer_deadline, timer_remaining, timer_finished
    stop_timer_sound()
    timer_deadline = None
    timer_finished = False
    notification_manager.clear()
    timer_remaining = float(
        selected_timer_seconds()
    )
    timer_start_button.setText("Start")
    duration_selector.setEnabled(True)
    seconds_selector.setEnabled(True)
    update_timer_display()
    update_timer_activity()
    update_clock()


def play_timer_sound():
    """Play a repeating alarm until Reset is clicked."""
    sound_path = app_data_folder / "timer_alert.wav"

    try:
        # Create the chime only if it doesn't exist.
        if not sound_path.is_file():
            sample_rate = 44100
            notes = [
                (784, 0.30),
                (988, 0.30),
                (1175, 0.55),
            ]

            samples = bytearray()

            for frequency, duration in notes:
                count = int(sample_rate * duration)

                for i in range(count):
                    t = i / sample_rate

                    fade_in = min(
                        1.0,
                        i / (sample_rate * 0.015),
                    )
                    fade_out = min(
                        1.0,
                        (count - i) / (sample_rate * 0.06),
                    )
                    envelope = max(
                        0.0,
                        min(fade_in, fade_out),
                    )

                    value = int(
                        30000
                        * envelope
                        * math.sin(
                            2 * math.pi * frequency * t
                        )
                    )

                    samples.extend(
                        struct.pack("<h", value)
                    )

            with wave.open(str(sound_path), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(sample_rate)
                wav.writeframes(samples)

        # Loop continuously without blocking the interface.
        winsound.PlaySound(
            str(sound_path),
            winsound.SND_FILENAME
            | winsound.SND_ASYNC
            | winsound.SND_LOOP
            | winsound.SND_NODEFAULT,
        )

    except (OSError, RuntimeError) as error:
        print(f"Timer alarm error: {error}", flush=True)


def stop_timer_sound():
    """Stop the repeating timer alarm."""
    winsound.PlaySound(None, 0)

def play_audio():
    try:
        print(f"Playing timer sound: {sound_path}", flush=True)
        # Play synchronously in a separate thread.
        # This avoids blocking the island's interface.
        winsound.PlaySound(
            str(sound_path),
            winsound.SND_FILENAME | winsound.SND_NODEFAULT,
        )

        print("Timer sound playback completed.", flush=True)

    except RuntimeError as error:
        print(f"Timer sound playback failed: {error}", flush=True)

    threading.Thread(
        target=play_audio,
        daemon=True,
    ).start()


def tick_timer():
    global timer_deadline, timer_remaining, timer_finished
    if timer_deadline is None:
        return
    timer_remaining = max(
        0.0,
        timer_deadline - time.monotonic(),
    )
    if timer_remaining <= 0:
        timer_deadline = None
        timer_remaining = 0.0
        timer_finished = True
        timer_start_button.setText("Start")
        duration_selector.setEnabled(True)
        seconds_selector.setEnabled(True)
        timer_label.setText("Time's up!")
        notification_manager.show_notification(
            "⏰ Time's up!",
            duration=6000,
            priority=10,
            notification_id="timer-finished",
        )
        
        
        # Timer completion sound
        sound_enabled = settings.value(
            "timer_sound",
            True,
            type=bool,
        )

        print(
            flush=True,
        )

        if sound_enabled:
            play_timer_sound()

        update_timer_activity()
        update_clock()
        return
    update_timer_display()
    update_timer_activity()
    update_clock()
timer_start_button.clicked.connect(start_pause_timer)
timer_reset_button.clicked.connect(reset_timer)
app.aboutToQuit.connect(stop_timer_sound)
duration_selector.valueChanged.connect(change_timer_duration)
seconds_selector.valueChanged.connect(change_timer_duration)
duration_selector.valueChanged.connect(
    lambda minutes: settings.setValue("timer_minutes", minutes)
)
seconds_selector.valueChanged.connect(
    lambda seconds: settings.setValue("timer_seconds", seconds)
)
countdown_timer = QTimer()
countdown_timer.timeout.connect(tick_timer)
countdown_timer.start(100)

def update_album_artwork(image_bytes):
    ARTWORK_SIZE = 58
    CORNER_RADIUS = 10
    if image_bytes:
        original = QPixmap()
        if original.loadFromData(image_bytes):
            # Fill the artwork square without stretching the image.
            scaled = original.scaled(
                ARTWORK_SIZE,
                ARTWORK_SIZE,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            # Prepare a transparent image.
            rounded = QPixmap(ARTWORK_SIZE, ARTWORK_SIZE)
            rounded.fill(Qt.GlobalColor.transparent)
            painter = QPainter(rounded)
            painter.setRenderHint(
                QPainter.RenderHint.Antialiasing
            )
            painter.setRenderHint(
                QPainter.RenderHint.SmoothPixmapTransform
            )
            # Clip the image to a rounded rectangle.
            path = QPainterPath()
            path.addRoundedRect(
                0,
                0,
                ARTWORK_SIZE,
                ARTWORK_SIZE,
                CORNER_RADIUS,
                CORNER_RADIUS,
            )
            painter.setClipPath(path)
            # Crop the center of the image.
            crop_x = (scaled.width() - ARTWORK_SIZE) // 2
            crop_y = (scaled.height() - ARTWORK_SIZE) // 2
            painter.drawPixmap(
                0,
                0,
                scaled,
                crop_x,
                crop_y,
                ARTWORK_SIZE,
                ARTWORK_SIZE,
            )
            painter.end()
            artwork_label.setPixmap(rounded)
            # Reuse the rounded image for the mini cover.
            mini_artwork.setPixmap(
                rounded.scaled(
                    32,
                    32,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            update_clock()
            return
    # Show a music note if artwork is missing or invalid.
    artwork_label.clear()
    artwork_label.setText("♫")
    mini_artwork.clear()
    mini_artwork.hide()
    update_clock()

def update_playback_controls(title, artist, status):
    global playback_is_playing
    global current_track_key
    global playback_position, playback_update_time
    global pending_seek
    artist_label.setText(artist.strip() if artist else "")
    artist_label.setToolTip(artist or "")
    media_label.setToolTip(title or "")
    has_media = bool(title)
    new_track_key = (title, artist) if has_media else None
    if new_track_key != current_track_key:
        current_track_key = new_track_key
        playback_position = 0.0
        playback_update_time = time.monotonic()
        pending_seek = None
    playback_is_playing = (
        has_media and status.upper() == "PLAYING"
    )
    for button in playback_buttons:
        button.setEnabled(has_media)
    if not has_media:
        play_pause_button.setText("⏯")
    elif playback_is_playing:
        play_pause_button.setText("⏸")
    else:
        play_pause_button.setText("▶")
    # Display the current song in the collapsed island.
    if playback_is_playing:
        song_title = title.strip()
        if not song_title:
            song_title = "Playing music"
        activity_manager.set_activity(
            "music",
            f"♫ {song_title}",
            priority=5,
        )
    else:
        activity_manager.remove_activity("music")
    update_clock()

def refresh_smooth_progress():
    if playback_duration <= 0:
        return
    if pending_seek is not None:
        return
    current_position = playback_position
    if playback_is_playing:
        elapsed_since_update = (
            time.monotonic() - playback_update_time
        )
        current_position += elapsed_since_update
    current_position = max(
        0,
        min(current_position, playback_duration),
    )
    if not music_progress.isSliderDown():
        music_progress.setValue(round(current_position))
        minutes, seconds = divmod(
            int(current_position), 60
        )
        elapsed_label.setText(f"{minutes}:{seconds:02d}")
    total_minutes, total_seconds = divmod(
        playback_duration, 60
    )
    duration_label.setText(
        f"{total_minutes}:{total_seconds:02d}"
    )

def update_music_progress(elapsed, duration):
    global pending_seek, playback_position
    global playback_duration, playback_update_time
    now = time.monotonic()
    if duration <= 0:
        pending_seek = None
        playback_position = 0.0
        playback_duration = 0
        playback_update_time = now
        music_progress.setEnabled(False)
        music_progress.setRange(0, 100)
        music_progress.setValue(0)
        elapsed_label.setText("0:00")
        duration_label.setText("0:00")
        return
    music_progress.setEnabled(True)
    music_progress.setRange(0, duration)
    if pending_seek is not None:
        reached_target = abs(elapsed - pending_seek) <= 3
        timed_out = now >= pending_seek_deadline
        if not reached_target and not timed_out:
            return
        pending_seek = None
        playback_position = float(elapsed)
        playback_update_time = now
    else:
        predicted_position = playback_position
        if playback_is_playing:
            predicted_position += now - playback_update_time
        difference = predicted_position - elapsed
        if playback_is_playing and 0 < difference <= 3:
            playback_position = predicted_position
        else:
            playback_position = float(elapsed)
        playback_update_time = now
    playback_duration = duration
    refresh_smooth_progress()

# Update the clock

# Fade animation for collapsed activity text
clock_opacity = QGraphicsOpacityEffect(label)
clock_opacity.setOpacity(1.0)
label.setGraphicsEffect(clock_opacity)
activity_fade = QPropertyAnimation(clock_opacity, b"opacity")
activity_fade.setDuration(250)
activity_fade.setEasingCurve(QEasingCurve.Type.OutQuad)
last_display_source = None

def update_clock():
    global last_display_source
    use_24_hour = settings.value(
        "clock_24_hour", True, type=bool
    )
    clock_format = "%H:%M" if use_24_hour else "%I:%M %p"
    clock_text = datetime.now().strftime(clock_format)
    if not use_24_hour:
        clock_text = clock_text.lstrip("0")
    # Determine what kind of content we're displaying.
    if notification_manager.message:
        display_source = (
            "notification",
            notification_manager.current_id,
            notification_manager.message,
        )
        clock_text += (
            f"  ·  {notification_manager.message}"
        )
    else:
        active_id = activity_manager.get_active_activity_id()
        active = activity_manager.get_active_activity()
        if active is not None:
            clock_text += f"  ·  {active['text']}"
        if active_id == "timer":
            display_source = (
                "timer-running"
                if timer_deadline is not None
                else "timer-paused"
            )
        elif active_id == "music":
            display_source = ("music", active["text"])
        else:
            display_source = "clock"
    current_width = (
        ISLAND_WIDTH
        if background.is_expanded
        else COLLAPSED_WIDTH
    )
    # Show the mini cover only when music is the
    # activity currently displayed in the island.
    showing_music = (
        not notification_manager.message
        and activity_manager.get_active_activity_id() == "music"
    )
    has_artwork = (
        mini_artwork.pixmap() is not None
        and not mini_artwork.pixmap().isNull()
    )
    if showing_music and has_artwork:
        mini_artwork.show()
        # Make room for the cover and avoid overlapping text.
        label.setGeometry(
            58,
            0,
            current_width - 78,
            COLLAPSED_HEIGHT,
        )
    else:
        mini_artwork.hide()
        # Restore the original clock-label position.
        label.setGeometry(
            24,
            0,
            current_width - 48,
            COLLAPSED_HEIGHT,
        )
    # Fit the complete text into the clock label.
    font_metrics = label.fontMetrics()
    available_width = max(0, label.width() - 16)
    fitted_text = font_metrics.elidedText(
        clock_text,
        Qt.TextElideMode.ElideRight,
        available_width,
    )
    label.setText(fitted_text)
    # Animate only when the activity type changes.
    if (
        last_display_source is not None
        and display_source != last_display_source
    ):
        activity_fade.stop()
        clock_opacity.setOpacity(0.35)
        activity_fade.setStartValue(0.35)
        activity_fade.setEndValue(1.0)
        activity_fade.start()
    last_display_source = display_source
notification_manager.changed.connect(update_clock)

# Windows startup configuration
STARTUP_REGISTRY_PATH = (
    r"Software\Microsoft\Windows\CurrentVersion\Run"
)
STARTUP_ENTRY_NAME = "WindowsDynamicIsland"

def is_startup_enabled():
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            STARTUP_REGISTRY_PATH,
            0,
            winreg.KEY_READ,
        ) as key:
            winreg.QueryValueEx(key, STARTUP_ENTRY_NAME)
            return True
    except FileNotFoundError:
        return False

def set_startup_enabled(enabled):
    if enabled:
        if getattr(sys, "frozen", False):
            # Use the packaged app when running as an EXE.
            command = f'"{sys.executable}"'
        else:
            # Use pythonw.exe to avoid a console window.
            python_executable = Path(
                sys.executable
            ).with_name("pythonw.exe")
            if not python_executable.exists():
                python_executable = Path(sys.executable)
            script_path = Path(__file__).resolve()
            command = (
                f'"{python_executable}" "{script_path}"'
            )
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            STARTUP_REGISTRY_PATH,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            winreg.SetValueEx(
                key,
                STARTUP_ENTRY_NAME,
                0,
                winreg.REG_SZ,
                command,
            )
    else:
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                STARTUP_REGISTRY_PATH,
                0,
                winreg.KEY_SET_VALUE,
            ) as key:
                winreg.DeleteValue(
                    key,
                    STARTUP_ENTRY_NAME,
                )
        except FileNotFoundError:
            pass

# Apply the user's Always-on-top preference.

def apply_always_on_top():
    enabled = settings.value(
        "always_on_top",
        True,
        type=bool,
    )
    old_position = window.pos()
    # Floating mode: keep the island out of the taskbar.
    # Normal mode: allow taskbar and Alt+Tab access.
    window.setWindowFlag(
        Qt.WindowType.Tool,
        enabled,
    )
    window.setWindowFlag(
        Qt.WindowType.WindowStaysOnTopHint,
        enabled,
    )
    # Preserve frameless and transparent window styling.
    window.setWindowFlag(
        Qt.WindowType.FramelessWindowHint,
        True,
    )
    window.show()
    window.move(old_position)
    if enabled:
        window.raise_()

def open_settings():
    dialog = QDialog(window)
    dialog.setWindowTitle("Dynamic Island Settings")
    dialog.setMinimumWidth(330)
    dialog.setStyleSheet("""
        QDialog {
            background-color: #202124;
            color: white;
        }
        QCheckBox {
            color: white;
            font-size: 13px;
            padding: 8px;
        }
        QPushButton {
            background-color: #34373B;
            color: white;
            border: none;
            border-radius: 6px;
            padding: 8px 16px;
        }
        QPushButton:hover {
            background-color: #465D76;
        }
    """)
    layout = QVBoxLayout(dialog)
    layout.setSpacing(12)
    layout.setContentsMargins(20, 20, 20, 20)
    clock_checkbox = QCheckBox("Use 24-hour clock")
    clock_checkbox.setChecked(
        settings.value("clock_24_hour", True, type=bool)
    )
    sound_checkbox = QCheckBox(
        "Play sound when timer finishes"
    )
    sound_checkbox.setChecked(
        settings.value("timer_sound", True, type=bool)
    )
    startup_checkbox = QCheckBox(
        "Launch Dynamic Island when Windows starts"
    )
    startup_checkbox.setChecked(
        is_startup_enabled()
    )
    auto_collapse_checkbox = QCheckBox(
        "Automatically collapse when idle"
    )
    auto_collapse_checkbox.setChecked(
        settings.value(
            "auto_collapse",
            True,
            type=bool,
        )
    )
    layout.addWidget(clock_checkbox)
    layout.addWidget(sound_checkbox)
    layout.addWidget(startup_checkbox)
    always_on_top_checkbox = QCheckBox(
        "Keep Dynamic Island always on top"
    )
    always_on_top_checkbox.setChecked(
        settings.value(
            "always_on_top",
            True,
            type=bool,
        )
    )
    layout.addWidget(auto_collapse_checkbox)
    layout.addWidget(always_on_top_checkbox)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Save
        | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        try:
            set_startup_enabled(
                startup_checkbox.isChecked()
            )
        except OSError as error:
            QMessageBox.warning(
                window,
                "Startup Settings Error",
                f"Could not update Windows startup:\n{error}",
            )
            return
        settings.setValue(
            "clock_24_hour",
            clock_checkbox.isChecked(),
        )
        settings.setValue(
            "always_on_top",
            always_on_top_checkbox.isChecked(),
        )
        # Apply after the Settings dialog finishes closing.
        QTimer.singleShot(0, apply_always_on_top)
        settings.setValue(
            "timer_sound",
            sound_checkbox.isChecked(),
        )
        settings.setValue(
            "auto_collapse",
            auto_collapse_checkbox.isChecked(),
        )
        update_clock()

# Right-click menu for Settings and Quit.

def show_island_menu(position):
    menu = QMenu(window)
    menu.setStyleSheet("""
        QMenu {
            background-color: #202124;
            color: white;
            border: 1px solid #45494F;
            border-radius: 8px;
            padding: 5px;
        }
        QMenu::item {
            padding: 8px 20px;
            border-radius: 5px;
        }
        QMenu::item:selected {
            background-color: #465D76;
        }
    """)
    settings_action = menu.addAction("Settings")
    menu.addSeparator()
    quit_action = menu.addAction("Quit Dynamic Island")
    selected_action = menu.exec(
        label.mapToGlobal(position)
    )
    if selected_action == settings_action:
        open_settings()
    elif selected_action == quit_action:
        QApplication.quit()
label.setContextMenuPolicy(
    Qt.ContextMenuPolicy.CustomContextMenu
)
label.customContextMenuRequested.connect(
    show_island_menu
)

# Update CPU, RAM, and battery information

def update_dashboard():
    global low_battery_alerted
    cpu_usage = psutil.cpu_percent(interval=None)
    ram_usage = psutil.virtual_memory().percent
    battery = psutil.sensors_battery()
    cpu_label.setText(f"CPU\n{cpu_usage:.0f}%")
    cpu_bar.setValue(int(cpu_usage))
    ram_label.setText(f"RAM\n{ram_usage:.0f}%")
    ram_bar.setValue(int(ram_usage))
    if battery is None:
        battery_label.setText("Battery\nN/A")
        battery_bar.setValue(0)
        return
    battery_level = battery.percent
    battery_label.setText(f"Battery\n{battery_level:.0f}%")
    battery_bar.setValue(int(battery_level))
    # Don't warn while the laptop is charging.
    if battery.power_plugged:
        low_battery_alerted = False
        return
    # Reset warning eligibility after recovery.
    if battery_level >= LOW_BATTERY_RESET_THRESHOLD:
        low_battery_alerted = False
    # Warn once when battery becomes low.
    if (
        battery_level <= LOW_BATTERY_THRESHOLD
        and not low_battery_alerted
    ):
        low_battery_alerted = True
        notification_manager.show_notification(
            f"🔋 Low battery — {battery_level:.0f}%",
            duration=6000,
            priority=8,
            notification_id="low-battery",
        )

# Initialize the displayed values
update_clock()
update_dashboard()

# Start the clock timer
clock_timer = QTimer()
clock_timer.timeout.connect(update_clock)
clock_timer.start(1000)

# Start the system monitoring timer
dashboard_timer = QTimer()
dashboard_timer.timeout.connect(update_dashboard)
dashboard_timer.start(1000)

# Update the displayed music position frequently
smooth_progress_timer = QTimer()
smooth_progress_timer.timeout.connect(refresh_smooth_progress)
smooth_progress_timer.start(100)

# Start Windows media monitoring
media_worker = MediaWorker()
media_worker.media_changed.connect(
    media_label.update_media
)
media_worker.media_changed.connect(
    update_playback_controls
)
media_worker.timeline_changed.connect(
    update_music_progress
)
media_worker.artwork_changed.connect(update_album_artwork)
previous_button.clicked.connect(
    lambda: media_worker.send_command("previous")
)

def send_play_pause():
    # Immediate feedback; media worker confirms real state on next refresh.
    if not play_pause_button.isEnabled():
        return
    play_pause_button.setText(
        "▶" if play_pause_button.text() == "⏸" else "⏸"
    )
    media_worker.send_command("play_pause")
play_pause_button.clicked.connect(send_play_pause)
next_button.clicked.connect(
    lambda: media_worker.send_command("next")
)

def show_seek_preview(slider_value):
    # Calculate the selected time using the actual
    # slider range and the song's duration.
    slider_maximum = music_progress.maximum()
    if slider_maximum <= 0 or playback_duration <= 0:
        return
    selected_seconds = (
        slider_value / slider_maximum
    ) * playback_duration
    selected_seconds = max(
        0,
        min(selected_seconds, playback_duration),
    )
    minutes, seconds = divmod(
        int(selected_seconds), 60
    )
    preview_text = f"Seek to {minutes}:{seconds:02d}"
    QToolTip.showText(
        QCursor.pos(),
        preview_text,
        music_progress,
    )

def request_music_seek():
    global pending_seek, pending_seek_deadline
    pending_seek = music_progress.value()
    pending_seek_deadline = time.monotonic() + 3.0
    elapsed_minutes, elapsed_seconds = divmod(pending_seek, 60)
    elapsed_label.setText(
        f"{elapsed_minutes}:{elapsed_seconds:02d}"
    )
    media_worker.send_command("seek", pending_seek)
music_progress.sliderReleased.connect(request_music_seek)
music_progress.sliderMoved.connect(show_seek_preview)
music_progress.sliderReleased.connect(
    QToolTip.hideText
)

# Position the island near the top center
center_x = (
    screen.geometry().x()
    + (screen.geometry().width() - window.width()) // 2
)
window.move(center_x, 20)

def show_dynamic_island():
    # The taskbar is the fallback when Windows denies foreground activation.
    if window.isMinimized():
        window.showNormal()
    else:
        window.show()
    window.raise_()
    window.activateWindow()

# Show the window before creating the tray icon.
window.show()
apply_always_on_top()

# Keep the app running even if the main window is temporarily hidden.
app.setQuitOnLastWindowClosed(True)
# Accessible when Always on top is off, and for normal floating mode.
tray_icon = QSystemTrayIcon(app)
tray_icon.setIcon(
    app.style().standardIcon(app.style().StandardPixmap.SP_ComputerIcon)
)
tray_icon.setToolTip("Windows Dynamic Island")
tray_menu = QMenu()
tray_show_action = tray_menu.addAction("Show Dynamic Island")
tray_settings_action = tray_menu.addAction("Settings")
tray_menu.addSeparator()
tray_quit_action = tray_menu.addAction("Quit Dynamic Island")
tray_show_action.triggered.connect(show_dynamic_island)
tray_settings_action.triggered.connect(open_settings)
tray_quit_action.triggered.connect(app.quit)
tray_icon.setContextMenu(tray_menu)

def on_tray_activated(reason):
    if reason in (
        QSystemTrayIcon.ActivationReason.Trigger,
        QSystemTrayIcon.ActivationReason.DoubleClick,
    ):
        show_dynamic_island()
tray_icon.activated.connect(on_tray_activated)
tray_icon.show()

# Start the media worker only after initialization is complete.
media_worker.start()

# ------------------------------------------

# Automatically collapse the island when idle

# ------------------------------------------
AUTO_COLLAPSE_SECONDS = 10
outside_since = None

def check_auto_collapse():
    global outside_since
    # Respect the user's Settings preference.
    if not settings.value(
        "auto_collapse",
        True,
        type=bool,
    ):
        outside_since = None
        return
    # Nothing to collapse.
    if not background.is_expanded:
        outside_since = None
        return
    # Never interrupt an expansion/collapse animation.
    if (
        background.animation.state()
        == QAbstractAnimation.State.Running
    ):
        outside_since = None
        return
    # Keep the island expanded while Settings is open.
    if QApplication.activeModalWidget() is not None:
        outside_since = None
        return
    # Don't collapse while the mouse is over the island.
    if window.geometry().contains(QCursor.pos()):
        outside_since = None
        return
    # The mouse is outside the island.
    now = time.monotonic()
    if outside_since is None:
        outside_since = now
        return
    if now - outside_since >= AUTO_COLLAPSE_SECONDS:
        outside_since = None
        background.toggle_expansion()
auto_collapse_timer = QTimer()
auto_collapse_timer.timeout.connect(check_auto_collapse)
auto_collapse_timer.start(250)

# Run the Qt event loop
exit_code = app.exec()

# Stop the media worker before exiting
media_worker.requestInterruption()
media_worker.wait()
lock_file.unlock()
sys.exit(exit_code)

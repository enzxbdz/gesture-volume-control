"""VolumeControl desktop entry point."""

from collections import deque
from dataclasses import asdict, dataclass
import ctypes
import json
import os
from pathlib import Path
from queue import Empty
import statistics
import time
import tkinter as tk
from tkinter import messagebox

import cv2
from PIL import Image, ImageTk

from devices import CameraFeed, MediaSession, VolumeEndpoint
from gestures import DEFAULT_RANGE, HAND_BONES, MAX_FRAME_GAP, GestureControl, clamp


BG = "#101820"
PANEL = "#17232e"
PANEL_RAISED = "#213240"
BORDER = "#314454"
TEXT = "#eff7fa"
MUTED = "#a5bac8"
MINT = "#75f1cd"
CYAN = "#8edcf5"
ERROR = "#ff9094"
CAMERA_BG = "#0a1016"
FONT = "Segoe UI"
POSE_LABELS = {"pause": "Pause", "play": "Play", "next": "Next", "previous": "Previous"}
SETTINGS_PATH = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "VolumeControl" / "settings.json"


@dataclass
class Settings:
    camera: int = 0
    hand: str = "Any"
    sensitivity: int = 3
    cap: int = 75
    minimum: float = DEFAULT_RANGE[0]
    maximum: float = DEFAULT_RANGE[1]

    @classmethod
    def load(cls):
        settings = cls()
        try:
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return settings
            for key, low, high in (("camera", 0, 9), ("sensitivity", 1, 5), ("cap", 10, 100)):
                value = data.get(key)
                if type(value) is int and low <= value <= high:
                    setattr(settings, key, value)
            if data.get("hand") in ("Any", "Left", "Right"):
                settings.hand = data["hand"]
            low, high = data.get("minimum"), data.get("maximum")
            if (type(low) in (int, float) and type(high) in (int, float)
                    and 0 <= low < high <= 3 and high - low >= 0.18):
                settings.minimum, settings.maximum = low, high
        except (OSError, ValueError):
            pass
        return settings

    def save(self):
        try:
            SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
            temporary = SETTINGS_PATH.with_name(f"settings.{os.getpid()}.tmp")
            temporary.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
            temporary.replace(SETTINGS_PATH)
        except OSError:
            return False
        return True


def label(parent, text="", size=11, color=TEXT, background=PANEL, weight="normal", **kwargs):
    return tk.Label(parent, text=text, font=(FONT, size, weight), bg=background, fg=color, **kwargs)


def button(parent, text, command, primary=False, width=None):
    return tk.Button(parent, text=text, command=command, font=(FONT, 10, "bold"),
                     bg=MINT if primary else PANEL_RAISED, fg=BG if primary else TEXT,
                     activebackground=CYAN if primary else BORDER, activeforeground=BG if primary else TEXT,
                     highlightthickness=1, highlightbackground=BORDER, highlightcolor=CYAN,
                     relief="flat", borderwidth=0, padx=10, pady=4, cursor="hand2", width=width)


def panel(parent, bg=PANEL):
    return tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=BORDER)


class VolumeMeter(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, width=230, height=165, bg=PANEL, highlightthickness=0)
        self.values = None
        self.bind("<Configure>", lambda _: self.redraw())

    def show(self, level, cap, pinch, held):
        values = (None if level is None else round(level), cap,
                  None if pinch is None else round(pinch, 2), held)
        if values != self.values:
            self.values = values
            self.redraw()

    def redraw(self):
        if self.values is None:
            return
        self.delete("all")
        level, cap, pinch, held = self.values
        width, height = self.winfo_width(), self.winfo_height()
        if width < 100 or height < 90:
            return
        top, bottom = 13, height - 14
        left, right = 51, 129
        scale = (bottom - top) / 100
        accent = CYAN if held else MINT
        self.create_rectangle(left, top, right, bottom, fill=CAMERA_BG, outline=BORDER)
        if level:
            fill = bottom - level * scale
            self.create_rectangle(left + 2, fill, right - 1, bottom - 1, fill=accent, width=0)
        for mark in (0, 25, 50, 75, 100):
            y = bottom - mark * scale
            self.create_line(left - 10, y, left - 3, y, fill=MUTED)
            self.create_text(left - 15, y, text=str(mark), anchor="e", fill=MUTED, font=(FONT, 9))
        cap_y = bottom - cap * scale
        self.create_line(left, cap_y, right + 6, cap_y, fill=TEXT, dash=(4, 3))
        self.create_text(right + 11, cap_y, text="Cap", anchor="w", fill=TEXT, font=(FONT, 9, "bold"))
        bar_left, bar_right = right + 54, width - 15
        if bar_right > bar_left + 12:
            center = (bar_left + bar_right) / 2
            middle = (top + bottom) / 2
            self.create_text(center, middle - 24, text="PINCH RANGE", fill=MUTED, font=(FONT, 8, "bold"))
            self.create_line(bar_left, middle, bar_right, middle, fill=BORDER, width=5)
            if pinch is not None:
                x = bar_left + (bar_right - bar_left) * pinch
                self.create_line(bar_left, middle, x, middle, fill=CYAN, width=5)
                self.create_oval(x - 4, middle - 4, x + 4, middle + 4, fill=CYAN, width=0)
            self.create_text(bar_left, middle + 16, text="Lower", anchor="w", fill=MUTED, font=(FONT, 8))
            self.create_text(bar_right, middle + 16, text="Raise", anchor="e", fill=MUTED, font=(FONT, 8))


class App:
    def __init__(self, root):
        self.root = root
        self.settings = Settings.load()
        self.gestures = GestureControl()
        self.camera = CameraFeed(self.settings.camera)
        self.audio = VolumeEndpoint()
        self.media = MediaSession()
        self.last_packet = None
        self.last_seen_hand = False
        self.volume = None
        self.pinch = None
        self.line_orientation = None
        self.audio_poll = 0.0
        self.media_status = "Checking…"
        self.media_last_seen = time.monotonic()
        self.notice_until = 0.0
        self.calibration = None
        self.calibration_samples = deque()
        self.calibration_low = None
        self.settings_job = None
        self.key_down = set()
        self.key_releases = {}
        self.closing = False
        self.build()
        self.tick()

    @property
    def limits(self):
        return self.settings.minimum, self.settings.maximum

    def build(self):
        root = self.root
        root.title("VolumeControl")
        root.configure(bg=BG)
        root.geometry("1120x740")
        root.minsize(920, 665)
        root.grid_columnconfigure(0, weight=1)
        root.grid_rowconfigure(1, weight=1)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<FocusOut>", self.clear_keys)

        head = panel(root)
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 12))
        head.grid_columnconfigure(1, weight=1)
        label(head, "VolumeControl", 21, weight="bold").grid(row=0, column=0, padx=(16, 25), pady=10)
        self.tracking_label = label(head, "Starting camera…", 12, CYAN, weight="bold", anchor="w")
        self.tracking_label.grid(row=0, column=1, sticky="ew")
        self.fps_label = label(head, "— FPS", 10, MUTED, width=9, anchor="e")
        self.fps_label.grid(row=0, column=2, padx=(6, 13))
        self.pause_button = button(head, "Pause gestures", self.toggle_pause, width=15)
        self.pause_button.grid(row=0, column=3, padx=(0, 14))

        body = tk.Frame(root, bg=BG)
        body.grid(row=1, column=0, sticky="nsew", padx=18)
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)
        left = tk.Frame(body, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(0, weight=1)
        self.build_preview(left)
        self.build_guide(left)

        side = panel(body)
        side.grid(row=0, column=1, sticky="ns")
        side.grid_columnconfigure(0, weight=1, minsize=280)
        side.grid_rowconfigure(2, weight=1)
        label(side, "SYSTEM VOLUME", 10, MUTED, weight="bold").grid(row=0, sticky="w", padx=15, pady=(10, 0))
        reading = tk.Frame(side, bg=PANEL)
        reading.grid(row=1, sticky="ew", padx=14)
        self.level_label = label(reading, "—", 38, weight="bold")
        self.level_label.pack(side="left")
        self.audio_label = label(reading, "", 10, MUTED, wraplength=110, justify="left")
        self.audio_label.pack(side="right", padx=(8, 0))
        self.meter = VolumeMeter(side)
        self.meter.grid(row=2, sticky="nsew", padx=9)
        self.build_settings(side)

        label(root, "Spread fingers to raise · Pinch to lower · Space to pause · Q to quit",
              11, MUTED, BG, anchor="w").grid(row=2, column=0, sticky="ew", padx=20, pady=(10, 13))
        root.bind_class("VolumeControlKeys", "<KeyPress>", self.on_key)
        root.bind_class("VolumeControlKeys", "<KeyRelease>", self.on_key_up)
        self.bind_keys(root)

    def build_preview(self, parent):
        self.preview = tk.Canvas(parent, bg=CAMERA_BG, highlightthickness=1, highlightbackground=BORDER)
        self.preview.grid(row=0, column=0, sticky="nsew")
        self.preview.bind("<Configure>", lambda _: self.render_preview())
        self.preview_image = None
        self.preview_data = None
        self.preview_note = "Starting camera…"
        self.frame_item = self.preview.create_image(0, 0, anchor="center")
        self.note_item = self.preview.create_text(0, 0, fill=MUTED, font=(FONT, 13), justify="center")
        self.badge_box = self.preview.create_rectangle(0, 0, 0, 0, fill=BG, outline=BORDER)
        self.badge_text = self.preview.create_text(26, 24, anchor="w", fill=CYAN, font=(FONT, 10, "bold"))
        self.preview.itemconfigure(self.badge_box, state="hidden")
        self.preview.itemconfigure(self.badge_text, state="hidden")

    def build_guide(self, parent):
        guide = panel(parent)
        guide.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        guide.grid_columnconfigure(1, weight=1)
        self.mode_icon = tk.Canvas(guide, width=22, height=24, bg=PANEL, highlightthickness=0)
        self.mode_icon.grid(row=0, column=0, padx=(12, 5), pady=(6, 0))
        self.mode_label = label(guide, "Volume held", 13, CYAN, weight="bold", anchor="w")
        self.mode_label.grid(row=0, column=1, sticky="ew", pady=(7, 0))
        self.media_label = label(guide, "Media · Checking…", 10, MUTED, anchor="e")
        self.media_label.grid(row=0, column=2, sticky="e", padx=12, pady=(7, 0))
        self.gesture_hint = label(guide, "Vertical to adjust · Horizontal to hold", 10, MUTED, anchor="w")
        self.gesture_hint.grid(row=1, column=0, columnspan=3, sticky="ew", padx=14, pady=(0, 7))
        poses = tk.Frame(guide, bg=PANEL)
        poses.grid(row=2, column=0, columnspan=3, sticky="ew", padx=12, pady=(0, 8))
        for column, (name, pose) in enumerate((
            ("Pause", "Open palm"), ("Play", "Thumbs up"),
            ("Next", "Index + middle"), ("Previous", "Index + middle + ring"),
        )):
            poses.grid_columnconfigure(column, weight=1, uniform="poses")
            cell = tk.Frame(poses, bg=PANEL_RAISED)
            cell.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 5, 0))
            label(cell, name, 10, TEXT, PANEL_RAISED, "bold").pack(pady=(3, 0))
            label(cell, pose, 9, MUTED, PANEL_RAISED).pack(padx=4, pady=(0, 4))

    def build_settings(self, parent):
        controls = tk.Frame(parent, bg=PANEL)
        controls.grid(row=3, sticky="ew", padx=13, pady=(6, 12))
        controls.grid_columnconfigure(0, weight=1)
        self.add_slider(controls, 0, "Volume cap", 10, 100, self.settings.cap, "cap")
        self.add_slider(controls, 2, "Sensitivity", 1, 5, self.settings.sensitivity, "sensitivity")
        choices = tk.Frame(controls, bg=PANEL)
        choices.grid(row=4, sticky="ew", pady=(6, 7))
        choices.columnconfigure(1, weight=1)
        self.camera_button = button(choices, f"Camera {self.settings.camera + 1}", self.cycle_camera, width=9)
        self.camera_button.grid(row=0, column=0)
        self.hand_button = button(choices, f"{self.settings.hand} hand", self.cycle_hand, width=10)
        self.hand_button.grid(row=0, column=1, padx=5, sticky="ew")
        button(choices, "Retry", self.retry).grid(row=0, column=2)

        actions = tk.Frame(controls, bg=PANEL)
        actions.grid(row=5, sticky="ew")
        actions.columnconfigure(0, weight=1)
        self.calibration_button = button(actions, "Quick calibration", self.calibrate, primary=True)
        self.calibration_button.grid(row=0, column=0, sticky="ew")
        self.cancel_calibration = button(actions, "Cancel", self.cancel_calibrate)
        self.cancel_calibration.grid(row=0, column=1, padx=(5, 0))
        self.cancel_calibration.grid_remove()
        self.calibration_label = label(controls, "Capture your comfortable pinch range.",
                                       9, MUTED, anchor="nw", justify="left", wraplength=251, height=2)
        self.calibration_label.grid(row=6, sticky="ew", pady=(5, 0))

    def add_slider(self, parent, row, title, start, end, initial, key):
        caption = label(parent, size=10, weight="bold", anchor="w")
        caption.grid(row=row, sticky="ew")

        def show(value):
            number = int(float(value))
            display = f"{number}%" if key == "cap" else ("Slowest", "Slow", "Balanced", "Fast", "Fastest")[number - 1]
            caption.configure(text=f"{title}  ·  {display}")

        def change(value):
            show(value)
            setattr(self.settings, key, int(float(value)))
            self.gestures.hold_volume()
            self.queue_save()

        # Starting at the saved value must not trigger an audio update or rewrite settings.
        scale = tk.Scale(parent, from_=start, to=end, orient="horizontal", showvalue=False,
                         bg=PANEL_RAISED, activebackground=CYAN, troughcolor=CAMERA_BG,
                         width=10, sliderlength=24, borderwidth=0, highlightthickness=1,
                         highlightcolor=CYAN, highlightbackground=PANEL, takefocus=True)
        scale.set(initial)
        scale.configure(command=change)
        scale.grid(row=row + 1, sticky="ew", pady=(0, 5))
        show(initial)

    def bind_keys(self, widget):
        widget.bindtags(("VolumeControlKeys", *widget.bindtags()))
        for child in widget.winfo_children():
            self.bind_keys(child)

    def clear_keys(self, _=None):
        self.key_down.clear()

    def on_key(self, event):
        key = event.keysym.lower()
        actions = {"space": self.toggle_pause, "q": self.close, "c": self.calibrate,
                   "r": self.retry, "escape": self.cancel_calibrate}
        if key not in actions:
            return None
        release = self.key_releases.pop(key, None)
        if release is not None:
            self.root.after_cancel(release)
        if key not in self.key_down:
            self.key_down.add(key)
            actions[key]()
        return "break"

    def on_key_up(self, event):
        key = event.keysym.lower()
        if key in self.key_down:
            def release():
                self.key_down.discard(key)
                self.key_releases.pop(key, None)
            self.key_releases[key] = self.root.after(35, release)
            return "break"
        return None

    def cycle_camera(self):
        self.settings.camera = (self.settings.camera + 1) % 10
        self.camera_button.configure(text=f"Camera {self.settings.camera + 1}")
        self.restart_camera()
        self.queue_save()

    def restart_camera(self):
        self.camera.select(self.settings.camera)
        self.last_seen_hand = False
        self.preview_data = None
        self.preview_note = "Starting camera…"
        self.render_preview()
        self.gestures.interrupt()
        self.calibration_samples.clear()
        self.media.clear()

    def retry(self):
        self.restart_camera()
        self.audio.control = None
        self.audio_poll = 0

    def cycle_hand(self):
        sides = ("Any", "Left", "Right")
        self.settings.hand = sides[(sides.index(self.settings.hand) + 1) % len(sides)]
        self.hand_button.configure(text=f"{self.settings.hand} hand")
        self.last_seen_hand = False
        self.gestures.interrupt()
        self.calibration_samples.clear()
        self.media.clear()
        self.queue_save()

    def toggle_pause(self):
        self.gestures.paused = not self.gestures.paused
        self.gestures.interrupt()
        self.media.clear()
        self.pause_button.configure(text="Resume gestures" if self.gestures.paused else "Pause gestures")

    def calibrate(self):
        if self.calibration is None:
            self.calibration = "minimum"
            self.gestures.interrupt()
            self.media.clear()
            self.calibration_samples.clear()
            self.calibration_button.configure(text="Capture close")
            self.cancel_calibration.grid()
            self.calibration_label.configure(text="1 of 2 · Hold a comfortable close pinch, then capture.", fg=CYAN)
            return
        samples = self.calibration_samples
        if len(samples) < 3 or samples[-1][0] - samples[0][0] < 0.34:
            self.calibration_label.configure(text="Keep your full hand in view and hold the pinch steady.", fg=CYAN)
            return
        distances = [distance for _, distance in samples]
        if max(distances) - min(distances) > 0.11:
            self.calibration_label.configure(text="Hold your fingers steady briefly, then capture again.", fg=CYAN)
            return
        distance = statistics.median(distances)
        if self.calibration == "minimum":
            self.calibration_low = distance
            self.calibration = "maximum"
            samples.clear()
            self.calibration_button.configure(text="Capture wide")
            self.calibration_label.configure(text="2 of 2 · Spread to a comfortable distance, then capture.", fg=CYAN)
            return
        if distance - self.calibration_low < 0.18 or distance > 3:
            self.calibration_label.configure(text="Spread farther from the first position and capture again.", fg=CYAN)
            return
        self.settings.minimum, self.settings.maximum = self.calibration_low, distance
        self.cancel_calibrate()
        self.calibration_label.configure(text="Range calibrated · Ready to use.", fg=MINT)
        self.queue_save()

    def cancel_calibrate(self):
        if self.calibration is not None:
            self.calibration = None
            self.calibration_samples.clear()
            self.gestures.interrupt()
            self.calibration_button.configure(text="Quick calibration")
            self.cancel_calibration.grid_remove()
            self.calibration_label.configure(text="Capture your comfortable pinch range.", fg=MUTED)

    def queue_save(self):
        if self.settings_job:
            self.root.after_cancel(self.settings_job)
        self.settings_job = self.root.after(400, self.save)

    def save(self):
        self.settings_job = None
        if not self.settings.save():
            self.calibration_label.configure(text="Windows could not save settings for the next launch.", fg=ERROR)

    def refresh_audio(self, now):
        if now >= self.audio_poll:
            device_id = self.audio.device_id
            self.audio_poll = now + 0.40
            try:
                self.volume = self.audio.refresh()
                if device_id != self.audio.device_id:
                    self.gestures.hold_volume()
            except Exception:
                self.volume = self.audio.control = None
                self.gestures.hold_volume()

    def read_media(self, now):
        try:
            while True:
                status, message = self.media.results.get_nowait()
                self.media_status = status
                self.media_last_seen = now
                if message:
                    color = MINT if message in ("Media paused", "Media playing", "Next track", "Previous track") else CYAN
                    self.media_label.configure(text=message, fg=ERROR if message == "Media error" else color)
                    self.notice_until = now + 2.4
        except Empty:
            pass
        if now >= self.notice_until:
            status = "Unavailable" if now - self.media_last_seen > 3.5 else self.media_status
            self.media_label.configure(text=f"Media · {status}",
                                       fg=ERROR if status in ("Unavailable", "Media unavailable") else MUTED)

    def handle_frame(self, packet, now):
        allowed = [hand for hand in packet.hands if self.settings.hand in ("Any", hand.side)]
        hand = allowed[0] if len(allowed) == 1 else None
        usable = hand is not None and hand.complete
        if not usable:
            self.calibration_samples.clear()
            self.media.clear()
        new_volume, media_action = self.gestures.update(
            hand, packet.time, self.volume, self.settings.cap, self.settings.sensitivity,
            self.limits, calibrating=self.calibration is not None,
        )
        if self.calibration:
            samples = self.calibration_samples
            if self.gestures.stable:
                samples.append((packet.time, hand.distance))
                while samples and packet.time - samples[0][0] > 0.56:
                    samples.popleft()
            else:
                samples.clear()

        if new_volume is not None:
            try:
                self.volume = self.audio.set(new_volume)
            except Exception:
                self.volume = self.audio.control = None
                self.gestures.hold_volume()
        if media_action:
            if now - self.media_last_seen > 3.5:
                self.media_label.configure(text="Media session unavailable", fg=ERROR)
                self.notice_until = now + 2.4
            elif not self.media.send(media_action):
                self.media_label.configure(text="Media command busy", fg=CYAN)
                self.notice_until = now + 1.2

        status = "Show your hand"
        if hand is not None:
            self.last_seen_hand = True
            if not hand.complete:
                status = "Keep your full hand in view"
            elif not self.gestures.stable:
                status = "Stabilizing tracking…"
            else:
                status = f"Tracking · {hand.side} hand"
        elif len(allowed) > 1:
            status = "Show one hand"
        elif packet.hands:
            status = f"Show your {self.settings.hand.lower()} hand"
        elif self.last_seen_hand:
            status = "Hand lost"

        self.set_tracking(status, MINT if self.gestures.stable else CYAN, packet.fps)
        self.preview_data = (packet.image, packet.hands, hand)
        self.preview_note = ""
        self.render_preview()
        self.pinch = clamp((hand.distance - self.limits[0]) / (self.limits[1] - self.limits[0]), 0, 1) if usable else None
        self.line_orientation = hand.orientation if usable else None

    def set_tracking(self, status, color, fps=0.0):
        self.tracking_label.configure(text=status, fg=color)
        self.fps_label.configure(text=f"{fps:.0f} FPS" if fps else "— FPS")

    def render_preview(self):
        width, height = self.preview.winfo_width(), self.preview.winfo_height()
        if width < 4 or height < 4:
            return
        self.preview.coords(self.frame_item, width / 2, height / 2)
        self.preview.coords(self.note_item, width / 2, height / 2)
        self.preview.itemconfigure(self.note_item, text=self.preview_note, width=width - 50)
        if self.preview_data is None:
            self.preview.itemconfigure(self.frame_item, image="")
            self.preview.itemconfigure(self.badge_text, state="hidden")
            self.preview.itemconfigure(self.badge_box, state="hidden")
            self.preview_image = None
            return

        frame, hands, active = self.preview_data
        self.preview.itemconfigure(self.badge_text, text=f"CAMERA {self.settings.camera + 1}", state="normal")
        self.preview.itemconfigure(self.badge_box, state="normal")
        bounds = self.preview.bbox(self.badge_text)
        self.preview.coords(self.badge_box, 15, 11, bounds[2] + 10, 37)
        frame_height, frame_width = frame.shape[:2]
        scale = min(width / frame_width, height / frame_height)
        size = (max(1, int(frame_width * scale)), max(1, int(frame_height * scale)))
        image = cv2.resize(frame, size, interpolation=cv2.INTER_LINEAR)
        for hand in hands:
            points = [(int(x * scale), int(y * scale)) for x, y, _ in hand.points]
            mint = (117, 241, 205)
            color = mint if hand is active and hand.complete else (142, 220, 245)
            outline = (12, 26, 34)
            for a, b in HAND_BONES:
                cv2.line(image, points[a], points[b], outline, 5, cv2.LINE_AA)
                cv2.line(image, points[a], points[b], color, 2, cv2.LINE_AA)
            for point in points:
                cv2.circle(image, point, 3, outline, -1, cv2.LINE_AA)
                cv2.circle(image, point, 2, color, -1, cv2.LINE_AA)
            if hand is active:
                cv2.line(image, points[4], points[8], outline, 6, cv2.LINE_AA)
                cv2.line(image, points[4], points[8], (142, 220, 245), 3, cv2.LINE_AA)
                for index in (4, 8):
                    cv2.circle(image, points[index], 10, outline, -1, cv2.LINE_AA)
                    cv2.circle(image, points[index], 8, color, 2, cv2.LINE_AA)
                    cv2.circle(image, points[index], 3, (244, 255, 255), -1, cv2.LINE_AA)
        self.preview_image = ImageTk.PhotoImage(image=Image.fromarray(image))
        self.preview.itemconfigure(self.frame_item, image=self.preview_image)

    def show_mode(self):
        control = self.gestures
        held = control.mode == "held" or self.volume is None
        self.mode_label.configure(text="Volume held" if held else "Volume control", fg=CYAN if held else MINT)
        self.mode_icon.delete("all")
        if held:
            self.mode_icon.create_arc(6, 3, 16, 14, start=0, extent=180, style="arc", outline=CYAN, width=2)
            self.mode_icon.create_rectangle(4, 9, 18, 20, outline=CYAN, width=2)
            self.mode_icon.create_line(11, 13, 11, 16, fill=CYAN, width=2)
        else:
            for x, y in ((5, 15), (11, 9), (17, 4)):
                self.mode_icon.create_line(x, 20, x, y, fill=MINT, width=3)

        hint = "Vertical to adjust · Horizontal to hold · Hold media poses briefly"
        if control.paused:
            hint = "Gestures paused · Space to resume"
        elif self.calibration:
            hint = "Calibrating · Gesture controls held"
        elif control.pose_candidate:
            if control.pose_latched:
                hint = "Release to a neutral hand before the next media gesture"
            else:
                hint = f"Recognizing {POSE_LABELS[control.pose_candidate]} · {int(control.pose_progress * 100)}%"
        elif control.stable and self.line_orientation is None:
            hint = "Angle transition · Align thumb and index vertically or horizontally"
        self.gesture_hint.configure(text=hint)
        self.level_label.configure(text="—" if self.volume is None else f"{self.volume:.0f}%")
        self.audio_label.configure(text="Audio unavailable" if self.volume is None else "", fg=ERROR)
        self.meter.show(self.volume, self.settings.cap, self.pinch, held)

    def tick(self):
        if self.closing:
            return
        now = time.monotonic()
        self.refresh_audio(now)
        self.read_media(now)
        packet = self.camera.latest
        if packet is not None and (packet.index, packet.generation) == self.camera.selection:
            if packet.error:
                self.set_tracking(packet.error, ERROR)
                self.preview_note = packet.detail
                self.preview_data = None
            elif now - packet.time > MAX_FRAME_GAP + 0.15:
                self.set_tracking("Camera waiting", CYAN)
                self.preview_note = "Waiting for a fresh webcam frame."
                self.preview_data = None
            elif packet is not self.last_packet:
                self.handle_frame(packet, now)
            self.last_packet = packet
        else:
            self.set_tracking("Starting camera…", CYAN)
            self.preview_data = None
            self.preview_note = "Starting camera…"

        if self.preview_data is None:
            self.gestures.interrupt()
            self.media.clear()
            self.calibration_samples.clear()
            self.pinch = None
            self.line_orientation = None
            self.render_preview()
        self.show_mode()
        self.root.after(22, self.tick)

    def close(self):
        self.closing = True
        if self.settings_job is not None:
            self.root.after_cancel(self.settings_job)
            self.save()
        self.camera.close()
        self.media.stop.set()
        self.media.clear()
        self.root.destroy()


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    try:
        App(root)
    except Exception as error:
        root.withdraw()
        messagebox.showerror("VolumeControl", f"VolumeControl could not start.\n\n{error}", parent=root)
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()

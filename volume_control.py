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
from tkinter import font as tkfont, messagebox

import cv2
from PIL import Image, ImageDraw, ImageTk

from devices import MEDIA_CONFIRMATIONS, CameraFeed, MediaSession, VolumeEndpoint
from gestures import DEFAULT_RANGE, HAND_BONES, MAX_FRAME_GAP, GestureControl, clamp


BG = "#0e151d"
PANEL = "#17222d"
PANEL_RAISED = "#223444"
BORDER = "#304456"
TEXT = "#eff7fa"
MUTED = "#a8bdcb"
MINT = "#75f1cd"
CYAN = "#8edcf5"
ERROR = "#ff9094"
CAMERA_BG = "#080e15"
FONT = "Segoe UI"
WINDOW_PADDING = 16
ROW_GAP = 8
MEDIA_PROMPTS = {
    "pause": ("Hold to pause", "Pausing playback…"),
    "play": ("Hold to play", "Starting playback…"),
    "next": ("Hold for next track", "Skipping to next track…"),
    "previous": ("Hold for previous track", "Returning to previous track…"),
}
DEMO_STEPS = (
    "Pinch to lower · Spread to raise",
    "Turn thumb and index sideways to hold",
    "Open palm · Hold to pause",
    "Thumbs up, other fingers curled · Hold to play",
    "Index and middle up, thumb tucked · Hold for next track",
    "Index, middle, and ring up, thumb tucked · Hold for previous track",
)
SETTINGS_PATH = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "VolumeControl" / "settings.json"


@dataclass
class Settings:
    camera: int = 0
    hand: str = "Any"
    sensitivity: int = 3
    cap: int = 75
    minimum: float = DEFAULT_RANGE[0]
    maximum: float = DEFAULT_RANGE[1]
    show_skeleton: bool = False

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
            if type(data.get("show_skeleton")) is bool:
                settings.show_skeleton = data["show_skeleton"]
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


def rounded_image(size, radius, fill, outline, stroke=1):
    image = Image.new("RGBA", size)
    bounds = (0, 0, size[0] - 1, size[1] - 1)
    ImageDraw.Draw(image).rounded_rectangle(bounds, radius, fill=fill, outline=outline, width=stroke)
    return image


def button(parent, text, command, primary=False, reserve=None, variable=None):
    control_font = tkfont.Font(root=parent, family=FONT, size=10, weight="bold")
    size = (max(control_font.measure(text), control_font.measure(reserve or "")) + 28,
            control_font.metrics("linespace") + 14)
    fill = MINT if primary else PANEL_RAISED
    background = parent.cget("bg")
    options = dict(text=text, command=command, font=(FONT, 10, "bold"), compound="center",
                   bg=background, fg=BG if primary else TEXT, activebackground=background,
                   activeforeground=BG if primary else TEXT, disabledforeground=MUTED,
                   relief="flat", overrelief="flat", borderwidth=0, highlightthickness=0,
                   padx=0, pady=0, cursor="hand2", takefocus=True)
    if variable is None:
        widget = tk.Button(parent, **options)
    else:
        widget = tk.Checkbutton(parent, variable=variable, indicatoron=False, selectcolor=background,
                                offrelief="flat", **options)
    images = {}
    for focused in (False, True):
        for selected in ((False, True) if variable is not None else (False,)):
            edge = CYAN if focused else MINT if selected or primary else BORDER
            surface = "#244d4d" if selected else fill
            images[focused, selected] = ImageTk.PhotoImage(
                rounded_image(size, 9, surface, edge, stroke=2 if focused else 1), master=widget
            )

    def style(event=None):
        focus = widget.focus_get() is widget
        widget.configure(image=images[focus, False])
        if variable is not None:
            widget.configure(selectimage=images[focus, True])

    widget.bind("<FocusIn>", style)
    widget.bind("<FocusOut>", style)
    widget.surface_images = images
    style()
    return widget


class RoundedPanel(tk.Frame):
    def __init__(self, parent, horizontal=16, vertical=8):
        super().__init__(parent, bg=BG)
        surface = tk.Canvas(self, bg=BG, highlightthickness=0)
        surface.place(relwidth=1, relheight=1)
        layer = surface.create_image(0, 0, anchor="nw")

        def redraw(event):
            self.surface_image = ImageTk.PhotoImage(
                rounded_image((event.width, event.height), 16, PANEL, BORDER), master=surface
            )
            surface.itemconfigure(layer, image=self.surface_image)

        surface.bind("<Configure>", redraw)
        self.content = tk.Frame(self, bg=PANEL)
        self.content.pack(expand=True, fill="both", padx=horizontal, pady=vertical)


class VolumeMeter(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, width=150, height=49, bg=PANEL, highlightthickness=0)
        self.values = None
        self.bind("<Configure>", lambda _: self.redraw())

    def show(self, level, cap, adjusting):
        values = (None if level is None else round(level, 2), cap, adjusting)
        if values != self.values:
            self.values = values
            self.redraw()

    def redraw(self):
        if self.values is None:
            return
        self.delete("all")
        level, cap, adjusting = self.values
        width, height = self.winfo_width(), self.winfo_height()
        if width < 60 or height < 40:
            return
        left, right, y = 6, width - 6, height - 21
        self.create_line(left, y, right, y, fill=BORDER, width=10, capstyle="round")
        if level and level > 0:
            volume_x = left + (right - left) * clamp(level, 0, 100) / 100
            self.create_line(left, y, volume_x, y, fill=MINT if adjusting else CYAN, width=10, capstyle="round")
        cap_x = left + (right - left) * cap / 100
        self.create_line(cap_x, y - 10, cap_x, y + 8, fill=TEXT, width=2)
        self.create_text(min(max(cap_x, 37), width - 37), y - 17, text=f"{cap}% cap",
                         fill=TEXT, font=(FONT, 9, "bold"))
        self.create_text(left - 2, height - 6, text="0%", anchor="w", fill=MUTED, font=(FONT, 8))
        self.create_text(right + 2, height - 6, text="100%", anchor="e", fill=MUTED, font=(FONT, 8))


class App:
    def __init__(self, root):
        self.root = root
        self.settings = Settings.load()
        self.gestures = GestureControl()
        self.camera = CameraFeed(self.settings.camera)
        self.audio = VolumeEndpoint()
        self.media = MediaSession()
        self.last_packet = None
        self.volume = None
        self.audio_poll = 0.0
        self.media_status = "Checking…"
        self.media_last_seen = time.monotonic()
        self.media_notice = ""
        self.media_notice_color = CYAN
        self.notice_until = 0.0
        self.cap_notice_until = 0.0
        self.cap_was_reached = False
        self.strip_status = None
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
        width = min(1120, root.winfo_screenwidth() - 32)
        height = min(830, root.winfo_screenheight() - 72)
        root.geometry(f"{width}x{height}")
        root.minsize(820, 550)
        root.grid_columnconfigure(0, weight=1)
        root.grid_rowconfigure(1, weight=1, minsize=230)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<FocusOut>", self.clear_keys)

        head = tk.Frame(root, bg=BG)
        head.grid(row=0, column=0, sticky="ew", padx=WINDOW_PADDING, pady=(12, ROW_GAP))
        tracking_font = tkfont.Font(root=root, family=FONT, size=10)
        tracking_width = tracking_font.measure("Keep your full hand in view") + 24
        head.grid_columnconfigure(1, weight=1, minsize=tracking_width)
        label(head, "VolumeControl", 19, background=BG, weight="bold").grid(row=0, column=0)
        self.tracking_label = label(head, "Starting camera…", 10, CYAN, BG, anchor="w")
        self.tracking_label.grid(row=0, column=1, sticky="ew", padx=(14, 6))
        self.skeleton = tk.BooleanVar(root, self.settings.show_skeleton)
        button(head, "Show skeleton", self.toggle_skeleton, variable=self.skeleton).grid(row=0, column=2)
        self.settings_button = button(head, "Settings", self.toggle_settings, reserve="Hide settings")
        self.settings_button.grid(row=0, column=3, padx=ROW_GAP)
        self.pause_button = button(head, "Pause gestures", self.toggle_pause, reserve="Resume gestures")
        self.pause_button.grid(row=0, column=4)

        self.build_preview(root)
        self.build_volume_strip(root)
        self.build_diagnostics(root)
        self.build_guide(root)
        self.build_settings(root)
        root.bind_class("VolumeControlKeys", "<KeyPress>", self.on_key)
        root.bind_class("VolumeControlKeys", "<KeyRelease>", self.on_key_up)
        self.bind_keys(root)
        self.fit_window()

    def build_preview(self, parent):
        self.preview = tk.Canvas(parent, bg=BG, width=1, height=230, highlightthickness=0)
        self.preview.grid(row=1, column=0, sticky="nsew", padx=WINDOW_PADDING)
        self.preview.bind("<Configure>", lambda _: self.queue_preview())
        self.preview_image = None
        self.preview_data = None
        self.preview_layout = None
        self.preview_job = None
        self.preview_note = "Starting camera…"
        self.framing_setup = True
        self.backdrop_item = self.preview.create_image(0, 0, anchor="nw")
        self.frame_item = self.preview.create_image(0, 0, anchor="nw")
        self.note_item = self.preview.create_text(0, 0, fill=MUTED, font=(FONT, 13), justify="center")

    def build_volume_strip(self, parent):
        strip = RoundedPanel(parent)
        strip.grid(row=2, column=0, sticky="ew", padx=WINDOW_PADDING, pady=(ROW_GAP, 0))
        body = strip.content
        body.grid_columnconfigure(1, weight=1)

        reading = tk.Frame(body, bg=PANEL)
        reading.grid(row=0, column=0, sticky="w", padx=(0, 18))
        self.audio_label = label(reading, "Audio unavailable", 10, ERROR, anchor="w", padx=0, pady=0)
        self.audio_label.pack(anchor="w")
        self.level_label = label(reading, "—", 36, weight="bold", width=5, anchor="w", padx=0, pady=0)
        self.level_label.pack(anchor="w")

        self.meter = VolumeMeter(body)
        self.meter.grid(row=0, column=1, sticky="ew", padx=(0, 18))
        tk.Frame(body, bg=BORDER, width=1).grid(row=0, column=2, sticky="ns", pady=6)

        status = tk.Frame(body, bg=PANEL)
        status.grid(row=0, column=3, sticky="ew", padx=(16, 0))
        detail_font = tkfont.Font(root=parent, family=FONT, size=11)
        status_width = detail_font.measure("Volume held · Bring your hand into view") + 12
        status.grid_columnconfigure(0, weight=1, minsize=status_width)
        self.mode_label = label(status, "Volume held", 15, CYAN, weight="bold", anchor="w", justify="left",
                                wraplength=status_width, padx=0)
        self.mode_label.grid(row=0, sticky="ew")
        self.status_detail = label(status, "Bring your hand into view", 11, MUTED, anchor="w", justify="left",
                                   wraplength=status_width, padx=0)
        self.status_detail.grid(row=1, sticky="ew")
        self.media_progress = tk.Canvas(status, height=5, bg=PANEL, highlightthickness=0)
        self.media_progress.grid(row=2, sticky="ew", pady=(3, 0))
        self.media_progress.bind("<Configure>", lambda _: self.draw_media_progress())
        self.progress_track = self.media_progress.create_rectangle(0, 0, 0, 0, fill=BORDER, width=0)
        self.progress_fill = self.media_progress.create_rectangle(0, 0, 0, 0, fill=MINT, width=0)
        self.media_progress.itemconfigure("all", state="hidden")

    def build_diagnostics(self, parent):
        diagnostics = RoundedPanel(parent, vertical=6)
        diagnostics.grid(row=3, column=0, sticky="ew", padx=WINDOW_PADDING, pady=(ROW_GAP, 0))
        body = diagnostics.content
        self.diagnostics = []
        for column, title in enumerate(("Angle", "Pinch distance", "FPS")):
            body.grid_columnconfigure(column, weight=1, uniform="readings")
            group = tk.Frame(body, bg=PANEL)
            group.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 14,
                                                               0 if column == 2 else 12))
            label(group, title, 11, MUTED, padx=0).pack(side="left")
            value = label(group, "—", 11, weight="bold", padx=0)
            value.pack(side="right", padx=(8, 0))
            if column != 2:
                tk.Frame(body, bg=BORDER, width=1).grid(row=0, column=column, sticky="nse")
            self.diagnostics.append(value)

    def build_guide(self, parent):
        guide = RoundedPanel(parent, vertical=6)
        guide.grid(row=4, column=0, sticky="ew", padx=WINDOW_PADDING, pady=(ROW_GAP, 10))
        body = guide.content
        body.grid_columnconfigure(1, weight=1)
        self.demo_step = 0
        self.gesture_hint = label(body, "", 12, weight="bold", justify="center")
        self.gesture_hint.grid(row=0, column=1, sticky="ew", padx=14, pady=2)
        self.gesture_hint.bind("<Configure>", lambda event: self.gesture_hint.configure(wraplength=event.width - 4))
        self.back_button = button(body, "Back", lambda: self.advance_guide(-1))
        self.back_button.grid(row=0, column=0)
        self.next_button = button(body, "Next", lambda: self.advance_guide(1))
        self.next_button.grid(row=0, column=2)
        self.advance_guide(0)

    def advance_guide(self, offset):
        self.demo_step = clamp(self.demo_step + offset, 0, len(DEMO_STEPS) - 1)
        self.gesture_hint.configure(text=DEMO_STEPS[self.demo_step])
        self.back_button.configure(state="normal" if self.demo_step else "disabled")
        self.next_button.configure(state="normal" if self.demo_step < len(DEMO_STEPS) - 1 else "disabled")

    def build_settings(self, parent):
        self.settings_panel = RoundedPanel(parent)
        self.settings_panel.grid(row=5, column=0, sticky="ew", padx=WINDOW_PADDING, pady=(0, 10))
        controls = self.settings_panel.content
        controls.grid_columnconfigure((0, 1), weight=1, uniform="settings")
        self.add_slider(controls, 0, "Volume cap", 10, 100, self.settings.cap, "cap")
        self.add_slider(controls, 1, "Sensitivity", 1, 5, self.settings.sensitivity, "sensitivity")

        choices = tk.Frame(controls, bg=PANEL)
        choices.grid(row=0, column=2, rowspan=2, padx=(6, 0), sticky="e")
        self.camera_button = button(choices, f"Camera {self.settings.camera + 1}", self.cycle_camera, reserve="Camera 10")
        self.camera_button.grid(row=0, column=0)
        self.hand_button = button(choices, f"{self.settings.hand} hand", self.cycle_hand, reserve="Right hand")
        self.hand_button.grid(row=0, column=1, padx=6)
        button(choices, "Retry", self.retry).grid(row=0, column=2)

        actions = tk.Frame(controls, bg=PANEL)
        actions.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(ROW_GAP, 0))
        actions.grid_columnconfigure(0, weight=1)
        self.calibration_label = label(actions, "Capture your comfortable pinch range.",
                                       11, MUTED, anchor="w", justify="left", padx=0)
        self.calibration_label.grid(row=0, column=0, sticky="ew", padx=(0, 14), pady=2)
        self.calibration_label.bind("<Configure>", lambda event: self.calibration_label.configure(
            wraplength=event.width - 4))
        self.calibration_button = button(actions, "Quick calibration", self.calibrate, primary=True)
        self.calibration_button.grid(row=0, column=1)
        self.cancel_calibration = button(actions, "Cancel", self.cancel_calibrate)
        self.cancel_calibration.grid(row=0, column=2, padx=(ROW_GAP, 0))
        self.cancel_calibration.grid_remove()
        self.settings_panel.grid_remove()

    def toggle_settings(self):
        visible = self.settings_panel.winfo_manager() == "grid"
        if visible:
            self.settings_panel.grid_remove()
        else:
            self.settings_panel.grid()
        self.settings_button.configure(text="Settings" if visible else "Hide settings")
        self.fit_window()

    def fit_window(self):
        self.root.update_idletasks()
        minimum_width = max(820, self.root.winfo_reqwidth())
        minimum_height = max(550, self.root.winfo_reqheight())
        self.root.minsize(minimum_width, minimum_height)
        width, height = self.root.winfo_width(), self.root.winfo_height()
        if width < minimum_width or height < minimum_height:
            self.root.geometry(f"{max(width, minimum_width)}x{max(height, minimum_height)}")

    def toggle_skeleton(self):
        self.settings.show_skeleton = self.skeleton.get()
        self.queue_save()
        self.queue_preview()

    def add_slider(self, parent, column, title, start, end, initial, key):
        caption = label(parent, size=10, weight="bold", anchor="w")
        caption.grid(row=0, column=column, sticky="ew")

        def show(value):
            number = int(float(value))
            display = f"{number}%" if key == "cap" else ("Slowest", "Slow", "Balanced", "Fast", "Fastest")[number - 1]
            caption.configure(text=f"{title}  ·  {display}")

        def change(value):
            show(value)
            setattr(self.settings, key, int(float(value)))
            self.gestures.hold_volume()
            self.cap_notice_until = 0
            self.queue_save()

        scale = tk.Scale(parent, from_=start, to=end, orient="horizontal", showvalue=False,
                         bg=PANEL_RAISED, activebackground=CYAN, troughcolor=CAMERA_BG,
                         width=10, sliderlength=24, borderwidth=0, highlightthickness=1,
                         highlightcolor=CYAN, highlightbackground=PANEL, takefocus=True)
        scale.set(initial)
        scale.configure(command=change)
        scale.grid(row=1, column=column, sticky="ew", padx=(0, 10))
        show(initial)


    def bind_keys(self, widget):
        widget.bindtags(("VolumeControlKeys", *widget.bindtags()))
        for child in widget.winfo_children():
            self.bind_keys(child)

    def clear_keys(self, _=None):
        self.key_down.clear()

    def on_key(self, event):
        key = event.keysym.lower()
        if key == "space" and isinstance(event.widget, (tk.Button, tk.Checkbutton, tk.Scale)):
            return None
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
        self.framing_setup = True
        self.preview_data = None
        self.preview_note = "Starting camera…"
        self.queue_preview()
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
        self.framing_setup = True
        if self.preview_data is not None:
            frame, _ = self.preview_data
            self.preview_data = (frame, None)
        self.queue_preview()
        self.gestures.interrupt()
        self.calibration_samples.clear()
        self.media.clear()
        self.queue_save()

    def toggle_pause(self):
        self.gestures.paused = not self.gestures.paused
        self.gestures.interrupt()
        self.media.clear()
        self.notice_until = self.cap_notice_until = 0.0
        self.pause_button.configure(text="Resume gestures" if self.gestures.paused else "Pause gestures")
        self.queue_preview()

    def calibrate(self):
        if not self.settings_panel.winfo_manager():
            self.toggle_settings()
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

    def set_volume(self, percent):
        if percent == self.volume:
            return
        self.volume = percent
        self.level_label.configure(text="—" if percent is None else f"{percent:.0f}%")
        self.audio_label.configure(text="Audio unavailable" if percent is None else "System volume",
                                   fg=ERROR if percent is None else MUTED)

    def refresh_audio(self, now):
        if now >= self.audio_poll:
            device_id = self.audio.device_id
            self.audio_poll = now + 0.25
            try:
                level = self.audio.refresh()
                if (device_id != self.audio.device_id or
                        (self.volume is not None and abs(level - self.volume) > 0.05)):
                    self.gestures.hold_volume()
                    self.cap_notice_until = 0
                self.set_volume(level)
            except Exception:
                self.set_volume(None)
                self.audio.control = None
                self.gestures.hold_volume()

    def show_media_notice(self, message, now, color=CYAN, duration=2.4):
        self.media_notice = message
        self.media_notice_color = color
        self.notice_until = now + duration

    def read_media(self, now):
        try:
            while True:
                status, message = self.media.results.get_nowait()
                self.media_status = status
                self.media_last_seen = now
                if message:
                    color = MINT if message in MEDIA_CONFIRMATIONS else ERROR
                    self.show_media_notice(message, now, color)
        except Empty:
            pass

    def handle_frame(self, packet, now):
        allowed = [hand for hand in packet.hands if self.settings.hand in ("Any", hand.side)]
        hand = allowed[0] if len(allowed) == 1 else None
        usable = hand is not None and hand.complete
        if not usable:
            self.calibration_samples.clear()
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
                self.set_volume(self.audio.set(new_volume))
            except Exception:
                self.set_volume(None)
                self.audio.control = None
                self.gestures.hold_volume()
        cap_reached = (self.gestures.cap_reached and self.volume is not None
                       and self.volume >= self.settings.cap - 0.05)
        if cap_reached and not self.cap_was_reached:
            self.cap_notice_until = now + 1.7
        elif self.gestures.active_orientation != "vertical":
            self.cap_notice_until = 0
        self.cap_was_reached = cap_reached
        if media_action:
            if now - self.media_last_seen > 3.5:
                self.show_media_notice("Media session unavailable", now, ERROR)
            elif self.media.send(media_action):
                self.show_media_notice(MEDIA_PROMPTS[media_action][1], now, duration=2.1)
            else:
                self.show_media_notice("Media command busy", now, duration=1.2)

        status = "Camera ready"
        if hand is not None:
            if not usable:
                status = "Keep your full hand in view"
            elif self.gestures.stable:
                self.framing_setup = False
                status = f"Tracking · {hand.side} hand"
            else:
                status = "Stabilizing tracking…"
        elif len(allowed) > 1:
            status = "Show one hand"
        elif packet.hands:
            status = f"Show your {self.settings.hand.lower()} hand"

        self.tracking_label.configure(text=status, fg=MINT if self.gestures.stable else CYAN)
        self.set_diagnostics(hand if usable else None, packet.fps)
        self.preview_data = (packet.image, hand)
        self.preview_note = ""
        self.queue_preview()

    def set_diagnostics(self, hand=None, fps=0.0):
        values = (f"{hand.angle:.0f}°" if hand else "—",
                  f"{hand.distance:.2f} × palm" if hand else "—",
                  f"{fps:.0f}" if fps else "—")
        for reading, value in zip(self.diagnostics, values):
            if reading.cget("text") != value:
                reading.configure(text=value)

    def queue_preview(self):
        if self.preview_job is None:
            self.preview_job = self.root.after_idle(self.render_preview)

    def render_preview(self):
        self.preview_job = None
        width, height = self.preview.winfo_width(), self.preview.winfo_height()
        if width < 4 or height < 4:
            return
        if self.preview_layout != (width, height):
            self.preview_layout = (width, height)
            backdrop = rounded_image(self.preview_layout, 16, CAMERA_BG, BORDER)
            self.preview_backdrop = ImageTk.PhotoImage(backdrop, master=self.preview)
            self.preview.itemconfigure(self.backdrop_item, image=self.preview_backdrop)
            self.preview_mask = Image.new("L", self.preview_layout)
            ImageDraw.Draw(self.preview_mask).rounded_rectangle((1, 1, width - 2, height - 2), 15, fill=255)
            self.preview_box = None

        self.preview.delete("guidance")
        self.preview.coords(self.note_item, width / 2, height / 2)
        self.preview.itemconfigure(self.note_item, text=self.preview_note, width=width - 50)
        if self.preview_data is None:
            self.preview.itemconfigure(self.frame_item, image="")
            self.preview_image = None
            return

        frame, hand = self.preview_data
        # Capture and inference use the same mirrored frame. Fit it without cropping landmarks.
        frame_height, frame_width = frame.shape[:2]
        scale = min((width - 2) / frame_width, (height - 2) / frame_height)
        size = (max(1, round(frame_width * scale)), max(1, round(frame_height * scale)))
        left, top = (width - size[0]) // 2, (height - size[1]) // 2
        box = left, top, left + size[0], top + size[1]
        if box != self.preview_box:
            self.preview_box = box
            self.preview_clip = self.preview_mask.crop(box)
        image = cv2.resize(frame, size, interpolation=cv2.INTER_LINEAR)
        if hand is not None and hand.complete:
            points = [(round(x * size[0] / frame_width), round(y * size[1] / frame_height))
                      for x, y, _ in hand.points]
            self.draw_hand(image, points)
            if (self.gestures.stable and not self.gestures.paused and not self.calibration
                    and hand.pose is None and hand.orientation is None and hand.distance >= 0.045):
                x = left + (points[4][0] + points[8][0]) / 2
                y = top + min(points[4][1], points[8][1])
                self.preview_hint("Turn thumb and index upright to adjust", x, y - 20, box)
        elif self.framing_setup or hand is not None or self.calibration:
            self.draw_framing_guide(image)
            self.preview_hint("Keep your full hand inside a guide", width / 2, top + 28, box)

        clipped = Image.fromarray(image)
        clipped.putalpha(self.preview_clip)
        self.preview_image = ImageTk.PhotoImage(clipped, master=self.preview)
        self.preview.coords(self.frame_item, left, top)
        self.preview.itemconfigure(self.frame_item, image=self.preview_image)

    def draw_hand(self, image, points):
        outline = (12, 26, 34)
        accent = (117, 241, 205) if self.gestures.active_orientation == "vertical" else (142, 220, 245)
        if self.skeleton.get():
            for a, b in HAND_BONES:
                cv2.line(image, points[a], points[b], outline, 4, cv2.LINE_AA)
                cv2.line(image, points[a], points[b], accent, 2, cv2.LINE_AA)
            for point in points:
                cv2.circle(image, point, 3, accent, -1, cv2.LINE_AA)
        cv2.line(image, points[4], points[8], outline, 6, cv2.LINE_AA)
        cv2.line(image, points[4], points[8], accent, 3, cv2.LINE_AA)
        for index in (4, 8):
            cv2.circle(image, points[index], 8, outline, -1, cv2.LINE_AA)
            cv2.circle(image, points[index], 6, accent, 2, cv2.LINE_AA)
            cv2.circle(image, points[index], 2, (244, 255, 255), -1, cv2.LINE_AA)

    @staticmethod
    def draw_framing_guide(image):
        height, width = image.shape[:2]
        half_width = min(round(width * 0.13), round(height * 0.22))
        inset = max(12, round(height * 0.06))
        arm = max(6, min(23, inset))
        for center in (round(width * 0.21), round(width * 0.79)):
            for x, dx in ((center - half_width, arm), (center + half_width, -arm)):
                for y, dy in ((round(height * 0.23), arm), (round(height * 0.83), -arm)):
                    for color, stroke in (((12, 26, 34), 4), ((190, 225, 239), 2)):
                        cv2.line(image, (x, y), (x + dx, y), color, stroke, cv2.LINE_AA)
                        cv2.line(image, (x, y), (x, y + dy), color, stroke, cv2.LINE_AA)

    def preview_hint(self, text, x, y, box):
        left, top, right, bottom = box
        if right - left < 170 or bottom - top < 64:
            return
        item = self.preview.create_text(x, y, text=text, fill=TEXT, font=(FONT, 10, "bold"),
                                        justify="center", width=right - left - 48, tags="guidance")
        x1, y1, x2, y2 = self.preview.bbox(item)
        dx = clamp(0, left + 24 - x1, right - 24 - x2)
        dy = clamp(0, top + 12 - y1, bottom - 12 - y2)
        self.preview.move(item, dx, dy)
        x1, y1, x2, y2 = self.preview.bbox(item)
        backing = self.preview.create_rectangle(x1 - 8, y1 - 3, x2 + 8, y2 + 3,
                                                fill=BG, outline=BORDER, tags="guidance")
        self.preview.tag_lower(backing, item)

    def draw_media_progress(self):
        width, height = self.media_progress.winfo_width(), self.media_progress.winfo_height()
        self.media_progress.coords(self.progress_track, 0, 0, width, height)
        self.media_progress.coords(self.progress_fill, 0, 0, width * self.gestures.pose_progress, height)

    def show_status(self, now):
        control = self.gestures
        hand = self.preview_data[1] if self.preview_data is not None else None
        usable = hand is not None and hand.complete
        adjusting = control.active_orientation == "vertical" and self.volume is not None
        progress = bool(control.pose_candidate and not control.pose_latched)
        message, color = "Volume held", CYAN
        detail = f"Media · {self.media_status}" if now - self.media_last_seen <= 3.5 else "Media unavailable"
        if control.paused:
            message, detail = "Gestures paused", "Resume gestures to adjust volume"
        elif self.calibration:
            message, detail = "Volume held · Calibrating", "Capture your pinch range in Settings"
        elif progress:
            message, detail = MEDIA_PROMPTS[control.pose_candidate][0], "Keep the pose steady"
        elif now < self.notice_until:
            message, color = self.media_notice, self.media_notice_color
            if not usable:
                detail = "Volume held · Bring your hand into view"
        elif not usable:
            detail = "Bring your hand into view"
        elif control.pose_latched and control.pose_candidate:
            detail = "Relax your hand before the next media gesture"
        elif adjusting:
            message, color = "Vertical · Adjusting", MINT
            if now < self.cap_notice_until:
                detail = "Gesture cap reached"
        elif control.active_orientation == "horizontal":
            message = "Horizontal · Holding"
        elif hand.orientation is None and hand.distance >= 0.045:
            message = "Diagonal · Holding"

        status = (message, color, detail, progress)
        if status != self.strip_status:
            self.strip_status = status
            self.mode_label.configure(text=message, fg=color)
            self.status_detail.configure(text=detail)
            self.media_progress.itemconfigure("all", state="normal" if progress else "hidden")
        if progress:
            self.draw_media_progress()
        self.meter.show(self.volume, self.settings.cap, adjusting)

    def tick(self):
        if self.closing:
            return
        now = time.monotonic()
        self.refresh_audio(now)
        self.read_media(now)
        packet = self.camera.latest
        error, status, note = False, "", ""
        if packet is None or (packet.index, packet.generation) != self.camera.selection:
            status = note = "Starting camera…"
        elif packet.error:
            error, status, note = True, packet.error, packet.detail
        elif now - packet.time > MAX_FRAME_GAP + 0.15:
            status, note = "Camera waiting", "Waiting for a fresh webcam frame."
        elif packet is not self.last_packet:
            self.handle_frame(packet, now)
        self.last_packet = packet

        if status:
            if self.preview_data is not None or note != self.preview_note:
                self.preview_data = None
                self.preview_note = note
                self.queue_preview()
            self.tracking_label.configure(text=status, fg=ERROR if error else CYAN)
            self.gestures.interrupt()
            self.calibration_samples.clear()
            self.cap_was_reached = False
            self.cap_notice_until = 0
            self.set_diagnostics()
        self.show_status(now)
        self.tick_job = self.root.after(12, self.tick)


    def close(self):
        self.closing = True
        self.root.after_cancel(self.tick_job)
        if self.preview_job is not None:
            self.root.after_cancel(self.preview_job)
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

"""Webcam, MediaPipe, and Windows audio/media integration."""

from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Thread
import time

import cv2
import mediapipe as mp
from pycaw.pycaw import AudioUtilities
from winrt.runtime import ApartmentType, init_apartment, uninit_apartment
from winrt.windows.foundation import AsyncStatus
from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager

from gestures import describe_hand


MODEL = Path(__file__).with_name("hand_landmarker.task")
MEDIA_METHODS = {
    "pause": ("try_pause_async", "Playback paused"),
    "play": ("try_play_async", "Playback started"),
    "next": ("try_skip_next_async", "Next track"),
    "previous": ("try_skip_previous_async", "Previous track"),
}
MEDIA_CONFIRMATIONS = frozenset(message for _, message in MEDIA_METHODS.values())


def create_landmarker():
    return mp.tasks.vision.HandLandmarker.create_from_options(
        mp.tasks.vision.HandLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(MODEL)),
            running_mode=mp.tasks.vision.RunningMode.VIDEO,
            num_hands=2,
            min_hand_detection_confidence=0.65,
            min_hand_presence_confidence=0.65,
            min_tracking_confidence=0.65,
        )
    )


@dataclass
class CameraFrame:
    index: int
    generation: int
    image: object = None
    hands: tuple = ()
    time: float = 0.0
    fps: float = 0.0
    error: str = ""
    detail: str = ""


class CameraFeed:
    def __init__(self, index):
        self.selection = (index, 0)
        self.latest = None
        self.stop = Event()
        self.wake = Event()
        self.worker = Thread(target=self._run, daemon=True, name="Webcam")
        self.worker.start()

    def select(self, index):
        self.selection = (index, self.selection[1] + 1)
        self.wake.set()

    def _capture(self, index, generation):
        camera = cv2.VideoCapture(index, cv2.CAP_MSMF)
        try:
            if not camera.isOpened():
                camera.open(index, cv2.CAP_DSHOW)
            if not camera.isOpened():
                return "Camera unavailable", "Check Windows camera access, or choose another camera."
            camera.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
            camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 540)
            camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            try:
                detector = create_landmarker()
            except Exception:
                return "Tracking error", "The hand tracking model could not start. Try Retry."

            with detector:
                return self._read(camera, detector, index, generation)
        finally:
            camera.release()

    def _read(self, camera, detector, index, generation):
        last_time = None
        timestamp = 0
        fps = 0.0
        misses = 0
        while not self.stop.is_set() and (index, generation) == self.selection:
            ok, frame = camera.read()
            if not ok or frame is None:
                misses += 1
                self.latest = CameraFrame(index, generation, error="Camera interrupted",
                                          detail="Waiting for a webcam frame.")
                if misses >= 5:
                    return "Camera interrupted", "Reconnect the webcam or choose Retry."
                self.stop.wait(0.08)
                continue
            misses = 0
            # Detect in the same mirrored coordinates used by the desktop preview.
            frame = cv2.cvtColor(cv2.flip(frame, 1), cv2.COLOR_BGR2RGB)
            height, width = frame.shape[:2]
            now = time.monotonic()
            timestamp = max(timestamp + 1, int(now * 1000))
            result = detector.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=frame), timestamp)
            hands = tuple(
                describe_hand(landmarks, handedness[0].category_name, width, height)
                for landmarks, handedness in zip(result.hand_landmarks, result.handedness)
                if handedness and len(landmarks) == 21
            )
            if last_time is not None:
                measured_fps = 1 / max(0.001, now - last_time)
                fps = measured_fps if not fps else 0.90 * fps + 0.10 * measured_fps
            last_time = now
            self.latest = CameraFrame(index, generation, frame, hands, now, fps)
        return None

    def _run(self):
        last_selection = None
        while not self.stop.is_set():
            selection = self.selection
            if selection != last_selection:
                last_selection = selection
                self.latest = None
                try:
                    issue = self._capture(*selection)
                except Exception:
                    issue = ("Camera or tracking error", "Check the webcam connection and choose Retry.")
                if issue and selection == self.selection:
                    self.latest = CameraFrame(*selection, error=issue[0], detail=issue[1])
            self.wake.wait(0.10)
            self.wake.clear()

    def close(self):
        self.stop.set()
        self.wake.set()


class VolumeEndpoint:
    def __init__(self):
        self.control = None
        self.device_id = None

    def refresh(self):
        device = AudioUtilities.GetSpeakers()
        if device.id != self.device_id or self.control is None:
            self.control = device.EndpointVolume
            self.device_id = device.id
        return self.control.GetMasterVolumeLevelScalar() * 100

    def set(self, percent):
        self.control.SetMasterVolumeLevelScalar(percent / 100, None)
        return self.control.GetMasterVolumeLevelScalar() * 100


class MediaSession:
    def __init__(self):
        self.requests = Queue(maxsize=1)
        self.results = Queue()
        self.stop = Event()
        Thread(target=self._run, daemon=True, name="Windows media session").start()

    def send(self, action):
        try:
            self.requests.put_nowait((action, time.monotonic()))
            return True
        except Full:
            return False

    def clear(self):
        try:
            self.requests.get_nowait()
        except Empty:
            pass

    @staticmethod
    def _result(operation):
        if operation.wait(2.0) == AsyncStatus.STARTED:
            operation.cancel()
            raise TimeoutError("Windows media session timed out")
        return operation.get_results()

    def _watch(self):
        manager = None
        while not self.stop.is_set():
            action = None
            try:
                command, requested = self.requests.get(timeout=0.42)
                if time.monotonic() - requested < 0.75:
                    action = command
            except Empty:
                pass

            try:
                if manager is None:
                    manager = self._result(GlobalSystemMediaTransportControlsSessionManager.request_async())
                session = manager.get_current_session()
                status = "No active media"
                message = ""
                if session is not None:
                    if action:
                        method, confirmed = MEDIA_METHODS[action]
                        accepted = self._result(getattr(session, method)())
                        message = confirmed if accepted else "Media app declined the command"
                    status = session.get_playback_info().playback_status.name.title()
                elif action:
                    message = "Open a supported media app first"
                self.results.put((status, message))
            except Exception:
                manager = None
                self.results.put(("Media unavailable", "Media error" if action else ""))

    def _run(self):
        try:
            init_apartment(ApartmentType.MULTI_THREADED)
        except OSError:
            self.results.put(("Media unavailable", "Media error"))
            return
        try:
            self._watch()
        finally:
            uninit_apartment()

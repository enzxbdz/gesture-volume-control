"""Hand geometry and timing for volume and media gestures."""

from dataclasses import dataclass
import math


HAND_BONES = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20), (17, 0),
)
DEFAULT_RANGE = (0.16, 0.87)
TRACKING_TIME = 0.12
VERTICAL_TIME = 0.12
HORIZONTAL_TIME = 0.27
MEDIA_TRACKING_TIME = 0.22
POSE_TIME = 0.65
RELEASE_TIME = 0.22
MAX_FRAME_GAP = 0.25


def clamp(value, lower, upper):
    return max(lower, min(value, upper))


def line_angle(dx, dy):
    return math.degrees(math.atan2(abs(dy), abs(dx)))


def orientation(dx, dy, palm_size):
    if math.hypot(dx, dy) < palm_size * 0.045:
        return None
    angle = line_angle(dx, dy)
    if angle <= 25:
        return "horizontal"
    if angle >= 65:
        return "vertical"
    return None


@dataclass(frozen=True)
class Hand:
    side: str
    points: tuple
    complete: bool
    palm_size: float
    distance: float
    orientation: str | None
    pose: str | None

    @property
    def angle(self):
        thumb, index = self.points[4], self.points[8]
        return line_angle(index[0] - thumb[0], index[1] - thumb[1])


def describe_hand(landmarks, side, width, height):
    points = tuple((p.x * width, p.y * height, p.z * width) for p in landmarks)
    span = max(1.0, math.dist(points[0][:2], points[9][:2]),
               0.75 * math.dist(points[5][:2], points[17][:2]))
    margin = 0.018 * min(width, height)
    complete = span >= 0.055 * min(width, height) and all(
        margin <= x <= width - margin and margin <= y <= height - margin
        for x, y, _ in points
    )
    dx = points[8][0] - points[4][0]
    dy = points[8][1] - points[4][1]
    return Hand(side, points, complete, span, math.hypot(dx, dy) / span,
                orientation(dx, dy, span), media_pose(points, span) if complete else None)


def straightness(points, joints):
    chain = [points[i] for i in joints]
    path = sum(math.dist(a, b) for a, b in zip(chain, chain[1:]))
    return math.dist(chain[0], chain[-1]) / max(path, 1.0)


def media_pose(points, span):
    fingers = []
    for base in (5, 9, 13, 17):
        tip = base + 3
        alignment = straightness(points, range(base, tip + 1))
        reach = math.dist(points[0], points[tip]) / max(math.dist(points[0], points[base]), 1.0)
        if alignment >= 0.89 and reach >= 1.3:
            fingers.append("up")
        elif alignment <= 0.80 or reach <= 1.14:
            fingers.append("folded")
        else:
            fingers.append(None)

    thumb_tucked = math.dist(points[4], points[5]) < 0.66 * span
    if fingers == ["up"] * 4 and not thumb_tucked:
        return "pause"

    thumb_dx = points[4][0] - points[2][0]
    thumb_up = points[2][1] - points[4][1]
    if (fingers == ["folded"] * 4 and thumb_up >= 0.48 * span
            and thumb_up > abs(thumb_dx) * 1.25
            and straightness(points, range(1, 5)) >= 0.82
            and math.dist(points[4][:2], points[8][:2]) >= 0.62 * span):
        return "play"

    if thumb_tucked and fingers[0:2] == ["up", "up"]:
        # Keep skip gestures directional so a sideways volume hand is less likely to trigger one.
        if all(points[tip - 3][1] - points[tip][1] >= 0.22 * span for tip in (8, 12)):
            if fingers[2:] == ["folded", "folded"]:
                return "next"
            if fingers[2:] == ["up", "folded"] and points[13][1] - points[16][1] >= 0.16 * span:
                return "previous"
    return None


class GestureControl:
    def __init__(self):
        self.paused = False
        self.mode = "held"
        self.stable = False
        self.pose_candidate = None
        self.pose_progress = 0.0
        self.pose_latched = False
        self._neutral_since = None
        self._pose_since = None
        self._hand_since = None
        self._orientation = None
        self._orientation_since = None
        self._volume_orientation = None
        self._last_hand = None
        self._last_frame = None
        self.active_orientation = None
        self.hold_volume()

    def hold_volume(self):
        self.mode = "held"
        self.cap_reached = False
        self._distance = None
        self._applied_distance = None
        self._target = None
        self._output = None

    def interrupt(self):
        self.hold_volume()
        self.stable = False
        self.active_orientation = None
        self._last_hand = self._last_frame = self._hand_since = None
        self._orientation = self._orientation_since = self._volume_orientation = None
        self._reset_pose()

    def _reset_pose(self):
        self.pose_candidate = self._pose_since = self._neutral_since = None
        self.pose_progress = 0.0

    def _move_volume(self, distance, level, cap, sensitivity, limits, dt):
        distance = clamp(distance, *limits)
        if self._target is None:
            self.cap_reached = False
            self._distance = self._applied_distance = distance
            self._output = self._target = level
            return None

        if abs(level - self._output) >= 2:
            # Respect a manual adjustment made with Windows' own controls.
            self.hold_volume()
            return None

        gain, smoothing, rate = (
            (0.65, 0.14, 28), (0.82, 0.09, 43), (1.0, 0.055, 62),
            (1.25, 0.04, 80), (1.55, 0.03, 105),
        )[sensitivity - 1]
        self._distance += (distance - self._distance) * (1 - math.exp(-dt / smoothing))
        movement = self._distance - self._applied_distance
        deadband = (limits[1] - limits[0]) * 0.014
        if abs(movement) > deadband:
            movement -= math.copysign(deadband, movement)
            self._applied_distance += movement
            delta = movement / (limits[1] - limits[0]) * gain * cap
            if delta < 0:
                self.cap_reached = False
            elif self._target + delta > cap:
                self.cap_reached = True
            if self._target <= cap or delta < 0:
                self._target = clamp(self._target + delta, 0.0, cap)

        if self._target == level:
            return None
        if level > cap + 0.1:
            # External volume above the cap is held until the user gestures downward.
            if self._target > cap:
                return None
            self._output = cap
            return cap
        self._output += clamp(self._target - self._output, -dt * rate, dt * rate)
        if abs(self._output - level) >= 0.4 or (self._output == self._target in (0, cap)
                                               and abs(self._output - level) > 0.05):
            return clamp(self._output, 0.0, cap)
        return None

    def update(self, hand, now, level, cap, sensitivity, limits, calibrating=False):
        """Return an optional new volume and a one-shot media command."""
        self.active_orientation = None
        if hand is None or not hand.complete:
            self.interrupt()
            return None, None

        dt = now - self._last_frame if self._last_frame is not None else 0.0
        previous = self._last_hand
        if (previous is None or dt > MAX_FRAME_GAP or previous.side != hand.side
                or math.dist(previous.points[0][:2], hand.points[0][:2])
                > 0.85 * max(previous.palm_size, hand.palm_size)):
            self.interrupt()
            self._hand_since = now
            dt = 0.0

        self._last_frame, self._last_hand = now, hand
        tracked_for = now - self._hand_since
        self.stable = tracked_for >= TRACKING_TIME
        if self.paused or calibrating:
            self.hold_volume()
            self._orientation = self._orientation_since = self._volume_orientation = None
            self._reset_pose()
            return None, None

        if hand.pose:
            self._neutral_since = None
            self.hold_volume()
            self._orientation = self._orientation_since = self._volume_orientation = None
            if tracked_for < MEDIA_TRACKING_TIME:
                return None, None
            if hand.pose != self.pose_candidate:
                self.pose_candidate = hand.pose
                self._pose_since = now
            self.pose_progress = 0.0 if self.pose_latched else min(1.0, (now - self._pose_since) / POSE_TIME)
            if self.pose_progress >= 1:
                self.pose_latched = True
                return None, hand.pose
            return None, None

        self.pose_candidate = None
        self.pose_progress = 0.0
        if tracked_for >= MEDIA_TRACKING_TIME:
            if self._neutral_since is None:
                self._neutral_since = now
            if now - self._neutral_since >= RELEASE_TIME:
                self.pose_latched = False
        if hand.orientation != self._orientation:
            self._orientation = hand.orientation
            self._orientation_since = now
        dwell = VERTICAL_TIME if hand.orientation == "vertical" else HORIZONTAL_TIME
        if self.stable and hand.orientation is not None and now - self._orientation_since >= dwell:
            self.active_orientation = self._volume_orientation = hand.orientation

        if self._volume_orientation != "vertical" or hand.orientation != "vertical":
            # Brief diagonal movement can interrupt writes without switching the displayed mode.
            if self._volume_orientation != "vertical":
                self.hold_volume()
            else:
                # Re-anchor even after a brief interruption to discard off-axis movement.
                self._target = None
                self.cap_reached = False
            return None, None

        if self.active_orientation != "vertical":
            return None, None
        self.mode = "volume"
        if level is None:
            return None, None
        return self._move_volume(hand.distance, level, cap, sensitivity, limits, dt), None

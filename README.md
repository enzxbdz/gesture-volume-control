# Gesture Volume Control

A touchless desktop audio and media controller built with OpenCV and MediaPipe. Designed around a clean, glanceable camera HUD, this application translates natural hand geometry and static poses into smooth, jitter-free system volume and playback controls.

![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![OpenCV](https://img.shields.io/badge/OpenCV-Computer%20Vision-5C3EE8?style=flat-square&logo=opencv&logoColor=white)
![MediaPipe](https://img.shields.io/badge/MediaPipe-Hand%20Landmarks-0097A7?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-00f5d4?style=flat-square)

---

## Why This Exists

Most webcam gesture prototypes clutter the screen with raw skeletal overlays, lack visual hierarchy, and suffer from "exit spikes"—where lowering your hand out of frame accidentally cranks the volume to 100% or skips a track.

**Gesture Volume Control** reimagines the prototype into a reliable daily utility by pairing a high-contrast heads-up display with a stateful gesture engine:
- **Glanceable Camera HUD:** Keeps your mirrored live feed unobstructed while anchoring telemetry, status badges, and scale marks in a dark-slate overlay with mint/cyan accents.
- **Orientation-Based Volume Lock:** Rotating your thumb-and-index line horizontal freezes the current volume while media continues playing, allowing you to rest or move your hand without losing your level.
- **Jump-Free Resume:** Returning to a vertical pinch orientation resumes smoothly from the held volume level—even if your finger spacing drifted while locked.
- **Debounced Media Poses:** Static playback gestures require a steady dwell window before triggering a single command, then lock until your hand leaves the pose.

---

## Interface & Visual Design

The interface is built around legibility across varying lighting conditions without competing with the camera feed:

* **Color System:** Dark-slate HUD panels paired with mint/cyan active indicators keep text crisp over both bright windows and dim rooms. Red is strictly reserved for camera or audio backend errors so normal tracking never feels like a warning state.
* **Top Status Bar:** Displays the application title, a real-time FPS counter, and high-contrast state pills (`Ready`, `Show your hand`, `Tracking`, `Volume Held`, `Paused`, `Error`).
* **Right-Aligned Volume Meter:** A wide vertical gauge featuring tick marks, a prominent percentage readout, a visual volume-cap marker, and a live pinch-distance mapping indicator.
* **Compact Footer Guide:** Replaces multi-line clutter with a single scannable prompt:  
  `Spread fingers to raise · Pinch to lower · Space to pause · Q to quit`
* **Active Mode & Pose Banner:** Displays the current interaction mode (`Volume`, `Held`, `Playing`, `Paused`) alongside real-time confirmation when a media pose registers.

---

## Controls & State Machine

### 1. Continuous Volume Control (Thumb & Index Pinch)
Volume adjustments are governed by both the **distance** between your thumb tip and index fingertip and the **angle** of the line connecting them:

| Hand Orientation | Zone | System Behavior |
| :--- | :--- | :--- |
| **Vertical** | `Active Volume` | Spread thumb and index finger apart to raise volume; pinch together to lower. |
| **Diagonal** | `Transition Buffer` | Deadzone angle that absorbs natural wrist tilt and prevents accidental mode toggles. |
| **Horizontal** | `Volume Held` | Displays a lock icon (`Volume held`), freezes system audio at its exact level, and keeps media playing. |

> **Anti-Jump Protection:** When rotating from **Horizontal** back to **Vertical**, the controller recalibrates its reference baseline to the held volume rather than snapping to the new physical pinch distance.

### 2. Discrete Media Poses
To prevent accidental skips or pauses mid-gesture, each pose must be held steady for a brief confirmation window (`POSE_HOLD_SECONDS`), fires **once**, and requires returning to a neutral hand position before re-triggering:

| Hand Pose | Action | On-Screen Confirmation |
| :--- | :--- | :--- |
| **Open Palm** | Pause current media | `Paused` |
| **Thumbs Up** | Play / Resume media | `Playing` |
| **Two Fingers Up** | Next track | `Next Track` |
| **Three Fingers Up** | Previous track | `Previous Track` |

### 3. Keyboard Shortcuts
Reliable keyboard overrides remain active at all times in case lighting or camera framing interrupts tracking:

| Key | Function |
| :--- | :--- |
| `Space` | Toggle tracking pause / resume without closing the app |
| `C` | Launch quick on-screen finger-span calibration |
| `H` | Switch active handedness (`Left` / `Right`) |
| `S` | Cycle sensitivity presets (`Steady`, `Normal`, `Fast`) |
| `Q` | Quit application cleanly |

---

## Safety Guardrails & Calibration

* **Maximum Volume Cap:** Set a hard ceiling (e.g., `85%`) so wide hand movements or sudden tracking re-acquisition can never blast audio unexpectedly.
* **Tracking Loss Freeze:** If your hand leaves the frame or landmarks drop below confidence thresholds, volume changes immediately suspend until tracking stabilizes.
* **Quick On-Screen Calibration:** Press `C` to follow a guided two-step prompt that records your natural minimum pinch and maximum comfortable spread, tailoring the response curve to your hand size and camera distance.
* **Adjustable Sensitivity:** Scale the pinch-to-volume curve for fine-grained micro-adjustments or rapid full-range sweeps.

---

## Getting Started

### Prerequisites
* **Python 3.9+**
* **Webcam** (built-in or external USB camera)
* **OS Audio Backend:**
  * **Windows:** `pycaw` + `comtypes` (Core Audio API)
  * **macOS:** `osascript` / AppleScript system volume hooks
  * **Linux:** `pulsectl` or `amixer` (PulseAudio / ALSA)

### Installation

1. **Clone the repository**
   ```bash
   git clone [https://github.com/YOUR_USERNAME/gesture-volume-control.git](https://github.com/YOUR_USERNAME/gesture-volume-control.git)
   cd gesture-volume-control

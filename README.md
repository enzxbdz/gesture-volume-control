# Gesture Volume Control

A touchless desktop audio and media controller built with OpenCV and MediaPipe. Designed around a clean, glanceable camera HUD, this application translates natural hand geometry and static poses into smooth, jitter-free system volume and playback controls.

![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![OpenCV](https://img.shields.io/badge/OpenCV-Computer%20Vision-5C3EE8?style=flat-square&logo=opencv&logoColor=white)
![MediaPipe](https://img.shields.io/badge/MediaPipe-Hand%20Landmarks-0097A7?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-00f5d4?style=flat-square)

---

## Overview

Most webcam gesture prototypes clutter the screen with raw skeletal overlays, lack visual hierarchy, and suffer from accidental volume spikes when moving your hand out of frame. **Gesture Volume Control** turns the concept into a reliable daily utility by pairing a high-contrast heads-up display with a stateful gesture engine:

- **Glanceable Camera HUD:** Keeps the mirrored live feed unobstructed while anchoring telemetry, status badges, and scale marks in a dark-slate overlay with mint/cyan accents.
- **Orientation-Based Volume Lock:** Rotating the thumb-and-index line horizontal freezes the current volume while media keeps playing, allowing you to rest or reposition your hand without losing your level.
- **Jump-Free Resume:** Returning to a vertical pinch orientation resumes smoothly from the held volume level—even if your finger spacing changed while locked.
- **Debounced Media Poses:** Static playback gestures require a steady dwell window before firing a single command, then wait for your hand to leave that pose before accepting another input.

---

## Interface & Visual Design

The HUD is designed for legibility across bright and dim environments without competing with the camera feed:

* **Color System:** Dark-slate HUD panels paired with mint or cyan accents keep labels crisp over both bright and dark camera scenes. Red is reserved strictly for camera or audio errors so normal tracking never feels like a warning state.
* **Top Status Bar:** Shows the application name, a real-time FPS readout, and high-contrast tracking states (`Ready`, `Show your hand`, `Tracking`, `Volume Held`, `Paused`, `Error`).
* **Right-Aligned Volume Meter:** A wide vertical gauge featuring scale tick marks, a prominent percentage hierarchy, a visual maximum-volume cap marker, and a live pinch-distance mapping indicator.
* **Compact Footer Guide:** Replaces multi-line clutter with a single scannable prompt:  
  `Spread fingers to raise · Pinch to lower · Space to pause · Q to quit`
* **On-Screen Mode & Gesture Guide:** Displays active controls and current mode (`Volume`, `Held`, `Playing`, `Paused`) alongside clear on-screen confirmations when media poses trigger.

---

## Controls & State Machine

### 1. Continuous Volume Control (Thumb & Index Pinch)
Volume adjustments are governed by both the **distance** between the thumb and index markers and the **angle** of the line connecting them:

| Hand Orientation | Zone | System Behavior |
| :--- | :--- | :--- |
| **Vertical** | `Active Volume` | Spread fingers apart to raise volume; pinch together to lower. |
| **Diagonal** | `Transition Buffer` | Deadzone angle that absorbs hand jitter and prevents accidental mode switching. |
| **Horizontal** | `Volume Held` | Displays a lock icon (`Volume held`), freezes system audio at its current level, and lets playback continue. |

> **Anti-Jump Protection:** When turning the thumb-index line back to **Vertical**, the controller avoids sudden volume jumps by resuming directly from the held level rather than snapping to the new finger distance.

### 2. Discrete Media Poses
To prevent accidental skips or pauses mid-movement, the app waits until it recognizes a pose steadily, sends a single command, and waits for your hand to leave that pose before accepting another:

| Hand Pose | Action | On-Screen Confirmation |
| :--- | :--- | :--- |
| **Open Palm** | Pause current media | `Paused` |
| **Thumbs Up** | Play / Resume media | `Playing` |
| **Two Fingers Up** | Next track | `Next Track` |
| **Three Fingers Up** | Previous track | `Previous Track` |

### 3. Keyboard Shortcuts
Simple keyboard shortcuts remain available at all times in case hand tracking is unreliable:

| Key | Function |
| :--- | :--- |
| `Space` | Pause / Resume gesture tracking without closing the app |
| `C` | Launch quick on-screen finger-distance calibration |
| `H` | Switch active handedness (`Left` / `Right`) or camera source |
| `S` | Adjust sensitivity (`Steady`, `Normal`, `Fast`) |
| `Q` | Quit application cleanly |

---

## Safety Guardrails & Calibration

* **Maximum Volume Cap:** Set a volume ceiling (e.g., `85%`) so large accidental gestures can never send the volume too high.
* **Clear Tracking Loss Feedback:** Displays an indicator when your hand is lost or partially out of frame and suspends volume changes until tracking is stable again.
* **Quick Calibration:** A short on-screen guide helps you map your comfortable minimum and maximum finger-distance range.
* **Sensitivity Control:** Tune the response curve so volume changes are slower and steadier, or faster across the same hand movement.
* **Handedness & Camera Options:** Switch between left and right hand tracking or select a different webcam source.

---

## Getting Started

### Prerequisites
* **Python 3.9+**
* **Webcam** (built-in or external USB camera)
* **OS Audio Backend:**
  * **Windows:** `pycaw` + `comtypes` (Windows Core Audio)
  * **macOS:** `osascript` / AppleScript system volume hooks
  * **Linux:** `pulsectl` or `amixer` (PulseAudio / ALSA)

### Installation

1. **Clone the repository**
   ```bash
   git clone [https://github.com/YOUR_USERNAME/gesture-volume-control.git](https://github.com/YOUR_USERNAME/gesture-volume-control.git)
   cd gesture-volume-control

# System Architecture

## Project Structure

```text
gesture-volume-control/
├── docs/
│   ├── ARCHITECTURE.md      # Module responsibilities & state machine details
│   └── CONFIGURATION.md     # Deep-dive on sensitivity, angles, & audio backends
├── core/
│   ├── hand_tracker.py      # MediaPipe landmark extraction & confidence filtering
│   ├── gesture_engine.py    # Orientation state machine, anti-jump logic, pose debouncer
│   └── audio_controller.py  # Cross-platform system volume & media key bindings
├── ui/
│   ├── hud_renderer.py      # Dark-slate overlay, top bar, volume meter, status badges
│   └── calibration.py       # Interactive on-screen pinch range calibration guide
├── config.py                # Default thresholds, HUD colors, and hardware settings
├── main.py                  # Application entry point & main OpenCV capture loop
├── requirements.txt
├── LICENSE
└── README.md

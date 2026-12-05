# VolumeControl

VolumeControl is a Windows desktop app that uses your webcam to control system volume and the current media session. Install a signed **VolumeControl MSIX** on 64-bit Windows 10 (version 1809 or later) or Windows 11, then open **VolumeControl** from Start. The package bundles Python and the hand-tracking model.

## Controls

| Gesture or key | Action |
| --- | --- |
| Thumb-to-index line vertical | Spread to raise volume and pinch to lower it. Hold the angle briefly to engage. |
| Thumb-to-index line horizontal | Hold the current volume and let playback continue. |
| Open palm | Pause media. |
| Thumbs up | Play media. Keep the other fingers curled. |
| Index and middle fingers up | Next track. Tuck your thumb and curl the remaining fingers. |
| Index, middle, and ring fingers up | Previous track. Tuck your thumb and curl your pinky. |
| Space | Pause or resume gesture input. |
| C / Esc | Start or capture calibration / cancel calibration. |
| R | Retry the camera and audio endpoint. |
| Q | Quit. |

For volume gestures, use your thumb and index finger with the other fingers loosely curled. The tracker holds volume when your hand leaves the frame, is clipped, or passes through a diagonal angle. When you return to vertical, the current pinch distance becomes the starting point for further changes. For a wider adjustment, hold the volume horizontally, reposition your fingers, and return to vertical.

The mirrored preview shows the thumb and index points and their connecting line. Use **Show skeleton** to reveal the full hand landmarks, and use **Next** or **Back** below the diagnostics to move through the demo at your own pace. The volume strip shows the current Windows volume, the gesture cap, and progress while holding a media pose.

Hold a media pose for about two-thirds of a second. Each pose sends one command. Return to a neutral hand with the full hand visible before the next command. Media gestures work with the active Windows media session when the player exposes the requested action. The screen shows the result and current playback state. [Windows media session documentation](https://learn.microsoft.com/en-us/uwp/api/windows.media.control.globalsystemmediatransportcontrolssession)

Open **Settings** and use **Quick calibration** to capture a comfortable close pinch and a comfortable spread. Hold each position steady for a moment, then click the capture button or press **C**. The cap defaults to **75%** and applies to volume writes made by VolumeControl. If another app or Windows puts the volume above the cap, VolumeControl waits for a lowering gesture before writing. The sensitivity, cap, hand preference, camera selection, calibration range, and skeleton preference are saved for the current Windows user.

## Windows permissions and privacy

VolumeControl runs with standard user permissions and uses Windows' normal camera access controls. It processes camera frames in memory on your device. It stores only preferences in `%LOCALAPPDATA%\VolumeControl\settings.json`. The app uses the standard Windows Core Audio and media session APIs and needs no network connection at runtime.

The locally built MSIX is an unsigned submission or signing artifact. Distribution through the Microsoft Store includes Microsoft signing. For direct downloads, sign the MSIX with a code-signing certificate trusted on the device. Managed Windows devices can also require approval under their App Control policy. [Microsoft MSIX signing](https://learn.microsoft.com/en-us/windows/msix/package/signing-package-overview) · [App Control for packaged apps](https://learn.microsoft.com/en-us/windows/security/application-security/application-control/app-control-for-business/design/manage-packaged-apps-with-appcontrol)

## Build from source

Use 64-bit Python 3.12 and the Windows SDK's MakeAppx tool. From the repository directory in PowerShell, run the following commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m unittest -v test_gestures
.\.venv\Scripts\python.exe build_msix.py
```

Run the source directly with `.\.venv\Scripts\python.exe volume_control.py`. The build puts the unsigned `VolumeControl.msix`, its SHA-256, and third-party notices in `dist\`. Use `--makeappx` if the SDK tool lives in a custom location.

The default package identity is a placeholder for development builds. For a Store submission, build with `--package-name`, `--publisher`, and `--publisher-name` set to the values assigned in Partner Center. For direct distribution, use the publisher value required by your signing certificate. Recompute the SHA-256 after signing before publishing the package and notices in a release. [Microsoft code signing options](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options)

The original `GestureVolumeControl.ipynb` is the prototype. The desktop entry point is `volume_control.py`. The app bundles the workspace's `hand_landmarker.task` model. [MediaPipe Hand Landmarker model information](https://ai.google.dev/edge/mediapipe/solutions/vision/hand_landmarker)

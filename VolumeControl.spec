# -*- mode: python ; coding: utf-8 -*-

from importlib.metadata import distribution
from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_dynamic_libs


root = Path(SPECPATH)
datas = [(str(root / "hand_landmarker.task"), ".")]
# Keep the dependency license notices with the files bundled by the build.
for name in (
    "absl-py", "certifi", "cffi", "comtypes", "contourpy", "cycler", "flatbuffers",
    "fonttools", "kiwisolver", "matplotlib", "mediapipe", "numpy", "opencv-contrib-python",
    "packaging", "pillow", "pycaw", "pycparser", "pyparsing", "python-dateutil", "six",
    "sounddevice", "winrt-runtime", "winrt-Windows.Foundation",
    "winrt-Windows.Foundation.Collections", "winrt-Windows.Media.Control",
    "winrt-Windows.Storage.Streams",
):
    package = distribution(name)
    for file in package.files or ():
        if any(part.lower().startswith(("license", "copying", "notice")) for part in file.parts):
            source = package.locate_file(file)
            if source.is_file():
                datas.append((str(source), f"licenses/{name}"))

python_license = Path(sys.base_prefix) / "LICENSE.txt"
if python_license.is_file():
    datas.append((str(python_license), "licenses/Python"))

a = Analysis(
    [str(root / "volume_control.py")],
    pathex=[str(root)],
    binaries=collect_dynamic_libs("mediapipe"),
    datas=datas,
    hiddenimports=["winrt.windows.foundation.collections", "winrt.windows.storage.streams"],
    # MediaPipe imports matplotlib when initializing its vision package.
    hooksconfig={"matplotlib": {"backends": ["Agg"]}},
    excludes=["IPython", "pytest", "sounddevice"],
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="VolumeControl",
    console=False,
    upx=False,
    uac_admin=False,
    uac_uiaccess=False,
    version=str(root / "windows_version_info.txt"),
)
app = COLLECT(exe, a.binaries, a.datas, upx=False, name="VolumeControl")

notices = ["Third-party notices for VolumeControl\n",
           "The hand_landmarker.task file is the MediaPipe Hand Landmarker model. "
           "See the MediaPipe notices below and the model information at "
           "https://ai.google.dev/edge/mediapipe/solutions/vision/hand_landmarker.\n"]
for source, folder in sorted(datas, key=lambda entry: (entry[1], entry[0])):
    if folder.startswith("licenses/"):
        source = Path(source)
        notices.append(f"\n{'=' * 72}\n{folder}/{source.name}\n{'=' * 72}\n")
        notices.append(source.read_text(encoding="utf-8", errors="replace"))
Path(DISTPATH, "THIRD-PARTY-NOTICES.txt").write_text("\n".join(notices), encoding="utf-8")

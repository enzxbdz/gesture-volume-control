"""Build an unsigned MSIX for Microsoft Store submission or publisher signing."""

import argparse
from hashlib import file_digest
import os
from pathlib import Path
import shutil
import subprocess
import sys
from xml.etree import ElementTree as ET

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parent
NAMESPACES = {
    "": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
    "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
    "uap7": "http://schemas.microsoft.com/appx/manifest/uap/windows10/7",
    "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities",
}


def find_makeappx():
    available = shutil.which("MakeAppx.exe")
    if available:
        return Path(available)
    sdk = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "bin"
    versions = [tool for tool in sdk.glob("*/x64/MakeAppx.exe")
                if len(tool.parent.parent.name.split(".")) == 4
                and all(part.isdigit() for part in tool.parent.parent.name.split("."))]
    return max(versions, key=lambda tool: tuple(map(int, tool.parent.parent.name.split("."))), default=None)


def write_manifest(payload, options):
    for prefix, uri in NAMESPACES.items():
        ET.register_namespace(prefix, uri)
    manifest = ET.parse(ROOT / "packaging" / "AppxManifest.xml")
    identity = manifest.find("Identity", NAMESPACES)
    identity.attrib.update(Name=options.package_name, Publisher=options.publisher, Version=options.version)
    manifest.find("Properties/PublisherDisplayName", NAMESPACES).text = options.publisher_name
    manifest.write(payload / "AppxManifest.xml", encoding="utf-8", xml_declaration=True)


def write_icons(payload):
    assets = payload / "Assets"
    assets.mkdir()
    icon = Image.new("RGBA", (256, 256), "#101820")
    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle((26, 26, 230, 230), radius=34, fill="#17232e", outline="#314454", width=6)
    draw.rounded_rectangle((61, 131, 86, 184), radius=8, fill="#8edcf5")
    draw.rounded_rectangle((115, 103, 140, 184), radius=8, fill="#75f1cd")
    draw.rounded_rectangle((169, 72, 194, 184), radius=8, fill="#75f1cd")
    for name, size in (("StoreLogo", 50), ("Square150x150Logo", 150), ("Square44x44Logo", 44)):
        icon.resize((size, size), Image.Resampling.LANCZOS).save(assets / f"{name}.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--makeappx", type=Path, help="path to Microsoft Windows SDK MakeAppx.exe")
    parser.add_argument("--package-name", default="VolumeControl", help="Identity Name from Partner Center")
    parser.add_argument("--publisher", default="CN=VolumeControl", help="package publisher identity")
    parser.add_argument("--publisher-name", default="VolumeControl", help="publisher display name")
    parser.add_argument("--version", default="1.0.0.0", help="four-part MSIX package version")
    options = parser.parse_args()
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        parser.error("Use 64-bit Python on Windows.")
    makeappx = options.makeappx or find_makeappx()
    if makeappx is None or not makeappx.is_file():
        parser.error("MakeAppx.exe was not found. Install the Windows SDK or supply --makeappx.")

    staging = ROOT / "build" / "msix"
    payload_parent = staging / "payload"
    payload = payload_parent / "VolumeControl"
    if not payload.resolve().is_relative_to(ROOT / "build"):
        parser.error("Keep the packaging directory under the project's build folder.")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm",
                    "--workpath", str(staging / "pyinstaller"), "--distpath", str(payload_parent),
                    str(ROOT / "VolumeControl.spec")], cwd=ROOT, check=True)
    write_manifest(payload, options)
    write_icons(payload)
    notices = "THIRD-PARTY-NOTICES.txt"
    shutil.copyfile(payload_parent / notices, payload / notices)

    archive = staging / "VolumeControl.msix"
    subprocess.run([str(makeappx.resolve()), "pack", "/d", str(payload), "/p", str(archive),
                    "/o", "/h", "SHA256"], cwd=ROOT, check=True)
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    package = output / archive.name
    archive.replace(package)
    shutil.copyfile(payload_parent / notices, output / notices)
    with package.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    (output / f"{package.name}.sha256").write_text(f"{digest}  {package.name}\n", encoding="ascii")
    print(f"Unsigned MSIX: {package}\nSHA-256: {digest}")


if __name__ == "__main__":
    main()

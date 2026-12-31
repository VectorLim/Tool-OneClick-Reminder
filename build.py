"""Build once, then package the selected machine profiles."""
import argparse
import os
import struct
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from reminder.config import read_profile

ROOT = Path(__file__).resolve().parent
EXE = "OneClickReminder.exe"


def select(args):
    paths = sorted((ROOT / "apps").glob("*/*.json"))
    if args.all:
        return paths
    if args.profile:
        matches = [p for p in paths if args.profile in (p.parent.name, p.stem, p.name)]
        if len(matches) != 1:
            raise SystemExit("Specify a unique machine folder or JSON filename.")
        return matches
    for number, path in enumerate(paths, 1):
        print(f"{number}. {path.parent.name} / {path.name}")
    choice = input("Machine number (Enter to cancel): ").strip()
    if not choice:
        return []
    if not choice.isdecimal() or not 1 <= int(choice) <= len(paths):
        raise SystemExit("Invalid machine number.")
    return [paths[int(choice) - 1]]


def package(exe, profile, output):
    output.mkdir(exist_ok=True)
    target = output / f"OneClickReminder-{profile.parent.name}-win-x86.zip"
    temp = target.with_suffix(".tmp")
    with ZipFile(temp, "w", ZIP_DEFLATED) as archive:
        archive.write(exe, EXE)
        archive.write(profile, profile.name)
        limits = profile.with_suffix(".yaml")
        if profile.parent.name == "asymtek" and limits.is_file():
            archive.write(limits, limits.name)
        for script in ("scheduling/Install.cmd", "scheduling/Host-Reminder.ps1"):
            archive.write(ROOT / script, script)
    temp.replace(target)
    print(target)


def ucrt_args():
    kits = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "Redist"
    if kits.is_dir():
        for candidate in sorted(kits.glob("**/ucrt/DLLs/x86"), reverse=True):
            if (candidate / "api-ms-win-crt-utility-l1-1-0.dll").is_file():
                return ["--paths", str(candidate)]
    downlevel = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "SysWOW64" / "downlevel"
    args = []
    for dll in sorted(downlevel.glob("api-ms-win-crt-*.dll")):
        args.extend(["--add-binary", f"{dll};."])
    return args


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--profile")
    group.add_argument("--all", action="store_true")
    profiles = select(parser.parse_args())
    if not profiles:
        return
    if os.name != "nt" or sys.version_info[:3] != (3, 8, 10) or struct.calcsize("P") != 4:
        raise SystemExit("Activate a Windows Python 3.8.10 32-bit environment. See README.")
    if len({p.parent for p in profiles}) != len(profiles):
        raise SystemExit("Each machine needs its own folder for --all.")
    for profile in profiles:
        read_profile(profile)
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile",
                        "--exclude-module", "comtypes",
                        "--exclude-module", "pywinauto",
                        "--exclude-module", "win32com",
                        "--exclude-module", "pythoncom",
                        *ucrt_args(),
                        "--windowed", "--noupx", "--name", "OneClickReminder", "--paths", str(ROOT),
                        "--specpath", str(work), "--distpath", str(work), "--workpath", str(work / "work"),
                        "reminder/__main__.py"], cwd=ROOT, check=True)
        for profile in profiles:
            package(work / EXE, profile, profile.parent)


if __name__ == "__main__":
    main()

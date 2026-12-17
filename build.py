"""Build once, then package the selected machine profiles."""
import argparse
import os
import struct
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from reminder.actions import action_path, bindings
from reminder.config import read_profile

ROOT = Path(__file__).resolve().parent
EXE = "OneClickReminder.exe"


def select(args):
    paths = sorted((ROOT / "machines").glob("*/*.json"))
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
    modules = {name.split(":")[0] for _, name in bindings(read_profile(profile))}
    output.mkdir(exist_ok=True)
    target = output / f"OneClickReminder-{profile.parent.name}-win-x86.zip"
    temp = target.with_suffix(".tmp")
    with ZipFile(temp, "w", ZIP_DEFLATED) as archive:
        archive.write(exe, EXE)
        archive.write(profile, profile.name)
        for file in sorted(modules):
            archive.write(action_path(profile.parent, file), file)
    temp.replace(target)
    print(target)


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
        for _, name in bindings(read_profile(profile)):
            module = action_path(profile.parent, name.split(":")[0])
            compile(module.read_bytes(), str(module), "exec")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile",
                    "--windowed", "--noupx", "--name", "OneClickReminder", "--paths", str(ROOT),
                    "--specpath", "build", "--distpath", "build", "--workpath", "build/work",
                    "reminder/__main__.py"], cwd=ROOT, check=True)
    for profile in profiles:
        package(ROOT / "build" / EXE, profile, ROOT / "dist")


if __name__ == "__main__":
    main()

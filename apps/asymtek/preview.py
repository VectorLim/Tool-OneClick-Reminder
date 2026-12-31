"""Synthetic Fluidmove records for the isolated, operator-driven preview."""
from datetime import datetime
from pathlib import Path


def prepare_log(profile, base, event):
    folder = base / "preview" / "fluidmove"
    if folder.resolve() == Path(profile.logFile.directory).resolve():
        raise ValueError("Preview and production log directories must be separate.")
    folder.mkdir(parents=True, exist_ok=True)
    profile.logFile.directory = str(folder)
    now = datetime.now()
    path = folder / now.strftime(profile.logFile.filePattern)
    if not event:
        path.touch(exist_ok=True)
        return
    if event == "awfc-failure":
        rows = ["Flux Flowrate Calibration,Flux calibration failed on Coat Grid instruction 1. "
                "The desired weight/unit of 1.00 mg could not be achieved."]
    else:
        if event == "fwm":
            failures = ["Flux Flowrate Calibration,Coat Grid instruction 1 unit weight is not within "
                        "specified limits."] * profile.app.fwmFailureLimit
        elif event in ("dwv", "dmv"):
            failures = ["Fluidmove Errors,The specified target dispense weight range has been exceeded."]
        else:
            raise ValueError("Unknown preview event.")
        rows = ["GO pressed, Wet run; Use conveyor.", *failures, "Production Run Ended"]
    data = "".join(f"{now:%Y-%m-%d,%H:%M:%S},{row}\r\n" for row in rows)
    with path.open("ab") as stream:
        stream.write(data.encode(profile.logFile.encoding))

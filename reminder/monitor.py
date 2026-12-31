"""Follow the latest machine log without holding a handle between polls."""
import codecs
import ctypes as ct
import fnmatch
import msvcrt
import os
from datetime import datetime, timezone
from pathlib import Path

from reminder.workflow import FailureLimit

_create = ct.WinDLL("kernel32", use_last_error=True).CreateFileW
_create.restype = ct.c_void_p
_create.argtypes = (ct.c_wchar_p, ct.c_ulong, ct.c_ulong, ct.c_void_p,
                    ct.c_ulong, ct.c_ulong, ct.c_void_p)


def shared_reader(path):
    # GENERIC_READ, share read/write/delete, OPEN_EXISTING.
    handle = _create(str(path), 0x80000000, 7, None, 3, 0, None)
    if handle == ct.c_void_p(-1).value:
        raise ct.WinError(ct.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        ct.windll.kernel32.CloseHandle(ct.c_void_p(handle))
        raise
    return os.fdopen(fd, "rb", buffering=0)


class Reader:
    def __init__(self, config, detector=None):
        self.cfg = config
        self.detector = detector
        self.startup = True
        self.path = self.identity = None
        self.reset()

    def reset(self):
        if not self.detector:
            self.failures = FailureLimit(self.cfg.failureLimit)
        self.offset = self.number = 0
        self.partial = ""
        self.decoder = codecs.getincrementaldecoder(self.cfg.encoding)()

    def _matches(self, line):
        text = line.casefold()
        if self.cfg.resetContains and self.cfg.resetContains.casefold() in text:
            self.failures.reset()
            return False
        if self.cfg.contains.casefold() not in text or not self.failures.fail():
            return False
        if not self.cfg.resetContains:
            self.failures.reset()
        return True

    def latest(self):
        cfg = self.cfg
        if self.detector:
            return Path(cfg.directory) / datetime.now().strftime(cfg.filePattern)
        best = None
        with os.scandir(cfg.directory) as entries:
            for entry in entries:
                if not fnmatch.fnmatch(entry.name, cfg.filePattern) or not entry.is_file():
                    continue
                if cfg.pattern and not cfg.pattern.search(entry.name):
                    continue
                stamp = entry.stat().st_mtime_ns if cfg.selectLatestBy == "lastwrite" else 0
                key = (stamp, entry.name)
                if best is None or key > best:
                    best = key
        if not best:
            raise FileNotFoundError(f"No {cfg.filePattern} in {cfg.directory}")
        return Path(cfg.directory) / best[1]

    def poll(self, emit):
        path = self.latest()
        if self.detector and self.startup:
            # Snapshot EOF before inspecting the UI. A file created later starts at zero.
            try:
                with shared_reader(path) as stream:
                    stat = os.fstat(stream.fileno())
                    self.path = path
                    self.identity = (path, stat.st_dev, stat.st_ino, stat.st_ctime_ns)
                    self.offset = stat.st_size
            except FileNotFoundError:
                pass
            self.startup = False
            self.detector.start()
        with shared_reader(path) as stream:
            stat = os.fstat(stream.fileno())
            identity = (path, stat.st_dev, stat.st_ino, stat.st_ctime_ns)
            if identity != self.identity or stat.st_size < self.offset:
                first = self.identity is None
                replaced = self.detector and self.path == path
                self.reset()
                self.path, self.identity = path, identity
                if replaced:
                    # A restored daily file may replay historical FWM misses and Abort events.
                    self.detector.log_replaced()
                    self.offset = stat.st_size
                    return
                if first and not self.detector and not self.cfg.readExisting:
                    self.offset = stat.st_size
                    return
            stream.seek(self.offset)
            for _ in range(256):
                block = stream.read(4096)
                if not block:
                    break
                state = self.decoder.getstate()
                try:
                    lines = (self.partial + self.decoder.decode(block)).split("\n")
                    if any(len(line) > 65536 for line in lines):
                        raise ValueError("Log line exceeds 65536 characters. Check encoding.")
                except ValueError:
                    self.decoder.setstate(state)
                    raise
                self.offset += len(block)
                self.partial = lines.pop()
                for line in lines:
                    self.number += 1
                    line = line.rstrip("\r")
                    fields = {"Path": str(path), "Line": line}
                    if self.detector:
                        match = self.detector.match(line)
                        if not match:
                            continue
                        fields.update(match)
                    elif not self._matches(line):
                        continue
                    emit(fields, self.number, datetime.now(timezone.utc))


def follow(config, send, stop, detector=None):
    reader = Reader(config, detector)
    previous = None
    while not stop.is_set():
        try:
            matches = []
            if detector:
                detector.caught_up.clear()
            reader.poll(lambda *args: matches.append(args))
            if detector and not reader.partial and reader.offset == reader.path.stat().st_size:
                detector.caught_up.set()
            status = f"Listening to {reader.path}"
        except (OSError, ValueError) as exc:
            status = f"Retrying {config.directory} — {exc}"
        for match in matches:
            if stop.is_set():
                return
            send("match", match)
        if status != previous:
            send("status", status)
            previous = status
        stop.wait(config.pollIntervalMs / 1000)

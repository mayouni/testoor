"""The closed room: where `testoor done` runs a program that answers something else than it should.

A program whose answers are changed may ask for memory without end, never stop, or remove a folder whose name it computed
wrongly. So a process of the room, and every program that it might have started, is held in four ways:

    memory    a limit that the system itself keeps; where it cannot be set, nothing runs in the room
    time      each test has a deadline; after it the test is interrupted, and later the process ends
    files     nothing is written, moved or removed outside the folders given to it
    others    no other program is started, and no network is reached

It guards against accidents, with what Python tells of itself (its audit events). A program written to do harm belongs in a
closed machine.
"""

import os
import socket
import sys
import threading
import time


class Closed(PermissionError):
    """the program asked for something that the room refuses"""


class TooLong(Exception):
    """a test that went past its deadline"""


def limit_memory(mb):
    """the memory that this process, with the ones it starts, may hold; False when the system offers no such limit"""
    size = int(mb) * 1024 * 1024
    if sys.platform != "win32":
        try:
            import resource
            if sys.platform != "linux":
                return False                              # macOS takes the limit and does not keep it
            resource.setrlimit(resource.RLIMIT_DATA, (size, size))
            return True
        except (ImportError, ValueError, OSError):
            return False
    import ctypes
    import ctypes.wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_longlong), ("b", ctypes.c_longlong), ("flags", w.DWORD), ("c", ctypes.c_size_t), ("d", ctypes.c_size_t),
                    ("e", w.DWORD), ("f", ctypes.c_size_t), ("g", w.DWORD), ("h", w.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_ulonglong * 6), ("process", ctypes.c_size_t), ("job", ctypes.c_size_t),
                    ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.GetCurrentProcess.restype = w.HANDLE
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job = k.CreateJobObjectW(None, None)
    held = Extended()
    held.basic.flags = 0x200 | 0x2000                     # the memory of the whole job; its processes end with it
    held.job = size
    # the handle is never closed: the job ends with this process
    return bool(job and k.SetInformationJobObject(job, 9, ctypes.byref(held), ctypes.sizeof(held))
                and k.AssignProcessToJobObject(job, k.GetCurrentProcess()))


WRITES = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
ONE = {"os.remove": 1, "os.rmdir": 1, "os.mkdir": 2, "os.truncate": None, "os.chmod": 2, "os.chown": 3, "os.utime": 3, "os.chflags": None,
       "os.lchmod": None, "os.lchflags": None, "shutil.rmtree": 1, "os.setxattr": None, "os.removexattr": None, "sqlite3.connect": None}
TWO = {"os.rename": (2, 3), "os.link": (2, 3), "os.symlink": (None, 2), "shutil.move": (None, None)}
STARTS = ("subprocess.Popen", "os.system", "os.exec", "os.fork", "os.forkpty", "os.posix_spawn", "os.spawn", "os.startfile", "os.startfile/2",
          "_winapi.CreateProcess", "_winapi.TerminateProcess", "pty.spawn", "os.kill", "os.killpg", "winreg.CreateKey", "winreg.SetValue",
          "winreg.DeleteKey", "winreg.DeleteValue", "winreg.SaveKey", "winreg.LoadKey", "webbrowser.open", "smtplib.connect", "ftplib.connect")
REACHES = ("socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo", "socket.gethostbyname")


class Room:
    """`folders`: where the program may write. `refused` counts what was refused."""

    def __init__(self, folders):
        self.folders = tuple(os.path.normcase(os.path.realpath(f)) for f in folders)
        self.refused, self.last = 0, ""
        self.asking = threading.local()

    def close(self):
        sys.addaudithook(self.hear)

    def inside(self, path, dir_fd=None):
        if isinstance(path, int):
            return True                                   # a file that is open already
        try:
            path = os.fsdecode(path)
            if dir_fd not in (None, -1):
                path = os.path.join(os.readlink("/proc/self/fd/%d" % dir_fd), path)
        except (TypeError, OSError):
            return False
        if os.path.normcase(path) in (os.path.normcase(os.devnull), "\\\\.\\nul", ":memory:"):
            return True
        # the folder of the name is made real, not the name: removing a link touches the link
        full = os.path.normcase(os.path.join(os.path.realpath(os.path.dirname(os.path.abspath(path))), os.path.basename(os.path.abspath(path))))
        return any(full.startswith(f + os.sep) for f in self.folders)

    def hear(self, event, args):
        if event != "open" and event not in ONE and event not in TWO and event not in STARTS and event not in REACHES:
            return
        if getattr(self.asking, "now", False):
            return                                        # what this very check asks of the system
        self.asking.now = True
        try:
            allowed = self.allows(event, args)
        finally:
            self.asking.now = False
        if not allowed:
            self.refused += 1
            self.last = "%s %r" % (event, args[:2])
            raise Closed("testoor's closed room refuses %s %r" % (event, args[:2]))

    def allows(self, event, args):
        if event == "open":
            path, mode, flags = args
            if not (isinstance(flags, int) and flags & WRITES) and not (isinstance(mode, str) and set(mode) & set("wax+")):
                return True
            # a folder cannot be written so: tempfile names the folder here, then the file in it, which is asked in its turn.
            # Through a link, the file that it names is the one that is written
            return isinstance(path, int) or os.path.isdir(path) or (self.inside(path) and self.inside(os.path.realpath(os.fsdecode(path))))
        if event in STARTS:
            return False
        if event in REACHES:
            return self.own_pair()
        if event in ONE:
            at = ONE[event]
            return self.inside(args[0], args[at] if at is not None and len(args) > at else None)
        return all(self.inside(args[i], args[at] if at is not None and len(args) > at else None)
                   for i, at in enumerate(TWO[event]) if not (event == "os.symlink" and i == 0))

    @staticmethod
    def own_pair():
        """Windows makes a pair of sockets for asyncio by a connection of the process to itself"""
        frame = sys._getframe(3)
        while frame is not None:
            if frame.f_code.co_filename == socket.__file__ and "socketpair" in frame.f_code.co_name:
                return True
            frame = frame.f_back
        return False


class Deadline(threading.Thread):
    """Interrupts the main thread when a test goes past its time, then ends the process when that does not suffice."""

    def __init__(self, stuck):
        super().__init__(daemon=True)
        self.main, self.until, self.stuck, self.lock = threading.main_thread().ident, None, stuck, threading.Lock()

    def begin(self, seconds):
        with self.lock:
            self.until = time.monotonic() + seconds

    def end(self):
        with self.lock:
            self.until = None
            self.send(None)                               # one that was sent and did not arrive

    def send(self, error):
        import ctypes
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(self.main), ctypes.py_object(error) if error else None)

    def run(self):
        while True:
            time.sleep(0.25)
            with self.lock:
                late = None if self.until is None else time.monotonic() - self.until
                if late is not None and late > 0:
                    if late > 5:
                        self.stuck()
                        os._exit(70)
                    self.send(TooLong)

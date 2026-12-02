"""Entry point: single instance check, logging, engine thread, window."""

import os
import sys


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    from . import profiles, winapi

    os.makedirs(profiles.APP_DIR, exist_ok=True)
    # pythonw / the windowed exe have no console; keep a log instead.
    if sys.stdout is None or getattr(sys, "frozen", False) or "--log" in argv:
        log = open(os.path.join(profiles.APP_DIR, "log.txt"), "w", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log

    inst = winapi.SingleInstance()
    if inst.already_running:
        inst.signal_show()   # bring the running copy's window up instead
        return 0
    try:   # crisp UI, and window positions in real pixels
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        # Our own taskbar button (with our icon), not python.exe's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Vulpaxy.MCSplitscreen")
    except Exception:
        pass

    from .engine import Engine
    from .ui import MainWindow

    engine = Engine(single_instance=inst)
    engine.start()
    engine.ready.wait(5)
    win = MainWindow(engine, inst)
    if "--play" in argv:     # start the games straight away (e.g. from a shortcut)
        win.root.after(800, win.play)
    try:
        win.run()
    finally:
        engine.stop()
        engine.join(1.0)
        engine.server.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

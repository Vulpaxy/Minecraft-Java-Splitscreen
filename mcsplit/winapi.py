"""Thin ctypes wrappers around the Win32 calls the app needs: finding each
player's game window, making it borderless and tiling it, and keeping only
one copy of the app running. (No input is sent through Windows: each game
copy gets its input from the agent.)"""

import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
winmm = ctypes.WinDLL("winmm")

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = (WNDENUMPROC, wintypes.LPARAM)
user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsWindow.argtypes = (wintypes.HWND,)
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
user32.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT)
user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.MonitorFromWindow.restype = wintypes.HANDLE
user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
user32.MonitorFromPoint.restype = wintypes.HANDLE
user32.MonitorFromPoint.argtypes = (wintypes.POINT, wintypes.DWORD)


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


user32.GetMonitorInfoW.argtypes = (wintypes.HANDLE, ctypes.POINTER(MONITORINFO))

GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CAPTION, WS_THICKFRAME = 0x00C00000, 0x00040000
WS_MINIMIZEBOX, WS_MAXIMIZEBOX, WS_SYSMENU = 0x00020000, 0x00010000, 0x00080000
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = \
    0x00080000, 0x00000020, 0x00000080, 0x08000000
SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x0004, 0x0010, 0x0020
SW_RESTORE = 9
WM_CLOSE = 0x0010
MONITOR_DEFAULTTOPRIMARY = 1
BORDER_STYLES = WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU


def window_title(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def window_pid(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def game_window(pid):
    """The visible Minecraft window of process `pid`, or None."""
    found = []

    @WNDENUMPROC
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and window_pid(hwnd) == pid and \
                window_title(hwnd).startswith("Minecraft"):
            found.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else None


def is_window(hwnd):
    return bool(hwnd) and bool(user32.IsWindow(hwnd))


def foreground_window():
    return user32.GetForegroundWindow()


def client_rect_on_screen(hwnd):
    """(left, top, right, bottom) of the window's inside area, in screen pixels."""
    r = wintypes.RECT()
    if not hwnd or not user32.GetClientRect(hwnd, ctypes.byref(r)):
        return None
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return (pt.x, pt.y, pt.x + r.right, pt.y + r.bottom)


def window_rect(hwnd):
    r = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return (r.left, r.top, r.right, r.bottom)


def monitor_rect(work_area=False, hwnd=None):
    """Rectangle of the monitor `hwnd` is on (the primary one if None)."""
    if hwnd:
        mon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTOPRIMARY)
    else:
        mon = user32.MonitorFromPoint(wintypes.POINT(0, 0), MONITOR_DEFAULTTOPRIMARY)
    mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(mon, ctypes.byref(mi))
    r = mi.rcWork if work_area else mi.rcMonitor
    return (r.left, r.top, r.right, r.bottom)


def place_borderless(hwnd, rect):
    """Remove the title bar/frame and put the window exactly at rect.
    Returns True if anything had to change."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
    changed = False
    if style & BORDER_STYLES:
        user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style & ~BORDER_STYLES)
        changed = True
    l, t, r, b = rect
    if changed or window_rect(hwnd) != tuple(rect):
        user32.SetWindowPos(hwnd, None, l, t, r - l, b - t,
                            SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
        changed = True
    return changed


WS_EX_APPWINDOW = 0x00040000
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
SWP_NOMOVE, SWP_NOSIZE, SWP_SHOWWINDOW = 0x0002, 0x0001, 0x0040
HWND_TOP = 0
user32.SetForegroundWindow.argtypes = (wintypes.HWND,)


def hide_taskbar_button(hwnd):
    """Take the window off the taskbar (and Alt+Tab): the game windows share
    the app's single "Minecraft Splitscreen" button instead. The taskbar only
    notices the style change when the window is shown again."""
    ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    if ex & WS_EX_TOOLWINDOW:
        return
    user32.ShowWindow(hwnd, SW_HIDE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, (ex | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW)
    user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)


def is_visible(hwnd):
    return bool(hwnd) and bool(user32.IsWindowVisible(hwnd))


def hide_window(hwnd):
    user32.ShowWindow(hwnd, SW_HIDE)


def show_on_top(hwnd):
    """Show (if hidden) and bring to the front without taking focus."""
    user32.SetWindowPos(hwnd, HWND_TOP, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)


def focus(hwnd):
    user32.SetForegroundWindow(hwnd)


def close_window(hwnd):
    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)


def make_click_through(hwnd):
    """For the player cursor overlays: never take clicks or focus."""
    ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED | WS_EX_TRANSPARENT |
                             WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)


def high_res_timer(enable=True):
    """Make time.sleep() accurate to ~1 ms (default Windows tick is 15.6 ms)."""
    (winmm.timeBeginPeriod if enable else winmm.timeEndPeriod)(1)


kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
kernel32.OpenMutexW.restype = wintypes.HANDLE
kernel32.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.CreateEventW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
kernel32.SetEvent.argtypes = (wintypes.HANDLE,)
kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
ERROR_ALREADY_EXISTS = 183
SYNCHRONIZE = 0x00100000


def mapper_running():
    """Is MC Controller Mapper running? It would send the focused game window
    a second copy of controller input."""
    h = kernel32.OpenMutexW(SYNCHRONIZE, False, "Local\\MCControllerMapper.Mutex")
    if h:
        kernel32.CloseHandle(h)
        return True
    return False


class SingleInstance:
    """Only one copy runs. Starting it again just asks the running copy to
    show its window (via a named event)."""

    def __init__(self, name="MCSplitscreen"):
        self.mutex = kernel32.CreateMutexW(None, False, f"Local\\{name}.Mutex")
        self.already_running = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
        self.event = kernel32.CreateEventW(None, False, False, f"Local\\{name}.Show")

    def signal_show(self):
        kernel32.SetEvent(self.event)

    def show_requested(self):
        return kernel32.WaitForSingleObject(self.event, 0) == 0

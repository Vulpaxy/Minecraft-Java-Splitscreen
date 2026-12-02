"""One splitscreen session: the game copies we started, and their windows.

Each player's copy is started directly (see mclaunch), and once its window
appears it's made borderless and put in that player's part of the screen."""

import time

from . import mclaunch, winapi

LAYOUTS = {   # for 2 players
    "Top and bottom": "rows",
    "Side by side": "cols",
}


def tile_rects(count, area, two_player="rows"):
    """Screen parts for `count` players, like console splitscreen:
    2 = top/bottom (or side by side), 3 = one on top + two below, 4 = 2x2."""
    l, t, r, b = area
    w, h = r - l, b - t
    hw, hh = w // 2, h // 2
    if count <= 1:
        return [area]
    if count == 2:
        if two_player == "cols":
            return [(l, t, l + hw, b), (l + hw, t, r, b)]
        return [(l, t, r, t + hh), (l, t + hh, r, b)]
    top_l, top_r = (l, t, l + hw, t + hh), (l + hw, t, r, t + hh)
    bot_l, bot_r = (l, t + hh, l + hw, b), (l + hw, t + hh, r, b)
    if count == 3:
        return [(l, t, r, t + hh), bot_l, bot_r]
    return [top_l, top_r, bot_l, bot_r]


class GameCopy:
    def __init__(self, n, proc, name):
        self.n = n
        self.proc = proc
        self.name = name
        self.hwnd = None
        self.started = time.monotonic()

    @property
    def pid(self):
        return self.proc.pid

    def running(self):
        return self.proc.poll() is None


class Session:
    def __init__(self):
        self.copies = {}      # player n -> GameCopy
        self.rects = {}       # player n -> screen rect while tiling
        self.tile = True
        self.one_taskbar_button = True
        self.hidden = False   # all game windows hidden via the shared taskbar button

    def running(self, n):
        c = self.copies.get(n)
        return bool(c and c.running())

    def any_running(self):
        return any(c.running() for c in self.copies.values())

    def start(self, n, version, name, agent_args, rect, memory_mb, mute):
        """Start player n's copy. Raises mclaunch.LaunchError."""
        game_dir = mclaunch.prepare_game_dir(n, mute=mute)
        if not mute and n > 1:
            mclaunch.restore_sound(n)
        w = h = None
        if rect:
            w, h = rect[2] - rect[0], rect[3] - rect[1]
        cmd = mclaunch.build_command(version, n, name, game_dir, agent_args,
                                     width=w, height=h, memory_mb=memory_mb)
        proc = mclaunch.launch(cmd, game_dir)
        self.copies[n] = GameCopy(n, proc, name)
        return proc

    def set_layout(self, rects):
        """rects: player -> screen rect for the players on screen; the
        others' windows are hidden."""
        self.rects = dict(rects)

    def tick(self):
        """Find new windows and keep them in place. Returns players whose
        game copy has exited since the last tick."""
        gone = []
        for n, c in list(self.copies.items()):
            if not c.running():
                gone.append(n)
                del self.copies[n]
                continue
            if not winapi.is_window(c.hwnd):
                c.hwnd = winapi.game_window(c.pid)
                if c.hwnd and self.one_taskbar_button:
                    winapi.hide_taskbar_button(c.hwnd)
                    if self.hidden:
                        winapi.hide_window(c.hwnd)
            if not c.hwnd:
                continue
            if n in self.rects:            # this player is on screen
                if self.tile and self.rects[n]:
                    winapi.place_borderless(c.hwnd, self.rects[n])
                if not self.hidden and not winapi.is_visible(c.hwnd):
                    winapi.show_on_top(c.hwnd)
            elif winapi.is_visible(c.hwnd):  # waiting to join: keep it out of sight
                winapi.hide_window(c.hwnd)
        return gone

    def hwnds(self):
        return [c.hwnd for n, c in sorted(self.copies.items())
                if c.hwnd and winapi.is_window(c.hwnd)]

    def show_all(self):
        """Bring every on-screen game window to the front, player 1's focused."""
        self.hidden = False
        hw = [c.hwnd for n, c in sorted(self.copies.items())
              if n in self.rects and c.hwnd and winapi.is_window(c.hwnd)]
        for h in reversed(hw):
            winapi.show_on_top(h)
        if hw:
            winapi.focus(hw[0])

    def hide_all(self):
        self.hidden = True
        for h in self.hwnds():
            winapi.hide_window(h)

    def hwnd(self, n):
        c = self.copies.get(n)
        return c.hwnd if c else None

    def close_all(self, timeout=20.0):
        """Ask every copy to quit like the window's close button would (the
        game saves the world first). Copies still running after `timeout`
        seconds are ended."""
        for c in self.copies.values():
            if c.hwnd and winapi.is_window(c.hwnd):
                winapi.close_window(c.hwnd)
            else:
                c.proc.terminate()
        end = time.monotonic() + timeout
        return end

    def kill_leftovers(self):
        for c in self.copies.values():
            if c.running():
                c.proc.kill()

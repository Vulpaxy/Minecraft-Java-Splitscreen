"""The app's side of the connection to the agent inside each game copy.

The app listens on 127.0.0.1 (random port). Every game copy it starts gets
the port, its player number and a random token in its -javaagent arguments;
the agent connects, says "HELLO <player> <token> <pid>" and then:
  app -> agent   K scancode keycode action | B button action | M dx dy | W n
  app -> agent   J host port   (join player 1's LAN world)
  agent -> app   S grabbed screen inWorld cursorX cursorY winW winH screenClass lanPort"""

import secrets
import socket
import threading
import time

from .keys import KEY_NAMES, MOUSE_BUTTONS


class AgentConn:
    def __init__(self, sock, player, pid):
        self.sock = sock
        self.player = player
        self.pid = pid
        self.alive = True
        self.state = {"grabbed": False, "screen": True, "in_world": False,
                      "cx": 0.0, "cy": 0.0, "w": 0, "h": 0, "time": 0.0}
        self._lock = threading.Lock()

    def send(self, data):
        if not self.alive or not data:
            return
        try:
            with self._lock:
                self.sock.sendall(data.encode("ascii"))
        except OSError:
            self.close()

    def close(self):
        self.alive = False
        try:
            self.sock.close()
        except OSError:
            pass


class AgentServer:
    def __init__(self, events=None):
        self.token = secrets.token_hex(8)
        self.events = events          # queue for ("lan", port) / ("agent", player)
        self.conns = {}               # player -> AgentConn
        self._lock = threading.Lock()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True, name="agent-accept").start()

    def agent_args(self, player):
        # player 1 hosts: their world opens to LAN by itself once they're in it
        host = 1 if player == 1 else 0
        return f"port={self.port},player={player},token={self.token},autohost={host}"

    def conn(self, player):
        c = self.conns.get(player)
        return c if c and c.alive else None

    def _accept(self):
        while True:
            try:
                s, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(s,), daemon=True, name="agent").start()

    def _serve(self, s):
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        f = s.makefile("r", encoding="ascii", errors="replace")
        try:
            hello = f.readline().split()
            if len(hello) < 4 or hello[0] != "HELLO" or hello[2] != self.token:
                s.close()
                return
            conn = AgentConn(s, int(hello[1]), int(hello[3]))
        except (OSError, ValueError):
            s.close()
            return
        with self._lock:
            old = self.conns.get(conn.player)
            self.conns[conn.player] = conn
        if old:
            old.close()
        if self.events:
            self.events.put(("agent", conn.player))
        try:
            for line in f:
                p = line.split()
                if not p:
                    continue
                if p[0] == "S" and len(p) >= 8:
                    conn.state = {"grabbed": p[1] == "1", "screen": p[2] == "1",
                                  "in_world": p[3] == "1", "cx": float(p[4]), "cy": float(p[5]),
                                  "w": int(p[6]), "h": int(p[7]), "time": time.monotonic(),
                                  "screen_name": p[8] if len(p) > 8 else "",
                                  "lan_port": int(p[9]) if len(p) > 9 else 0}
                elif p[0] == "LAN" and len(p) >= 2 and self.events:
                    self.events.put(("lan", int(p[1])))
        except (OSError, ValueError):
            pass
        conn.close()

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass
        for c in list(self.conns.values()):
            c.close()


class AgentSink:
    """Translator output for one player: collects commands for this tick and
    sends them to that player's game copy in one go."""

    def __init__(self):
        self.conn = None
        self.buf = []

    def key(self, name, down):
        sc, kc = KEY_NAMES[name]
        self.buf.append(f"K {sc} {kc} {1 if down else 0}\n")

    def mouse(self, name, down, menu=False):
        self.buf.append(f"B {MOUSE_BUTTONS[name]} {1 if down else 0}\n")

    def wheel(self, clicks, menu=False):
        self.buf.append(f"W {clicks}\n")

    def move(self, dx, dy, menu=False):
        self.buf.append(f"M {dx} {dy}\n")

    def flush(self):
        if self.buf:
            if self.conn:
                self.conn.send("".join(self.buf))
            self.buf = []

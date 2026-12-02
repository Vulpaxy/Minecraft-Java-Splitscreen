"""Starts Minecraft Java Edition directly, without the Minecraft Launcher.

It reads the version files the official launcher has already downloaded
(.minecraft/versions/<id>/<id>.json, libraries, assets and the Java runtime it
installs), builds the same command line the launcher would, and starts one
copy per player with:
  * an offline player name (LAN play only; no Microsoft sign-in),
  * its own game folder (options, worlds, logs) under the app's folder,
  * the MC Splitscreen agent (-javaagent) so the app can send it input.
Nothing is downloaded: a version must have been played once in the official
launcher. Versions with "inheritsFrom" (e.g. Fabric profiles) are supported."""

import glob
import hashlib
import json
import os
import platform
import subprocess
import sys
import uuid
import zipfile

from . import profiles as P

MC_DIR = os.environ.get("MCSPLIT_MC_DIR") or os.path.join(
    os.environ.get("APPDATA", os.path.expanduser("~")), ".minecraft")
INSTANCES_DIR = os.path.join(P.APP_DIR, "players")
LAUNCHER_NAME = "mc-splitscreen"
LAUNCHER_VERSION = "1.0"


class LaunchError(Exception):
    pass


# ------------------------------------------------------------------ versions

def _read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _version_json(vid):
    return os.path.join(MC_DIR, "versions", vid, vid + ".json")


def list_versions():
    """Installed versions that can be started: [(id, type, releaseTime)],
    newest first."""
    out = []
    vdir = os.path.join(MC_DIR, "versions")
    try:
        names = os.listdir(vdir)
    except OSError:
        return out
    for vid in names:
        try:
            v = load_version(vid)
            _jar_path(v)        # raises if the game jar isn't there
        except Exception:
            continue
        out.append((vid, v.get("type", ""), v.get("releaseTime", "")))
    out.sort(key=lambda t: t[2], reverse=True)
    return out


def load_version(vid, _depth=0):
    """The version's JSON with any inheritsFrom parents merged in."""
    v = _read_json(_version_json(vid))
    parent_id = v.get("inheritsFrom")
    if not parent_id:
        v.setdefault("_jar", v.get("jar") or vid)
        return v
    if _depth > 5:
        raise LaunchError("version inheritance is too deep")
    parent = load_version(parent_id, _depth + 1)
    merged = dict(parent)
    for k, val in v.items():
        if k == "libraries":
            merged["libraries"] = list(val) + list(parent.get("libraries", []))
        elif k == "arguments":
            args = {}
            for kind in ("game", "jvm"):
                args[kind] = list(parent.get("arguments", {}).get(kind, [])) + \
                    list(val.get(kind, []))
            merged["arguments"] = args
        else:
            merged[k] = val
    merged["id"] = vid
    merged["_jar"] = v.get("jar") or parent.get("_jar") or parent_id
    return merged


def _jar_path(v):
    jid = v["_jar"]
    path = os.path.join(MC_DIR, "versions", jid, jid + ".jar")
    if not os.path.exists(path):
        raise LaunchError(f"{jid}.jar is missing")
    return path


# ------------------------------------------------------------------ rules

def _os_name():
    return {"win32": "windows", "darwin": "osx"}.get(sys.platform, "linux")


def _rules_ok(rules, features):
    if not rules:
        return True
    allowed = False
    for r in rules:
        match = True
        o = r.get("os")
        if o:
            if "name" in o and o["name"] != _os_name():
                match = False
            if "arch" in o and o["arch"] == "x86" and platform.machine().endswith("64"):
                match = False
            vr = o.get("versionRange")
            if vr and sys.platform == "win32":
                ver = platform.version()   # e.g. 10.0.26300
                key = tuple(int(x) for x in ver.split(".")[:3] if x.isdigit())
                lo = tuple(int(x) for x in vr.get("min", "0").split("."))
                hi = vr.get("max")
                if key < lo or (hi and key >= tuple(int(x) for x in hi.split("."))):
                    match = False
        for f, want in (r.get("features") or {}).items():
            if bool(features.get(f)) != bool(want):
                match = False
        if match:
            allowed = r.get("action") == "allow"
    return allowed


# ------------------------------------------------------------------ libraries

def _maven_path(name):
    parts = name.split(":")
    group, art, ver = parts[0], parts[1], parts[2]
    ext = "jar"
    if "@" in ver:
        ver, ext = ver.split("@", 1)
    classifier = "-" + parts[3] if len(parts) > 3 else ""
    return "/".join(group.split(".") + [art, ver, f"{art}-{ver}{classifier}.{ext}"])


def _libraries(v, features):
    """(classpath jars, legacy natives jars). Later duplicates of the same
    group:artifact are dropped (child versions come first)."""
    lib_dir = os.path.join(MC_DIR, "libraries")
    cp, natives, seen = [], [], set()
    for lib in v.get("libraries", []):
        if not _rules_ok(lib.get("rules"), features):
            continue
        name = lib.get("name", "")
        parts = name.split(":")
        key = ":".join(parts[:2] + parts[3:4])   # group:artifact[:classifier]
        dl = lib.get("downloads", {})
        nat = (lib.get("natives") or {}).get(_os_name())
        if nat:
            nat = nat.replace("${arch}", "64")
            info = (dl.get("classifiers") or {}).get(nat)
            rel = info["path"] if info else _maven_path(name + ":" + nat)
            natives.append(os.path.join(lib_dir, rel))
            if not dl.get("artifact"):
                continue
        if key in seen:
            continue
        seen.add(key)
        art = dl.get("artifact")
        rel = art["path"] if art and art.get("path") else _maven_path(name)
        cp.append(os.path.join(lib_dir, rel.replace("/", os.sep)))
    return cp, natives


# ------------------------------------------------------------------ java

def find_java(v, override=None):
    if override and os.path.exists(override):
        return override
    comp = (v.get("javaVersion") or {}).get("component", "java-runtime-gamma")
    exe = "javaw.exe" if sys.platform == "win32" else "java"
    roots = []
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            roots.append(os.path.join(base, "Minecraft Launcher", "runtime"))
    local = os.environ.get("LOCALAPPDATA", "")
    roots += glob.glob(os.path.join(local, "Packages", "Microsoft.4297127D64EC6_*",
                                    "LocalCache", "Local", "runtime"))
    roots.append(os.path.join(MC_DIR, "runtime"))
    for root in roots:
        for path in glob.glob(os.path.join(root, comp, "*", comp, "bin", exe)):
            return path
    raise LaunchError(f"Couldn't find the Java runtime '{comp}' that Minecraft uses. "
                      "Start this version once from the Minecraft Launcher so it installs it.")


# ------------------------------------------------------------------ players

def offline_uuid(name):
    """The UUID a vanilla server gives an offline player."""
    h = bytearray(hashlib.md5(("OfflinePlayer:" + name).encode("utf-8")).digest())
    h[6] = (h[6] & 0x0F) | 0x30
    h[8] = (h[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(h)))


def player_dir(n):
    return os.path.join(INSTANCES_DIR, f"P{n}")


def prepare_game_dir(n, mute=False):
    """Create the player's game folder. The first time, copy the person's
    normal options.txt (video settings, key bindings, ...). Every time, set
    what splitscreen needs."""
    d = player_dir(n)
    os.makedirs(d, exist_ok=True)
    opt = os.path.join(d, "options.txt")
    lines = []
    if os.path.exists(opt):
        with open(opt, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    else:
        try:
            with open(os.path.join(MC_DIR, "options.txt"), encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            pass
    want = {
        "pauseOnLostFocus": "false",        # the agent keeps windows active anyway
        "fullscreen": "false",
        "inactivityFpsLimit": '"minimized"',
        "onboardAccessibility": "false",
        "skipMultiplayerWarning": "true",
        "joinedFirstServer": "true",
        "tutorialStep": "none",
    }
    if mute:
        want["soundCategory_master"] = "0.0"
    elif n == 1 or not any(l.startswith("soundCategory_master:") for l in lines):
        want["soundCategory_master"] = None   # leave as is
    out, done = [], set()
    for line in lines:
        k = line.split(":", 1)[0]
        if k in want:
            done.add(k)
            if want[k] is not None:
                line = f"{k}:{want[k]}"
        out.append(line)
    for k, val in want.items():
        if k not in done and val is not None:
            out.append(f"{k}:{val}")
    with open(opt, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    return d


def restore_sound(n):
    """Undo a mute from an earlier session (when 'sound from player 1 only'
    was switched off)."""
    opt = os.path.join(player_dir(n), "options.txt")
    try:
        with open(opt, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return
    if "soundCategory_master:0.0" in text:
        with open(opt, "w", encoding="utf-8", newline="\n") as f:
            f.write(text.replace("soundCategory_master:0.0", "soundCategory_master:1.0"))


# ------------------------------------------------------------------ command

def _agent_jar():
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        return os.path.join(base, "data", "mcsplit-agent.jar")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "mcsplit-agent.jar")


def build_command(vid, player, name, game_dir, agent_args, width=None, height=None,
                  memory_mb=2048, java=None):
    v = load_version(vid)
    features = {"has_custom_resolution": bool(width and height)}
    jar = _jar_path(v)
    cp, natives = _libraries(v, features)
    missing = [p for p in cp + natives if not os.path.exists(p)]
    if missing:
        raise LaunchError(
            f"{len(missing)} library file(s) of {vid} are missing, e.g.\n{missing[0]}\n\n"
            "Start this version once from the Minecraft Launcher so it downloads them.")
    natives_dir = os.path.join(game_dir, "natives", vid)
    os.makedirs(natives_dir, exist_ok=True)
    for nj in natives:   # old versions: native libraries ship inside jars
        try:
            with zipfile.ZipFile(nj) as z:
                for m in z.namelist():
                    if not m.startswith("META-INF") and not m.endswith("/"):
                        target = os.path.join(natives_dir, os.path.basename(m))
                        if not os.path.exists(target):
                            with open(target, "wb") as f:
                                f.write(z.read(m))
        except (OSError, zipfile.BadZipFile):
            pass
    agent = _agent_jar()
    if not os.path.exists(agent):
        raise LaunchError("mcsplit-agent.jar is missing (run tools/build_agent.py).")

    assets = v.get("assetIndex", {}).get("id") or v.get("assets", "legacy")
    sep = os.pathsep
    subst = {
        "auth_player_name": name, "version_name": vid, "game_directory": game_dir,
        "assets_root": os.path.join(MC_DIR, "assets"), "game_assets": os.path.join(MC_DIR, "assets"),
        "assets_index_name": assets, "auth_uuid": offline_uuid(name).replace("-", ""),
        "auth_access_token": "0", "auth_session": "0", "clientid": "0", "auth_xuid": "0",
        "user_type": "legacy", "version_type": v.get("type", "release"), "user_properties": "{}",
        "natives_directory": natives_dir, "launcher_name": LAUNCHER_NAME,
        "launcher_version": LAUNCHER_VERSION, "classpath": sep.join(cp + [jar]),
        "library_directory": os.path.join(MC_DIR, "libraries"), "classpath_separator": sep,
        "resolution_width": str(width or 854), "resolution_height": str(height or 480),
    }

    def expand(s):
        for k, val in subst.items():
            s = s.replace("${" + k + "}", val)
        return s

    def collect(items):
        out = []
        for a in items:
            if isinstance(a, str):
                out.append(expand(a))
            elif _rules_ok(a.get("rules"), features):
                val = a.get("value")
                out += [expand(x) for x in (val if isinstance(val, list) else [val])]
        return out

    args = v.get("arguments") or {}
    # Our own memory settings instead of "default-user-jvm" (26.x asks for
    # 2-4 GB *each* and pre-touches it, too much for several copies).
    jvm = [f"-Xms{min(512, memory_mb)}M", f"-Xmx{memory_mb}M"]
    if args.get("jvm"):
        jvm += collect(args["jvm"])
    else:   # versions before 1.13
        jvm += [f"-Djava.library.path={natives_dir}", "-cp", subst["classpath"]]
    jvm.insert(0, f"-javaagent:{agent}={agent_args}")
    if args.get("game"):
        game = collect(args["game"])
    else:
        game = [expand(a) for a in v.get("minecraftArguments", "").split()]
    # Older versions don't have the custom resolution feature in their JSON.
    if width and height and "--width" not in game:
        game += ["--width", str(width), "--height", str(height)]
    java_exe = find_java(v, java)
    return [java_exe] + jvm + [v["mainClass"]] + game


def launch(cmd, game_dir):
    """Start the game. The (long) arguments go in an @argfile, which also
    avoids Windows' command-line length limit."""
    argfile = os.path.join(game_dir, "mcsplit-launch.args")
    with open(argfile, "w", encoding="utf-8") as f:
        for a in cmd[1:]:
            f.write('"' + a.replace("\\", "\\\\").replace('"', '\\"') + '"\n')
    log = open(os.path.join(game_dir, "mcsplit-output.log"), "w", encoding="utf-8", errors="replace")
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen([cmd[0], "@" + argfile], cwd=game_dir, stdout=log,
                            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            creationflags=flags)

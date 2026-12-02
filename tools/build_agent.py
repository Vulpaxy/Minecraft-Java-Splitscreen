"""Compile the Java agent into mcsplit/data/mcsplit-agent.jar.

Uses a JDK's javac: $JAVA_HOME, then javac on PATH, then the Java that the
Minecraft Launcher downloads (it is a full JDK). Targets Java 21 so the jar
also loads in older Minecraft versions' Java."""

import glob
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "agent", "src")
OUT = os.path.join(ROOT, "mcsplit", "data", "mcsplit-agent.jar")

MANIFEST = (
    "Manifest-Version: 1.0\r\n"
    "Premain-Class: mcsplit.agent.Agent\r\n"
    "Agent-Class: mcsplit.agent.Agent\r\n"
    "Created-By: MC Splitscreen\r\n\r\n"
)


def find_javac():
    exe = "javac.exe" if sys.platform == "win32" else "javac"
    cands = []
    if os.environ.get("JAVA_HOME"):
        cands.append(os.path.join(os.environ["JAVA_HOME"], "bin", exe))
    if shutil.which("javac"):
        cands.append(shutil.which("javac"))
    for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")):
        cands += sorted(glob.glob(os.path.join(base, "Minecraft Launcher", "runtime", "*",
                                               "windows-x64", "*", "bin", exe)), reverse=True)
    cands += sorted(glob.glob(os.path.join(os.environ.get("APPDATA", ""), ".minecraft", "runtime",
                                           "*", "*", "*", "bin", exe)), reverse=True)
    for c in cands:
        if c and os.path.exists(c):
            return c
    sys.exit("No javac found. Set JAVA_HOME to a JDK (21 or newer).")


def main():
    javac = find_javac()
    sources = glob.glob(os.path.join(SRC, "**", "*.java"), recursive=True)
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([javac, "--release", "21", "-encoding", "UTF-8", "-d", tmp] + sources,
                       check=True)
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("META-INF/MANIFEST.MF", MANIFEST)
            for path in glob.glob(os.path.join(tmp, "**", "*.class"), recursive=True):
                z.write(path, os.path.relpath(path, tmp).replace(os.sep, "/"))
    print("built", os.path.relpath(OUT, ROOT), "with", javac)


if __name__ == "__main__":
    main()

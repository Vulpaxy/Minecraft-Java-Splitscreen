# MC Splitscreen

Splitscreen for **Minecraft Java Edition** on one PC: up to 4 players, each with their own controller, each in their own part of the screen. No mod loader and no mods folder. It's a separate app from [Minecraft Java Gamepad Controls UNMODDED](https://github.com/Vulpaxy/Minecraft-Java-Gamepad-Controls-UNMODDED) (MC Controller Mapper), and uses the same controller profiles: the first time it runs, it copies the mapper's profiles if it finds any.

## Screenshots

![Two players, top and bottom](assets/screenshots/top-bottom.jpg)

![Two players, side by side](assets/screenshots/side-by-side.jpg)

## How it works

- **It starts Minecraft itself.** It reads the versions the official Minecraft Launcher has already downloaded (`%APPDATA%\.minecraft`) and starts one copy per player. Each copy gets an offline player name and its own game folder (`%APPDATA%\MCSplitscreen\players\P1..P4`: options, worlds, logs). The first time, each player's options are copied from your normal `options.txt`.
- **It splits the screen.** Each game window is made borderless and placed in its player's part of the screen: top/bottom or side by side for 2 players, one on top and two below for 3, a 2×2 grid for 4.
- **Each controller drives its own copy.** Windows only sends keyboard and mouse input to the window in front, so this can't work like MC Controller Mapper does. Instead, each copy runs a small **Java agent** (`-javaagent`, added to the launch command automatically). The agent takes that player's input from the app over a local connection and passes it to the game's own input handlers, just like real keys and mouse would. It also keeps every copy acting as the active window, so the game doesn't pause and the camera keeps turning. The agent changes no game files and doesn't modify any game code. It needs Minecraft 26.1 or newer, whose code is no longer obfuscated.
- **Coloured cursors.** In menus, each player's cursor is drawn over their part of the screen in their colour.
- **Press A to join.** Press Play and player 1's game opens full size, while the other copies load hidden in the background. As soon as player 1 is in a world, it's opened to LAN automatically. The other players press **A** (or Start) on their controller to join, and the screen splits. If player 1 leaves the world, it goes back to one screen.
- **Skins.** Offline players would all get a default skin, so each player row has a **Skin** button: pick a skin PNG (64×64, or the old 64×32, which is converted) and choose the classic or slim arms. Every game copy shows that player in their skin. With no skin picked, the game's default is used. Skins are kept in `%APPDATA%\MCSplitscreen\skins`.
- **One taskbar button.** The game windows share the app's taskbar button: click it to bring them all to the front, click it again while playing to hide them.

## Limits

- **LAN only.** Players use offline names, so this doesn't work on online servers or Realms.
- **Install versions first.** A version must have been played once in the Minecraft Launcher, because nothing is downloaded.
- **Memory.** Every copy is a full game. Pick the memory per player in the app (2 GB each is fine for 2 players on 12 GB of RAM).
- **Quit MC Controller Mapper before playing.** If it's running too, the player whose window is in front gets every button twice.

## Download

Get `MC.Splitscreen.exe` from the [Releases page](../../releases/latest). Windows 10/11, nothing to install. SmartScreen may warn about an unknown app (the .exe isn't code-signed): *More info → Run anyway*.

## Run / build from source

```powershell
pip install -r requirements.txt
python tools\build_agent.py
python "MC Splitscreen.pyw"
```

`--play` starts the games straight away. `.\build.bat` makes `dist\MC Splitscreen.exe`.

The agent is compiled with any JDK 21+, or with the full JDK the Minecraft Launcher installs under `Program Files (x86)\Minecraft Launcher\runtime`.

## Testing

Set `MCSPLIT_HOME` (settings folder), `MCSPLIT_FAKE_PADS=pad1.json;pad2.json` (file-driven fake controllers) and `MCSPLIT_STATE_FILE` (the app writes each player's state there). Then drive the games with `tools\pad.py`, for example `python tools\pad.py <dir> 2 cursor 960 248` followed by `python tools\pad.py <dir> 2 tap pad:a`.

## Playing alone with a controller?

For one player, use the original app this one grew out of: **[Minecraft Java Gamepad Controls UNMODDED](https://github.com/Vulpaxy/Minecraft-Java-Gamepad-Controls-UNMODDED)** (MC Controller Mapper). It adds controller support to Minecraft Java with no mods.

## License and disclaimer

MIT License, see [LICENSE](LICENSE).

This is a fan-made tool. It is not an official Minecraft product and is not approved by or associated with Mojang or Microsoft. "Minecraft" is a trademark of Mojang Synergies AB. It contains no game code or assets: it starts the copy of Minecraft you already own, from the files the official launcher downloaded.

Made by [Vulpaxy](https://github.com/Vulpaxy).

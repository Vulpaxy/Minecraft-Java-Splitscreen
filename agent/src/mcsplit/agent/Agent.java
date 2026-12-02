package mcsplit.agent;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.lang.instrument.Instrumentation;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.HashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.WeakHashMap;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Supplier;

/**
 * MC Splitscreen agent. MC Splitscreen adds it to each copy of Minecraft it
 * starts (-javaagent:mcsplit-agent.jar=port=N,player=P,token=T).
 *
 * Windows only sends input to the window in front, so with several copies of
 * the game on screen only one of them could be played. This agent gets its
 * player's controller input from the app over a local connection and hands it
 * to the game's own input handlers (KeyboardHandler.keyPress,
 * MouseHandler.onButton / onMove / onScroll) on the game thread, exactly as
 * the game's SDL event pump does for real input. It also:
 *   - keeps the game treating its window as active, so a copy that isn't the
 *     focused window still turns the camera and doesn't pause;
 *   - lets players 2-4 (offline names) join player 1's world: once player 1
 *     opens the world to LAN, the server stops asking for Mojang sign-in;
 *   - reports back whether a menu is open and where the menu cursor is;
 *   - shows the skins picked in the app (offline players have no skins from
 *     Mojang's servers): each picked PNG becomes a texture, and that
 *     player's skin, in every copy, points at it.
 *
 * It changes no game files and transforms no classes: everything is done
 * with reflection on Minecraft's own (unobfuscated, 26.x and later) names.
 */
public final class Agent {
    private static String host = "127.0.0.1";
    private static int port;
    private static int player;
    private static String token = "";
    private static boolean keepActive = true;
    private static boolean lanOffline = true;
    private static boolean autoHost;          // player 1: open the world to LAN by itself
    private static volatile int lanPort;      // our world's LAN port, 0 if not open

    // game objects / members, found once the game is up
    private static Object mc;
    private static Object window;
    private static Object mouse;
    private static Object keyboard;
    private static Object gui;
    private static Method mExecute, mGetWindow, mHandle, mKeyPress, mOnButton, mOnMove, mOnScroll;
    private static Method mGuiScreen, mScreenW, mScreenH, mGetServer;
    private static Constructor<?> cKeyEvent, cButtonInfo;
    private static Field fFocused, fXpos, fYpos, fGrabbed, fPlayer;

    private static volatile OutputStream out;
    private static final Set<Integer> heldMods = new HashSet<>();   // modifier scancodes held
    private static volatile boolean lanDone;

    /** Picked skins: lower-case player name -> skin. */
    private static final Map<String, Skin> skins = new ConcurrentHashMap<>();
    /** PlayerInfo -> its original skin lookup, for players we gave a skin. */
    private static final Map<Object, Object> originalLookups = new WeakHashMap<>();
    private static int skinCounter;
    private static int stateTicks;

    private static final class Skin {
        final String path;
        final boolean slim;
        Object playerSkin;      // built on the game thread
        Supplier<Object> lookup;
        boolean failed;

        Skin(String path, boolean slim) {
            this.path = path;
            this.slim = slim;
        }
    }

    public static void premain(String args, Instrumentation inst) { start(args); }

    public static void agentmain(String args, Instrumentation inst) { start(args); }

    private static void start(String args) {
        if (args != null) {
            for (String kv : args.split(",")) {
                String[] p = kv.split("=", 2);
                if (p.length != 2) continue;
                switch (p[0].trim()) {
                    case "host" -> host = p[1].trim();
                    case "port" -> port = Integer.parseInt(p[1].trim());
                    case "player" -> player = Integer.parseInt(p[1].trim());
                    case "token" -> token = p[1].trim();
                    case "active" -> keepActive = !p[1].trim().equals("0");
                    case "lan" -> lanOffline = !p[1].trim().equals("0");
                    case "autohost" -> autoHost = p[1].trim().equals("1");
                    default -> { }
                }
            }
        }
        Thread t = new Thread(Agent::main, "MC Splitscreen agent");
        t.setDaemon(true);
        t.start();
    }

    private static void log(String s) {
        System.out.println("[MC Splitscreen] " + s);
    }

    // ------------------------------------------------------------ startup

    private static void main() {
        try {
            waitForGame();
            log("hooked into the game (player " + player + ")");
        } catch (Throwable e) {
            log("could not hook into the game: " + e);
            e.printStackTrace();
            return;
        }
        Thread s = new Thread(Agent::stateLoop, "MC Splitscreen state");
        s.setDaemon(true);
        s.start();
        while (true) {   // (re)connect to the app for as long as the game runs
            try (Socket sock = new Socket()) {
                sock.connect(new InetSocketAddress(host, port), 2000);
                sock.setTcpNoDelay(true);
                out = sock.getOutputStream();
                send("HELLO " + player + " " + token + " " + ProcessHandle.current().pid());
                BufferedReader in = new BufferedReader(
                        new InputStreamReader(sock.getInputStream(), StandardCharsets.UTF_8));
                String line;
                while ((line = in.readLine()) != null) {
                    handle(line);
                }
            } catch (Exception e) {
                // app not running (yet) or gone: try again shortly
            } finally {
                out = null;
                releaseMods();
            }
            sleep(1000);
        }
    }

    /** Minecraft is created on the "Render thread" (renamed main thread).
     *  Wait for it without touching the Minecraft class before the game has
     *  initialised it itself, then look everything up. */
    private static void waitForGame() throws Exception {
        Thread render = null;
        while (render == null) {
            for (Thread t : Thread.getAllStackTraces().keySet()) {
                if ("Render thread".equals(t.getName())) render = t;
            }
            if (render == null) sleep(250);
        }
        ClassLoader cl = render.getContextClassLoader();
        if (cl == null) cl = ClassLoader.getSystemClassLoader();
        sleep(2000);
        Class<?> cMc = Class.forName("net.minecraft.client.Minecraft", true, cl);
        Method getInstance = cMc.getMethod("getInstance");
        mGetWindow = cMc.getMethod("getWindow");
        Field fMouse = cMc.getField("mouseHandler");
        Field fKeyboard = cMc.getField("keyboardHandler");
        Field fGui = cMc.getField("gui");
        while (true) {
            mc = getInstance.invoke(null);
            if (mc != null) {
                window = mGetWindow.invoke(mc);
                mouse = fMouse.get(mc);
                keyboard = fKeyboard.get(mc);
                gui = fGui.get(mc);
                if (window != null && mouse != null && keyboard != null && gui != null) break;
            }
            sleep(250);
        }
        mExecute = find(cMc, "execute", Runnable.class);
        mGetServer = cMc.getMethod("getSingleplayerServer");
        fPlayer = cMc.getField("player");

        Class<?> cWin = window.getClass();
        mHandle = cWin.getMethod("handle");
        mScreenW = cWin.getMethod("getScreenWidth");
        mScreenH = cWin.getMethod("getScreenHeight");
        fFocused = field(cWin, "focused");

        Class<?> cKeyEv = Class.forName("net.minecraft.client.input.KeyEvent", true, cl);
        Class<?> cBtn = Class.forName("net.minecraft.client.input.MouseButtonInfo", true, cl);
        cKeyEvent = cKeyEv.getConstructor(int.class, int.class, int.class);
        cButtonInfo = cBtn.getConstructor(int.class, int.class);

        Class<?> cKb = keyboard.getClass();
        mKeyPress = cKb.getMethod("keyPress", long.class, int.class, cKeyEv);
        Class<?> cMouse = mouse.getClass();
        mOnButton = cMouse.getMethod("onButton", long.class, cBtn, int.class);
        mOnMove = cMouse.getMethod("onMove", long.class, double.class, double.class, double.class, double.class);
        mOnScroll = cMouse.getMethod("onScroll", long.class, double.class, double.class);
        fXpos = field(cMouse, "xpos");
        fYpos = field(cMouse, "ypos");
        fGrabbed = field(cMouse, "mouseGrabbed");
        mGuiScreen = gui.getClass().getMethod("screen");
    }

    private static Method find(Class<?> c, String name, Class<?>... params) throws NoSuchMethodException {
        for (Class<?> k = c; k != null; k = k.getSuperclass()) {
            try {
                Method m = k.getDeclaredMethod(name, params);
                m.setAccessible(true);
                return m;
            } catch (NoSuchMethodException ignored) { }
        }
        return c.getMethod(name, params);
    }

    private static Field field(Class<?> c, String name) throws NoSuchFieldException {
        Field f = c.getDeclaredField(name);
        f.setAccessible(true);
        return f;
    }

    // ------------------------------------------------------------ input

    /** Run on the game thread, like the game's own input events. */
    private static void onGameThread(Runnable r) {
        try {
            mExecute.invoke(mc, (Runnable) () -> {
                try {
                    stayActive();
                    r.run();
                } catch (Throwable e) {
                    log("input error: " + e);
                }
            });
        } catch (Exception e) {
            log("could not queue input: " + e);
        }
    }

    private static void stayActive() throws Exception {
        if (keepActive) fFocused.setBoolean(window, true);
    }

    private static long handle() throws Exception {
        return (long) mHandle.invoke(window);
    }

    private static int mods() {
        int m = 0;
        synchronized (heldMods) {
            for (int sc : heldMods) {
                switch (sc) {
                    case 225 -> m |= 0x0001;   // SDL_KMOD_LSHIFT
                    case 229 -> m |= 0x0002;   // RSHIFT
                    case 224 -> m |= 0x0040;   // LCTRL
                    case 228 -> m |= 0x0080;   // RCTRL
                    case 226 -> m |= 0x0100;   // LALT
                    case 230 -> m |= 0x0200;   // RALT
                    default -> { }
                }
            }
        }
        return m;
    }

    private static void releaseMods() {
        Integer[] held;
        synchronized (heldMods) {
            held = heldMods.toArray(new Integer[0]);
        }
        for (int sc : held) {
            key(sc, sc | (1 << 30), 0);
        }
    }

    /** action: 1 press, 0 release, -1 repeat (as the game's SDL handler). */
    private static void key(int scancode, int keycode, int action) {
        if (scancode >= 224 && scancode <= 231) {
            synchronized (heldMods) {
                if (action == 0) heldMods.remove(scancode); else heldMods.add(scancode);
            }
        }
        int m = mods();
        onGameThread(() -> {
            try {
                Object ev = cKeyEvent.newInstance(scancode, keycode, m);
                mKeyPress.invoke(keyboard, handle(), action, ev);
            } catch (Exception e) {
                throw new RuntimeException(e);
            }
        });
    }

    private static void button(int button, int action) {
        int m = mods();
        onGameThread(() -> {
            try {
                Object info = cButtonInfo.newInstance(button, m);
                mOnButton.invoke(mouse, handle(), info, action);
            } catch (Exception e) {
                throw new RuntimeException(e);
            }
        });
    }

    /** Relative motion: turns the camera while playing, moves the menu
     *  cursor (kept inside the window) while a menu is open. */
    private static void move(double dx, double dy) {
        onGameThread(() -> {
            try {
                double x = fXpos.getDouble(mouse), y = fYpos.getDouble(mouse);
                if (!fGrabbed.getBoolean(mouse)) {
                    int w = (int) mScreenW.invoke(window), h = (int) mScreenH.invoke(window);
                    x = Math.max(0, Math.min(w - 1, x + dx));
                    y = Math.max(0, Math.min(h - 1, y + dy));
                }
                mOnMove.invoke(mouse, handle(), x, y, dx, dy);
            } catch (Exception e) {
                throw new RuntimeException(e);
            }
        });
    }

    private static void scroll(double amount) {
        onGameThread(() -> {
            try {
                mOnScroll.invoke(mouse, handle(), 0.0, amount);
            } catch (Exception e) {
                throw new RuntimeException(e);
            }
        });
    }

    /** Protocol from the app, one command per line:
     *    K scancode keycode action   key (1 press, 0 release, -1 repeat)
     *    B button action             mouse button (SDL numbering: 1 L, 2 M, 3 R)
     *    M dx dy                     relative mouse motion
     *    W amount                    wheel (+ = up)
     *    C x y                       put the menu cursor at window coordinates
     *    J host port                 join that server (player 1's LAN world)
     *    SKIN model name path        model = slim | wide | default (no path:
     *                                back to the game's default skin) */
    private static void handle(String line) {
        String[] p = line.trim().split(" ");
        if (p.length == 0) return;
        try {
            switch (p[0]) {
                case "K" -> key(Integer.parseInt(p[1]), Integer.parseInt(p[2]), Integer.parseInt(p[3]));
                case "B" -> button(Integer.parseInt(p[1]), Integer.parseInt(p[2]));
                case "M" -> move(Double.parseDouble(p[1]), Double.parseDouble(p[2]));
                case "W" -> scroll(Double.parseDouble(p[1]));
                case "C" -> {
                    double cx = Double.parseDouble(p[1]), cy = Double.parseDouble(p[2]);
                    onGameThread(() -> {
                        try {
                            if (!fGrabbed.getBoolean(mouse)) {
                                double x = fXpos.getDouble(mouse), y = fYpos.getDouble(mouse);
                                mOnMove.invoke(mouse, handle(), cx, cy, cx - x, cy - y);
                            }
                        } catch (Exception e) {
                            throw new RuntimeException(e);
                        }
                    });
                }
                case "SKIN" -> {
                    String[] q = line.trim().split(" ", 4);
                    String key = q[2].toLowerCase(Locale.ROOT);
                    if (q[1].equals("default") || q.length < 4) skins.remove(key);
                    else skins.put(key, new Skin(q[3], q[1].equals("slim")));
                }
                case "J" -> {
                    String h = p[1];
                    int port = Integer.parseInt(p[2]);
                    onGameThread(() -> join(h, port));
                }
                default -> { }
            }
        } catch (RuntimeException e) {
            log("bad command '" + line + "': " + e);
        }
    }

    // ------------------------------------------------------------ state

    /** Every 50 ms, on the game thread: keep the window active, let LAN
     *  guests in without Mojang sign-in, and report state to the app:
     *    S grabbed screenOpen inWorld cursorX cursorY windowW windowH screenClass */
    private static void stateLoop() {
        while (true) {
            sleep(50);
            onGameThread(() -> {
                try {
                    if (autoHost) publishToLan();
                    if (++stateTicks % 5 == 0) applySkins();
                    if (lanOffline) openLanToOfflinePlayers();
                    if (out == null) return;
                    boolean grabbed = fGrabbed.getBoolean(mouse);
                    Object scr = mGuiScreen.invoke(gui);
                    boolean screen = scr != null;
                    boolean inWorld = fPlayer.get(mc) != null;
                    send(String.format(Locale.ROOT, "S %d %d %d %.1f %.1f %d %d %s %d",
                            grabbed ? 1 : 0, screen ? 1 : 0, inWorld ? 1 : 0,
                            fXpos.getDouble(mouse), fYpos.getDouble(mouse),
                            (int) mScreenW.invoke(window), (int) mScreenH.invoke(window),
                            screen ? scr.getClass().getSimpleName() : "-", lanPort));
                } catch (Exception e) {
                    throw new RuntimeException(e);
                }
            });
        }
    }

    /** Player 1: once they're in their own world, open it to LAN (like
     *  Esc -> Open to LAN), on a free port, so the others can join. */
    private static void publishToLan() throws Exception {
        Object server = mGetServer.invoke(mc);
        if (server == null || fPlayer.get(mc) == null) return;
        Class<?> c = server.getClass();
        if ((boolean) c.getMethod("isPublished").invoke(server)) return;
        Class<?> scope = Class.forName("net.minecraft.server.MinecraftServer$MultiplayerScope",
                true, c.getClassLoader());
        Object lan = scope.getMethod("valueOf", String.class).invoke(null, "LAN");
        int port;
        try (java.net.ServerSocket s = new java.net.ServerSocket(0)) {
            port = s.getLocalPort();
        }
        boolean ok = (boolean) c.getMethod("publishServer", scope, int.class).invoke(server, lan, port);
        log(ok ? "opened the world to LAN on port " + port : "could not open the world to LAN");
    }

    /** Players 2-4: join player 1's world (unless already in a world or
     *  on the way there). */
    private static void join(String host, int port) {
        try {
            if (fPlayer.get(mc) != null) return;
            Object scr = mGuiScreen.invoke(gui);
            String name = scr == null ? "" : scr.getClass().getSimpleName();
            if (name.contains("Connect") || name.contains("Loading") || name.contains("Receiving")) return;
            ClassLoader cl = mc.getClass().getClassLoader();
            Class<?> cAddr = Class.forName("net.minecraft.client.multiplayer.resolver.ServerAddress", true, cl);
            Class<?> cData = Class.forName("net.minecraft.client.multiplayer.ServerData", true, cl);
            Class<?> cType = Class.forName("net.minecraft.client.multiplayer.ServerData$Type", true, cl);
            Class<?> cTransfer = Class.forName("net.minecraft.client.multiplayer.TransferState", true, cl);
            Class<?> cScreen = Class.forName("net.minecraft.client.gui.screens.Screen", true, cl);
            Class<?> cConnect = Class.forName("net.minecraft.client.gui.screens.ConnectScreen", true, cl);
            Object addr = cAddr.getConstructor(String.class, int.class).newInstance(host, port);
            Object type = cType.getMethod("valueOf", String.class).invoke(null, "LAN");
            Object data = cData.getConstructor(String.class, String.class, cType)
                    .newInstance("Splitscreen", host + ":" + port, type);
            cConnect.getMethod("startConnecting", cScreen, mc.getClass(), cAddr, cData, boolean.class, cTransfer)
                    .invoke(null, scr, mc, addr, data, false, null);
            log("joining " + host + ":" + port);
        } catch (Exception e) {
            log("could not join " + host + ":" + port + ": " + e);
        }
    }

    private static void openLanToOfflinePlayers() throws Exception {
        Object server = mGetServer.invoke(mc);
        if (server == null) {
            lanDone = false;
            lanPort = 0;
            return;
        }
        if (lanDone) return;
        Class<?> c = server.getClass();
        if (!(boolean) c.getMethod("isPublished").invoke(server)) return;
        if ((boolean) c.getMethod("usesAuthentication").invoke(server)) {
            c.getMethod("setUsesAuthentication", boolean.class).invoke(server, false);
        }
        lanDone = true;
        lanPort = (int) c.getMethod("getPort").invoke(server);
        log("world open to LAN on port " + lanPort + "; offline players can join");
    }

    /** Give every player in the world the skin picked for them (or put
     *  back the game's own skin if their pick was cleared). */
    private static void applySkins() {
        try {
            Object conn = mc.getClass().getMethod("getConnection").invoke(mc);
            if (conn == null) return;
            Method infoOf = conn.getClass().getMethod("getPlayerInfoIgnoreCase", String.class);
            Class<?> cInfo = Class.forName("net.minecraft.client.multiplayer.PlayerInfo", true,
                    mc.getClass().getClassLoader());
            Field fLookup = field(cInfo, "skinLookup");
            // players whose skin was cleared: restore the game's lookup
            synchronized (originalLookups) {
                for (Object info : originalLookups.keySet().toArray()) {
                    Method gp = cInfo.getMethod("getProfile");
                    Object profile = gp.invoke(info);
                    String name = (String) profile.getClass().getMethod("name").invoke(profile);
                    Skin s = skins.get(name.toLowerCase(Locale.ROOT));
                    if (s == null || s.failed) {
                        fLookup.set(info, originalLookups.remove(info));
                    }
                }
            }
            for (Map.Entry<String, Skin> e : skins.entrySet()) {
                Skin s = e.getValue();
                if (s.failed) continue;
                Object info = infoOf.invoke(conn, e.getKey());
                if (info == null) continue;
                if (s.playerSkin == null) buildSkin(s);
                if (s.playerSkin == null) continue;
                Object cur = fLookup.get(info);
                if (cur != s.lookup) {
                    synchronized (originalLookups) {
                        originalLookups.putIfAbsent(info, cur);
                    }
                    fLookup.set(info, s.lookup);
                }
            }
        } catch (Exception ex) {
            log("skin error: " + ex);
        }
    }

    /** PNG -> texture -> PlayerSkin. Runs on the game (render) thread. */
    private static void buildSkin(Skin s) {
        try {
            ClassLoader cl = mc.getClass().getClassLoader();
            Class<?> cImg = Class.forName("com.mojang.blaze3d.platform.NativeImage", true, cl);
            Class<?> cDyn = Class.forName("net.minecraft.client.renderer.texture.DynamicTexture", true, cl);
            Class<?> cAbs = Class.forName("net.minecraft.client.renderer.texture.AbstractTexture", true, cl);
            Class<?> cId = Class.forName("net.minecraft.resources.Identifier", true, cl);
            Class<?> cTexAsset = Class.forName("net.minecraft.core.ClientAsset$Texture", true, cl);
            Class<?> cDownloaded = Class.forName("net.minecraft.core.ClientAsset$DownloadedTexture", true, cl);
            Class<?> cModel = Class.forName("net.minecraft.world.entity.player.PlayerModelType", true, cl);
            Class<?> cSkin = Class.forName("net.minecraft.world.entity.player.PlayerSkin", true, cl);

            Object img;
            try (java.io.InputStream in = new java.io.FileInputStream(s.path)) {
                img = cImg.getMethod("read", java.io.InputStream.class).invoke(null, in);
            }
            Supplier<String> label = () -> "MC Splitscreen skin";
            Object tex = cDyn.getConstructor(Supplier.class, cImg).newInstance(label, img);
            Object id = cId.getMethod("fromNamespaceAndPath", String.class, String.class)
                    .invoke(null, "mcsplit", "skins/skin_" + (++skinCounter));
            Object tm = mc.getClass().getMethod("getTextureManager").invoke(mc);
            tm.getClass().getMethod("register", cId, cAbs).invoke(tm, id, tex);
            Object body = cDownloaded.getConstructor(cId, String.class).newInstance(id, "file:" + s.path);
            Object model = cModel.getMethod("valueOf", String.class).invoke(null, s.slim ? "SLIM" : "WIDE");
            Object skin = cSkin.getMethod("insecure", cTexAsset, cTexAsset, cTexAsset, cModel)
                    .invoke(null, body, null, null, model);
            s.playerSkin = skin;
            s.lookup = () -> skin;
            log("loaded skin " + s.path);
        } catch (Exception ex) {
            s.failed = true;
            log("could not load skin " + s.path + ": " + ex);
        }
    }

    private static void send(String s) {
        OutputStream o = out;
        if (o == null) return;
        try {
            synchronized (Agent.class) {
                o.write((s + "\n").getBytes(StandardCharsets.UTF_8));
                o.flush();
            }
        } catch (Exception e) {
            out = null;
        }
    }

    private static void sleep(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException ignored) { }
    }
}

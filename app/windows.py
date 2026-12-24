"""Small Windows notification-area control. All tray calls run on the main thread."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import webbrowser


def tray(url, bridge):
    u = c.WinDLL("user32", use_last_error=True)
    sh = c.WinDLL("shell32", use_last_error=True)
    k = c.WinDLL("kernel32", use_last_error=True)
    ptr = c.c_void_p
    text = w.LPCWSTR
    num = c.c_int
    uint = w.UINT
    ssize = c.c_ssize_t
    callback = c.WINFUNCTYPE(ssize, w.HWND, uint, w.WPARAM, w.LPARAM)

    class WindowClass(c.Structure):
        _fields_ = [("style",uint), ("proc",callback), ("cls",num), ("wnd",num),
                    ("instance",ptr), ("icon",ptr), ("cursor",ptr), ("brush",ptr),
                    ("menu",text), ("name",text)]

    class Icon(c.Structure):
        _fields_ = [("size",w.DWORD), ("hwnd",ptr), ("id",uint), ("flags",uint),
                    ("event",uint), ("icon",ptr), ("tip",c.c_wchar*128),
                    ("state",w.DWORD), ("mask",w.DWORD), ("info",c.c_wchar*256),
                    ("version",uint), ("title",c.c_wchar*64), ("infoFlags",w.DWORD),
                    ("guid",c.c_ubyte*16), ("balloon",ptr)]

    def api(func, returns, *args):
        func.restype, func.argtypes = returns, args
        return func

    module = api(k.GetModuleHandleW,ptr,text)(None)
    default = api(u.DefWindowProcW,ssize,ptr,uint,w.WPARAM,w.LPARAM)
    create = api(u.CreateWindowExW,ptr,uint,text,text,uint,num,num,num,num,ptr,ptr,ptr,ptr)
    notify = api(sh.Shell_NotifyIconW,w.BOOL,w.DWORD,c.POINTER(Icon))
    load = api(u.LoadImageW,ptr,ptr,text,uint,num,num,uint)
    make = api(u.CreatePopupMenu,ptr)
    add = api(u.AppendMenuW,w.BOOL,ptr,uint,c.c_size_t,text)
    track = api(u.TrackPopupMenu,uint,ptr,uint,num,num,num,ptr,ptr)
    foreground = api(u.SetForegroundWindow,w.BOOL,ptr)
    destroy = api(u.DestroyMenu,w.BOOL,ptr)
    refresh = api(u.RegisterWindowMessageW,uint,text)("TaskbarCreated")
    note = Icon()
    event = 0x8001

    def menu(hwnd):
        popup = make()
        try:
            add(popup, 0, 1, "Open Reelink")
            cfg = bridge.snapshot()["config"]
            add(popup, 0 if cfg["client_id"] else 1, 2,
                "Stop sharing" if cfg["enabled"] else "Start sharing")
            add(popup, 0x800, 0, None)
            add(popup, 0, 3, "Quit Reelink")
            pos = w.POINT()
            u.GetCursorPos(c.byref(pos))
            foreground(hwnd)
            selection = track(popup, 0x100 | 2, pos.x, pos.y, 0, hwnd, None)
            if selection == 1:
                webbrowser.open(url)
            if selection == 2:
                bridge.configure(dict(cfg, enabled=not cfg["enabled"]))
            if selection == 3:
                bridge.shutdown.set()
        finally:
            destroy(popup)

    @callback
    def proc(hwnd, msg, wp, lp):
        if msg == event:
            if lp == 0x202:
                webbrowser.open(url)
            if lp == 0x205:
                menu(hwnd)
            return 0
        if msg == refresh and note.hwnd:
            notify(0, c.byref(note))
            return 0
        if msg in (0x10, 0x16) and (msg == 0x10 or wp):
            bridge.shutdown.set()
            return 0
        return default(hwnd, msg, wp, lp)

    wc = WindowClass(proc=proc, instance=module, name="ReelinkTrayWindow")
    if not api(u.RegisterClassW,w.WORD,c.POINTER(WindowClass))(c.byref(wc)):
        raise c.WinError(c.get_last_error())
    hwnd = create(0, wc.name, "Reelink", 0, 0,0,0,0, None,None,module,None)
    if not hwnd:
        raise c.WinError(c.get_last_error())
    note.size, note.hwnd, note.id, note.flags, note.event = c.sizeof(note), hwnd, 1, 7, event
    note.icon = load(None, str(Path(__file__).with_name("reel.ico")), 1, 32,32,0x10)
    note.tip = "Reelink  •  PotPlayer for Discord"
    peek = api(u.PeekMessageW,w.BOOL,c.POINTER(w.MSG),ptr,uint,uint,uint)
    dispatch = api(u.DispatchMessageW,ssize,c.POINTER(w.MSG))
    msg = w.MSG()
    try:
        if not note.icon or not notify(0, c.byref(note)):
            raise RuntimeError("Could not add the tray icon.")
        while not bridge.shutdown.wait(.09):
            while peek(c.byref(msg),None,0,0,1):
                u.TranslateMessage(c.byref(msg))
                dispatch(c.byref(msg))
    finally:
        notify(2, c.byref(note))
        api(u.DestroyWindow,w.BOOL,ptr)(hwnd)
        api(u.DestroyIcon,w.BOOL,ptr)(note.icon)
        api(u.UnregisterClassW,w.BOOL,text,ptr)(wc.name,module)

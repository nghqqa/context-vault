#!/usr/bin/env python3
"""Context Vault — Windows 瑞士风格自绘托盘浮窗与高 DPI 品牌视觉模块.

纯 Python 3.9+ 标准库 (ctypes/winreg) + Pillow, 零额外 GUI 框架依赖:
1. PerMonitorV2 高 DPI 感知 + Win11 深色系统菜单适配
2. Swiss International Style 品牌图标 ('几何金库门' Vault Core) 生成与多尺寸 .ico 导出
3. 双主题 (Light/Dark, 与 tools/ui/console.css 同源) 托盘悬浮控制卡绘制
4. 64 位安全 Win32 分层窗口 (UpdateLayeredWindow) 悬停/点击/键盘/失焦闭环
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import io
import struct
import time
import winreg
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ---------------- Win32 常量与 64 位安全绑定 ----------------

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

WM_DESTROY = 0x0002
WM_ACTIVATE = 0x0006
WM_CLOSE = 0x0010
WM_SETCURSOR = 0x0020
WM_KEYDOWN = 0x0100
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_MOUSELEAVE = 0x02A3
WM_APP_REFRESH = 0x8001

WA_INACTIVE = 0
HTCLIENT = 1
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_END = 0x23
VK_HOME = 0x24
VK_UP = 0x26
VK_DOWN = 0x28

MB_YESNO = 0x00000004
MB_ICONWARNING = 0x00000030
MB_TOPMOST = 0x00040000
IDYES = 6

CS_HREDRAW = 0x0002
CS_VREDRAW = 0x0001
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000

TME_LEAVE = 0x00000002
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
BI_RGB = 0
DIB_RGB_COLORS = 0
MONITOR_DEFAULTTONEAREST = 2
MDT_EFFECTIVE_DPI = 0
IDC_ARROW = 32512
IDC_HAND = 32649
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = wt.HWND(-1)
SWP_NOACTIVATE = 0x0010


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HANDLE),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HANDLE),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HANDLE),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("rcMonitor", wt.RECT),
        ("rcWork", wt.RECT),
        ("dwFlags", wt.DWORD),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", wt.LONG),
        ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", wt.DWORD * 3),
    ]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("hwndTrack", wt.HWND),
        ("dwHoverTime", wt.DWORD),
    ]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wt.LONG), ("cy", wt.LONG)]


_WIN32_READY = False
_USER32 = None
_GDI32 = None
_KERNEL32 = None
_SHCORE = None


def _init_win32():
    global _WIN32_READY, _USER32, _GDI32, _KERNEL32, _SHCORE
    if _WIN32_READY:
        return
    u = ctypes.WinDLL("user32", use_last_error=True)
    g = ctypes.WinDLL("gdi32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        sc = ctypes.WinDLL("shcore", use_last_error=True)
    except OSError:
        sc = None

    k.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    k.GetModuleHandleW.restype = wt.HINSTANCE
    k.GetCurrentThreadId.argtypes = []
    k.GetCurrentThreadId.restype = wt.DWORD

    u.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    u.RegisterClassExW.restype = wt.ATOM
    u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    u.GetWindowThreadProcessId.restype = wt.DWORD
    u.CreateWindowExW.argtypes = [
        wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
    ]
    u.CreateWindowExW.restype = wt.HWND
    u.DestroyWindow.argtypes = [wt.HWND]
    u.DestroyWindow.restype = wt.BOOL
    u.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    u.ShowWindow.restype = wt.BOOL
    u.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
    u.SetWindowPos.restype = wt.BOOL
    u.SetForegroundWindow.argtypes = [wt.HWND]
    u.SetForegroundWindow.restype = wt.BOOL
    u.SetFocus.argtypes = [wt.HWND]
    u.SetFocus.restype = wt.HWND
    u.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    u.DefWindowProcW.restype = LRESULT
    u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    u.PostMessageW.restype = wt.BOOL
    u.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
    u.GetCursorPos.restype = wt.BOOL
    u.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
    u.MonitorFromPoint.restype = wt.HANDLE
    u.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.POINTER(MONITORINFO)]
    u.GetMonitorInfoW.restype = wt.BOOL
    u.LoadCursorW.argtypes = [wt.HINSTANCE, wt.LPCWSTR]
    u.LoadCursorW.restype = wt.HANDLE
    u.SetCursor.argtypes = [wt.HANDLE]
    u.SetCursor.restype = wt.HANDLE
    u.TrackMouseEvent.argtypes = [ctypes.POINTER(TRACKMOUSEEVENT)]
    u.TrackMouseEvent.restype = wt.BOOL
    u.GetDC.argtypes = [wt.HWND]
    u.GetDC.restype = wt.HDC
    u.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
    u.ReleaseDC.restype = ctypes.c_int
    u.UpdateLayeredWindow.argtypes = [
        wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT), ctypes.POINTER(SIZE),
        wt.HDC, ctypes.POINTER(wt.POINT), wt.COLORREF,
        ctypes.POINTER(BLENDFUNCTION), wt.DWORD,
    ]
    u.UpdateLayeredWindow.restype = wt.BOOL
    u.GetKeyState.argtypes = [ctypes.c_int]
    u.GetKeyState.restype = wt.SHORT
    u.MessageBoxW.argtypes = [wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.UINT]
    u.MessageBoxW.restype = ctypes.c_int

    g.CreateCompatibleDC.argtypes = [wt.HDC]
    g.CreateCompatibleDC.restype = wt.HDC
    g.DeleteDC.argtypes = [wt.HDC]
    g.DeleteDC.restype = wt.BOOL
    g.CreateDIBSection.argtypes = [
        wt.HDC, ctypes.POINTER(BITMAPINFO), wt.UINT,
        ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD,
    ]
    g.CreateDIBSection.restype = wt.HBITMAP
    g.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
    g.SelectObject.restype = wt.HGDIOBJ
    g.DeleteObject.argtypes = [wt.HGDIOBJ]
    g.DeleteObject.restype = wt.BOOL

    if sc is not None and hasattr(sc, "GetDpiForMonitor"):
        sc.GetDpiForMonitor.argtypes = [
            wt.HANDLE, ctypes.c_int, ctypes.POINTER(wt.UINT), ctypes.POINTER(wt.UINT)
        ]
        sc.GetDpiForMonitor.restype = ctypes.c_long

    _USER32, _GDI32, _KERNEL32, _SHCORE = u, g, k, sc
    _WIN32_READY = True


def _make_int_resource(ident: int) -> wt.LPCWSTR:
    return ctypes.cast(ctypes.c_void_p(ident), wt.LPCWSTR)


# ---------------- DPI 与系统主题 ----------------

def confirm_box(title: str, text: str) -> bool:
    """弹出原生 Win32 确认框 (Yes/No)."""
    _init_win32()
    res = _USER32.MessageBoxW(None, text, title, MB_YESNO | MB_ICONWARNING | MB_TOPMOST)
    return res == IDYES


def enable_dpi_awareness() -> None:
    """开启 Per-Monitor V2 高 DPI 感知, 消除高分屏锯齿与模糊."""
    try:
        u = ctypes.windll.user32
        if hasattr(u, "SetProcessDpiAwarenessContext"):
            u.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            u.SetProcessDpiAwarenessContext.restype = wt.BOOL
            # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (HANDLE)-4
            if u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                return
    except Exception:
        pass
    try:
        shcore = ctypes.windll.shcore
        if hasattr(shcore, "SetProcessDpiAwareness"):
            if shcore.SetProcessDpiAwareness(2) == 0:
                return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def enable_win32_dark_menus() -> None:
    """允许系统原生右键菜单与弹出对话框跟随 Windows 11 深色模式."""
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetProcAddress.argtypes = [wt.HMODULE, ctypes.c_void_p]
        k.GetProcAddress.restype = ctypes.c_void_p
        ux = ctypes.WinDLL("uxtheme")
        addr_mode = k.GetProcAddress(ux._handle, ctypes.c_void_p(135))
        if addr_mode:
            fn_mode = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_int)(addr_mode)
            fn_mode(1)  # AllowDark
        addr_flush = k.GetProcAddress(ux._handle, ctypes.c_void_p(136))
        if addr_flush:
            fn_flush = ctypes.WINFUNCTYPE(None)(addr_flush)
            fn_flush()
    except Exception:
        pass


def is_system_dark_mode() -> bool:
    """读取 Windows 个人化主题设置 (优先匹配任务栏 SystemUsesLightTheme)."""
    path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            for name in ("SystemUsesLightTheme", "AppsUseLightTheme"):
                try:
                    val, _ = winreg.QueryValueEx(k, name)
                    return int(val) == 0
                except OSError:
                    continue
    except OSError:
        pass
    return False


# ---------------- 品牌图标生成 (Swiss '几何金库门' Vault Core) ----------------
# 统一坐标基准 (对应 viewBox='0 0 24 24', 内嵌 21x21 底徽 [1.5 .. 22.5]):
# - 底徽圆角 rx=3.0/21.0 (~14.3% Swiss Crisp)
# - C 框与红色锁芯三向内边距严格等距 (2.3/21.0)

def _draw_brand_badge(
    draw: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    size: int,
    radius: int,
    *,
    rim: bool = True,
) -> None:
    bg = (22, 24, 28, 255)
    rim_col = (66, 72, 82, 255)
    white = (255, 255, 255, 255)
    acc = (225, 37, 27, 255)
    draw.rounded_rectangle(
        [x0, y0, x0 + size - 1, y0 + size - 1],
        radius=radius,
        fill=bg,
        outline=rim_col if rim else None,
        width=max(1, round(size * 0.038)) if rim else 0,
    )
    # 坐标映射: SVG [1.5..22.5] -> badge [0..21]
    u = lambda v: round(v * size / 21.0)  # noqa: E731
    cx0, cy0 = x0 + u(3.5), y0 + u(3.3)
    cx1, cy1 = x0 + u(17.5), y0 + u(17.7)
    r_outer = max(2, u(2.0))
    r_tip = max(1, u(1.0))
    r_inner = max(1, u(0.8))

    # 白色 C 形几何金库门框 (左侧圆角 2.0, 右侧臂端圆角 1.0, 内角圆角 0.8)
    draw.rounded_rectangle([cx0, cy0, cx1, cy1], radius=r_outer, fill=white)
    draw.rectangle([x0 + u(12.0), cy0, cx1 - r_tip, cy1], fill=white)
    draw.rounded_rectangle([x0 + u(13.5), cy0, cx1, y0 + u(6.4)], radius=r_tip, fill=white)
    draw.rounded_rectangle([x0 + u(13.5), y0 + u(14.6), cx1, cy1], radius=r_tip, fill=white)
    # 右侧中空切口 (上/下/左均留出 2.3/21 等距通道)
    ix0, iy0, iy1 = x0 + u(7.0), y0 + u(6.4), y0 + u(14.6)
    draw.rounded_rectangle([ix0, iy0, x0 + u(18.6), iy1], radius=r_inner, fill=bg)
    draw.rectangle([x0 + u(10.0), iy0, x0 + u(18.6), iy1], fill=bg)

    # 信号红实体锁芯 (上/下/左通道 = 2.3/21)
    bx0, by0, bx1, by1 = x0 + u(9.3), y0 + u(8.7), cx1, y0 + u(12.3)
    draw.rounded_rectangle([bx0, by0, bx1, by1], radius=max(1, u(0.7)), fill=acc)


def make_brand_icon(size: int = 64, *, rim: bool = True) -> Image.Image:
    """4x 超采样生成高清晰瑞士极简'几何金库门'品牌图标 (RGBA)."""
    ss = 4
    hi = size * ss
    img = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = round(hi * (1.5 / 24.0))
    box = hi - pad * 2
    radius = max(ss, round(box * (3.0 / 21.0)))
    _draw_brand_badge(draw, pad, pad, box, radius, rim=rim)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def _encode_ico_dib(img: Image.Image) -> bytes:
    """将 PIL RGBA 图像编码为 Windows 标准 32 位 BGRA 自底向上 DIB + 1bpp AND 掩码."""
    im = img.convert("RGBA")
    w, h = im.size
    flip = Image.Transpose.FLIP_TOP_BOTTOM if hasattr(Image, "Transpose") else Image.FLIP_TOP_BOTTOM
    im_bot = im.transpose(flip)
    r, g, b, a = im_bot.split()
    xor_bytes = Image.merge("RGBA", (b, g, r, a)).tobytes()

    stride = ((w + 31) // 32) * 4
    alpha_bytes = a.tobytes()
    and_mask = bytearray(stride * h)
    for y in range(h):
        row_off = y * stride
        px_off = y * w
        for x in range(w):
            if alpha_bytes[px_off + x] == 0:
                and_mask[row_off + (x >> 3)] |= 0x80 >> (x & 7)

    bih = struct.pack(
        "<IiiHHIIiiII",
        40,              # biSize
        w,               # biWidth
        h * 2,           # biHeight (XOR + AND)
        1,               # biPlanes
        32,              # biBitCount
        0,               # biCompression = BI_RGB
        len(xor_bytes),  # biSizeImage
        0, 0, 0, 0,
    )
    return bih + xor_bytes + bytes(and_mask)


def save_brand_ico(path: Path) -> None:
    """生成 Win32 原生多尺寸 EXE 图标 (16..128 用 32-bit DIB, 256 用 PNG)."""
    sizes = [16, 24, 32, 48, 64, 128, 256]
    entries = []
    for s in sizes:
        im = make_brand_icon(s)
        if s >= 256:
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            payload = buf.getvalue()
        else:
            payload = _encode_ico_dib(im)
        entries.append((s, payload))

    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    dir_bytes = bytearray()
    for s, payload in entries:
        bw = 0 if s >= 256 else s
        bh = 0 if s >= 256 else s
        dir_bytes.extend(struct.pack("<BBBBHHII", bw, bh, 0, 0, 1, 32, len(payload), offset))
        offset += len(payload)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + bytes(dir_bytes) + b"".join(p for _, p in entries))


# ---------------- 数据模型与瑞士风卡片绘制 ----------------

@dataclass
class TrayPopoverModel:
    version: str
    port: int
    snapshots: int
    service_on: bool
    sync_on: bool
    syncing: bool
    last_sync_label: str
    autostart: bool
    frozen: bool
    dark: bool
    index_label: str = ""
    ready_update_version: str = ""


_FONT_CACHE: Dict[Tuple[str, int], ImageFont.ImageFont] = {}
_FONT_CANDIDATES = {
    "sans_bold": (
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
    ),
    "sans": (
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
    ),
    "mono_bold": (
        r"C:\Windows\Fonts\consolab.ttf",
        r"C:\Windows\Fonts\consola.ttf",
        r"C:\Windows\Fonts\lucon.ttf",
    ),
    "mono": (
        r"C:\Windows\Fonts\consola.ttf",
        r"C:\Windows\Fonts\lucon.ttf",
    ),
}


def _get_font(role: str, px_size: int) -> ImageFont.ImageFont:
    key = (role, px_size)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    for p in _FONT_CANDIDATES.get(role, ()):
        if Path(p).is_file():
            try:
                font = ImageFont.truetype(p, px_size)
                _FONT_CACHE[key] = font
                return font
            except OSError:
                continue
    font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def _palette(dark: bool) -> dict:
    if dark:
        return {
            "surface": (29, 31, 34, 255),
            "header": (35, 38, 42, 255),
            "subtle": (39, 42, 46, 255),
            "hover": (45, 49, 55, 255),
            "pressed": (53, 58, 66, 255),
            "line": (58, 62, 68, 255),
            "line_soft": (44, 48, 53, 255),
            "ink": (237, 237, 235, 255),
            "ink_2": (184, 188, 194, 255),
            "ink_3": (154, 160, 168, 255),
            "focus_ring": (110, 168, 254, 255),
            "acc": (225, 37, 27, 255),
            "acc_text": (255, 112, 102, 255),
            "cta": (237, 237, 235, 255),
            "cta_hover": (214, 214, 210, 255),
            "cta_pressed": (192, 192, 188, 255),
            "cta_ink": (17, 17, 17, 255),
            "ok": (63, 185, 80, 255),
            "ok_bg": (37, 58, 46, 255),
            "ok_line": (50, 96, 67, 255),
            "warn": (245, 176, 39, 255),
            "warn_bg": (62, 53, 35, 255),
            "warn_line": (106, 84, 42, 255),
            "err": (255, 112, 112, 255),
            "err_bg": (66, 40, 42, 255),
            "err_line": (118, 56, 59, 255),
            "switch_on": (63, 185, 80, 255),
            "switch_off": (62, 67, 76, 255),
            "thumb": (255, 255, 255, 255),
            "pill_bg": (47, 51, 56, 255),
            "pill_line": (66, 70, 78, 255),
            "shadow": (0, 0, 0, 140),
        }
    return {
        "surface": (255, 255, 255, 255),
        "header": (248, 248, 246, 255),
        "subtle": (244, 244, 242, 255),
        "hover": (240, 240, 236, 255),
        "pressed": (228, 228, 222, 255),
        "line": (210, 210, 205, 255),
        "line_soft": (230, 230, 226, 255),
        "ink": (10, 10, 10, 255),
        "ink_2": (51, 51, 51, 255),
        "ink_3": (102, 102, 98, 255),
        "focus_ring": (29, 91, 191, 255),
        "acc": (225, 37, 27, 255),
        "acc_text": (200, 30, 20, 255),
        "cta": (20, 20, 20, 255),
        "cta_hover": (44, 44, 44, 255),
        "cta_pressed": (64, 64, 64, 255),
        "cta_ink": (255, 255, 255, 255),
        "ok": (21, 122, 63, 255),
        "ok_bg": (234, 247, 239, 255),
        "ok_line": (168, 222, 192, 255),
        "warn": (154, 82, 0, 255),
        "warn_bg": (254, 245, 231, 255),
        "warn_line": (237, 208, 154, 255),
        "err": (153, 15, 15, 255),
        "err_bg": (253, 240, 240, 255),
        "err_line": (234, 188, 188, 255),
        "switch_on": (21, 122, 63, 255),
        "switch_off": (196, 196, 190, 255),
        "thumb": (255, 255, 255, 255),
        "pill_bg": (236, 236, 232, 255),
        "pill_line": (212, 212, 208, 255),
        "shadow": (0, 0, 0, 72),
    }


def _text_bounds(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> Tuple[int, int, int, int]:
    return draw.textbbox((0, 0), text, font=font)


def _draw_text_vcenter(draw: ImageDraw.ImageDraw, x: float, cy: float, text: str, font: ImageFont.ImageFont, fill) -> int:
    l, t, r, b = _text_bounds(draw, text, font)
    draw.text((round(x - l), round(cy - (t + b) / 2.0)), text, font=font, fill=fill)
    return r - l


def _draw_text_center(draw: ImageDraw.ImageDraw, cx: float, cy: float, text: str, font: ImageFont.ImageFont, fill) -> None:
    l, t, r, b = _text_bounds(draw, text, font)
    draw.text((round(cx - (l + r) / 2.0), round(cy - (t + b) / 2.0)), text, font=font, fill=fill)


def _draw_text_right_vcenter(draw: ImageDraw.ImageDraw, right_x: float, cy: float, text: str, font: ImageFont.ImageFont, fill) -> int:
    l, t, r, b = _text_bounds(draw, text, font)
    w = r - l
    draw.text((round(right_x - r), round(cy - (t + b) / 2.0)), text, font=font, fill=fill)
    return w


def _draw_glyph(draw: ImageDraw.ImageDraw, kind: str, cx: float, cy: float, r: int, color, stroke: int) -> None:
    """用几何原语绘制清晰向量感小图标, 彻底摆脱字体缺字与 emoji 失真."""
    x0, y0, x1, y1 = round(cx - r), round(cy - r), round(cx + r), round(cy + r)
    if kind == "console":
        draw.rounded_rectangle([x0, y0 + 1, x1, y1 - 1], radius=max(2, stroke), outline=color, width=stroke)
        bar_y = y0 + max(4, round(r * 0.65))
        draw.line([(x0, bar_y), (x1, bar_y)], fill=color, width=stroke)
        pad = max(2, stroke)
        draw.rectangle([x0 + pad, y0 + pad + 1, x0 + pad + stroke, y0 + pad + stroke + 1], fill=color)
    elif kind == "arrow_r":
        mid = round(cy)
        draw.line([(x0 + 1, mid), (x1 - 1, mid)], fill=color, width=stroke)
        head = max(3, round(r * 0.55))
        draw.line([(x1 - head - 1, mid - head), (x1 - 1, mid), (x1 - head - 1, mid + head)], fill=color, width=stroke, joint="curve")
    elif kind == "sync":
        draw.arc([x0, y0, x1, y1], start=25, end=165, fill=color, width=stroke)
        draw.arc([x0, y0, x1, y1], start=205, end=345, fill=color, width=stroke)
        ah = max(2, round(r * 0.42))
        ax1, ay1 = round(cx + r * 0.78), round(cy - r * 0.24)
        draw.line([(ax1 - ah, ay1 - ah), (ax1, ay1), (ax1 + ah // 2, ay1 - ah)], fill=color, width=stroke)
        ax2, ay2 = round(cx - r * 0.78), round(cy + r * 0.24)
        draw.line([(ax2 + ah, ay2 + ah), (ax2, ay2), (ax2 - ah // 2, ay2 + ah)], fill=color, width=stroke)
    elif kind == "backup":
        lid_y = y0 + max(4, round(r * 0.6))
        draw.rounded_rectangle([x0, y0, x1, lid_y], radius=max(1, stroke // 2), outline=color, width=stroke)
        draw.rectangle([x0 + 1, lid_y, x1 - 1, y1], outline=color, width=stroke)
        slot_w = max(3, round(r * 0.48))
        slot_y = round(cy + r * 0.25)
        draw.line([(round(cx - slot_w), slot_y), (round(cx + slot_w), slot_y)], fill=color, width=stroke)
    elif kind == "chart":
        bw = max(2, round(r * 0.36))
        gap = max(2, round(r * 0.22))
        bx = round(cx - bw * 1.5 - gap)
        heights = [round(r * 0.9), round(r * 1.65), round(r * 1.25)]
        for idx, h in enumerate(heights):
            rx = bx + idx * (bw + gap)
            draw.rectangle([rx, y1 - h, rx + bw, y1], fill=color)


def _draw_switch(draw: ImageDraw.ImageDraw, x0: int, y0: int, w: int, h: int, checked: bool, pal: dict) -> None:
    radius = h // 2
    track_col = pal["switch_on"] if checked else pal["switch_off"]
    draw.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=radius, fill=track_col)
    pad = max(2, round(h * 0.14))
    d = h - pad * 2
    tx = (x0 + w - pad - d) if checked else (x0 + pad)
    ty = y0 + pad
    draw.ellipse([tx, ty, tx + d, ty + d], fill=pal["thumb"])


def _rounded_mask(w: int, h: int, radius: int) -> Image.Image:
    """2x 超采样圆角矩形遮罩, 确保卡片四角零锯齿、底栏悬停无溢出."""
    ss = 2
    m = Image.new("L", (w * ss, h * ss), 0)
    md = ImageDraw.Draw(m)
    md.rounded_rectangle([0, 0, w * ss - 1, h * ss - 1], radius=radius * ss, fill=255)
    return m.resize((w, h), Image.Resampling.LANCZOS)


_FOCUS_ORDER = (
    "open_console",
    "sync_now",
    "backup_now",
    "open_dashboard",
    "toggle_sync",
    "toggle_autostart",
    "check_update",
    "restart",
    "quit",
)


def render_popover_card(
    model: TrayPopoverModel,
    *,
    scale: float = 1.0,
    hover_id: Optional[str] = None,
    pressed_id: Optional[str] = None,
    focus_id: Optional[str] = None,
) -> Tuple[Image.Image, Dict[str, Tuple[int, int, int, int]], Tuple[int, int, int, int]]:
    """渲染瑞士国际主义风格托盘悬浮控制卡, 返回 (RGBA图, 热区dict, 卡片矩形)."""
    sc = max(1.0, float(scale))
    s = lambda v: round(v * sc)  # noqa: E731

    pal = _palette(model.dark)
    cw_l = 332
    pad_l = 14
    radius_l = 4

    hdr_h = 54
    metrics_top = 12
    metrics_h = 50
    cta_top = 10
    cta_h = 38
    actions_top = 8
    row_h = 36
    div_gap = 6
    toggles_h = 36 * 2
    footer_top = 8
    footer_h = 42

    y_metrics = hdr_h + metrics_top
    y_cta = y_metrics + metrics_h + cta_top
    y_act0 = y_cta + cta_h + actions_top
    y_div = y_act0 + row_h * 3 + div_gap
    y_tog0 = y_div + 1 + div_gap
    y_footer = y_tog0 + toggles_h + footer_top
    ch_l = y_footer + footer_h

    cw, ch = s(cw_l), s(ch_l)
    pad = s(pad_l)
    canvas_w, canvas_h = cw + pad * 2, ch + pad * 2

    card = Image.new("RGBA", (cw, ch), pal["surface"])
    cd = ImageDraw.Draw(card)

    f_title = _get_font("sans_bold", max(12, s(14.5)))
    f_pill = _get_font("mono_bold", max(10, s(10.5)))
    f_status = _get_font("sans_bold", max(10, s(11)))
    f_k_lbl = _get_font("sans", max(10, s(10.8)))
    f_k_num = _get_font("mono_bold", max(13, s(16)))
    f_k_host = _get_font("mono_bold", max(11, s(12.5)))
    f_cta = _get_font("sans_bold", max(11, s(13)))
    f_row = _get_font("sans", max(11, s(12.5)))
    f_row_sub = _get_font("sans", max(10, s(11)))
    f_foot = _get_font("sans", max(11, s(11.8)))
    stroke = max(1, round(1.5 * sc))
    icon_r = max(5, s(6.5))

    hit_local: Dict[str, Tuple[int, int, int, int]] = {}

    def _btn_bg(item_id: str, default_bg=None):
        if pressed_id == item_id:
            return pal["pressed"]
        if hover_id == item_id or focus_id == item_id:
            return pal["hover"]
        return default_bg

    def _draw_focus_ring(x0: int, y0: int, x1: int, y1: int, rad: int = 0) -> None:
        fw = max(1, s(1.8))
        inset = max(1, s(1))
        if rad > 0:
            cd.rounded_rectangle(
                [x0 + inset, y0 + inset, x1 - inset - 1, y1 - inset - 1],
                radius=rad,
                outline=pal["focus_ring"],
                width=fw,
            )
        else:
            cd.rectangle(
                [x0 + inset, y0 + inset, x1 - inset - 1, y1 - inset - 1],
                outline=pal["focus_ring"],
                width=fw,
            )

    # 1) 顶栏 (Header Band)
    cd.rectangle([0, 0, cw - 1, s(hdr_h) - 1], fill=pal["header"])
    cd.line([(0, s(hdr_h)), (cw - 1, s(hdr_h))], fill=pal["line_soft"], width=max(1, s(1)))

    badge_sz = s(24)
    badge_x, badge_y = s(14), (s(hdr_h) - badge_sz) // 2
    brand_img = make_brand_icon(badge_sz, rim=model.dark)
    card.alpha_composite(brand_img, dest=(badge_x, badge_y))

    title_x = badge_x + badge_sz + s(10)
    hdr_cy = s(hdr_h) / 2.0
    tw = _draw_text_vcenter(cd, title_x, hdr_cy, "Context Vault", f_title, pal["ink"])

    ver_text = f"v{model.version.lstrip('vV')}"
    vl, vt, vr, vb = _text_bounds(cd, ver_text, f_pill)
    vw, vh = (vr - vl) + s(10), s(18)
    vx = title_x + tw + s(7)
    vy = round(hdr_cy - vh / 2.0)
    cd.rounded_rectangle([vx, vy, vx + vw, vy + vh], radius=s(3), fill=pal["pill_bg"], outline=pal["pill_line"], width=1)
    _draw_text_center(cd, vx + vw / 2.0, vy + vh / 2.0, ver_text, f_pill, pal["ink_2"])

    if not model.frozen:
        dl, dt, dr, db = _text_bounds(cd, "DEV", f_pill)
        dw = (dr - dl) + s(8)
        dx = vx + vw + s(4)
        cd.rounded_rectangle([dx, vy, dx + dw, vy + vh], radius=s(3), fill=pal["warn_bg"], outline=pal["warn_line"], width=1)
        _draw_text_center(cd, dx + dw / 2.0, vy + vh / 2.0, "DEV", f_pill, pal["warn"])

    if model.index_label:
        if "失败" in model.index_label:
            st_lbl, st_fg, st_bg, st_bd = "索引异常", pal["err"], pal["err_bg"], pal["err_line"]
        else:
            st_lbl, st_fg, st_bg, st_bd = "准备中", pal["warn"], pal["warn_bg"], pal["warn_line"]
    elif model.syncing:
        st_lbl, st_fg, st_bg, st_bd = "同步中", pal["warn"], pal["warn_bg"], pal["warn_line"]
    elif model.service_on:
        st_lbl, st_fg, st_bg, st_bd = "运行中", pal["ok"], pal["ok_bg"], pal["ok_line"]
    else:
        st_lbl, st_fg, st_bg, st_bd = "未启动", pal["err"], pal["err_bg"], pal["err_line"]

    sl, st_, sr, sb = _text_bounds(cd, st_lbl, f_status)
    dot_d = max(4, s(6))
    pill_w = (sr - sl) + dot_d + s(16)
    pill_h = s(22)
    px1 = cw - s(14)
    px0 = px1 - pill_w
    py0 = round(hdr_cy - pill_h / 2.0)
    cd.rounded_rectangle([px0, py0, px1, py0 + pill_h], radius=pill_h // 2, fill=st_bg, outline=st_bd, width=1)
    dot_y = round(hdr_cy - dot_d / 2.0)
    cd.ellipse([px0 + s(7), dot_y, px0 + s(7) + dot_d, dot_y + dot_d], fill=st_fg)
    _draw_text_vcenter(cd, px0 + s(7) + dot_d + s(5), hdr_cy, st_lbl, f_status, st_fg)

    # 2) 指标网格带 (Metrics Strip)
    mx0, my0, mx1, my1 = s(14), s(y_metrics), cw - s(14), s(y_metrics + metrics_h)
    cd.rounded_rectangle([mx0, my0, mx1, my1], radius=s(2), fill=pal["subtle"], outline=pal["line_soft"], width=1)
    if model.index_label:
        # 索引准备或异常时改用通栏展示，避免长进度文案压到右侧「本地服务」。
        _draw_text_vcenter(cd, mx0 + s(12), my0 + s(15), "搜索索引", f_k_lbl, pal["ink_3"])
        host_txt = f"127.0.0.1:{model.port}"
        hl, _, hr, _ = _text_bounds(cd, host_txt, f_k_lbl)
        _draw_text_vcenter(cd, mx1 - s(12) - (hr - hl), my0 + s(15), host_txt, f_k_lbl, pal["ink_3"])
        lbl = str(model.index_label)
        max_w = (mx1 - mx0) - s(24)
        while len(lbl) > 4:
            ll, _, lr, _ = _text_bounds(cd, lbl, f_k_lbl)
            if (lr - ll) <= max_w:
                break
            lbl = lbl[:-2] + "…"
        idx_fg = pal["err"] if "失败" in model.index_label else pal["ink"]
        _draw_text_vcenter(cd, mx0 + s(12), my0 + s(35), lbl, f_k_lbl, idx_fg)
    else:
        mid_x = (mx0 + mx1) // 2
        cd.line([(mid_x, my0 + s(8)), (mid_x, my1 - s(8))], fill=pal["line_soft"], width=1)
        _draw_text_vcenter(cd, mx0 + s(12), my0 + s(15), "快照资产", f_k_lbl, pal["ink_3"])
        _draw_text_vcenter(cd, mx0 + s(12), my0 + s(35), f"{model.snapshots:,}", f_k_num, pal["ink"])
        _draw_text_vcenter(cd, mid_x + s(12), my0 + s(15), "本地服务", f_k_lbl, pal["ink_3"])
        _draw_text_vcenter(cd, mid_x + s(12), my0 + s(35), f"127.0.0.1:{model.port}", f_k_host, pal["ink"])

    # 3) 主行动按钮 (Primary CTA)
    cx0, cy0, cx1, cy1 = s(14), s(y_cta), cw - s(14), s(y_cta + cta_h)
    cta_fill = pal["cta_pressed"] if pressed_id == "open_console" else (
        pal["cta_hover"] if (hover_id == "open_console" or focus_id == "open_console") else pal["cta"]
    )
    cd.rounded_rectangle([cx0, cy0, cx1, cy1], radius=s(2), fill=cta_fill)
    if focus_id == "open_console":
        _draw_focus_ring(cx0, cy0, cx1, cy1, rad=s(2))
    cta_cy = (cy0 + cy1) / 2.0
    _draw_glyph(cd, "console", cx0 + s(20), cta_cy, icon_r, pal["cta_ink"], stroke)
    _draw_text_vcenter(cd, cx0 + s(35), cta_cy, "打开 Web 控制台", f_cta, pal["cta_ink"])
    _draw_glyph(cd, "arrow_r", cx1 - s(18), cta_cy, max(4, s(5.5)), pal["cta_ink"], stroke)
    hit_local["open_console"] = (cx0, cy0, cx1, cy1)

    # 4) 核心操作行
    core_rows = [
        ("sync_now", "sync", "立即同步全部会话", "同步中…" if model.syncing else model.last_sync_label),
        ("backup_now", "backup", "立即备份 Vault", "zip 轮换"),
        ("open_dashboard", "chart", "打开 Token 报表", "静态页"),
    ]
    for idx, (rid, icon_k, label, right_lbl) in enumerate(core_rows):
        rx0, rx1 = s(8), cw - s(8)
        ry0 = s(y_act0 + idx * row_h)
        ry1 = s(y_act0 + (idx + 1) * row_h)
        bg = _btn_bg(rid)
        if bg is not None:
            cd.rounded_rectangle([rx0, ry0, rx1, ry1], radius=s(2), fill=bg)
        if focus_id == rid:
            _draw_focus_ring(rx0, ry0, rx1, ry1, rad=s(2))
        rcy = (ry0 + ry1) / 2.0
        _draw_glyph(cd, icon_k, rx0 + s(20), rcy, icon_r, pal["ink_2"] if (hover_id != rid and focus_id != rid) else pal["ink"], stroke)
        _draw_text_vcenter(cd, rx0 + s(36), rcy, label, f_row, pal["ink"])
        if right_lbl:
            _draw_text_right_vcenter(cd, rx1 - s(12), rcy, right_lbl, f_row_sub, pal["ink_3"])
        hit_local[rid] = (rx0, ry0, rx1, ry1)

    # 5) 分割线
    cd.line([(s(14), s(y_div)), (cw - s(14), s(y_div))], fill=pal["line_soft"], width=1)

    # 6) 自动化开关行 (原位切换不关闭窗口)
    toggles = [
        ("toggle_sync", "自动入库", "每 2 分钟", model.sync_on),
        ("toggle_autostart", "开机自启", "", model.autostart),
    ]
    sw_w, sw_h = s(34), s(18)
    for idx, (tid, label, hint, checked) in enumerate(toggles):
        rx0, rx1 = s(8), cw - s(8)
        ry0 = s(y_tog0 + idx * row_h)
        ry1 = s(y_tog0 + (idx + 1) * row_h)
        bg = _btn_bg(tid)
        if bg is not None:
            cd.rounded_rectangle([rx0, ry0, rx1, ry1], radius=s(2), fill=bg)
        if focus_id == tid:
            _draw_focus_ring(rx0, ry0, rx1, ry1, rad=s(2))
        rcy = (ry0 + ry1) / 2.0
        lw = _draw_text_vcenter(cd, rx0 + s(12), rcy, label, f_row, pal["ink"])
        if hint:
            _draw_text_vcenter(cd, rx0 + s(12) + lw + s(8), rcy, hint, f_k_lbl, pal["ink_3"])
        _draw_switch(cd, rx1 - s(12) - sw_w, round(rcy - sw_h / 2.0), sw_w, sw_h, checked, pal)
        hit_local[tid] = (rx0, ry0, rx1, ry1)

    # 7) 底栏操作带 (3 等分紧凑动作)
    fy0 = s(y_footer)
    cd.rectangle([0, fy0, cw - 1, ch - 1], fill=pal["header"])
    restart_lbl = "重启服务" if model.frozen else "重启重载"
    upd_ver = (model.ready_update_version or "").strip().lstrip("vV")
    upd_lbl = f"热更 v{upd_ver}" if upd_ver else "检查更新"
    foot_items = [
        ("check_update", upd_lbl, False),
        ("restart", restart_lbl, False),
        ("quit", "退出", True),
    ]
    col_bounds = [0, cw // 3, (cw * 2) // 3, cw]
    for idx, (fid, label, danger) in enumerate(foot_items):
        fx0, fx1 = col_bounds[idx], col_bounds[idx + 1]
        is_hover = hover_id == fid or focus_id == fid
        is_press = pressed_id == fid
        if is_press or is_hover:
            if danger:
                fill_col = pal["err_bg"]
            else:
                fill_col = pal["pressed"] if is_press else pal["hover"]
            cd.rectangle([fx0, fy0, fx1 - 1, ch - 1], fill=fill_col)
        if focus_id == fid:
            _draw_focus_ring(fx0, fy0, fx1, ch)
        if fid == "check_update" and upd_ver:
            fg_col = pal["acc_text"]
        else:
            fg_col = pal["acc_text"] if (danger and (is_hover or is_press)) else (pal["ink"] if is_hover else pal["ink_2"])
        _draw_text_center(cd, (fx0 + fx1) / 2.0, (fy0 + ch) / 2.0, label, f_foot, fg_col)
        hit_local[fid] = (fx0, fy0, fx1, ch)

    cd.line([(0, fy0), (cw - 1, fy0)], fill=pal["line_soft"], width=1)
    cd.line([(col_bounds[1], fy0 + s(10)), (col_bounds[1], ch - s(10))], fill=pal["line_soft"], width=1)
    cd.line([(col_bounds[2], fy0 + s(10)), (col_bounds[2], ch - s(10))], fill=pal["line_soft"], width=1)

    # 8) 应用抗锯齿圆角遮罩 + 绘制外框描边
    mask = _rounded_mask(cw, ch, s(radius_l))
    card.putalpha(mask)
    cd.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=s(radius_l), outline=pal["line"], width=max(1, s(1)))

    # 9) 软投影合成为最终 RGBA 画布
    canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    sh = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    sh_d = ImageDraw.Draw(sh)
    sh_off = s(4)
    sh_d.rounded_rectangle(
        [pad, pad + sh_off, pad + cw - 1, pad + ch - 1 + sh_off],
        radius=s(radius_l),
        fill=pal["shadow"],
    )
    sh = sh.filter(ImageFilter.GaussianBlur(radius=max(2, s(6))))
    canvas.alpha_composite(sh)
    canvas.alpha_composite(card, dest=(pad, pad))

    hit_canvas = {k: (x0 + pad, y0 + pad, x1 + pad, y1 + pad) for k, (x0, y0, x1, y1) in hit_local.items()}
    card_rect = (pad, pad, pad + cw, pad + ch)
    return canvas, hit_canvas, card_rect


# ---------------- Win32 分层悬浮窗口 ----------------

class TrayPopoverWindow:
    """无边框、高 DPI、透明软投影的 Win32 分层托盘悬浮窗."""

    _CLASS_NAME = "ContextVaultTrayPopover"
    _CLASS_ATOM = 0
    _INSTANCES: Dict[int, "TrayPopoverWindow"] = {}
    _WNDPROC_REF = None

    def __init__(
        self,
        model_provider: Callable[[], TrayPopoverModel],
        on_action: Callable[[str], None],
    ) -> None:
        self._model_provider = model_provider
        self._on_action = on_action
        self._hwnd: Optional[int] = None
        self._visible = False
        self._last_closed_at = 0.0
        self._hover_id: Optional[str] = None
        self._pressed_id: Optional[str] = None
        self._focus_id: Optional[str] = None
        self._tracking_leave = False
        self._hit_rects: Dict[str, Tuple[int, int, int, int]] = {}
        self._card_rect: Tuple[int, int, int, int] = (0, 0, 0, 0)
        self._win_pos: Tuple[int, int] = (0, 0)
        self._win_size: Tuple[int, int] = (0, 0)
        self._scale = 1.0

    @classmethod
    def _ensure_class(cls) -> None:
        _init_win32()
        if cls._CLASS_ATOM:
            return

        @WNDPROC
        def _router(hwnd, msg, wparam, lparam):
            inst = cls._INSTANCES.get(int(hwnd))
            if inst is not None:
                res = inst._wndproc(hwnd, msg, wparam, lparam)
                if res is not None:
                    return res
            return _USER32.DefWindowProcW(hwnd, msg, wparam, lparam)

        cls._WNDPROC_REF = _router
        hinst = _KERNEL32.GetModuleHandleW(None)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = CS_HREDRAW | CS_VREDRAW
        wc.lpfnWndProc = cls._WNDPROC_REF
        wc.hInstance = hinst
        wc.hCursor = _USER32.LoadCursorW(None, _make_int_resource(IDC_ARROW))
        wc.lpszClassName = cls._CLASS_NAME
        atom = _USER32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            err = ctypes.get_last_error()
            if err != 1410:  # ERROR_CLASS_ALREADY_EXISTS
                raise ctypes.WinError(err)
        cls._CLASS_ATOM = atom or 1

    def _hit_test(self, x: int, y: int) -> Optional[str]:
        for key, (x0, y0, x1, y1) in self._hit_rects.items():
            if x0 <= x < x1 and y0 <= y < y1:
                return key
        return None

    def _anchor_geometry(self, w: int, h: int, pad: int, cursor_xy: Optional[Tuple[int, int]]) -> Tuple[int, int, float]:
        pt = wt.POINT()
        if cursor_xy is not None:
            pt.x, pt.y = int(cursor_xy[0]), int(cursor_xy[1])
        else:
            _USER32.GetCursorPos(ctypes.byref(pt))

        hmon = _USER32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if hmon and _USER32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            wa = mi.rcWork
            wl, wt_, wr, wb = wa.left, wa.top, wa.right, wa.bottom
        else:
            wl, wt_, wr, wb = 0, 0, 1920, 1040

        dpi_val = 96
        if _SHCORE is not None and hmon and hasattr(_SHCORE, "GetDpiForMonitor"):
            dx, dy = wt.UINT(96), wt.UINT(96)
            if _SHCORE.GetDpiForMonitor(hmon, MDT_EFFECTIVE_DPI, ctypes.byref(dx), ctypes.byref(dy)) == 0 and dx.value:
                dpi_val = int(dx.value)
        scale = max(1.0, dpi_val / 96.0)

        gap = round(8 * scale)
        card_w = w - pad * 2
        card_h = h - pad * 2
        card_x = pt.x - (card_w * 3) // 4
        card_y = pt.y - card_h - gap
        if card_y < wt_ + gap:
            card_y = pt.y + gap

        min_cx = wl + gap
        max_cx = max(min_cx, wr - card_w - gap)
        min_cy = wt_ + gap
        max_cy = max(min_cy, wb - card_h - gap)
        card_x = max(min_cx, min(card_x, max_cx))
        card_y = max(min_cy, min(card_y, max_cy))
        return card_x - pad, card_y - pad, scale

    def _upload_layered(self, rgba_img: Image.Image, x: int, y: int) -> None:
        hwnd = self._hwnd
        if not hwnd:
            return
        w, h = rgba_img.size
        premul = rgba_img.convert("RGBa")
        r, g, b, a = premul.split()
        bgra_bytes = Image.merge("RGBA", (b, g, r, a)).tobytes()

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        bmi.bmiHeader.biSizeImage = w * h * 4

        screen_dc = _USER32.GetDC(None)
        if not screen_dc:
            raise ctypes.WinError(ctypes.get_last_error())
        mem_dc = None
        hbmp = None
        old_bmp = None
        try:
            mem_dc = _GDI32.CreateCompatibleDC(screen_dc)
            if not mem_dc:
                raise ctypes.WinError(ctypes.get_last_error())
            bits_ptr = ctypes.c_void_p()
            hbmp = _GDI32.CreateDIBSection(mem_dc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), None, 0)
            if not hbmp or not bits_ptr.value:
                raise ctypes.WinError(ctypes.get_last_error())
            ctypes.memmove(bits_ptr, bgra_bytes, len(bgra_bytes))
            old_bmp = _GDI32.SelectObject(mem_dc, hbmp)

            dst_pt = wt.POINT(x, y)
            win_sz = SIZE(w, h)
            src_pt = wt.POINT(0, 0)
            blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
            ok = _USER32.UpdateLayeredWindow(
                hwnd,
                screen_dc,
                ctypes.byref(dst_pt),
                ctypes.byref(win_sz),
                mem_dc,
                ctypes.byref(src_pt),
                0,
                ctypes.byref(blend),
                ULW_ALPHA,
            )
            if not ok:
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            if mem_dc and old_bmp:
                _GDI32.SelectObject(mem_dc, old_bmp)
            if hbmp:
                _GDI32.DeleteObject(hbmp)
            if mem_dc:
                _GDI32.DeleteDC(mem_dc)
            _USER32.ReleaseDC(None, screen_dc)

    def _render_and_push(self, *, anchor_cursor: Optional[Tuple[int, int]] = None, reposition: bool = False) -> None:
        model = self._model_provider()
        if reposition:
            _, _, probe_scale = self._anchor_geometry(400, 400, 14, anchor_cursor)
            self._scale = probe_scale
        img, hits, card_rect = render_popover_card(
            model,
            scale=self._scale,
            hover_id=self._hover_id,
            pressed_id=self._pressed_id,
            focus_id=self._focus_id,
        )
        self._hit_rects = hits
        self._card_rect = card_rect
        w, h = img.size
        pad = card_rect[0]
        if reposition:
            wx, wy, _ = self._anchor_geometry(w, h, pad, anchor_cursor)
            self._win_pos = (wx, wy)
        else:
            wx, wy = self._win_pos
        self._win_size = (w, h)
        self._upload_layered(img, wx, wy)

    def _ensure_hwnd(self) -> int:
        self._ensure_class()
        if self._hwnd:
            return self._hwnd
        hinst = _KERNEL32.GetModuleHandleW(None)
        ex_style = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW
        hwnd = _USER32.CreateWindowExW(
            ex_style,
            self._CLASS_NAME,
            "Context Vault",
            WS_POPUP,
            0, 0, 1, 1,
            None, None, hinst, None,
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self._hwnd = int(hwnd)
        self._INSTANCES[self._hwnd] = self
        return self._hwnd

    def show(self, cursor_xy: Optional[Tuple[int, int]] = None) -> None:
        if self._visible:
            self.hide()
            return
        if time.monotonic() - self._last_closed_at < 0.22:
            return
        hwnd = self._ensure_hwnd()
        self._hover_id = None
        self._pressed_id = None
        self._focus_id = None
        self._tracking_leave = False
        self._render_and_push(anchor_cursor=cursor_xy, reposition=True)
        wx, wy = self._win_pos
        ww, wh = self._win_size
        _USER32.SetWindowPos(hwnd, HWND_TOPMOST, wx, wy, ww, wh, SWP_NOACTIVATE)
        _USER32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        self._visible = True
        _USER32.SetForegroundWindow(hwnd)
        _USER32.SetFocus(hwnd)

    def toggle(self, cursor_xy: Optional[Tuple[int, int]] = None) -> None:
        if self._visible:
            self.hide()
        else:
            self.show(cursor_xy=cursor_xy)

    def hide(self) -> None:
        if not self._visible and not self._hwnd:
            return
        was_visible = self._visible
        self._visible = False
        self._hover_id = None
        self._pressed_id = None
        self._focus_id = None
        self._tracking_leave = False
        if was_visible:
            self._last_closed_at = time.monotonic()
        if self._hwnd:
            _USER32.ShowWindow(self._hwnd, SW_HIDE)

    def refresh_if_visible(self) -> None:
        if self._visible and self._hwnd:
            _USER32.PostMessageW(self._hwnd, WM_APP_REFRESH, 0, 0)

    def destroy(self) -> None:
        self._visible = False
        hwnd = self._hwnd
        if not hwnd:
            return
        try:
            owner_tid = _USER32.GetWindowThreadProcessId(hwnd, None)
            cur_tid = _KERNEL32.GetCurrentThreadId()
        except Exception:
            owner_tid = 0
            cur_tid = 0
        if owner_tid and cur_tid and owner_tid != cur_tid:
            try:
                _USER32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
            return
        self._hwnd = None
        self._INSTANCES.pop(hwnd, None)
        try:
            _USER32.DestroyWindow(hwnd)
        except Exception:
            pass

    def _activate(self, action_id: str) -> None:
        if action_id in ("toggle_sync", "toggle_autostart"):
            self._on_action(action_id)
            if self._visible:
                self._render_and_push(reposition=False)
            return
        self.hide()
        self._on_action(action_id)

    def _wndproc(self, hwnd, msg, wparam, lparam) -> Optional[int]:
        if msg == WM_ACTIVATE:
            if (int(wparam) & 0xFFFF) == WA_INACTIVE:
                self.hide()
            return 0

        if msg == WM_APP_REFRESH:
            if self._visible:
                self._render_and_push(reposition=False)
            return 0

        if msg == WM_MOUSEMOVE:
            if not self._tracking_leave:
                tme = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), TME_LEAVE, hwnd, 0)
                if _USER32.TrackMouseEvent(ctypes.byref(tme)):
                    self._tracking_leave = True
            x = ctypes.c_short(lparam & 0xFFFF).value
            y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            nhov = self._hit_test(x, y)
            if nhov != self._hover_id:
                self._hover_id = nhov
                self._render_and_push(reposition=False)
            return 0

        if msg == WM_MOUSELEAVE:
            self._tracking_leave = False
            if self._hover_id is not None or self._pressed_id is not None:
                self._hover_id = None
                self._pressed_id = None
                if self._visible:
                    self._render_and_push(reposition=False)
            return 0

        if msg == WM_SETCURSOR:
            if (lparam & 0xFFFF) == HTCLIENT:
                cur_id = IDC_HAND if self._hover_id is not None else IDC_ARROW
                _USER32.SetCursor(_USER32.LoadCursorW(None, _make_int_resource(cur_id)))
                return 1

        if msg == WM_LBUTTONDOWN:
            x = ctypes.c_short(lparam & 0xFFFF).value
            y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            hit = self._hit_test(x, y)
            cx0, cy0, cx1, cy1 = self._card_rect
            if hit is None and not (cx0 <= x < cx1 and cy0 <= y < cy1):
                self.hide()
                return 0
            if hit != self._pressed_id:
                self._pressed_id = hit
                self._render_and_push(reposition=False)
            return 0

        if msg == WM_LBUTTONUP:
            x = ctypes.c_short(lparam & 0xFFFF).value
            y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            pressed = self._pressed_id
            self._pressed_id = None
            hit = self._hit_test(x, y)
            if pressed and pressed == hit:
                self._activate(pressed)
            elif self._visible:
                self._render_and_push(reposition=False)
            return 0

        if msg == WM_KEYDOWN:
            vk = int(wparam) & 0xFFFF
            if vk == VK_ESCAPE:
                self.hide()
                return 0
            if vk in (VK_TAB, VK_DOWN, VK_UP, VK_HOME, VK_END):
                order = [k for k in _FOCUS_ORDER if k in self._hit_rects] or list(_FOCUS_ORDER)
                if vk == VK_HOME:
                    self._focus_id = order[0]
                elif vk == VK_END:
                    self._focus_id = order[-1]
                else:
                    reverse = (vk == VK_UP) or (vk == VK_TAB and bool(_USER32.GetKeyState(VK_SHIFT) & 0x8000))
                    if self._focus_id in order:
                        idx = order.index(self._focus_id)
                        step = -1 if reverse else 1
                        self._focus_id = order[(idx + step) % len(order)]
                    else:
                        self._focus_id = order[-1] if reverse else order[0]
                if self._visible:
                    self._render_and_push(reposition=False)
                return 0
            if vk in (VK_RETURN, VK_SPACE):
                target = self._focus_id or self._hover_id or ("open_console" if vk == VK_RETURN else None)
                if target:
                    self._activate(target)
                return 0

        if msg == WM_CLOSE:
            self._visible = False
            _USER32.DestroyWindow(hwnd)
            return 0

        if msg == WM_DESTROY:
            self._visible = False
            self._INSTANCES.pop(int(hwnd), None)
            if self._hwnd == int(hwnd):
                self._hwnd = None
            return 0

        return None

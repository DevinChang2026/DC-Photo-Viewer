import tkinter as tk
import os
import sys
import json
import io
import time
import threading
import ctypes
import platform
import winreg
import shutil
import subprocess
import tempfile
import urllib.request
import urllib.error
import webbrowser
from ctypes import wintypes
from tkinter import filedialog, messagebox, simpledialog
from tkinter import ttk
from PIL import Image, ImageTk, ImageOps, ImageEnhance, ImageFilter, ImageDraw, ImageFont
from tkinterdnd2 import DND_FILES, TkinterDnD

class _PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def get_memory_usage_percent():
    try:
        counters = _PROCESS_MEMORY_COUNTERS_EX()
        counters.cb = ctypes.sizeof(counters)
        psapi = ctypes.windll.psapi
        kernel32 = ctypes.windll.kernel32
        if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb): return 0.0
        mem_status = _MEMORYSTATUSEX()
        mem_status.dwLength = ctypes.sizeof(mem_status)
        if not kernel32.GlobalMemoryStatusEx(ctypes.byref(mem_status)) or mem_status.ullTotalPhys <= 0: return 0.0
        return (counters.WorkingSetSize / float(mem_status.ullTotalPhys)) * 100.0
    except (OSError, AttributeError, TypeError, ValueError): return 0.0


def get_memory_info():
    try:
        mem_status = _MEMORYSTATUSEX(); mem_status.dwLength = ctypes.sizeof(mem_status)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem_status)) or mem_status.ullTotalPhys <= 0: return None
        return mem_status.ullTotalPhys, mem_status.ullAvailPhys, mem_status.dwMemoryLoad
    except (OSError, AttributeError, TypeError, ValueError): return None


_winsat_score_cache = None
def get_winsat_scores():
    global _winsat_score_cache
    if _winsat_score_cache is not None: return _winsat_score_cache
    script = "Get-CimInstance Win32_WinSAT | Select-Object WinSPRLevel,CPUScore,D3DScore,DiskScore,GraphicsScore,MemoryScore,WinSATAssessmentState | ConvertTo-Json -Compress"
    try:
        completed = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, encoding="utf-8", errors="ignore", timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        output = completed.stdout.strip().lstrip("\ufeff")
        if completed.returncode != 0 or not output: _winsat_score_cache = {}; return _winsat_score_cache
        data = json.loads(output)
        if isinstance(data, list): data = data[0] if data else {}
        _winsat_score_cache = data if isinstance(data, dict) else {}
    except (OSError, ValueError, subprocess.SubprocessError): _winsat_score_cache = {}
    return _winsat_score_cache


def _read_registry(hive, subkey, value_name):
    try:
        with winreg.OpenKey(hive, subkey) as key:
            value, _ = winreg.QueryValueEx(key, value_name)
            return value
    except OSError: return None


def _enum_registry_values(hive, subkey):
    names = []
    try:
        with winreg.OpenKey(hive, subkey) as key:
            index = 0
            while True:
                try: names.append(winreg.EnumKey(key, index))
                except OSError: break
                index += 1
    except OSError: pass
    return names


def find_onedrive_path():
    for name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        value = os.environ.get(name)
        if value and os.path.isdir(value): return value
    accounts_base = r"Software\Microsoft\OneDrive\Accounts"
    for account in _enum_registry_values(winreg.HKEY_CURRENT_USER, accounts_base):
        user_folder = _read_registry(winreg.HKEY_CURRENT_USER, accounts_base + "\\" + account, "UserFolder")
        if user_folder and os.path.isdir(str(user_folder)): return str(user_folder)
    root_rel = _read_registry(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\OneDrive", "UserFolder")
    if root_rel and os.path.isdir(str(root_rel)): return str(root_rel)
    return ""


def find_icloud_path():
    candidates = []
    candidates.append(_read_registry(winreg.HKEY_CURRENT_USER, r"Software\Apple Inc.\Internet Services\iCloud Drive", "Path"))
    candidates.append(_read_registry(winreg.HKEY_CURRENT_USER, r"Software\Apple Inc.\iCloudDrive", "Path"))
    for subkey in (r"Software\Apple Inc.\iCloudDrive", r"Software\Apple Inc.\Internet Services"):
        for name in _enum_registry_values(winreg.HKEY_CURRENT_USER, subkey):
            value = _read_registry(winreg.HKEY_CURRENT_USER, subkey + "\\" + name, "Path")
            if value: candidates.append(value)
    home = os.path.expanduser("~")
    candidates.extend([os.path.join(home, "iCloudDrive"), os.path.join(home, "iCloud Drive"), os.path.join(os.environ.get("USERPROFILE", home), "iCloudDrive"), os.path.join(os.environ.get("USERPROFILE", home), "iCloud Drive")])
    for candidate in candidates:
        if candidate and os.path.isdir(str(candidate)): return str(candidate)
    return ""


def is_system_dark_mode():
    apps_use_light = _read_registry(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "AppsUseLightTheme")
    return apps_use_light == 0


def extract_icon_from_dll(dll_path, icon_index=0, size=48):
    try:
        shell32 = ctypes.windll.shell32
        user32 = ctypes.windll.user32
        shell32.ExtractIconExW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.HICON, wintypes.HICON, wintypes.UINT]
        shell32.ExtractIconExW.restype = wintypes.UINT
        user32.DestroyIcon.argtypes = [wintypes.HICON]
        user32.DestroyIcon.restype = wintypes.BOOL
        large_icon = wintypes.HICON(); small_icon = wintypes.HICON()
        extracted = shell32.ExtractIconExW(dll_path, icon_index, ctypes.byref(large_icon), ctypes.byref(small_icon), 1)
        icon_handle = large_icon.value or small_icon.value
        if extracted == 0 or not icon_handle: return None
        try: return _hicon_to_image(icon_handle, size)
        finally:
            if large_icon.value: user32.DestroyIcon(large_icon)
            if small_icon.value: user32.DestroyIcon(small_icon)
    except (OSError, AttributeError, TypeError, ValueError): return None


def _hicon_to_image(hicon, size=48):
    import ctypes.wintypes as _wt
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    user32.GetIconInfo.argtypes = [_wt.HICON, ctypes.c_void_p]; user32.GetIconInfo.restype = _wt.BOOL
    gdi32.GetObjectW.argtypes = [_wt.HGDIOBJ, ctypes.c_int, ctypes.c_void_p]; gdi32.GetObjectW.restype = ctypes.c_int
    gdi32.GetDIBits.argtypes = [_wt.HDC, _wt.HBITMAP, _wt.UINT, _wt.UINT, ctypes.c_void_p, ctypes.c_void_p, _wt.UINT]; gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.DeleteObject.argtypes = [_wt.HGDIOBJ]; gdi32.DeleteObject.restype = _wt.BOOL

    class _IconInfo(ctypes.Structure):
        _fields_ = [("fIcon", _wt.BOOL), ("xHotspot", _wt.DWORD), ("yHotspot", _wt.DWORD), ("hbmMask", _wt.HBITMAP), ("hbmColor", _wt.HBITMAP)]
    class _Bitmap(ctypes.Structure):
        _fields_ = [("bmType", ctypes.c_long), ("bmWidth", ctypes.c_long), ("bmHeight", ctypes.c_long), ("bmWidthBytes", ctypes.c_long), ("bmPlanes", ctypes.c_ushort), ("bmBitsPixel", ctypes.c_ushort), ("bmBits", ctypes.c_void_p)]

    icon_info = _IconInfo()
    if not user32.GetIconInfo(hicon, ctypes.byref(icon_info)): return None
    try:
        bitmap = _Bitmap()
        if not gdi32.GetObjectW(icon_info.hbmColor, ctypes.sizeof(bitmap), ctypes.byref(bitmap)): return None
        width, height = bitmap.bmWidth, bitmap.bmHeight
        if width <= 0 or height <= 0: return None
        bitmap_info = (ctypes.c_ubyte * (40 + 4 * 3))()
        ctypes.memset(bitmap_info, 0, ctypes.sizeof(bitmap_info))
        ctypes.cast(bitmap_info, ctypes.POINTER(ctypes.c_ulong))[0] = 40
        ctypes.cast(bitmap_info, ctypes.POINTER(ctypes.c_long))[1] = width
        ctypes.cast(bitmap_info, ctypes.POINTER(ctypes.c_long))[2] = -height
        ctypes.cast(bitmap_info, ctypes.POINTER(ctypes.c_ushort))[6] = 1
        ctypes.cast(bitmap_info, ctypes.POINTER(ctypes.c_ushort))[7] = 32
        pixel_buffer = (ctypes.c_ubyte * (width * height * 4))()
        gdi32.CreateCompatibleDC.argtypes = [_wt.HDC]; gdi32.CreateCompatibleDC.restype = _wt.HDC
        gdi32.DeleteDC.argtypes = [_wt.HDC]; gdi32.DeleteDC.restype = _wt.BOOL
        mem_dc = gdi32.CreateCompatibleDC(None)
        try:
            if not gdi32.GetDIBits(mem_dc, icon_info.hbmColor, 0, height, pixel_buffer, bitmap_info, 0): return None
        finally:
            if mem_dc: gdi32.DeleteDC(mem_dc)
        image = Image.frombuffer("RGBA", (width, height), bytes(pixel_buffer), "raw", "BGRA", 0, 1)
        image.thumbnail((size, size), Image.Resampling.LANCZOS)
        return image
    finally:
        if icon_info.hbmColor: gdi32.DeleteObject(icon_info.hbmColor)
        if icon_info.hbmMask: gdi32.DeleteObject(icon_info.hbmMask)


def get_system_version():
    product = _read_registry(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "ProductName")
    display = _read_registry(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "DisplayVersion")
    build = _read_registry(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuild")
    ubr = _read_registry(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "UBR")
    parts = []
    if product: parts.append(str(product))
    if display: parts.append(str(display))
    if build:
        build_text = f"Build {build}"
        if ubr: build_text += f".{ubr}"
        parts.append(build_text)
    if parts: return " ".join(parts)
    return f"{platform.system()} {platform.release()} {platform.version()}"


def get_windows_version_numbers():
    major = _read_registry(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentMajorVersionNumber")
    minor = _read_registry(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentMinorVersionNumber")
    try:
        if major is not None: major = int(major)
        if minor is not None: minor = int(minor)
    except (TypeError, ValueError): major, minor = None, None
    if major is None:
        parts = platform.release().split(".")
        try:
            major = int(parts[0]); minor = int(parts[1]) if len(parts) > 1 else 0
        except (ValueError, IndexError): major, minor = 0, 0
    return major, minor


def get_directx_version():
    major, minor = get_windows_version_numbers()
    if major >= 10: return "DirectX 12"
    if major == 6:
        if minor >= 3: return "DirectX 11.2"
        if minor == 2: return "DirectX 11.1"
        return "DirectX 11"
    return "未知"


def get_cpu_name():
    name = _read_registry(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString")
    return str(name).strip() if name else platform.processor() or "未知 CPU"


def get_cpu_features():
    features = (("SSE", 6), ("SSE2", 10), ("SSE3", 13), ("SSSE3", 36), ("SSE4.1", 37), ("SSE4.2", 38), ("AVX", 39), ("AVX2", 40), ("AVX-512F", 41))
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.IsProcessorFeaturePresent.argtypes = [wintypes.DWORD]
        kernel32.IsProcessorFeaturePresent.restype = wintypes.BOOL
        return [name for name, feature_id in features if kernel32.IsProcessorFeaturePresent(feature_id)]
    except (OSError, AttributeError): return []


def get_gpus():
    gpus = []
    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as class_key:
            index = 0
            while True:
                try: subkey_name = winreg.EnumKey(class_key, index)
                except OSError: break
                index += 1
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + "\\" + subkey_name) as key:
                        try: name = str(winreg.QueryValueEx(key, "DriverDesc")[0])
                        except OSError: continue
                        vram_bytes = 0
                        for value_name in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                raw = winreg.QueryValueEx(key, value_name)[0]
                                vram_bytes = int.from_bytes(raw, "little") if isinstance(raw, bytes) else int(raw)
                                break
                            except (OSError, TypeError, ValueError): continue
                        gpus.append((name, vram_bytes))
                except OSError: continue
    except OSError: pass
    return gpus


def format_bytes(size_bytes):
    try: size_bytes = float(size_bytes)
    except (TypeError, ValueError): return "未知"
    if size_bytes <= 0: return "未知"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size_bytes < 1024.0 or unit == "TB": return f"{int(size_bytes)} {unit}" if unit == "B" else f"{size_bytes:.2f} {unit}"
        size_bytes /= 1024.0
    return f"{int(size_bytes)} B"


_MODIFIER_NAMES = {"Control": "Ctrl", "Alt": "Alt", "Shift": "Shift", "Meta": "Win"}
_SPECIAL_KEY_NAMES = {"space": "空格", "Return": "回车", "Escape": "Esc", "Tab": "Tab", "BackSpace": "退格", "Delete": "Delete", "Insert": "Insert", "Home": "Home", "End": "End", "Prior": "PageUp", "Next": "PageDown", "Up": "↑", "Down": "↓", "Left": "←", "Right": "→"}

def shortcut_seq_to_text(sequence):
    inner = sequence.strip()[1:-1] if sequence.startswith("<") and sequence.endswith(">") else sequence.strip()
    parts, token, depth = [], "", 0
    for char in inner:
        if char == "<": depth += 1
        elif char == ">": depth -= 1
        if char == "-" and depth == 0: parts.append(token); token = ""
        else: token += char
    if token: parts.append(token)
    modifiers, keys = [], []
    for part in parts:
        if part in _MODIFIER_NAMES: modifiers.append(_MODIFIER_NAMES[part])
        elif part != "KeyPress": keys.append(part)
    text_parts = modifiers + [(_SPECIAL_KEY_NAMES.get(key, key) if len(key) > 1 else key.upper()) for key in keys]
    return "+".join(text_parts)

def shortcut_text_to_seq(text):
    parts = [part.strip() for part in text.split("+") if part.strip()]
    modifiers, key = [], ""
    for part in parts:
        lower = part.lower()
        if lower == "ctrl": modifiers.append("Control")
        elif lower == "alt": modifiers.append("Alt")
        elif lower == "shift": modifiers.append("Shift")
        elif lower in ("win", "meta", "cmd"): modifiers.append("Meta")
        else: key = part
    if not key: return ""
    reverse_special = {value: name for name, value in _SPECIAL_KEY_NAMES.items()}
    reverse_direction = {"↑": "Up", "↓": "Down", "←": "Left", "→": "Right"}
    if key in reverse_direction: key = reverse_direction[key]
    elif key in reverse_special: key = reverse_special[key]
    elif len(key) == 1: key = key.lower()
    return "<" + "-".join(modifiers + [key]) + ">"

def main():
    root = TkinterDnD.Tk()
    root.title("DC照片查看器")
    base_dir = os.path.dirname(os.path.abspath(__file__))
    icon_root = os.path.join(base_dir, "pit")

    def set_window_icon(window):
        for icon_path in (os.path.join(base_dir, "app_icon.ico"), os.path.join(icon_root, "imageres_3.ico")):
            try:
                window.iconbitmap(icon_path)
                return
            except tk.TclError:
                continue

    # ---- 设置窗口图标 ----
    set_window_icon(root)
    root.geometry("1000x700")
    root.minsize(600, 400)
    image_paths = []; current_index = -1; zoom_percent = 100
    min_zoom = 10; max_zoom = 500; max_tabs = 20; max_address_length = 32768; max_render_pixels = 16000000
    image_cache = {}; image_format_cache = {}; thumbnail_cache = {}; folder_thumbnail_cache = {}
    recent_paths = []; recent_item_ids = []; zoom_job = None; viewport_render_job = None; current_folder = ""; current_folder_images = []
    show_drives = True; show_folders = True; show_onedrive = False; show_icloud = False
    cloud_settings_unlocked = True; cloud_onedrive_preference = False; cloud_icloud_preference = False
    startup_folder = ""; remember_recent = True; close_all_action = "主页"; warn_before_close_all = True
    fullscreen_mode = False; maximized_mode = True; show_startup_tip = True
    memory_monitor_enabled = True; memory_limit_percent = 50; theme_mode = "system"
    shortcuts = {}; left_sidebar_visible = True; right_sidebar_visible = False; favorites_visible = False
    favorite_paths = []; favorite_tags = {}; cloud_setting_controls = []; cloud_setting_vars = []
    slideshow_job = None; slideshow_running = False; file_clipboard_paths = []; file_clipboard_mode = "copy"
    canvas_image = None; canvas_image_id = None; drag_start = None; fit_mode = False
    selection_mode = False; selection_rect = None; selection_start = None
    slideshow_interval = 3000; slideshow_random = False; slideshow_loop = True; folder_sort_mode = "name"
    history_back = []; history_forward = []
    edit_rotation = 0; edit_flipped_h = False; edit_flipped_v = False; edit_crop = None; edit_filters = []
    zoom_out_button = None; zoom_in_button = None; previous_button = None; next_button = None
    open_folder_button = None; zoom_scale = None; zoom_entry = None; settings_button = None; home_button = None
    close_tab_button = None; close_all_tabs_button = None; close_selected_tab_button = None; clear_recent_button = None
    favorite_button = None; fit_button = None; actual_size_button = None; rotate_button = None; info_button = None
    slideshow_button = None; left_sidebar_button = None; right_sidebar_button = None; favorites_button = None
    settings_window = None; tab_notebook = None; home_tab = None; tab_paths = {}; tab_frames = {}
    folder_icon_cache = {}; navigation_icon_cache = {}; cloud_icon_cache = {}
    default_folder_icon_path = os.path.join(icon_root, "imageres_3.ico")
    default_drive_icon_path = os.path.join(icon_root, "imageres_35.ico")
    system_drive_icon_path = os.path.join(icon_root, "imageres_36.ico")
    folder_icon_path = default_folder_icon_path; drive_icon_path = default_drive_icon_path
    icon_paths = {"folder": folder_icon_path, "system_drive": system_drive_icon_path, "drive": drive_icon_path}
    system_dll_icons = {"folder": ("imageres.dll", 3), "drive": ("imageres.dll", 35), "system_drive": ("imageres.dll", 36), "onedrive": ("imageres.dll", -1), "icloud": ("imageres.dll", -1)}
    windows_dir = os.environ.get("SystemRoot", r"C:\Windows"); system32_dir = os.path.join(windows_dir, "System32")
    settings = {}
    config_path = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "照片查看器", "settings.json")
    try:
        with open(config_path, "r", encoding="utf-8") as config_file: settings = json.load(config_file)
        show_drives = bool(settings.get("show_drives", show_drives)); show_folders = bool(settings.get("show_folders", show_folders))
        cloud_onedrive_preference = bool(settings.get("show_onedrive", cloud_onedrive_preference)); cloud_icloud_preference = bool(settings.get("show_icloud", cloud_icloud_preference))
        startup_folder = settings.get("startup_folder", startup_folder); remember_recent = bool(settings.get("remember_recent", remember_recent))
        close_all_action = settings.get("close_all_action", close_all_action); warn_before_close_all = bool(settings.get("warn_before_close_all", warn_before_close_all))
        fullscreen_mode = bool(settings.get("fullscreen_mode", fullscreen_mode)); maximized_mode = bool(settings.get("maximized_mode", maximized_mode))
        show_startup_tip = bool(settings.get("show_startup_tip", show_startup_tip)); memory_monitor_enabled = bool(settings.get("memory_monitor_enabled", memory_monitor_enabled))
        try: memory_limit_percent = max(1, min(100, int(settings.get("memory_limit_percent", memory_limit_percent))))
        except (TypeError, ValueError): memory_limit_percent = 50
        theme_mode = settings.get("theme_mode", theme_mode)
        if theme_mode not in ("system", "dark", "light"): theme_mode = "system"
        slideshow_interval = settings.get("slideshow_interval", slideshow_interval)
        try: slideshow_interval = max(500, min(60000, int(slideshow_interval)))
        except (TypeError, ValueError): slideshow_interval = 3000
        slideshow_random = bool(settings.get("slideshow_random", slideshow_random)); slideshow_loop = bool(settings.get("slideshow_loop", slideshow_loop))
        folder_sort_mode = settings.get("folder_sort_mode", folder_sort_mode)
        if folder_sort_mode not in ("name", "size", "date"): folder_sort_mode = "name"
        shortcuts = dict(settings.get("shortcuts", {})); left_sidebar_visible = bool(settings.get("left_sidebar_visible", left_sidebar_visible))
        right_sidebar_visible = bool(settings.get("right_sidebar_visible", right_sidebar_visible)); favorites_visible = bool(settings.get("favorites_visible", favorites_visible))
        favorite_paths = [path for path in settings.get("favorite_paths", []) if os.path.isfile(path)]
        favorite_tags = {path: tags for path, tags in (settings.get("favorite_tags", {}) or {}).items() if isinstance(tags, list)}
    except (OSError, TypeError, ValueError, json.JSONDecodeError): pass
    system_drive = os.path.splitdrive(os.environ.get("SystemRoot", "C:\\"))[0].upper()
    onedrive_root = find_onedrive_path(); icloud_root = find_icloud_path()

    def is_onedrive_path(path):
        if not onedrive_root: return False
        try: return os.path.commonpath((os.path.abspath(path), os.path.abspath(onedrive_root))) == os.path.abspath(onedrive_root)
        except ValueError: return False

    def unlock_cloud_settings(event=None):
        nonlocal cloud_settings_unlocked, show_onedrive, show_icloud
        if cloud_settings_unlocked: return "break"
        cloud_settings_unlocked = True; show_onedrive = cloud_onedrive_preference; show_icloud = cloud_icloud_preference
        for control, variable, value in zip(cloud_setting_controls, cloud_setting_vars, (show_onedrive, show_icloud)):
            variable.set(value); control.configure(state=tk.NORMAL)
        load_drives(); return "break"

    def resolve_dark_mode(): return True if theme_mode == "dark" else False if theme_mode == "light" else is_system_dark_mode()

    def compute_colors(dark):
        return {"bg": "#14161a" if dark else "#f4f6f9", "panel": "#1c1f24" if dark else "#ffffff", "panel_alt": "#262a31" if dark else "#e2e8f0", "text": "#e6e8ec" if dark else "#1f2430", "text_dim": "#8b93a1" if dark else "#667085", "accent": settings.get("accent_color", "#3b82f6" if dark else "#2563eb"), "border": "#2f343d" if dark else "#d6dce5", "image_bg": "#0f1115" if dark else "#1b1d22", "selection": "#1e3a5f" if dark else "#dbeafe", "hover": "#323842" if dark else "#d0d9e6", "placeholder": "#7b8494" if dark else "#cfd6e1"}

    dark_mode = resolve_dark_mode(); colors = compute_colors(dark_mode)
    default_font = ("Microsoft YaHei UI", 10); bold_font = ("Microsoft YaHei UI", 10, "bold")
    style = ttk.Style(root)
    try: style.theme_use("clam")
    except tk.TclError: pass

    def apply_style_colors():
        style.configure(".", font=default_font, background=colors["bg"], foreground=colors["text"])
        style.configure("TFrame", background=colors["bg"]); style.configure("TLabel", background=colors["bg"], foreground=colors["text"])
        style.configure("TButton", background=colors["panel_alt"], foreground=colors["text"], borderwidth=1, bordercolor=colors["border"], lightcolor=colors["panel_alt"], darkcolor=colors["border"], relief="flat", padding=(14, 7), focusthickness=0)
        style.map("TButton", background=[("active", colors["hover"]), ("pressed", colors["accent"]), ("disabled", colors["panel_alt"])], foreground=[("active", colors["text"]), ("pressed", "#ffffff"), ("disabled", colors["text_dim"])])
        style.configure("Compact.TButton", background=colors["panel_alt"], foreground=colors["text"], borderwidth=1, bordercolor=colors["border"], lightcolor=colors["panel_alt"], darkcolor=colors["border"], padding=(6, 2), font=("Microsoft YaHei UI", 9))
        style.map("Compact.TButton", background=[("active", colors["hover"]), ("pressed", colors["accent"]), ("disabled", colors["panel_alt"])], foreground=[("active", colors["text"]), ("pressed", "#ffffff"), ("disabled", colors["text_dim"])])
        style.configure("Treeview", background=colors["panel"], foreground=colors["text"], fieldbackground=colors["panel"], rowheight=60, borderwidth=0, relief="flat")
        style.map("Treeview", background=[("selected", colors["selection"])], foreground=[("selected", colors["text"])])
        style.configure("Shortcut.Treeview", background=colors["panel"], foreground=colors["text"], fieldbackground=colors["panel"], rowheight=34, borderwidth=0)
        style.map("Shortcut.Treeview", background=[("selected", colors["selection"])], foreground=[("selected", colors["text"])])
        style.configure("TNotebook", background=colors["bg"], borderwidth=0, tabmargins=(0, 0, 0, 6))
        style.configure("TNotebook.Tab", background=colors["panel_alt"], foreground=colors["text_dim"], padding=(18, 8), borderwidth=0, font=default_font)
        style.map("TNotebook.Tab", background=[("selected", colors["accent"]), ("active", colors["hover"])], foreground=[("selected", "#ffffff"), ("active", colors["text"])])
        style.configure("TEntry", fieldbackground=colors["panel"], foreground=colors["text"], bordercolor=colors["border"], lightcolor=colors["border"], darkcolor=colors["border"], padding=(8, 6), insertcolor=colors["text"])
        style.configure("TCombobox", fieldbackground=colors["panel"], background=colors["panel_alt"], foreground=colors["text"], arrowcolor=colors["text"], padding=(8, 6))
        style.map("TCombobox", fieldbackground=[("readonly", colors["panel"])], foreground=[("readonly", colors["text"])])
        style.configure("TScrollbar", background=colors["panel_alt"], troughcolor=colors["bg"], borderwidth=0, arrowcolor=colors["text_dim"], relief="flat")
        style.map("TScrollbar", background=[("active", colors["hover"])])
        style.configure("TCheckbutton", background=colors["bg"], foreground=colors["text"]); style.map("TCheckbutton", background=[("active", colors["bg"])])
        style.configure("TRadiobutton", background=colors["bg"], foreground=colors["text"]); style.map("TRadiobutton", background=[("active", colors["bg"])])
    apply_style_colors()

    def recolor_native(widget):
        try:
            c = widget.winfo_class()
            if c in ("Frame", "Labelframe", "Toplevel"): widget.configure(bg=colors["bg"])
            elif c == "Canvas": widget.configure(bg=colors["panel"])
            elif c in ("Label", "Checkbutton", "Radiobutton"): widget.configure(bg=colors["bg"], fg=colors["text"], activebackground=colors["bg"], activeforeground=colors["text"])
            elif c == "Entry": widget.configure(bg=colors["panel"], fg=colors["text"], insertbackground=colors["text"])
        except tk.TclError: pass
        for child in widget.winfo_children(): recolor_native(child)

    def apply_theme(mode, custom_accent=None):
        nonlocal theme_mode, dark_mode
        if mode in ("system", "dark", "light"): theme_mode = mode
        if custom_accent:
            colors["accent"] = custom_accent
            settings["accent_color"] = custom_accent
        else: colors["accent"] = "#3b82f6" if dark_mode else "#2563eb"
        new_dark = resolve_dark_mode()
        if new_dark == dark_mode and not custom_accent: return new_dark
        dark_mode = new_dark
        curr_accent = colors["accent"]; colors.clear(); colors.update(compute_colors(dark_mode)); colors["accent"] = curr_accent
        apply_style_colors(); root.configure(bg=colors["bg"]); content.configure(bg=colors["bg"]); recolor_native(root)
        if 'image_area' in locals(): image_area.configure(bg=colors["image_bg"])
        if 'image_canvas' in locals(): image_canvas.configure(bg=colors["image_bg"])
        if 'placeholder_id' in locals(): image_canvas.itemconfigure(placeholder_id, fill=colors["placeholder"])
        if 'explorer' in locals(): explorer.tag_configure("hover", background=colors["selection"])
        return new_dark

    toolbar = tk.Frame(root, bg=colors["bg"]); toolbar.pack(fill="x", padx=14, pady=(10, 0))
    tk.Label(toolbar, text="DC 照片查看器", bg=colors["bg"], fg=colors["accent"], font=("Microsoft YaHei UI", 15, "bold")).pack(side="left")
    address_row = tk.Frame(root, bg=colors["bg"]); address_row.pack(fill="x", padx=14, pady=(8, 0))
    tk.Label(address_row, text="地址", bg=colors["bg"], fg=colors["text_dim"], font=bold_font).pack(side="left")
    address_entry = ttk.Entry(address_row); address_entry.pack(side="left", fill="x", expand=True, padx=(8, 6))
    address_entry.configure(validate="key", validatecommand=(root.register(lambda value: len(value) <= max_address_length), "%P"))
    
    # 工具栏折叠控制
    toolbar_visible = [True]
    def toggle_toolbar():
        if toolbar_visible[0]: toolbar.pack_forget()
        else: toolbar.pack(fill="x", padx=14, pady=(10, 0), before=address_row)
        toolbar_visible[0] = not toolbar_visible[0]
    ttk.Button(address_row, text="︿", width=3, command=toggle_toolbar).pack(side="right")

    breadcrumb_frame = tk.Frame(root, bg=colors["bg"])
    def refresh_breadcrumb():
        for child in breadcrumb_frame.winfo_children(): child.destroy()
        if not current_folder:
            tk.Label(breadcrumb_frame, text="此电脑", bg=colors["bg"], fg=colors["text_dim"]).pack(side="left"); return
        parts = [p for p in current_folder.replace("\\", "/").split("/") if p]; acc = ""
        for i, part in enumerate(parts):
            acc = (acc + "/" + part) if i > 0 else part + "/"
            lbl = tk.Label(breadcrumb_frame, text=part, bg=colors["bg"], fg=colors["accent"], cursor="hand2")
            lbl.pack(side="left"); lbl.bind("<Button-1>", lambda e, p=acc: load_folder(p))
            if i < len(parts) - 1: tk.Label(breadcrumb_frame, text=" › ", bg=colors["bg"], fg=colors["text_dim"]).pack(side="left")

    tab_bar = tk.Frame(root, bg=colors["bg"]); tab_bar.pack(fill="x", padx=14, pady=(8, 0))
    tab_notebook = ttk.Notebook(tab_bar, height=1); tab_notebook.pack(side="left", fill="x", expand=True)
    home_tab = tk.Frame(tab_notebook, bg=colors["bg"]); tab_notebook.add(home_tab, text="主页"); tab_frames["home"] = home_tab
    tab_notebook.configure(style="TNotebook")

    content = tk.Frame(root, bg=colors["bg"]); content.pack(fill="both", expand=True, padx=14, pady=(8, 12))
    list_frame = tk.Frame(content, width=260, bg=colors["bg"]); list_frame.pack(side="left", fill="y", padx=(0, 12)); list_frame.pack_propagate(False)
    browser_header = tk.Frame(list_frame, bg=colors["bg"]); browser_header.pack(fill="x")
    tk.Label(browser_header, text="文件浏览器", bg=colors["bg"], fg=colors["text"], font=bold_font).pack(side="left")
    explorer = ttk.Treeview(list_frame, show="tree", style="Treeview")
    explorer_scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=explorer.yview)
    explorer.configure(yscrollcommand=explorer_scrollbar.set); explorer_scrollbar.pack(side="right", fill="y", pady=(6, 0))
    explorer.pack(side="left", fill="both", expand=True, pady=(6, 0))
    explorer.tag_configure("hover", background=colors["selection"])
    explorer_hover_row = [None]
    def clear_explorer_hover():
        if explorer_hover_row[0] is not None:
            try: explorer.item(explorer_hover_row[0], tags=())
            except tk.TclError: pass
            explorer_hover_row[0] = None
    def explorer_motion(event):
        row_id = explorer.identify_row(event.y)
        if row_id == explorer_hover_row[0]: return
        if explorer_hover_row[0] is not None:
            try: explorer.item(explorer_hover_row[0], tags=())
            except tk.TclError: pass
        if row_id: explorer.item(row_id, tags=("hover",))
        explorer_hover_row[0] = row_id
    explorer.bind("<Motion>", explorer_motion, add="+"); explorer.bind("<Leave>", lambda event: clear_explorer_hover(), add="+")

    viewer = tk.Frame(content, bg=colors["bg"]); viewer.pack(side="left", fill="both", expand=True); viewer.pack_propagate(False)
    image_area = tk.Frame(viewer, bg=colors["image_bg"]); image_area.pack(fill="both", expand=True)
    image_canvas = tk.Canvas(image_area, background=colors["image_bg"], highlightthickness=0)
    def on_canvas_xscroll(*args):
        image_canvas.xview(*args); schedule_viewport_rerender()
    def on_canvas_yscroll(*args):
        image_canvas.yview(*args); schedule_viewport_rerender()
    h_scroll = ttk.Scrollbar(image_area, orient="horizontal", command=on_canvas_xscroll); v_scroll = ttk.Scrollbar(image_area, orient="vertical", command=on_canvas_yscroll)
    image_canvas.configure(xscrollcommand=h_scroll.set, yscrollcommand=v_scroll.set)
    v_scroll.pack(side="right", fill="y"); h_scroll.pack(side="bottom", fill="x"); image_canvas.pack(side="left", fill="both", expand=True)
    placeholder_id = image_canvas.create_text(500, 300, text="请在左侧打开图片，或将图片拖拽到此处", fill=colors["placeholder"], font=("Microsoft YaHei UI", 16), anchor="center", width=700, tags="placeholder")
    image_label = image_canvas
    
    navigation_bar = tk.Frame(viewer, bg=colors["bg"]); navigation_bar.pack(fill="x", pady=(8, 0))
    nav_row1 = tk.Frame(navigation_bar, bg=colors["bg"]); nav_row1.pack(fill="x")
    nav_inner1 = tk.Frame(nav_row1, bg=colors["bg"]); nav_inner1.pack(anchor="center")

    recent_frame = tk.Frame(content, width=230, bg=colors["bg"]); recent_frame.pack(side="right", fill="y", padx=(12, 0)); recent_frame.pack_propagate(False); recent_frame.configure(width=230)
    recent_header = tk.Frame(recent_frame, bg=colors["bg"]); recent_header.pack(fill="x")
    tk.Label(recent_header, text="最近打开", bg=colors["bg"], fg=colors["text"], font=bold_font).pack(side="left")
    recent_list = ttk.Treeview(recent_frame, show="tree", style="Treeview")
    recent_scrollbar = ttk.Scrollbar(recent_frame, orient="vertical", command=recent_list.yview)
    recent_list.configure(yscrollcommand=recent_scrollbar.set); recent_scrollbar.pack(side="right", fill="y", pady=(6, 0)); recent_list.pack(side="left", fill="both", expand=True, pady=(6, 0))

    favorites_frame = tk.Frame(root, bg=colors["bg"]); favorites_frame.pack(fill="x", padx=12, pady=(0, 8))
    favorites_header = tk.Frame(favorites_frame, bg=colors["bg"]); favorites_header.pack(fill="x")
    tk.Label(favorites_header, text="收藏图片", bg=colors["bg"], fg=colors["text"], font=bold_font).pack(side="left")
    favorites_list = ttk.Treeview(favorites_frame, show="tree", height=2, style="Treeview"); favorites_list.pack(side="left", fill="x", expand=True)
    
    class Tooltip:
        def __init__(self, widget, text):
            self.widget = widget; self.text = text; self.tip = None
            widget.bind("<Enter>", self.show, add="+"); widget.bind("<Leave>", self.hide, add="+")
        def show(self, event=None):
            if self.tip: return
            self.tip = tk.Toplevel(self.widget); self.tip.wm_overrideredirect(True)
            self.tip.wm_geometry(f"+{self.widget.winfo_rootx() + 12}+{self.widget.winfo_rooty() + self.widget.winfo_height() + 4}")
            tk.Label(self.tip, text=self.text, relief="solid", borderwidth=1, background=colors["panel_alt"], foreground=colors["text"], padx=8, pady=4).pack()
        def hide(self, event=None):
            if self.tip: self.tip.destroy(); self.tip = None
    def open_address():
        address = address_entry.get().strip().strip('"')
        if len(address) > max_address_length: messagebox.showwarning("地址过长", f"地址不能超过 {max_address_length} 个字符。"); return
        if not address: return
        if os.path.isdir(address): ensure_folder_tab(address); load_folder(address); return
        if os.path.isfile(address):
            add_images([address])
            if address in image_paths: show_image(image_paths.index(address))
            return
        messagebox.showwarning("地址无效", f"找不到文件或文件夹：\n{address}")

    def ensure_image_tab(photo_path, force_new=False):
        photo_path = os.path.abspath(photo_path)
        if not force_new: return
        if len(tab_notebook.tabs()) >= max_tabs: messagebox.showwarning("标签页数量已达上限", f"最多只能创建 {max_tabs} 个标签页。"); return
        tab_frame = tk.Frame(tab_notebook); tab_id = str(tab_frame)
        tab_paths[tab_id] = ("image", photo_path); tab_frames[tab_id] = tab_frame
        tab_notebook.add(tab_frame, text=os.path.basename(photo_path)); tab_notebook.select(tab_id); update_close_tab_buttons()

    def ensure_folder_tab(folder_path, force_new=False):
        folder_path = os.path.abspath(folder_path)
        if not force_new: return
        if len(tab_notebook.tabs()) >= max_tabs: messagebox.showwarning("标签页数量已达上限", f"最多只能创建 {max_tabs} 个标签页。"); return
        tab_frame = tk.Frame(tab_notebook); tab_id = str(tab_frame)
        tab_paths[tab_id] = ("folder", folder_path); tab_frames[tab_id] = tab_frame
        tab_notebook.add(tab_frame, text=os.path.basename(folder_path) or folder_path); tab_notebook.select(tab_id); update_close_tab_buttons()

    def select_tab_image(event=None):
        selected_tab = tab_notebook.select()
        if selected_tab == str(home_tab) or (selected_tab in tab_paths and tab_paths[selected_tab][0] == "home"):
            load_drives(); root.title("DC 照片查看器"); reset_viewer_to_home(); update_close_tab_buttons(); return
        if selected_tab not in tab_paths: update_close_tab_buttons(); return
        item_kind, item_path = tab_paths[selected_tab]
        if item_kind == "image":
            if item_path not in image_paths and os.path.isfile(item_path): add_images([item_path])
            if item_path in image_paths: show_image(image_paths.index(item_path))
        elif item_kind == "folder": load_folder(item_path)
        update_close_tab_buttons()

    def update_close_tab_buttons():
        state = tk.NORMAL if len(tab_notebook.tabs()) > 1 else tk.DISABLED
        if close_selected_tab_button is not None: close_selected_tab_button.configure(state=state)
        if close_tab_button is not None: close_tab_button.configure(state=state)
        if close_all_tabs_button is not None: close_all_tabs_button.configure(state=state)

    def rename_current_tab():
        selected_tab = tab_notebook.select()
        if selected_tab == str(home_tab) or selected_tab not in tab_paths: return
        current_name = tab_notebook.tab(selected_tab, "text")
        new_name = simpledialog.askstring("重命名标签页", "请输入新的标签页名称：", initialvalue=current_name, parent=root)
        if new_name and new_name.strip(): tab_notebook.tab(selected_tab, text=new_name.strip())

    def reset_viewer_to_home():
        nonlocal current_index, canvas_image, canvas_image_id
        current_index = -1
        if canvas_image_id is not None:
            try: image_canvas.delete(canvas_image_id)
            except tk.TclError: pass
            canvas_image_id = None
        image_canvas.delete("placeholder")
        image_canvas.create_text(500, 300, text="请在左侧打开图片，或将图片拖拽到此处", fill=colors["placeholder"], font=("Microsoft YaHei UI", 16), anchor="center", width=700, tags="placeholder")
        update_control_states()

    def clear_current_image():
        if not 0 <= current_index < len(image_paths): return
        reset_viewer_to_home()
        address_entry.delete(0, tk.END); address_entry.insert(0, "此电脑")
        root.title("DC 照片查看器")

    def go_home():
        if tab_notebook.select() == str(home_tab) and not current_folder: return
        tab_notebook.select(home_tab); load_drives(); root.title("DC 照片查看器"); reset_viewer_to_home()

    def close_tab(tab_id=None):
        tab_id = tab_id or tab_notebook.select()
        if tab_id not in tab_paths: return
        tab_ids = list(tab_notebook.tabs()); closed_index = tab_ids.index(tab_id)
        tab_notebook.forget(tab_id); tab_paths.pop(tab_id, None); tab_frames.pop(tab_id, None)
        remaining_tabs = list(tab_notebook.tabs())
        if remaining_tabs: tab_notebook.select(remaining_tabs[min(closed_index, len(remaining_tabs) - 1)])
        else: tab_notebook.select(home_tab)
        select_tab_image(); update_close_tab_buttons()

    def close_all_tabs():
        non_home_tabs = [tab_id for tab_id in tab_notebook.tabs() if tab_id in tab_paths]
        if not non_home_tabs: go_home(); return
        if warn_before_close_all and len(non_home_tabs) > 1:
            if not messagebox.askyesno("关闭多个标签页", f"确定要关闭全部 {len(non_home_tabs)} 个标签页吗？"): return
        for tab_id in non_home_tabs:
            tab_notebook.forget(tab_id); tab_paths.pop(tab_id, None); tab_frames.pop(tab_id, None)
        if close_all_action == "退出": save_settings(); root.destroy()
        else: tab_notebook.select(home_tab); go_home()
        update_close_tab_buttons()

    def add_home_tab():
        if len(tab_notebook.tabs()) >= max_tabs: messagebox.showwarning("标签页数量已达上限", f"最多只能创建 {max_tabs} 个标签页。"); return
        tab_frame = tk.Frame(tab_notebook); tab_id = str(tab_frame)
        tab_paths[tab_id] = ("home", ""); tab_frames[tab_id] = tab_frame
        tab_notebook.add(tab_frame, text="主页"); tab_notebook.select(tab_id); load_drives(); reset_viewer_to_home(); update_close_tab_buttons()

    load_states = {}; loading_overlay = None; load_request_id = 0; async_load_threshold = 2 * 1024 * 1024

    def _destroy_loading_overlay():
        nonlocal loading_overlay
        if loading_overlay is not None:
            try:
                if loading_overlay.winfo_exists(): loading_overlay.destroy()
            except tk.TclError: pass
        loading_overlay = None

    def _finish_show_image(index, request_id, force_new_tab):
        if request_id != load_request_id or not 0 <= index < len(image_paths): return
        _destroy_loading_overlay()
        render_current_image(); ensure_image_tab(image_paths[index], force_new=force_new_tab)
        selected_tab = tab_notebook.select()
        if selected_tab in tab_paths and tab_paths[selected_tab] == ("image", os.path.abspath(image_paths[index])):
            tab_notebook.tab(selected_tab, text=os.path.basename(image_paths[index]))
        select_explorer_image(image_paths[index]); root.title(f"{os.path.basename(image_paths[index])} - 图片查看器")
        update_favorite_button(); update_control_states()

    def _start_async_image_load(index, path, request_id, force_new_tab):
        nonlocal loading_overlay
        _destroy_loading_overlay()
        state = {"progress": 0, "status": "正在读取文件…", "done": False, "image": None, "error": None, "start": time.perf_counter(), "decoding": False}
        load_states[request_id] = state
        def worker():
            try:
                total = max(1, os.path.getsize(path)); chunks = []; read_bytes = 0
                with open(path, "rb") as image_file:
                    while True:
                        chunk = image_file.read(1024 * 1024)
                        if not chunk: break
                        chunks.append(chunk); read_bytes += len(chunk)
                        state["progress"] = min(60, int(read_bytes * 60 / total)); state["status"] = "正在读取文件…"
                state["decoding"] = True; state["progress"] = 70; state["status"] = "正在解码图片…"
                image_data = b"".join(chunks)
                with Image.open(io.BytesIO(image_data)) as source_image:
                    image_format_cache[path] = source_image.format
                    loaded_image = source_image.copy()
                state["image"] = loaded_image; state["progress"] = 100; state["done"] = True
            except (OSError, SyntaxError, ValueError, MemoryError) as error:
                state["error"] = str(error); state["done"] = True
        threading.Thread(target=worker, daemon=True).start()
        overlay = tk.Frame(image_area, bg=colors["image_bg"]); overlay.place(x=0, y=0, relwidth=1, relheight=1)
        card = tk.Frame(overlay, bg=colors["panel"], highlightbackground=colors["border"], highlightthickness=1); card.place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(card, text=os.path.basename(path), bg=colors["panel"], fg=colors["text"], font=bold_font).pack(padx=28, pady=(18, 6))
        progress_bar = ttk.Progressbar(card, maximum=100, length=320, mode="determinate"); progress_bar.pack(padx=28, pady=(0, 8))
        status_var = tk.StringVar(value="正在加载…")
        tk.Label(card, textvariable=status_var, bg=colors["panel"], fg=colors["text_dim"], font=default_font).pack(padx=28, pady=(0, 18))
        loading_overlay = overlay
        def poll():
            if request_id != load_request_id: return
            try:
                if not overlay.winfo_exists(): return
            except tk.TclError: return
            if state["done"]:
                load_states.pop(request_id, None)
                if state["error"] is not None:
                    _destroy_loading_overlay()
                    messagebox.showerror("无法打开图片", f"无法打开文件：\n{path}\n\n原因：{state['error']}"); return
                image_cache[path] = state["image"]
                _finish_show_image(index, request_id, force_new_tab); return
            progress_value = state["progress"]; progress_bar["value"] = progress_value
            if state["decoding"]: status_var.set("正在解码图片，请稍候…")
            else:
                elapsed = time.perf_counter() - state["start"]; elapsed_seconds = elapsed
                eta = (elapsed_seconds / progress_value * (100 - progress_value)) if progress_value >= 3 else 0
                status_var.set(f"正在加载 {progress_value}% · ETA: {max(0, eta):.1f} 秒")
            root.after(80, poll)
        poll()

    def show_image(index, force_new_tab=False):
        nonlocal current_index, canvas_image, canvas_image_id, edit_rotation, edit_flipped_h, edit_flipped_v, edit_crop, edit_filters, load_request_id
        if not 0 <= index < len(image_paths): return
        path = image_paths[index]
        current_index = index; edit_rotation = 0; edit_flipped_h = False; edit_flipped_v = False; edit_crop = None; edit_filters = []
        load_request_id += 1; request_id = load_request_id
        if path not in image_cache:
            try: file_size = os.path.getsize(path)
            except OSError: file_size = 0
            if file_size > async_load_threshold:
                ensure_image_tab(path, force_new=force_new_tab); select_explorer_image(path)
                root.title(f"{os.path.basename(path)} - 图片查看器"); update_favorite_button(); update_control_states()
                _start_async_image_load(index, path, request_id, force_new_tab); return
            try:
                with Image.open(path) as source_image:
                    image_format_cache[path] = source_image.format; image_cache[path] = source_image.copy()
            except (OSError, SyntaxError, ValueError) as error:
                messagebox.showerror("无法打开图片", f"无法打开文件：\n{path}\n\n原因：{error}"); return
        _finish_show_image(index, request_id, force_new_tab)

    def render_current_image():
        nonlocal canvas_image, canvas_image_id
        if not 0 <= current_index < len(image_paths): return
        image = image_cache.get(image_paths[current_index])
        if image is None:
            try:
                with Image.open(image_paths[current_index]) as source_image: image = source_image.copy(); image_cache[image_paths[current_index]] = image
            except (OSError, SyntaxError, ValueError): return
        edited = _apply_edits(image)
        if fit_mode:
            canvas_width = max(1, image_canvas.winfo_width()); canvas_height = max(1, image_canvas.winfo_height())
            ratio = min(canvas_width / edited.width, canvas_height / edited.height)
            width = max(1, int(edited.width * ratio)); height = max(1, int(edited.height * ratio))
            edited = edited.resize((width, height), Image.Resampling.BILINEAR)
            canvas_image = ImageTk.PhotoImage(edited); image_canvas.delete("placeholder")
            if canvas_image_id is not None: image_canvas.delete(canvas_image_id)
            canvas_image_id = image_canvas.create_image(0, 0, image=canvas_image, anchor="nw")
            image_canvas.configure(scrollregion=(0, 0, width, height))
        else:
            zoom_factor = zoom_percent / 100
            virtual_width = max(1, int(edited.width * zoom_factor)); virtual_height = max(1, int(edited.height * zoom_factor))
            image_canvas.configure(scrollregion=(0, 0, virtual_width, virtual_height))
            if virtual_width * virtual_height > max_render_pixels:
                _render_viewport_region(edited, zoom_factor, virtual_width, virtual_height)
            else:
                resized = edited.resize((virtual_width, virtual_height), Image.Resampling.BILINEAR)
                canvas_image = ImageTk.PhotoImage(resized); image_canvas.delete("placeholder")
                if canvas_image_id is not None: image_canvas.delete(canvas_image_id)
                canvas_image_id = image_canvas.create_image(0, 0, image=canvas_image, anchor="nw")
        address_entry.delete(0, tk.END); address_entry.insert(0, image_paths[current_index])

    def _render_viewport_region(edited, zoom_factor, virtual_width, virtual_height):
        nonlocal canvas_image, canvas_image_id
        view_width = max(1, image_canvas.winfo_width()); view_height = max(1, image_canvas.winfo_height())
        view_left = max(0.0, image_canvas.canvasx(0)); view_top = max(0.0, image_canvas.canvasy(0))
        pad = 150
        left = max(0, int(view_left) - pad); top = max(0, int(view_top) - pad)
        right = min(virtual_width, int(view_left + view_width) + pad); bottom = min(virtual_height, int(view_top + view_height) + pad)
        if right <= left or bottom <= top: return
        source_left = max(0, min(edited.width - 1, int(left / zoom_factor)))
        source_top = max(0, min(edited.height - 1, int(top / zoom_factor)))
        source_right = min(edited.width, max(source_left + 1, int(right / zoom_factor) + 1))
        source_bottom = min(edited.height, max(source_top + 1, int(bottom / zoom_factor) + 1))
        crop = edited.crop((source_left, source_top, source_right, source_bottom))
        target_width = max(1, right - left); target_height = max(1, bottom - top)
        crop = crop.resize((target_width, target_height), Image.Resampling.BILINEAR)
        canvas_image = ImageTk.PhotoImage(crop); image_canvas.delete("placeholder")
        if canvas_image_id is not None: image_canvas.delete(canvas_image_id)
        canvas_image_id = image_canvas.create_image(left, top, image=canvas_image, anchor="nw")

    def schedule_viewport_rerender():
        nonlocal viewport_render_job
        if fit_mode or not 0 <= current_index < len(image_paths): return
        image = image_cache.get(image_paths[current_index])
        if image is None: return
        zoom_factor = zoom_percent / 100
        if int(image.width * zoom_factor) * int(image.height * zoom_factor) <= max_render_pixels: return
        if viewport_render_job is not None:
            try: root.after_cancel(viewport_render_job)
            except tk.TclError: pass
        viewport_render_job = root.after(30, render_current_image)

    def add_images(photo_paths):
        invalid_paths = []
        for photo_path in photo_paths:
            if photo_path in image_paths: continue
            try:
                with Image.open(photo_path) as image: image.verify()
            except (OSError, SyntaxError, ValueError): invalid_paths.append(photo_path); continue
            image_paths.append(photo_path); ensure_explorer_image(photo_path); ensure_recent_image(photo_path)
        if invalid_paths: messagebox.showwarning("文件无法打开", "以下文件不是有效图片。\n\n" + "\n".join(invalid_paths))
        if current_index == -1 and image_paths: show_image(0)

    def toggle_fit_mode():
        nonlocal fit_mode; fit_mode = not fit_mode; render_current_image()

    def actual_size():
        nonlocal zoom_percent, fit_mode
        fit_mode = False; zoom_percent = 100
        if zoom_scale is not None:
            zoom_scale.set(100); zoom_entry.configure(state=tk.NORMAL); zoom_entry.delete(0, tk.END); zoom_entry.insert(0, "100%")
        render_current_image(); update_control_states()

    def fit_to_window():
        nonlocal fit_mode; fit_mode = True; render_current_image()

    def show_image_info():
        if not 0 <= current_index < len(image_paths): return
        path = image_paths[current_index]
        try:
            image = image_cache.get(path)
            if image is None:
                with Image.open(path) as source_image: image = source_image.copy()
            width, height = image.size; file_size = os.path.getsize(path)
            parts = [f"文件：{os.path.basename(path)}", f"尺寸：{width} × {height} 像素", f"大小：{format_bytes(file_size)}", f"格式：{image_format_cache.get(path) or (image.format if image.format else '未知')}", f"模式：{image.mode}"]
            if hasattr(image, "info") and image.info.get("dpi"): parts.append(f"分辨率：{image.info['dpi'][0]:.0f} DPI")
            messagebox.showinfo("图片信息", "\n".join(parts))
        except (OSError, ValueError, SyntaxError) as error: messagebox.showerror("图片信息", f"无法读取图片信息：\n{error}")

    def show_exif_info():
        if not 0 <= current_index < len(image_paths): return
        path = image_paths[current_index]
        try:
            from PIL import ExifTags
            with Image.open(path) as image: exif_data = image.getexif()
            if not exif_data: messagebox.showinfo("EXIF 信息", "该图片不包含 EXIF 信息。"); return
            lines = []; camera_tags = {"Make": "相机厂商", "Model": "相机型号", "DateTime": "拍摄时间", "ExposureTime": "曝光时间", "FNumber": "光圈", "ISOSpeedRatings": "ISO", "FocalLength": "焦距", "LensModel": "镜头", "Flash": "闪光灯", "Software": "软件", "ExifImageWidth": "宽度", "ExifImageHeight": "高度", "GPSInfo": "GPS 信息"}
            exif_dict = {ExifTags.TAGS.get(tag_id, str(tag_id)): value for tag_id, value in exif_data.items()}
            for std_name, zh_name in camera_tags.items():
                if std_name in exif_dict:
                    value = exif_dict[std_name]
                    if std_name == "FNumber":
                        try: value = f"f/{float(value):.1f}"
                        except (TypeError, ValueError): pass
                    elif std_name == "ExposureTime":
                        try: value = f"{float(value):.4f} 秒"
                        except (TypeError, ValueError): pass
                    elif std_name == "ISOSpeedRatings": value = str(value).strip("()")
                    elif std_name == "FocalLength": value = f"{value} mm"
                    elif std_name == "Flash": value = "已开启" if value and int(value) & 1 else "未开启"
                    lines.append(f"{zh_name}：{value}")
            shown = set(camera_tags.keys())
            for tag_name, value in exif_dict.items():
                if tag_name not in shown and tag_name not in ("MakerNote", "UserComment"): lines.append(f"{tag_name}：{value}")
            messagebox.showinfo("EXIF 信息", "\n".join(lines) if lines else "无可用 EXIF 信息。")
        except (OSError, ValueError, SyntaxError) as error: messagebox.showerror("EXIF 信息", f"无法读取 EXIF 信息：\n{error}")

    filter_definitions = [
        ("grayscale", "黑白"), ("sepia", "怀旧"), ("invert", "反色"),
        ("autocontrast", "自动对比度"), ("sharpen", "锐化"), ("blur", "柔化"),
        ("brighten", "增亮"), ("darken", "变暗"), ("contrast", "增强对比度"), ("saturate", "增强饱和度"),
    ]

    def _apply_filter_rgb(image, operation):
        if image.mode == "RGBA":
            rgb = image.convert("RGB"); alpha = image.getchannel("A")
            result = operation(rgb).convert("RGB"); result.putalpha(alpha); return result
        return operation(image if image.mode == "RGB" else image.convert("RGB"))

    def apply_filter_to_image(image, filter_name):
        if filter_name == "grayscale": return _apply_filter_rgb(image, lambda im: ImageOps.grayscale(im).convert("RGB"))
        if filter_name == "sepia": return _apply_filter_rgb(image, lambda im: ImageOps.colorize(ImageOps.grayscale(im), "#2b1a0c", "#ffe6b8"))
        if filter_name == "invert": return _apply_filter_rgb(image, lambda im: ImageOps.invert(im))
        if filter_name == "autocontrast": return _apply_filter_rgb(image, lambda im: ImageOps.autocontrast(im, cutoff=1))
        if filter_name == "sharpen": return _apply_filter_rgb(image, lambda im: ImageEnhance.Sharpness(im).enhance(2.5))
        if filter_name == "blur": return _apply_filter_rgb(image, lambda im: im.filter(ImageFilter.GaussianBlur(2)))
        if filter_name == "brighten": return _apply_filter_rgb(image, lambda im: ImageEnhance.Brightness(im).enhance(1.15))
        if filter_name == "darken": return _apply_filter_rgb(image, lambda im: ImageEnhance.Brightness(im).enhance(0.85))
        if filter_name == "contrast": return _apply_filter_rgb(image, lambda im: ImageEnhance.Contrast(im).enhance(1.3))
        if filter_name == "saturate": return _apply_filter_rgb(image, lambda im: ImageEnhance.Color(im).enhance(1.4))
        return image

    def _apply_edits(image):
        edited = image
        if edit_rotation: edited = edited.rotate(-edit_rotation, expand=True)
        if edit_flipped_h: edited = edited.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if edit_flipped_v: edited = edited.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        if edit_crop:
            try: edited = edited.crop(edit_crop)
            except (ValueError, TypeError): pass
        for filter_name in edit_filters: edited = apply_filter_to_image(edited, filter_name)
        return edited

    def _edited_image():
        if not 0 <= current_index < len(image_paths): return None
        image = image_cache.get(image_paths[current_index])
        if image is None: return None
        return _apply_edits(image)

    def rotate_right():
        nonlocal edit_rotation; edit_rotation = (edit_rotation + 90) % 360; render_current_image()
    def rotate_left():
        nonlocal edit_rotation; edit_rotation = (edit_rotation - 90) % 360; render_current_image()
    def flip_horizontal():
        nonlocal edit_flipped_h; edit_flipped_h = not edit_flipped_h; render_current_image()
    def flip_vertical():
        nonlocal edit_flipped_v; edit_flipped_v = not edit_flipped_v; render_current_image()

    def save_image_as():
        if not 0 <= current_index < len(image_paths): return
        edited = _edited_image()
        if edited is None: return
        original_path = image_paths[current_index]
        base_name = os.path.splitext(os.path.basename(original_path))[0]
        default_name = f"{base_name}_编辑"
        save_path = filedialog.asksaveasfilename(title="另存为", defaultextension=".png", initialfile=default_name, filetypes=[("PNG 图片", "*.png"), ("JPEG 图片", "*.jpg *.jpeg"), ("BMP 图片", "*.bmp"), ("所有文件", "*.*")])
        if not save_path: return
        try:
            save_image = edited
            if save_path.lower().endswith((".jpg", ".jpeg")):
                if save_image.mode in ("RGBA", "P"): save_image = save_image.convert("RGB")
            elif save_image.mode not in ("RGB", "RGBA"): save_image = save_image.convert("RGB")
            save_image.save(save_path); messagebox.showinfo("保存成功", f"图片已保存到：\n{save_path}")
        except (OSError, ValueError, Exception) as error: messagebox.showerror("保存失败", f"无法保存图片：\n{error}")

    def resize_and_save():
        if not 0 <= current_index < len(image_paths): return
        edited = _edited_image()
        if edited is None: return
        original_width, original_height = edited.size
        value = simpledialog.askstring("等比缩放", f"当前尺寸：{original_width} × {original_height}\n输入新的宽度（像素），高度将自动等比计算：", parent=root)
        if not value: return
        try: new_width = int(float(value))
        except (TypeError, ValueError): messagebox.showwarning("无效输入", "请输入有效的数字宽度。"); return
        if new_width <= 0 or new_width > 100000: messagebox.showwarning("无效输入", "宽度必须在 1 到 100000 之间。"); return
        ratio = new_width / original_width; new_height = max(1, int(original_height * ratio))
        resized = edited.resize((new_width, new_height), Image.Resampling.LANCZOS)
        save_path = filedialog.asksaveasfilename(title="缩放后另存为", defaultextension=".png", filetypes=[("PNG 图片", "*.png"), ("JPEG 图片", "*.jpg *.jpeg"), ("BMP 图片", "*.bmp"), ("所有文件", "*.*")])
        if not save_path: return
        try:
            save_image = resized
            if save_path.lower().endswith((".jpg", ".jpeg")):
                if save_image.mode in ("RGBA", "P"): save_image = save_image.convert("RGB")
            elif save_image.mode not in ("RGB", "RGBA"): save_image = save_image.convert("RGB")
            save_image.save(save_path); messagebox.showinfo("保存成功", f"图片已缩放为 {new_width} × {new_height} 并保存到：\n{save_path}")
        except (OSError, ValueError, Exception) as error: messagebox.showerror("保存失败", f"无法保存图片：\n{error}")

    def reset_all_edits():
        nonlocal edit_rotation, edit_flipped_h, edit_flipped_v, edit_crop, edit_filters
        edit_rotation = 0; edit_flipped_h = False; edit_flipped_v = False; edit_crop = None; edit_filters = []
        render_current_image(); update_control_states()

    def apply_filter(filter_name):
        nonlocal edit_filters
        if not 0 <= current_index < len(image_paths): return
        edit_filters.append(filter_name); render_current_image()

    def undo_filter():
        if not 0 <= current_index < len(image_paths): return
        if edit_filters: edit_filters.pop(); render_current_image()

    def clear_filters():
        nonlocal edit_filters
        if not 0 <= current_index < len(image_paths): return
        edit_filters = []; render_current_image()

    def build_filter_menu(parent_menu):
        filter_menu = tk.Menu(parent_menu, tearoff=False)
        for filter_id, filter_label in filter_definitions: filter_menu.add_command(label=filter_label, command=lambda fid=filter_id: apply_filter(fid))
        filter_menu.add_separator(); filter_menu.add_command(label="撤销上一个滤镜", command=undo_filter); filter_menu.add_command(label="清除全部滤镜", command=clear_filters)
        return filter_menu

    def crop_image():
        nonlocal edit_crop
        if not 0 <= current_index < len(image_paths): return
        edited = _edited_image()
        if edited is None: return
        width, height = edited.size
        crop_win = tk.Toplevel(root); crop_win.title("裁剪图片"); crop_win.configure(bg=colors["bg"]); crop_win.resizable(False, False); crop_win.transient(root); crop_win.grab_set()
        set_window_icon(crop_win)
        tk.Label(crop_win, text=f"当前图片尺寸：{width} × {height} 像素", bg=colors["bg"], fg=colors["text"], font=bold_font).pack(padx=18, pady=(14, 8))
        tk.Label(crop_win, text="输入要保留区域的左、上边界和右、下边界（像素）", bg=colors["bg"], fg=colors["text_dim"]).pack(padx=18, pady=(0, 10))
        fields_frame = tk.Frame(crop_win, bg=colors["bg"]); fields_frame.pack(padx=18)
        crop_vars = {}
        for row_index, (key, label, default_value) in enumerate((("left", "左边界", 0), ("top", "上边界", 0), ("right", "右边界", width), ("bottom", "下边界", height))):
            tk.Label(fields_frame, text=label, bg=colors["bg"], fg=colors["text"], width=8, anchor="w").grid(row=row_index, column=0, pady=3, sticky="w")
            var = tk.StringVar(value=str(default_value)); crop_vars[key] = var
            ttk.Entry(fields_frame, textvariable=var, width=10).grid(row=row_index, column=1, pady=3, padx=(6, 0))
        def confirm_crop():
            nonlocal edit_crop
            try:
                left, top, right, bottom = (int(float(crop_vars[key].get())) for key in ("left", "top", "right", "bottom"))
            except (TypeError, ValueError): messagebox.showwarning("无效输入", "请输入有效的数字。", parent=crop_win); return
            if not (0 <= left < right <= width and 0 <= top < bottom <= height): messagebox.showwarning("无效范围", f"边界必须满足 0 ≤ 左 < 右 ≤ {width}，0 ≤ 上 < 下 ≤ {height}。", parent=crop_win); return
            if left == 0 and top == 0 and right == width and bottom == height: crop_win.destroy(); return
            if edit_crop:
                old_left, old_top, _, _ = edit_crop; edit_crop = (old_left + left, old_top + top, old_left + right, old_top + bottom)
            else: edit_crop = (left, top, right, bottom)
            crop_win.destroy(); render_current_image()
        buttons = tk.Frame(crop_win, bg=colors["bg"]); buttons.pack(pady=14)
        ttk.Button(buttons, text="应用裁剪", command=confirm_crop).pack(side="left")
        ttk.Button(buttons, text="取消", command=crop_win.destroy).pack(side="left", padx=(8, 0))
        crop_win.wait_window()

    def add_watermark():
        if not 0 <= current_index < len(image_paths): return
        edited = _edited_image()
        if edited is None: return
        original_path = image_paths[current_index]; base_name = os.path.splitext(os.path.basename(original_path))[0]
        mark_win = tk.Toplevel(root); mark_win.title("添加文字水印"); mark_win.configure(bg=colors["bg"]); mark_win.resizable(False, False); mark_win.transient(root); mark_win.grab_set()
        set_window_icon(mark_win)
        rows_frame = tk.Frame(mark_win, bg=colors["bg"]); rows_frame.pack(padx=18, pady=14)
        text_var = tk.StringVar(value="© " + base_name); position_var = tk.StringVar(value="右下角"); size_var = tk.StringVar(value="0"); opacity_var = tk.IntVar(value=80); color_var = tk.StringVar(value="白色")
        def add_row(label, widget):
            row = tk.Frame(rows_frame, bg=colors["bg"]); row.pack(fill="x", pady=4)
            tk.Label(row, text=label, bg=colors["bg"], fg=colors["text"], width=10, anchor="w").pack(side="left"); widget.pack(side="left", fill="x", expand=True)
        add_row("水印文字", ttk.Entry(rows_frame, textvariable=text_var, width=28))
        add_row("位置", ttk.Combobox(rows_frame, textvariable=position_var, values=("右下角", "左下角", "右上角", "左上角", "居中"), state="readonly", width=12))
        add_row("字号", ttk.Entry(rows_frame, textvariable=size_var, width=10))
        add_row("颜色", ttk.Combobox(rows_frame, textvariable=color_var, values=("白色", "黑色", "黄色", "红色"), state="readonly", width=12))
        add_row("不透明度", tk.Scale(rows_frame, from_=10, to=100, orient="horizontal", variable=opacity_var, length=180, showvalue=True))
        tk.Label(rows_frame, text="字号填 0 表示按图片尺寸自动计算", bg=colors["bg"], fg=colors["text_dim"]).pack(anchor="w", pady=(4, 0))
        def save_watermarked():
            watermark_text = text_var.get().strip()
            if not watermark_text: messagebox.showwarning("缺少文字", "请输入水印文字。", parent=mark_win); return
            try: font_size = int(float(size_var.get()))
            except (TypeError, ValueError): font_size = 0
            base = edited.convert("RGBA"); width, height = base.size
            if font_size <= 0: font_size = max(16, min(width, height) // 16)
            font_candidates = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", name) for name in ("msyh.ttc", "simhei.ttf", "arial.ttf")]
            watermark_font = None
            for font_path in font_candidates:
                if os.path.isfile(font_path):
                    try: watermark_font = ImageFont.truetype(font_path, font_size); break
                    except OSError: continue
            if watermark_font is None: watermark_font = ImageFont.load_default()
            overlay = Image.new("RGBA", base.size, (0, 0, 0, 0)); draw = ImageDraw.Draw(overlay)
            bbox = draw.textbbox((0, 0), watermark_text, font=watermark_font); text_width = bbox[2] - bbox[0]; text_height = bbox[3] - bbox[1]
            margin = max(10, min(width, height) // 40); position = position_var.get()
            if "左" in position: x = margin
            elif position == "居中": x = (width - text_width) // 2
            else: x = width - text_width - margin
            if "上" in position: y = margin
            elif position == "居中": y = (height - text_height) // 2
            else: y = height - text_height - margin
            alpha = int(255 * max(10, min(100, opacity_var.get())) / 100)
            fill_colors = {"白色": (255, 255, 255), "黑色": (0, 0, 0), "黄色": (255, 220, 0), "红色": (255, 60, 60)}
            fill_color = fill_colors.get(color_var.get(), (255, 255, 255))
            shadow_offset = max(1, font_size // 24)
            draw.text((x + shadow_offset, y + shadow_offset), watermark_text, font=watermark_font, fill=(0, 0, 0, min(alpha, 160)))
            draw.text((x, y), watermark_text, font=watermark_font, fill=fill_color + (alpha,))
            result = Image.alpha_composite(base, overlay)
            save_path = filedialog.asksaveasfilename(title="水印图片另存为", defaultextension=".png", initialfile=f"{base_name}_水印", filetypes=[("PNG 图片", "*.png"), ("JPEG 图片", "*.jpg *.jpeg"), ("所有文件", "*.*")])
            if not save_path: return
            try:
                save_image = result.convert("RGB") if save_path.lower().endswith((".jpg", ".jpeg")) else result
                save_image.save(save_path); mark_win.destroy(); messagebox.showinfo("保存成功", f"已添加水印并保存到：\n{save_path}")
            except (OSError, ValueError, Exception) as error: messagebox.showerror("保存失败", f"无法保存图片：\n{error}", parent=mark_win)
        button_row = tk.Frame(mark_win, bg=colors["bg"]); button_row.pack(pady=(0, 14))
        ttk.Button(button_row, text="添加水印并保存", command=save_watermarked).pack(side="left")
        ttk.Button(button_row, text="取消", command=mark_win.destroy).pack(side="left", padx=(8, 0))
        mark_win.wait_window()

    def compress_and_save():
        if not 0 <= current_index < len(image_paths): return
        edited = _edited_image()
        if edited is None: return
        base_name = os.path.splitext(os.path.basename(image_paths[current_index]))[0]
        quality = simpledialog.askinteger("压缩图片", "请输入 JPEG 压缩质量（1-100，数值越小文件越小）：", parent=root, initialvalue=85, minvalue=1, maxvalue=100)
        if quality is None: return
        save_path = filedialog.asksaveasfilename(title="压缩后另存为", defaultextension=".jpg", initialfile=f"{base_name}_压缩", filetypes=[("JPEG 图片", "*.jpg *.jpeg"), ("所有文件", "*.*")])
        if not save_path: return
        try:
            edited.convert("RGB").save(save_path, "JPEG", quality=quality, optimize=True)
            messagebox.showinfo("保存成功", f"图片已压缩（质量 {quality}%，{format_bytes(os.path.getsize(save_path))}）并保存到：\n{save_path}")
        except (OSError, ValueError, Exception) as error: messagebox.showerror("保存失败", f"无法保存图片：\n{error}")

    def export_to_pdf():
        if not 0 <= current_index < len(image_paths): return
        edited = _edited_image()
        if edited is None: return
        base_name = os.path.splitext(os.path.basename(image_paths[current_index]))[0]
        save_path = filedialog.asksaveasfilename(title="导出为 PDF", defaultextension=".pdf", initialfile=f"{base_name}.pdf", filetypes=[("PDF 文档", "*.pdf"), ("所有文件", "*.*")])
        if not save_path: return
        try:
            edited.convert("RGB").save(save_path, "PDF", resolution=96.0)
            messagebox.showinfo("导出成功", f"图片已导出为 PDF：\n{save_path}")
        except (OSError, ValueError, Exception) as error: messagebox.showerror("导出失败", f"无法导出 PDF：\n{error}")

    def set_as_wallpaper():
        if os.name != "nt": messagebox.showinfo("不支持", "该功能仅支持 Windows 系统。"); return
        edited = _edited_image()
        if edited is None: return
        try:
            wallpaper_path = os.path.join(tempfile.gettempdir(), "dc_photo_viewer_wallpaper.jpg")
            edited.convert("RGB").save(wallpaper_path, "JPEG", quality=95)
            result = ctypes.windll.user32.SystemParametersInfoW(20, 0, wallpaper_path, 3)
            if result == 0: raise OSError("系统未接受该壁纸设置")
            messagebox.showinfo("设置成功", "已将当前图片设置为桌面壁纸（裁剪/滤镜效果会一并应用）。")
        except (OSError, ValueError, Exception) as error: messagebox.showerror("设置失败", f"无法设置桌面壁纸：\n{error}")

    def select_image():
        photo_paths = filedialog.askopenfilenames(title="选择照片", filetypes=[("图片文件", "*.jpg *.jpeg *.png *.gif *.bmp"), ("所有文件", "*.*")])
        add_images(photo_paths)

    def select_folder():
        folder_path = filedialog.askdirectory(title="选择图片文件夹")
        if not folder_path: return
        ensure_folder_tab(folder_path); load_folder(folder_path)
        image_extensions = {".jpg", ".jpeg", ".png", ".gif", ".bmp"}
        photo_paths = [entry.path for entry in os.scandir(folder_path) if entry.is_file() and os.path.splitext(entry.name)[1].lower() in image_extensions]
        add_images(sorted(photo_paths))

    def _get_entry_size(entry):
        try: return entry.stat().st_size
        except OSError: return 0

    def _get_entry_mtime(entry):
        try: return entry.stat().st_mtime
        except OSError: return 0

    def load_folder(folder_path):
        nonlocal current_folder, current_folder_images
        folder_path = os.path.abspath(folder_path)
        try: entries = list(os.scandir(folder_path))
        except OSError as error: messagebox.showerror("无法打开文件夹", f"无法打开文件夹：\n{folder_path}\n\n原因：{error}"); return
        if current_folder and current_folder != folder_path:
            if not history_back or history_back[-1] != current_folder: history_back.append(current_folder)
            history_forward.clear()
        try:
            if folder_sort_mode == "size": entries = sorted(entries, key=lambda entry: (not entry.is_dir(), _get_entry_size(entry) if not entry.is_dir() else 0, entry.name.lower()))
            elif folder_sort_mode == "date": entries = sorted(entries, key=lambda entry: (not entry.is_dir(), _get_entry_mtime(entry) if not entry.is_dir() else 0, entry.name.lower()))
            else: entries = sorted(entries, key=lambda entry: (not entry.is_dir(), entry.name.lower()))
        except OSError: entries = sorted(entries, key=lambda entry: (not entry.is_dir(), entry.name.lower()))
        current_folder = folder_path
        selected_tab = tab_notebook.select()
        if selected_tab in tab_paths and tab_paths[selected_tab] == ("folder", current_folder): tab_notebook.tab(selected_tab, text=os.path.basename(current_folder) or current_folder)
        address_entry.delete(0, tk.END); address_entry.insert(0, current_folder)
        current_folder_images = []; explorer.delete(*explorer.get_children())
        parent = os.path.dirname(current_folder)
        if parent and parent != current_folder: explorer.insert("", "end", text="..", values=(parent, "folder"))
        else: explorer.insert("", "end", text="此电脑", values=("", "drives"))
        for entry in entries:
            if entry.is_dir() and not show_folders: continue
            if entry.is_dir() or os.path.splitext(entry.name)[1].lower() in {".jpg", ".jpeg", ".png", ".gif", ".bmp"}:
                kind = "folder" if entry.is_dir() else "image"
                if kind == "image": current_folder_images.append(entry.path)
                if kind == "folder" and is_onedrive_path(entry.path): thumbnail = get_folder_icon("folder")
                else: thumbnail = get_file_icon(entry.path, "folder") if kind == "folder" else get_thumbnail(entry.path)
                explorer.insert("", "end", text=entry.name, image=thumbnail, values=(entry.path, kind))
        update_next_button()
        if explorer.get_children():
            first_item = explorer.get_children()[0]; explorer.selection_set(first_item); explorer.focus(first_item)
        explorer.focus_set(); refresh_breadcrumb()

    def go_back():
        if not history_back: return
        if current_folder: history_forward.append(current_folder)
        load_folder(history_back.pop())

    def go_forward():
        if not history_forward: return
        if current_folder: history_back.append(current_folder)
        load_folder(history_forward.pop())

    def set_folder_sort_mode(mode):
        nonlocal folder_sort_mode
        if mode not in ("name", "size", "date"): return
        folder_sort_mode = mode
        if current_folder: load_folder(current_folder)
        else: load_drives()
        save_settings()

    def get_folder_icon(icon_kind):
        if icon_kind in folder_icon_cache: return folder_icon_cache[icon_kind]
        if icon_kind in system_dll_icons:
            dll_name, icon_index = system_dll_icons[icon_kind]; dll_path = os.path.join(system32_dir, dll_name)
            if os.path.isfile(dll_path):
                image = extract_icon_from_dll(dll_path, icon_index, 48)
                if image is not None:
                    photo = ImageTk.PhotoImage(image); folder_icon_cache[icon_kind] = photo; return photo
        try:
            with Image.open(icon_paths[icon_kind]) as source_icon:
                icon_image = source_icon.convert("RGBA"); icon_image.thumbnail((48, 48), Image.Resampling.LANCZOS)
            folder_icon_cache[icon_kind] = ImageTk.PhotoImage(icon_image)
        except (OSError, SyntaxError, ValueError, KeyError): return ""
        return folder_icon_cache[icon_kind]

    def get_file_icon(file_path, fallback_kind):
        cache_key = f"system:{os.path.abspath(file_path)}"
        if cache_key in folder_icon_cache: return folder_icon_cache[cache_key]
        try:
            shell32 = ctypes.windll.shell32; user32 = ctypes.windll.user32; gdi32 = ctypes.windll.gdi32
            shell32.SHGetFileInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p, wintypes.UINT, wintypes.UINT]
            shell32.SHGetFileInfoW.restype = ctypes.c_void_p
            user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.c_void_p]; user32.GetIconInfo.restype = wintypes.BOOL
            user32.DestroyIcon.argtypes = [wintypes.HICON]; user32.DestroyIcon.restype = wintypes.BOOL
            gdi32.GetObjectW.argtypes = [wintypes.HGDIOBJ, ctypes.c_int, ctypes.c_void_p]; gdi32.GetObjectW.restype = ctypes.c_int
            gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
            gdi32.GetDIBits.restype = ctypes.c_int; gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]; gdi32.DeleteObject.restype = wintypes.BOOL
            class ShellFileInfo(ctypes.Structure):
                _fields_ = [("hIcon", wintypes.HICON), ("iIcon", ctypes.c_int), ("dwAttributes", wintypes.DWORD), ("szDisplayName", wintypes.WCHAR * 260), ("szTypeName", wintypes.WCHAR * 80)]
            class IconInfo(ctypes.Structure):
                _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD), ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP)]
            class Bitmap(ctypes.Structure):
                _fields_ = [("bmType", ctypes.c_long), ("bmWidth", ctypes.c_long), ("bmHeight", ctypes.c_long), ("bmWidthBytes", ctypes.c_long), ("bmPlanes", ctypes.c_ushort), ("bmBitsPixel", ctypes.c_ushort), ("bmBits", ctypes.c_void_p)]
            file_info = ShellFileInfo(); flags = 0x100 | 0x0
            result = shell32.SHGetFileInfoW(file_path, 0, ctypes.byref(file_info), ctypes.sizeof(file_info), flags)
            if not result or not file_info.hIcon: raise OSError("无法取得 Explorer 图标")
            icon_info = IconInfo()
            if not user32.GetIconInfo(file_info.hIcon, ctypes.byref(icon_info)): raise OSError("无法读取 Explorer 图标")
            bitmap = Bitmap()
            if not gdi32.GetObjectW(icon_info.hbmColor, ctypes.sizeof(bitmap), ctypes.byref(bitmap)): raise OSError("无法读取 Explorer 图像")
            width = bitmap.bmWidth; height = bitmap.bmHeight
            bitmap_info = (ctypes.c_ubyte * (40 + 4 * 3))(); ctypes.memset(bitmap_info, 0, ctypes.sizeof(bitmap_info))
            ctypes.cast(bitmap_info, ctypes.POINTER(ctypes.c_ulong))[0] = 40
            ctypes.cast(bitmap_info, ctypes.POINTER(ctypes.c_long))[1] = width
            ctypes.cast(bitmap_info, ctypes.POINTER(ctypes.c_long))[2] = -height
            ctypes.cast(bitmap_info, ctypes.POINTER(ctypes.c_ushort))[6] = 1
            ctypes.cast(bitmap_info, ctypes.POINTER(ctypes.c_ushort))[7] = 32
            pixel_buffer = (ctypes.c_ubyte * (width * height * 4))()
            gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]; gdi32.CreateCompatibleDC.restype = wintypes.HDC
            gdi32.DeleteDC.argtypes = [wintypes.HDC]; gdi32.DeleteDC.restype = wintypes.BOOL
            mem_dc = gdi32.CreateCompatibleDC(None)
            try: result = gdi32.GetDIBits(mem_dc, icon_info.hbmColor, 0, height, pixel_buffer, bitmap_info, 0)
            finally:
                if mem_dc: gdi32.DeleteDC(mem_dc)
            if not result: raise OSError("无法转换 Explorer 图标")
            icon_image = Image.frombuffer("RGBA", (width, height), bytes(pixel_buffer), "raw", "BGRA", 0, 1)
            icon_image.thumbnail((48, 48), Image.Resampling.LANCZOS); folder_icon_cache[cache_key] = ImageTk.PhotoImage(icon_image)
            return folder_icon_cache[cache_key]
        except (OSError, AttributeError, TypeError, ValueError, ctypes.ArgumentError): return get_folder_icon(fallback_kind)
        finally:
            try:
                if 'file_info' in locals() and file_info.hIcon: user32.DestroyIcon(file_info.hIcon)
                if 'icon_info' in locals():
                    if icon_info.hbmColor: gdi32.DeleteObject(icon_info.hbmColor)
                    if icon_info.hbmMask: gdi32.DeleteObject(icon_info.hbmMask)
            except (AttributeError, OSError, ctypes.ArgumentError): pass

    cloud_icon_urls = {"onedrive": "https://onedrive.live.com/favicon.ico", "icloud": "https://www.icloud.com/favicon.ico"}
    def cloud_icon_path_for(cloud_kind):
        return os.path.join(os.path.dirname(config_path), "cloud_icons", f"{cloud_kind}.ico")
    def create_icloud_icon(icon_path):
        os.makedirs(os.path.dirname(icon_path), exist_ok=True)
        scale_size = 192; mask = Image.new("L", (scale_size, scale_size), 0); mask_draw = ImageDraw.Draw(mask)
        mask_draw.ellipse((42, 58, 134, 150), fill=255); mask_draw.ellipse((14, 96, 92, 174), fill=255); mask_draw.ellipse((102, 90, 176, 164), fill=255); mask_draw.rounded_rectangle((22, 120, 172, 176), radius=28, fill=255)
        gradient = Image.new("RGBA", (scale_size, scale_size)); gradient_draw = ImageDraw.Draw(gradient)
        for y in range(scale_size):
            t = y / (scale_size - 1); red = int(76 + (20 - 76) * t); green = int(170 + (110 - 170) * t); blue = int(255 + (235 - 255) * t)
            gradient_draw.line((0, y, scale_size, y), fill=(red, green, blue, 255))
        icon_image = Image.new("RGBA", (scale_size, scale_size), (0, 0, 0, 0)); icon_image.paste(gradient, (0, 0), mask)
        icon_image.resize((48, 48), Image.Resampling.LANCZOS).save(icon_path)
    def download_cloud_icon(cloud_kind):
        icon_path = cloud_icon_path_for(cloud_kind); url = cloud_icon_urls[cloud_kind]
        temp_path = icon_path + ".tmp"
        if cloud_kind == "icloud":
            try:
                create_icloud_icon(icon_path); cloud_icon_cache.pop(cloud_kind, None); return icon_path, None
            except (OSError, ValueError) as error: return None, str(error)
        try:
            os.makedirs(os.path.dirname(icon_path), exist_ok=True)
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 DC-Photo-Viewer"})
            with urllib.request.urlopen(request, timeout=8) as response: data = response.read(512 * 1024)
            with open(temp_path, "wb") as icon_file: icon_file.write(data)
            try:
                with Image.open(temp_path) as downloaded_icon: downloaded_icon.verify()
            except (OSError, SyntaxError, ValueError):
                try: os.remove(temp_path)
                except OSError: pass
                return None, "下载到的内容不是有效图标文件"
            os.replace(temp_path, icon_path); cloud_icon_cache.pop(cloud_kind, None)
            return icon_path, None
        except urllib.error.HTTPError as error: return None, f"服务器返回错误 HTTP {error.code}：{error.reason}"
        except urllib.error.URLError as error: return None, f"网络连接失败：{getattr(error, 'reason', error)}"
        except (TimeoutError, OSError, ValueError) as error: return None, str(error)

    def get_cloud_icon(cloud_kind):
        if cloud_kind in cloud_icon_cache: return cloud_icon_cache[cloud_kind]
        icon_path = cloud_icon_path_for(cloud_kind)
        if not os.path.isfile(icon_path):
            fallback_exe = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "OneDrive", "OneDrive.exe") if cloud_kind == "onedrive" else ""
            if fallback_exe and os.path.isfile(fallback_exe):
                try:
                    shell_icon = get_file_icon(fallback_exe, "folder")
                    if shell_icon: cloud_icon_cache[cloud_kind] = shell_icon; return shell_icon
                except (OSError, tk.TclError): pass
            return get_folder_icon("folder")
        try:
            with Image.open(icon_path) as source_icon:
                icon_image = source_icon.convert("RGBA"); icon_image.thumbnail((48, 48), Image.Resampling.LANCZOS)
            cloud_icon_cache[cloud_kind] = ImageTk.PhotoImage(icon_image)
        except (OSError, SyntaxError, ValueError): return get_folder_icon("folder")
        return cloud_icon_cache[cloud_kind]

    def get_navigation_icon(icon_kind):
        if icon_kind in navigation_icon_cache: return navigation_icon_cache[icon_kind]
        dll_path = os.path.join(system32_dir, "imageres.dll"); nav_dll_index = {"previous": 1, "next": 0}.get(icon_kind)
        if nav_dll_index is not None and os.path.isfile(dll_path):
            image = extract_icon_from_dll(dll_path, nav_dll_index, 20)
            if image is not None:
                navigation_icon_cache[icon_kind] = ImageTk.PhotoImage(image); return navigation_icon_cache[icon_kind]
        try:
            with Image.open(os.path.join(icon_root, "icon.ico")) as source_icon:
                icon_image = source_icon.convert("RGBA")
                if icon_kind == "next": icon_image = icon_image.rotate(180, expand=True)
                icon_image.thumbnail((20, 20), Image.Resampling.LANCZOS)
            navigation_icon_cache[icon_kind] = ImageTk.PhotoImage(icon_image)
        except (OSError, SyntaxError, ValueError): return ""
        return navigation_icon_cache[icon_kind]

    def get_shell_icon(icon_index, size=24):
        cache_key = f"shell32_icon:{icon_index}:{size}"
        if cache_key in navigation_icon_cache: return navigation_icon_cache[cache_key]
        image = extract_icon_from_dll(os.path.join(system32_dir, "shell32.dll"), icon_index, size)
        if image is None: return ""
        photo = ImageTk.PhotoImage(image); navigation_icon_cache[cache_key] = photo; return photo

    def get_thumbnail(photo_path):
        if photo_path in thumbnail_cache: return thumbnail_cache[photo_path]
        try:
            with Image.open(photo_path) as source_image: thumbnail_image = source_image.copy()
            thumbnail_image.thumbnail((48, 48), Image.Resampling.BILINEAR); thumbnail = ImageTk.PhotoImage(thumbnail_image)
        except (OSError, SyntaxError, ValueError): return ""
        thumbnail_cache[photo_path] = thumbnail; return thumbnail

    def refresh_favorites():
        favorites_list.delete(*favorites_list.get_children())
        for photo_path in favorite_paths:
            tags = favorite_tags.get(photo_path, []); display_name = os.path.basename(photo_path)
            if tags: display_name = f"[{'、'.join(tags)}] {display_name}"
            favorites_list.insert("", "end", image=get_thumbnail(photo_path), text=display_name, values=(photo_path, "image"))

    def set_favorite_tags():
        selection = favorites_list.selection()
        if not selection:
            if not (0 <= current_index < len(image_paths) and image_paths[current_index] in favorite_paths): messagebox.showinfo("设置标签", "请先在收藏栏选中一张图片。"); return
            photo_path = image_paths[current_index]
        else: photo_path = os.path.abspath(favorites_list.item(selection[0], "values")[0])
        current_tags = favorite_tags.get(photo_path, [])
        tags_input = simpledialog.askstring("设置标签", f"为「{os.path.basename(photo_path)}」设置标签：\n\n用逗号或空格分隔多个标签（留空则清除标签）", parent=root, initialvalue="、".join(current_tags))
        if tags_input is None: return
        new_tags = [tag.strip() for tag in tags_input.replace("，", ",").replace("、", ",").replace(" ", ",").split(",") if tag.strip()]
        if new_tags: favorite_tags[photo_path] = new_tags
        else: favorite_tags.pop(photo_path, None)
        refresh_favorites(); save_settings()

    def export_favorites():
        if not favorite_paths: messagebox.showinfo("导出收藏", "暂无收藏图片。"); return
        save_path = filedialog.asksaveasfilename(title="导出收藏列表", defaultextension=".txt", filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")])
        if not save_path: return
        try:
            with open(save_path, "w", encoding="utf-8") as file:
                for path in favorite_paths:
                    tags = favorite_tags.get(path, []); line = path
                    if tags: line += "\t" + "、".join(tags)
                    file.write(line + "\n")
            messagebox.showinfo("导出成功", f"已导出 {len(favorite_paths)} 个收藏到：\n{save_path}")
        except OSError as error: messagebox.showerror("导出失败", f"无法导出收藏：\n{error}")

    def import_favorites():
        open_path = filedialog.askopenfilename(title="导入收藏列表", filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")])
        if not open_path: return
        imported = 0; skipped = 0
        try:
            with open(open_path, "r", encoding="utf-8") as file:
                for line in file:
                    line = line.rstrip("\n")
                    if not line.strip(): continue
                    parts = line.split("\t", 1); path = parts[0].strip(); tags = []
                    if len(parts) > 1 and parts[1].strip(): tags = [tag.strip() for tag in parts[1].replace("、", ",").split(",") if tag.strip()]
                    if not os.path.isfile(path): skipped += 1; continue
                    if path not in favorite_paths: favorite_paths.append(path); imported += 1
                    if tags: favorite_tags[path] = tags
            refresh_favorites(); save_settings(); messagebox.showinfo("导入完成", f"成功导入 {imported} 个收藏，跳过 {skipped} 个不存在的文件。")
        except OSError as error: messagebox.showerror("导入失败", f"无法导入收藏：\n{error}")

    def open_favorite(event=None):
        selection = favorites_list.selection()
        if not selection: return
        photo_path = os.path.abspath(favorites_list.item(selection[0], "values")[0])
        if not os.path.isfile(photo_path): messagebox.showwarning("文件不存在", f"收藏的图片已不存在：\n{photo_path}"); return
        if photo_path not in image_paths: image_paths.append(photo_path)
        show_image(image_paths.index(photo_path))

    def update_favorite_button():
        if favorite_button is None: return
        is_favorite = 0 <= current_index < len(image_paths) and image_paths[current_index] in favorite_paths
        favorite_button.configure(text="取消收藏" if is_favorite else "收藏图片")

    def toggle_favorite():
        if not 0 <= current_index < len(image_paths): return
        photo_path = image_paths[current_index]
        if photo_path in favorite_paths: favorite_paths.remove(photo_path)
        else: favorite_paths.append(photo_path)
        refresh_favorites(); update_favorite_button(); save_settings()

    slideshow_chrome_hidden = False
    def hide_chrome_for_slideshow():
        nonlocal slideshow_chrome_hidden
        if slideshow_chrome_hidden: return
        for widget in (toolbar, address_row, tab_bar, favorites_frame, navigation_bar, list_frame, recent_frame): widget.pack_forget()
        slideshow_chrome_hidden = True
    def restore_chrome_after_slideshow():
        nonlocal slideshow_chrome_hidden, fit_mode
        if not slideshow_chrome_hidden: return
        if toolbar_visible[0]: toolbar.pack(fill="x", padx=14, pady=(10, 0), before=content)
        address_row.pack(fill="x", padx=14, pady=(8, 0), before=content)
        tab_bar.pack(fill="x", padx=14, pady=(8, 0), before=content)
        if favorites_visible: favorites_frame.pack(fill="x", padx=14, pady=(0, 8))
        navigation_bar.pack(fill="x", pady=(8, 0))
        refresh_content_layout(); slideshow_chrome_hidden = False
        fit_mode = True; render_current_image()

    def stop_slideshow():
        nonlocal slideshow_job, slideshow_running
        slideshow_running = False; root.attributes("-fullscreen", False)
        if slideshow_job is not None: root.after_cancel(slideshow_job); slideshow_job = None
        if slideshow_button is not None: slideshow_button.configure(text="幻灯片")
        restore_chrome_after_slideshow()

    def slideshow_tick():
        nonlocal slideshow_job
        import random
        if not slideshow_running: return
        navigation_paths = get_slideshow_images()
        if slideshow_random and len(navigation_paths) >= 2:
            current_path = image_paths[current_index] if 0 <= current_index < len(image_paths) else ""
            candidates = [path for path in navigation_paths if path != current_path]
            if candidates:
                pick = random.choice(candidates); add_images([pick]); fade_to_image(pick)
        else: show_next_image()
        slideshow_job = root.after(slideshow_interval, slideshow_tick)

    def get_slideshow_images():
        current_path = image_paths[current_index] if 0 <= current_index < len(image_paths) else ""
        favorite_images = [path for path in favorite_paths if os.path.isfile(path)]
        if current_path in favorite_images and len(favorite_images) >= 2: return favorite_images
        folder_images = [path for path in current_folder_images if os.path.isfile(path)]
        if len(folder_images) >= 2: return folder_images
        return [path for path in image_paths if os.path.isfile(path)]

    def toggle_slideshow():
        nonlocal slideshow_job, slideshow_running, fit_mode
        if len(get_slideshow_images()) < 2: messagebox.showinfo("幻灯片", "至少需要两张有效图片才能播放。"); return
        if slideshow_running: stop_slideshow(); return
        slideshow_running = True; root.attributes("-fullscreen", True); slideshow_button.configure(text="停止幻灯片")
        fit_mode = True; hide_chrome_for_slideshow(); root.update_idletasks(); render_current_image()
        slideshow_job = root.after(slideshow_interval, slideshow_tick)
        root.bind_all("<Left>", lambda event: slideshow_manual_nav("prev") if slideshow_running else None)
        root.bind_all("<Right>", lambda event: slideshow_manual_nav("next") if slideshow_running else None)

    def slideshow_manual_nav(direction):
        nonlocal slideshow_job
        if not slideshow_running: return "break"
        if direction == "prev": show_previous_image()
        else: show_next_image()
        if slideshow_job is not None: root.after_cancel(slideshow_job)
        slideshow_job = root.after(slideshow_interval, slideshow_tick)
        return "break"

    def toggle_left_sidebar():
        nonlocal left_sidebar_visible
        left_sidebar_visible = not left_sidebar_visible; refresh_content_layout()
        left_sidebar_button.configure(text="左栏")

    def toggle_right_sidebar():
        nonlocal right_sidebar_visible
        right_sidebar_visible = not right_sidebar_visible; refresh_content_layout()
        right_sidebar_button.configure(text="右栏")

    def refresh_content_layout():
        for frame in (list_frame, viewer, recent_frame): frame.pack_forget()
        if left_sidebar_visible: list_frame.pack(side="left", fill="y", padx=(0, 12))
        if right_sidebar_visible: recent_frame.pack(side="right", fill="y", padx=(12, 0))
        viewer.pack(side="left", fill="both", expand=True)

    def toggle_favorites_bar():
        nonlocal favorites_visible
        favorites_visible = not favorites_visible
        if favorites_visible: favorites_list.pack(side="left", fill="x", expand=True, padx=(8, 0)); favorites_button.configure(text="收藏栏")
        else: favorites_list.pack_forget(); favorites_button.configure(text="收藏栏")

    def get_selected_file_paths():
        paths = []
        for item_id in explorer.selection():
            values = explorer.item(item_id, "values")
            if len(values) >= 2 and values[1] in ("folder", "image") and os.path.exists(values[0]): paths.append(values[0])
        return paths

    def copy_selected_files(cut=False):
        nonlocal file_clipboard_paths, file_clipboard_mode
        file_clipboard_paths = get_selected_file_paths(); file_clipboard_mode = "cut" if cut else "copy"

    def paste_files():
        nonlocal file_clipboard_paths
        if not file_clipboard_paths: return
        destination = current_folder or os.path.expanduser("~")
        if not os.path.isdir(destination): messagebox.showwarning("无法粘贴", "请先打开一个有效文件夹。"); return
        failed = []
        for source in file_clipboard_paths:
            try:
                target = os.path.join(destination, os.path.basename(source))
                if os.path.abspath(source) == os.path.abspath(target): continue
                if os.path.exists(target): messagebox.showwarning("无法粘贴", f"目标已存在：\n{target}"); continue
                if file_clipboard_mode == "cut": shutil.move(source, target)
                elif os.path.isdir(source): shutil.copytree(source, target)
                else: shutil.copy2(source, target)
            except OSError as error: failed.append(f"{source}: {error}")
        if file_clipboard_mode == "cut": file_clipboard_paths = []
        if failed: messagebox.showwarning("部分文件无法粘贴", "\n".join(failed))
        load_folder(destination)

    def delete_selected_files():
        selected_paths = get_selected_file_paths()
        if not selected_paths: return
        if not messagebox.askyesno("删除文件", f"确定删除选中的 {len(selected_paths)} 个项目吗？"): return
        failed = []
        for path in selected_paths:
            try:
                if os.path.isdir(path): shutil.rmtree(path)
                else: os.remove(path)
            except OSError as error: failed.append(f"{path}: {error}")
        if failed: messagebox.showwarning("部分文件无法删除", "\n".join(failed))
        load_folder(current_folder) if current_folder else load_drives()

    def _get_selected_images():
        paths = []
        for item_id in explorer.selection():
            values = explorer.item(item_id, "values")
            if len(values) >= 2 and values[1] == "image" and os.path.isfile(values[0]): paths.append(values[0])
        return paths

    def select_all_images():
        image_items = [item_id for item_id in explorer.get_children() if explorer.item(item_id, "values") and explorer.item(item_id, "values")[1] == "image"]
        if image_items: explorer.selection_set(image_items)

    def invert_selection():
        all_items = explorer.get_children(); current = set(explorer.selection())
        explorer.selection_set([item_id for item_id in all_items if item_id not in current])

    def batch_rename():
        paths = _get_selected_images()
        if not paths: messagebox.showinfo("批量重命名", "请先在文件浏览器中选中一个或多个图片。"); return
        pattern = simpledialog.askstring("批量重命名", f"将重命名 {len(paths)} 个文件。\n\n输入命名模板（用 # 或 ### 表示序号，如：\n  旅行_### → 旅行_001、旅行_002…\n  不带 # 则自动追加序号）：", parent=root, initialvalue="图片_###")
        if not pattern: return
        failed = []; renamed = 0; sorted_paths = sorted(paths, key=os.path.basename)
        for index, path in enumerate(sorted_paths, 1):
            directory = os.path.dirname(path); extension = os.path.splitext(path)[1]
            if "#" in pattern:
                hashes = pattern.count("#"); name = pattern.replace("#" * hashes, str(index).zfill(hashes))
            else: name = f"{pattern}_{index:03d}"
            new_path = os.path.join(directory, name + extension)
            if os.path.abspath(new_path) == os.path.abspath(path): continue
            if os.path.exists(new_path): failed.append(f"{os.path.basename(path)} → 目标已存在"); continue
            try: os.rename(path, new_path); renamed += 1
            except OSError as error: failed.append(f"{os.path.basename(path)}: {error}")
        if failed: messagebox.showwarning("部分文件未能重命名", "\n".join(failed))
        load_folder(current_folder) if current_folder else load_drives()
        if renamed: messagebox.showinfo("批量重命名", f"已重命名 {renamed} 个文件。")

    def batch_convert():
        paths = _get_selected_images()
        if not paths: messagebox.showinfo("批量转换格式", "请先选中一个或多个图片。"); return
        target_format = simpledialog.askstring("批量转换格式", "输入目标格式（png / jpg / bmp / webp）：", parent=root, initialvalue="png")
        if not target_format: return
        target_format = target_format.lower().lstrip(".")
        format_map = {"png": (".png", "PNG"), "jpg": (".jpg", "JPEG"), "jpeg": (".jpg", "JPEG"), "bmp": (".bmp", "BMP"), "webp": (".webp", "WEBP")}
        if target_format not in format_map: messagebox.showwarning("无效格式", "仅支持 png / jpg / bmp / webp。"); return
        new_ext, pil_format = format_map[target_format]
        output_dir = filedialog.askdirectory(title="选择输出文件夹")
        if not output_dir: return
        failed = []; converted = 0
        for path in paths:
            base = os.path.splitext(os.path.basename(path))[0]; out_path = os.path.join(output_dir, base + new_ext)
            try:
                with Image.open(path) as image:
                    image = image.convert("RGB"); image.save(out_path, pil_format)
                converted += 1
            except (OSError, ValueError) as error: failed.append(f"{os.path.basename(path)}: {error}")
        if failed: messagebox.showwarning("部分转换失败", "\n".join(failed))
        messagebox.showinfo("批量转换", f"已转换 {converted} 个文件到：\n{output_dir}")

    def batch_rotate(clockwise=True):
        paths = _get_selected_images()
        if not paths: messagebox.showinfo("批量旋转", "请先选中一个或多个图片。"); return
        if not messagebox.askyesno("批量旋转", f"确定要{'顺时针' if clockwise else '逆时针'}旋转 {len(paths)} 个图片吗？\n\n此操作会直接覆盖原文件。"): return
        angle = -90 if clockwise else 90; failed = []; done = 0
        for path in paths:
            try:
                with Image.open(path) as image:
                    rotated = image.rotate(angle, expand=True); rotated.save(path)
                done += 1
            except (OSError, ValueError) as error: failed.append(f"{os.path.basename(path)}: {error}")
        if failed: messagebox.showwarning("部分旋转失败", "\n".join(failed))
        for path in paths: image_cache.pop(path, None); thumbnail_cache.pop(path, None)
        load_folder(current_folder) if current_folder else load_drives()
        if done: messagebox.showinfo("批量旋转", f"已旋转 {done} 个图片。")

    def batch_flip(horizontal=True):
        paths = _get_selected_images()
        if not paths: messagebox.showinfo("批量翻转", "请先选中一个或多个图片。"); return
        direction = "水平" if horizontal else "垂直"
        if not messagebox.askyesno("批量翻转", f"确定要{direction}翻转 {len(paths)} 个图片吗？\n\n此操作会直接覆盖原文件。"): return
        method = Image.Transpose.FLIP_LEFT_RIGHT if horizontal else Image.Transpose.FLIP_TOP_BOTTOM; failed = []; done = 0
        for path in paths:
            try:
                with Image.open(path) as image: image.transpose(method).save(path)
                done += 1
            except (OSError, ValueError) as error: failed.append(f"{os.path.basename(path)}: {error}")
        if failed: messagebox.showwarning("部分翻转失败", "\n".join(failed))
        for path in paths: image_cache.pop(path, None); thumbnail_cache.pop(path, None)
        load_folder(current_folder) if current_folder else load_drives()
        if done: messagebox.showinfo("批量翻转", f"已翻转 {done} 个图片。")

    def get_folder_thumbnail(folder_path):
        if folder_path in folder_thumbnail_cache: return folder_thumbnail_cache[folder_path]
        try: image_paths_in_folder = sorted(entry.path for entry in os.scandir(folder_path) if entry.is_file() and os.path.splitext(entry.name)[1].lower() in {".jpg", ".jpeg", ".png", ".gif", ".bmp"})
        except OSError: return ""
        for photo_path in image_paths_in_folder:
            thumbnail = get_thumbnail(photo_path)
            if thumbnail: folder_thumbnail_cache[folder_path] = thumbnail; return thumbnail
        return ""

    def ensure_explorer_image(photo_path):
        for item_id in explorer.get_children():
            item_path, item_kind = explorer.item(item_id, "values")
            if item_kind == "image" and os.path.abspath(item_path) == os.path.abspath(photo_path): return
        item_id = explorer.insert("", "end", text=os.path.basename(photo_path), image=get_thumbnail(photo_path), values=(photo_path, "image"))
        explorer.see(item_id)

    def select_explorer_image(photo_path):
        for item_id in explorer.get_children():
            item_values = explorer.item(item_id, "values")
            if len(item_values) >= 2 and item_values[1] == "image" and os.path.abspath(item_values[0]) == os.path.abspath(photo_path):
                explorer.selection_set(item_id); explorer.focus(item_id); explorer.see(item_id); return

    def ensure_recent_image(photo_path):
        if not remember_recent: update_recent_clear_button(); return
        if photo_path in recent_paths:
            recent_list.selection_set(recent_item_ids[recent_paths.index(photo_path)]); return
        recent_paths.append(photo_path)
        recent_item_ids.append(recent_list.insert("", "end", image=get_thumbnail(photo_path), text=os.path.basename(photo_path), values=(photo_path, "image")))
        recent_list.selection_set(recent_item_ids[-1]); update_recent_clear_button()

    def update_recent_clear_button():
        if clear_recent_button is not None:
            state = tk.NORMAL if remember_recent and recent_paths else tk.DISABLED
            clear_recent_button.configure(state=state)

    def load_recent_images():
        if not remember_recent: return
        for recent_path in settings.get("recent_paths", []):
            if not os.path.isfile(recent_path) or recent_path in recent_paths: continue
            recent_paths.append(recent_path)
            recent_item_ids.append(recent_list.insert("", "end", image=get_thumbnail(recent_path), text=os.path.basename(recent_path), values=(recent_path, "image")))
        update_recent_clear_button()

    def save_settings():
        try:
            os.makedirs(os.path.dirname(config_path), exist_ok=True)
            with open(config_path, "w", encoding="utf-8") as config_file:
                json.dump({"show_drives": show_drives, "show_folders": show_folders, "show_onedrive": cloud_onedrive_preference, "show_icloud": cloud_icloud_preference, "startup_folder": startup_folder, "remember_recent": remember_recent, "close_all_action": close_all_action, "warn_before_close_all": warn_before_close_all, "fullscreen_mode": fullscreen_mode, "maximized_mode": maximized_mode, "show_startup_tip": show_startup_tip, "recent_paths": recent_paths if remember_recent else [], "favorite_paths": favorite_paths, "favorite_tags": favorite_tags, "left_sidebar_visible": left_sidebar_visible, "right_sidebar_visible": right_sidebar_visible, "favorites_visible": favorites_visible, "memory_monitor_enabled": memory_monitor_enabled, "memory_limit_percent": memory_limit_percent, "theme_mode": theme_mode, "slideshow_interval": slideshow_interval, "slideshow_random": slideshow_random, "slideshow_loop": slideshow_loop, "folder_sort_mode": folder_sort_mode, "shortcuts": shortcuts, "accent_color": settings.get("accent_color", "#3b82f6")}, config_file, ensure_ascii=False, indent=2)
        except OSError: pass

    def open_recent_image(event):
        item_id = recent_list.identify_row(event.y)
        if item_id:
            recent_list.selection_set(item_id); item_values = recent_list.item(item_id, "values")
            if not item_values: return
            photo_path = item_values[0]
            if not os.path.isfile(photo_path): messagebox.showwarning("文件不存在", f"最近打开的文件已不存在：\n{photo_path}"); return
            photo_folder = os.path.dirname(os.path.abspath(photo_path))
            if current_folder != photo_folder: load_folder(photo_folder)
            add_images([photo_path])
            if photo_path in image_paths: show_image(image_paths.index(photo_path))

    def remove_recent_image():
        selection = recent_list.selection()
        if not selection: return
        item_id = selection[0]; item_values = recent_list.item(item_id, "values")
        if not item_values: return
        photo_path = item_values[0]
        if photo_path in recent_paths: recent_paths.remove(photo_path)
        recent_item_ids[:] = [item for item in recent_item_ids if item != item_id]; recent_list.delete(item_id)
        save_settings(); update_recent_clear_button()

    def clear_recent_images():
        if not recent_paths: return
        if not messagebox.askyesno("清空最近打开", "确定要删除全部最近打开记录吗？"): return
        recent_paths.clear(); recent_item_ids.clear(); recent_list.delete(*recent_list.get_children()); save_settings(); update_recent_clear_button()

    def show_about():
        about_win = tk.Toplevel(root); about_win.title("关于"); about_win.geometry("320x240"); about_win.resizable(False, False); about_win.transient(root); about_win.grab_set()
        set_window_icon(about_win)
        about_win.update_idletasks(); width = 320; height = 240; x = (about_win.winfo_screenwidth() // 2) - (width // 2); y = (about_win.winfo_screenheight() // 2) - (height // 2)
        about_win.geometry(f'{width}x{height}+{x}+{y}')
        frame = tk.Frame(about_win, bg=colors["bg"], padx=20, pady=20); frame.pack(fill="both", expand=True)
        tk.Label(frame, text="多功能照片查看器", font=("Microsoft YaHei UI", 14, "bold"), bg=colors["bg"], fg=colors["text"]).pack(pady=(0, 10))
        tk.Label(frame, text="版本：3.1.8", font=default_font, bg=colors["bg"], fg=colors["accent"]).pack(pady=2)
        tk.Label(frame, text="作者：DevinChang", font=default_font, bg=colors["bg"], fg=colors["text"]).pack(pady=2)
        github_label = tk.Label(frame, text="GitHub 项目地址", font=default_font, bg=colors["bg"], fg="#06c", cursor="hand2"); github_label.pack()
        github_label.bind("<Button-1>", lambda event: webbrowser.open("https://github.com/DevinChang2026/DC-Photo-Viewer"))
        ttk.Button(about_win, text="确定", command=about_win.destroy).pack(side="bottom", pady=10)

    def show_startup_tip_window():
        nonlocal show_startup_tip
        if not show_startup_tip: return
        tip = tk.Toplevel(root); tip.title("欢迎使用 DC 照片查看器"); tip.configure(bg=colors["bg"]); tip.resizable(False, False); tip.transient(root)
        set_window_icon(tip)
        tip_width, tip_height = 480, 460
        tip.geometry(f"{tip_width}x{tip_height}+{(tip.winfo_screenwidth() - tip_width) // 2}+{(tip.winfo_screenheight() - tip_height) // 2}")
        header = tk.Frame(tip, bg=colors["accent"], height=88); header.pack(fill="x"); header.pack_propagate(False)
        tk.Label(header, text="DC 照片查看器", font=("Microsoft YaHei UI", 18, "bold"), bg=colors["accent"], fg="#ffffff").pack(anchor="w", padx=22, pady=(16, 0))
        tk.Label(header, text="版本 3.1.8  ·  快速、清晰、好用", font=("Microsoft YaHei UI", 10), bg=colors["accent"], fg="#e8f0ff").pack(anchor="w", padx=22, pady=(2, 0))
        body = tk.Frame(tip, bg=colors["bg"]); body.pack(fill="both", expand=True, padx=22, pady=14)
        tips = [
            "拖拽图片到窗口即可快速打开，左侧可浏览磁盘与文件夹",
            "右键图片可旋转、裁剪、加滤镜、加水印、压缩、导出 PDF",
            "Ctrl + 滚轮缩放，Ctrl+←/→ 切换图片，F5 播放幻灯片",
            "幻灯片播放时会自动隐藏界面并全屏展示图片",
            "设置 → 系统 可查看详细的电脑与软件运行信息",
        ]
        for tip_line in tips:
            row = tk.Frame(body, bg=colors["bg"]); row.pack(fill="x", pady=5)
            tk.Label(row, text="●", bg=colors["bg"], fg=colors["accent"], font=("Microsoft YaHei UI", 9)).pack(side="left", anchor="n", padx=(0, 8))
            tk.Label(row, text=tip_line, bg=colors["bg"], fg=colors["text"], font=default_font, wraplength=390, justify="left").pack(side="left", anchor="w")
        keep_var = tk.BooleanVar(value=show_startup_tip)
        tk.Checkbutton(body, text="下次启动时继续显示此提示", variable=keep_var, bg=colors["bg"], fg=colors["text_dim"], activebackground=colors["bg"], activeforeground=colors["text"], selectcolor=colors["panel"]).pack(anchor="w", pady=(8, 0))
        def close_tip():
            nonlocal show_startup_tip
            show_startup_tip = keep_var.get(); save_settings(); tip.destroy()
        start_button = ttk.Button(tip, text="开始使用", command=close_tip); start_button.pack(side="bottom", pady=(0, 16))
        tip.bind("<Return>", lambda event: close_tip()); tip.bind("<KP_Enter>", lambda event: close_tip()); tip.bind("<Escape>", lambda event: close_tip())
        tip.protocol("WM_DELETE_WINDOW", close_tip); tip.grab_set(); start_button.focus_set(); tip.focus_force()

    def open_cache_cleanup_window():
        cleanup_win = tk.Toplevel(root); cleanup_win.title("清理缓存"); cleanup_win.configure(bg=colors["bg"]); cleanup_win.geometry("500x240"); cleanup_win.resizable(False, False); cleanup_win.transient(root)
        set_window_icon(cleanup_win)
        tk.Label(cleanup_win, text="清理缓存", font=("Microsoft YaHei UI", 14, "bold"), bg=colors["bg"], fg=colors["text"]).pack(anchor="w", padx=20, pady=(16, 4))
        tk.Label(cleanup_win, text="将清理缩略图、图标、云盘图标及临时文件缓存；不会删除 OneDrive / iCloud 同步目录中的文件。", bg=colors["bg"], fg=colors["text_dim"], wraplength=460, justify="left").pack(anchor="w", padx=20)
        status_var = tk.StringVar(value="准备清理…")
        tk.Label(cleanup_win, textvariable=status_var, bg=colors["bg"], fg=colors["text"], anchor="w").pack(fill="x", padx=20, pady=(14, 6))
        progress_bar = ttk.Progressbar(cleanup_win, maximum=100, mode="determinate"); progress_bar.pack(fill="x", padx=20, pady=(0, 12))
        close_button = ttk.Button(cleanup_win, text="关闭", command=cleanup_win.destroy, state=tk.DISABLED); close_button.pack(side="bottom", pady=(0, 14))
        cloud_icon_dir = os.path.join(os.path.dirname(config_path), "cloud_icons")
        def remove_file(path):
            try:
                if os.path.isfile(path): os.remove(path); return 1
            except OSError: pass
            return 0
        def clear_dir(path):
            try:
                if os.path.isdir(path):
                    shutil.rmtree(path, ignore_errors=True); return 1
            except OSError: pass
            return 0
        tasks = [
            ("缩略图缓存", lambda: thumbnail_cache.clear()),
            ("文件夹缩略图缓存", lambda: folder_thumbnail_cache.clear()),
            ("临时加载状态", lambda: load_states.clear()),
            ("临时壁纸文件", lambda: remove_file(os.path.join(tempfile.gettempdir(), "dc_photo_viewer_wallpaper.jpg"))),
        ]
        total_tasks = len(tasks)
        def run_task(index=0):
            if not cleanup_win.winfo_exists(): return
            if index >= total_tasks:
                progress_bar["value"] = 100; status_var.set("清理完成 · 100% · ETA: 0.0 秒"); close_button.configure(state=tk.NORMAL); return
            task_name, task_action = tasks[index]
            try: task_action()
            except Exception: pass
            progress = int((index + 1) / total_tasks * 100)
            remaining = (total_tasks - index - 1) * 0.18
            progress_bar["value"] = progress
            status_var.set(f"正在清理：{task_name}… {progress}% · ETA: {remaining:.1f} 秒")
            cleanup_win.after(180, lambda: run_task(index + 1))
        cleanup_win.after(100, run_task)

    def open_settings():
        nonlocal show_drives, show_folders, show_onedrive, show_icloud, cloud_onedrive_preference, cloud_icloud_preference, startup_folder, folder_icon_path, drive_icon_path, remember_recent, close_all_action, warn_before_close_all, fullscreen_mode, maximized_mode, show_startup_tip, settings_window
        if settings_window is not None and settings_window.winfo_exists(): settings_window.deiconify(); settings_window.lift(); settings_window.focus_force(); return
        settings_window = tk.Toplevel(root); settings_window.title("设置"); settings_window.configure(bg=colors["bg"])
        set_window_icon(settings_window)
        settings_height = min(1000, max(760, root.winfo_screenheight() - 80)); settings_window.geometry(f"600x{settings_height}"); 
        settings_window.minsize(600, 400)  # 把最小宽度改小，防止大缩放时撑爆
        settings_window.resizable(True, True)
        settings_window.focus_force()
        settings_window.transient(root)
        settings_window.grab_set(); 
        settings_window.lift()
        settings_window.focus_force()
        show_drives_var = tk.BooleanVar(value=show_drives); show_folders_var = tk.BooleanVar(value=show_folders); show_onedrive_var = tk.BooleanVar(value=show_onedrive); show_icloud_var = tk.BooleanVar(value=show_icloud)
        remember_recent_var = tk.BooleanVar(value=remember_recent); warn_before_close_all_var = tk.BooleanVar(value=warn_before_close_all); fullscreen_var = tk.BooleanVar(value=fullscreen_mode); maximized_var = tk.BooleanVar(value=maximized_mode); show_startup_tip_var = tk.BooleanVar(value=show_startup_tip)
        close_all_action_var = tk.StringVar(value=close_all_action); startup_folder_var = tk.StringVar(value=startup_folder or "启动时显示磁盘"); folder_icon_var = tk.StringVar(value=folder_icon_path); drive_icon_var = tk.StringVar(value=drive_icon_path)
        memory_monitor_var = tk.BooleanVar(value=memory_monitor_enabled); memory_limit_var = tk.StringVar(value=str(memory_limit_percent)); theme_mode_var = tk.StringVar(value=theme_mode)
        accent_color_var = tk.StringVar(value=settings.get("accent_color", "#3b82f6")); is_accent_synced = tk.BooleanVar(value=settings.get("accent_synced", True))
        slideshow_interval_var = tk.StringVar(value=str(slideshow_interval // 1000)); slideshow_random_var = tk.BooleanVar(value=slideshow_random); slideshow_loop_var = tk.BooleanVar(value=slideshow_loop)
        settings_notebook = ttk.Notebook(settings_window); settings_notebook.pack(fill="both", expand=True, padx=12, pady=12)
        general_tab_container = tk.Frame(settings_notebook, bg=colors["bg"]); general_canvas = tk.Canvas(general_tab_container, highlightthickness=0, bg=colors["panel"]); general_scrollbar = ttk.Scrollbar(general_tab_container, orient="vertical", command=general_canvas.yview)
        general_canvas.configure(yscrollcommand=general_scrollbar.set); general_scrollbar.pack(side="right", fill="y"); general_canvas.pack(side="left", fill="both", expand=True)
        general_tab = tk.Frame(general_canvas, bg=colors["panel"]); general_window_id = general_canvas.create_window((0, 0), window=general_tab, anchor="nw")
        def resize_general_content(event): general_canvas.itemconfigure(general_window_id, width=event.width); general_canvas.configure(scrollregion=general_canvas.bbox("all"))
        general_tab.bind("<Configure>", resize_general_content); general_canvas.bind("<Configure>", resize_general_content)
        shortcut_tab = tk.Frame(settings_notebook); settings_notebook.add(general_tab_container, text="常规设置"); settings_notebook.add(shortcut_tab, text="快捷键编辑")
        tk.Label(shortcut_tab, text="点击下表任意一行，再按下新的按键组合即可修改", font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w", padx=16, pady=(16, 4))
        tk.Label(shortcut_tab, text="按 Esc 取消录制；右键某行可恢复该项默认值", font=("Microsoft YaHei UI", 9), foreground="#666").pack(anchor="w", padx=16, pady=(0, 10))
        shortcut_bottom_bar = tk.Frame(shortcut_tab); shortcut_bottom_bar.pack(side="bottom", fill="x", padx=16, pady=(4, 12))
        shortcut_tree_frame = tk.Frame(shortcut_tab); shortcut_tree_frame.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        shortcut_tree = ttk.Treeview(shortcut_tree_frame, columns=("action", "key"), show="headings", height=8, style="Shortcut.Treeview"); shortcut_tree.heading("action", text="功能"); shortcut_tree.heading("key", text="当前快捷键"); shortcut_tree.column("action", width=280, anchor="w"); shortcut_tree.column("key", width=200, anchor="w")
        shortcut_scrollbar = ttk.Scrollbar(shortcut_tree_frame, orient="vertical", command=shortcut_tree.yview); shortcut_tree.configure(yscrollcommand=shortcut_scrollbar.set); shortcut_scrollbar.pack(side="right", fill="y"); shortcut_tree.pack(side="left", fill="both", expand=True)
        shortcut_tree_items = {}
        def refresh_shortcut_tree():
            for item_id in list(shortcut_tree_items.values()): shortcut_tree.delete(item_id)
            shortcut_tree_items.clear()
            for shortcut_id in shortcut_registry:
                entry_info = shortcut_registry[shortcut_id]; current_seq = get_shortcut_sequence(shortcut_id); current_text = shortcut_seq_to_text(current_seq) if current_seq else "（未设置）"
                item_id = shortcut_tree.insert("", "end", values=(entry_info["name"], current_text)); shortcut_tree_items[shortcut_id] = item_id
        def record_shortcut(shortcut_id):
            entry_info = shortcut_registry[shortcut_id]; recorder = tk.Toplevel(settings_window); recorder.title("修改快捷键"); recorder.geometry("420x160"); recorder.resizable(False, False); recorder.transient(settings_window); recorder.grab_set()
            tk.Label(recorder, text=f"正在为「{entry_info['name']}」录制快捷键", font=("Microsoft YaHei UI", 11, "bold")).pack(pady=(18, 8)); tk.Label(recorder, text="请按下新的按键组合（如 Ctrl+Shift+S）……", foreground="#666").pack(pady=4)
            record_result = [""]
            def on_key(event):
                keysym = event.keysym
                if keysym == "Escape": record_result[0] = ""; recorder.destroy(); return "break"
                modifiers = []
                if event.state & 0x0004: modifiers.append("Control")
                if event.state & 0x20000: modifiers.append("Alt")
                if event.state & 0x0001: modifiers.append("Shift")
                if event.state & 0x0008: modifiers.append("Meta")
                if keysym in ("Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L", "Shift_R", "Super_L", "Super_R"): return "break"
                if len(keysym) == 1: key_token = keysym.lower()
                else: key_token = keysym
                seq_parts = modifiers + [key_token]; record_result[0] = "<" + "-".join(seq_parts) + ">"; recorder.destroy(); return "break"
            recorder.bind("<KeyPress>", on_key); recorder.focus_force(); recorder.wait_window(); new_seq = record_result[0]
            if new_seq == "": return
            for other_id in shortcut_registry:
                if other_id == shortcut_id: continue
                if get_shortcut_sequence(other_id) == new_seq: messagebox.showwarning("快捷键冲突", f"该按键组合已分配给「{shortcut_registry[other_id]['name']}」。\n请重新选择其他组合。", parent=settings_window); return
            shortcuts[shortcut_id] = new_seq; apply_shortcut_binding(shortcut_id, new_seq); refresh_shortcut_tree()
        def reset_shortcut_to_default(shortcut_id):
            entry_info = shortcut_registry[shortcut_id]; shortcuts[shortcut_id] = entry_info["default"]; apply_shortcut_binding(shortcut_id, entry_info["default"]); refresh_shortcut_tree()
        def reset_all_shortcuts():
            if not messagebox.askyesno("恢复默认", "确定要恢复所有快捷键为默认值吗？", parent=settings_window): return
            for shortcut_id in shortcut_registry: shortcuts[shortcut_id] = shortcut_registry[shortcut_id]["default"]; apply_shortcut_binding(shortcut_id, shortcut_registry[shortcut_id]["default"])
            refresh_shortcut_tree()
        def on_shortcut_tree_click(event):
            item_id = shortcut_tree.identify_row(event.y)
            if not item_id: return
            for shortcut_id, tree_item in shortcut_tree_items.items():
                if tree_item == item_id: record_shortcut(shortcut_id); break
        def on_shortcut_tree_right_click(event):
            item_id = shortcut_tree.identify_row(event.y)
            if not item_id: return
            for shortcut_id, tree_item in shortcut_tree_items.items():
                if tree_item == item_id:
                    shortcut_tree.selection_set(item_id); reset_menu = tk.Menu(shortcut_tab, tearoff=False)
                    reset_menu.add_command(label="恢复该项默认值", command=lambda sid=shortcut_id: reset_shortcut_to_default(sid)); reset_menu.post(event.x_root, event.y_root); break
        shortcut_tree.bind("<ButtonRelease-1>", on_shortcut_tree_click); shortcut_tree.bind("<Button-3>", on_shortcut_tree_right_click)
        ttk.Button(shortcut_bottom_bar, text="恢复全部默认", command=reset_all_shortcuts).pack(side="left"); refresh_shortcut_tree()
        system_tab = tk.Frame(settings_notebook); settings_notebook.add(system_tab, text="系统监测")
        system_bottom_bar = tk.Frame(system_tab); system_bottom_bar.pack(side="bottom", fill="x", padx=16, pady=(4, 12))
        system_canvas = tk.Canvas(system_tab, highlightthickness=0, bg=colors["panel"]); system_scrollbar = ttk.Scrollbar(system_tab, orient="vertical", command=system_canvas.yview)
        system_canvas.configure(yscrollcommand=system_scrollbar.set); system_scrollbar.pack(side="right", fill="y", padx=(0, 8), pady=8); system_canvas.pack(side="left", fill="both", expand=True, padx=(12, 0), pady=8)
        system_info_frame = tk.Frame(system_canvas, bg=colors["panel"]); system_window_id = system_canvas.create_window((0, 0), window=system_info_frame, anchor="nw")
        def resize_system_content(event=None):
            system_canvas.itemconfigure(system_window_id, width=max(300, system_canvas.winfo_width())); system_canvas.configure(scrollregion=system_canvas.bbox("all"))
        system_info_frame.bind("<Configure>", resize_system_content); system_canvas.bind("<Configure>", resize_system_content)
        def add_system_row(container, title, value):
            row = tk.Frame(container, bg=colors["panel"]); row.pack(fill="x", padx=14, pady=4)
            tk.Label(row, text=title, width=15, anchor="w", bg=colors["panel"], fg=colors["text_dim"], font=default_font).pack(side="left")
            value_label = tk.Label(row, text=value, anchor="w", justify="left", bg=colors["panel"], fg=colors["text"], font=default_font, wraplength=380)
            value_label.pack(side="left", fill="x", expand=True); return value_label
        def add_system_section(container, title):
            section = tk.Frame(container, bg=colors["panel"]); section.pack(fill="x", padx=14, pady=(12, 2))
            tk.Label(section, text=title, bg=colors["panel"], fg=colors["accent"], font=bold_font).pack(anchor="w")
            tk.Frame(section, bg=colors["border"], height=1).pack(fill="x", pady=(4, 0))
        live_memory_labels = {}
        def build_system_info():
            for child in system_info_frame.winfo_children(): child.destroy()
            live_memory_labels.clear()
            add_system_section(system_info_frame, "软件信息")
            add_system_row(system_info_frame, "软件名称", "DC 多功能照片查看器"); add_system_row(system_info_frame, "软件版本", "3.1.8")
            add_system_row(system_info_frame, "Python 版本", platform.python_version()); add_system_row(system_info_frame, "Pillow 版本", Image.__version__)
            add_system_row(system_info_frame, "Tk 版本", str(root.tk.call("info", "patchlevel"))); add_system_row(system_info_frame, "界面主题", {"dark": "深色", "light": "浅色"}.get(theme_mode, "跟随系统"))
            add_system_row(system_info_frame, "配置文件", config_path)
            add_system_section(system_info_frame, "系统信息")
            add_system_row(system_info_frame, "操作系统", get_system_version()); add_system_row(system_info_frame, "系统架构", f"{platform.machine()} · {platform.architecture()[0]}")
            add_system_row(system_info_frame, "计算机名", platform.node()); add_system_row(system_info_frame, "当前用户", os.environ.get("USERNAME", "未知"))
            add_system_row(system_info_frame, "DirectX 版本", get_directx_version()); add_system_row(system_info_frame, "屏幕分辨率", f"{root.winfo_screenwidth()} × {root.winfo_screenheight()} 像素")
            add_system_section(system_info_frame, "硬件信息")
            add_system_row(system_info_frame, "处理器", get_cpu_name()); add_system_row(system_info_frame, "逻辑处理器", f"{os.cpu_count() or '未知'} 线程")
            features = get_cpu_features(); add_system_row(system_info_frame, "CPU 解码支持", "、".join(features) if features else "未检测到")
            mem_info = get_memory_info()
            if mem_info:
                total_phys, avail_phys, mem_load = mem_info; used_phys = total_phys - avail_phys
                live_memory_labels["physical"] = add_system_row(system_info_frame, "物理内存", f"共 {format_bytes(total_phys)} · 已用 {format_bytes(used_phys)} ({mem_load}%) · 可用 {format_bytes(avail_phys)}")
            else: add_system_row(system_info_frame, "物理内存", "未检测到")
            live_memory_labels["app"] = add_system_row(system_info_frame, "本软件内存占用", f"{get_memory_usage_percent():.2f}%")
            gpus = get_gpus()
            if gpus:
                for index, (name, vram) in enumerate(gpus, 1): add_system_row(system_info_frame, f"显卡 {index}", name); add_system_row(system_info_frame, f"显卡 {index} 显存", format_bytes(vram))
            else: add_system_row(system_info_frame, "显卡", "未检测到")
            add_system_section(system_info_frame, "WinSAT 性能评分")
            winsat_scores = get_winsat_scores()
            if winsat_scores:
                def format_winsat_score(score_key):
                    score_value = winsat_scores.get(score_key)
                    try: return f"{float(score_value):.1f} 分"
                    except (TypeError, ValueError): return "未提供"
                add_system_row(system_info_frame, "基础分数", format_winsat_score("WinSPRLevel") + "（取各项最低分）")
                add_system_row(system_info_frame, "处理器 (CPU)", format_winsat_score("CPUScore"))
                add_system_row(system_info_frame, "内存 (RAM)", format_winsat_score("MemoryScore"))
                add_system_row(system_info_frame, "显卡 (2D/Aero)", format_winsat_score("GraphicsScore"))
                add_system_row(system_info_frame, "游戏图形 (3D)", format_winsat_score("D3DScore"))
                add_system_row(system_info_frame, "主硬盘", format_winsat_score("DiskScore"))
                add_system_row(system_info_frame, "评分来源", "Windows 系统评估工具 WinSAT（可在命令提示符运行 winsat formal 更新）")
            else:
                add_system_row(system_info_frame, "WinSAT 评分", "未检测到系统评分（可在命令提示符以管理员身份运行 winsat formal 生成）")
            resize_system_content()
        def refresh_live_memory():
            if settings_window is None or not settings_window.winfo_exists(): return
            mem_info = get_memory_info()
            if mem_info and "physical" in live_memory_labels:
                total_phys, avail_phys, mem_load = mem_info; used_phys = total_phys - avail_phys
                live_memory_labels["physical"].configure(text=f"共 {format_bytes(total_phys)} · 已用 {format_bytes(used_phys)} ({mem_load}%) · 可用 {format_bytes(avail_phys)}")
            if "app" in live_memory_labels: live_memory_labels["app"].configure(text=f"{get_memory_usage_percent():.2f}%")
            settings_window.after(2000, refresh_live_memory)
        def scroll_settings_wheel(event):
            try: hovered_widget = root.winfo_containing(event.x_root, event.y_root)
            except (tk.TclError, KeyError): return
            widget = hovered_widget
            while widget is not None:
                if widget is system_canvas: system_canvas.yview_scroll(int(-event.delta / 120) * 3, "units"); return "break"
                if widget is general_canvas: general_canvas.yview_scroll(int(-event.delta / 120) * 3, "units"); return "break"
                widget = getattr(widget, "master", None)
        settings_window.bind_all("<MouseWheel>", scroll_settings_wheel)
        ttk.Button(system_bottom_bar, text="重新检测", command=build_system_info).pack(side="left")
        ttk.Button(system_bottom_bar, text="刷新内存数据", command=refresh_live_memory).pack(side="left", padx=(8, 0))
        build_system_info(); settings_window.after(2000, refresh_live_memory)
        tk.Label(general_tab, text="外观").pack(anchor="w", padx=16, pady=(16, 8)); theme_row = tk.Frame(general_tab); theme_row.pack(fill="x", padx=16)
        tk.Radiobutton(theme_row, text="深色", variable=theme_mode_var, value="dark", command=lambda: apply_theme("dark")).pack(side="left")
        tk.Radiobutton(theme_row, text="浅色", variable=theme_mode_var, value="light", command=lambda: apply_theme("light")).pack(side="left", padx=(12, 0))
        tk.Radiobutton(theme_row, text="跟随系统", variable=theme_mode_var, value="system", command=lambda: apply_theme("system")).pack(side="left", padx=(12, 0))
        accent_row = tk.Frame(general_tab); accent_row.pack(fill="x", padx=16, pady=(8, 0)); tk.Label(accent_row, text="主题强调色").pack(side="left")
        def choose_color():
            from tkinter import colorchooser
            color = colorchooser.askcolor(title="选择主题色", initialcolor=accent_color_var.get())[1]
            if color: accent_color_var.set(color); apply_theme(theme_mode_var.get(), color)
        ttk.Button(accent_row, text="选择颜色", command=choose_color).pack(side="left", padx=(8, 0)); tk.Checkbutton(accent_row, text="跟随系统/深色模式", variable=is_accent_synced).pack(side="left", padx=(12, 0))
        tk.Label(general_tab, text="文件浏览器显示设置").pack(anchor="w", padx=16, pady=(16, 8))
        tk.Checkbutton(general_tab, text="显示磁盘", variable=show_drives_var).pack(anchor="w", padx=16); tk.Checkbutton(general_tab, text="显示文件夹", variable=show_folders_var).pack(anchor="w", padx=16)
        tk.Checkbutton(general_tab, text="显示 OneDrive", variable=show_onedrive_var, state=tk.NORMAL if cloud_settings_unlocked else tk.DISABLED).pack(anchor="w", padx=16)
        tk.Checkbutton(general_tab, text="显示 iCloud", variable=show_icloud_var, state=tk.NORMAL if cloud_settings_unlocked else tk.DISABLED).pack(anchor="w", padx=16)
        tk.Checkbutton(general_tab, text="记录最近打开", variable=remember_recent_var).pack(anchor="w", padx=16); tk.Checkbutton(general_tab, text="关闭多个标签页前提示", variable=warn_before_close_all_var).pack(anchor="w", padx=16)
        tk.Checkbutton(general_tab, text="启动时全屏", variable=fullscreen_var).pack(anchor="w", padx=16); tk.Checkbutton(general_tab, text="启动时最大化", variable=maximized_var).pack(anchor="w", padx=16); tk.Checkbutton(general_tab, text="启动时显示提示", variable=show_startup_tip_var).pack(anchor="w", padx=16)
        memory_row = tk.Frame(general_tab); memory_row.pack(fill="x", padx=16, pady=(8, 0)); tk.Checkbutton(memory_row, text="启用内存监控", variable=memory_monitor_var).pack(side="left")
        tk.Label(memory_row, text="，当软件内存占用率超过").pack(side="left"); ttk.Entry(memory_row, textvariable=memory_limit_var, width=5, justify="center").pack(side="left", padx=(4, 0)); tk.Label(memory_row, text="% 时提示关闭").pack(side="left", padx=(4, 0))
        tk.Label(general_tab, text="幻灯片").pack(anchor="w", padx=16, pady=(16, 8)); slideshow_interval_row = tk.Frame(general_tab); slideshow_interval_row.pack(fill="x", padx=16)
        tk.Label(slideshow_interval_row, text="切换间隔").pack(side="left"); ttk.Entry(slideshow_interval_row, textvariable=slideshow_interval_var, width=5, justify="center").pack(side="left", padx=(8, 0)); tk.Label(slideshow_interval_row, text="秒").pack(side="left", padx=(4, 0))
        tk.Checkbutton(general_tab, text="随机播放", variable=slideshow_random_var).pack(anchor="w", padx=16); tk.Checkbutton(general_tab, text="循环播放", variable=slideshow_loop_var).pack(anchor="w", padx=16)
        close_action_row = tk.Frame(general_tab); close_action_row.pack(fill="x", padx=16, pady=(8, 0)); tk.Label(close_action_row, text="关闭全部标签后", width=16, anchor="w").pack(side="left")
        ttk.Combobox(close_action_row, textvariable=close_all_action_var, values=("主页", "退出"), state="readonly", width=10).pack(side="left")
        cache_row = tk.Frame(general_tab); cache_row.pack(fill="x", padx=16, pady=(16, 0))
        tk.Label(cache_row, text="缓存管理").pack(side="left")
        ttk.Button(cache_row, text="清理缓存…", command=open_cache_cleanup_window).pack(side="left", padx=(8, 0))
        button_row = tk.Frame(general_tab); button_row.pack(side="bottom", fill="x", padx=16, pady=16)
        def close_settings():
            nonlocal settings_window
            try: settings_window.unbind_all("<MouseWheel>")
            except (tk.TclError, AttributeError): pass
            if settings_window is not None and settings_window.winfo_exists(): settings_window.grab_release(); settings_window.destroy()
            settings_window = None
        def apply_settings():
            nonlocal show_drives, show_folders, show_onedrive, show_icloud, cloud_onedrive_preference, cloud_icloud_preference, startup_folder, remember_recent, close_all_action, warn_before_close_all, fullscreen_mode, maximized_mode, show_startup_tip, memory_monitor_enabled, memory_limit_percent, slideshow_interval, slideshow_random, slideshow_loop
            was_onedrive = show_onedrive; was_icloud = show_icloud
            new_onedrive = show_onedrive_var.get(); new_icloud = show_icloud_var.get()
            for cloud_kind, cloud_name, was_enabled, new_enabled, cloud_var in (("onedrive", "OneDrive", was_onedrive, new_onedrive, show_onedrive_var), ("icloud", "iCloud", was_icloud, new_icloud, show_icloud_var)):
                if new_enabled and not was_enabled:
                    if not messagebox.askokcancel("启用云盘显示", f"启用 {cloud_name} 后可能会在本地产生缓存文件，是否继续？", parent=settings_window):
                        new_enabled = False; cloud_var.set(False)
                    else:
                        icon_path, download_error = download_cloud_icon(cloud_kind)
                        if download_error: messagebox.showwarning("图标下载失败", f"{cloud_name} 图标下载失败：{download_error}\n将使用内置默认图标。", parent=settings_window)
            show_drives = show_drives_var.get(); show_folders = show_folders_var.get(); show_onedrive = new_onedrive; show_icloud = new_icloud
            if cloud_settings_unlocked: cloud_onedrive_preference = show_onedrive; cloud_icloud_preference = show_icloud
            remember_recent = remember_recent_var.get(); warn_before_close_all = warn_before_close_all_var.get(); fullscreen_mode = fullscreen_var.get(); maximized_mode = maximized_var.get(); show_startup_tip = show_startup_tip_var.get(); close_all_action = close_all_action_var.get(); memory_monitor_enabled = memory_monitor_var.get()
            try: memory_limit_percent = max(1, min(100, int(float(memory_limit_var.get()))))
            except (TypeError, ValueError): memory_limit_percent = 50
            try: slideshow_interval = max(1, min(3600, int(float(slideshow_interval_var.get())))) * 1000
            except (TypeError, ValueError): slideshow_interval = 3000
            slideshow_random = slideshow_random_var.get(); slideshow_loop = slideshow_loop_var.get(); apply_theme(theme_mode_var.get(), accent_color_var.get())
            root.attributes("-fullscreen", fullscreen_mode); root.state("zoomed" if maximized_mode else "normal")
            if not remember_recent: recent_paths.clear(); recent_item_ids.clear(); recent_list.delete(*recent_list.get_children())
            update_recent_clear_button()
            selected_folder = startup_folder_var.get(); startup_folder = "" if selected_folder == "启动时显示磁盘" else selected_folder
            if startup_folder and os.path.isdir(startup_folder): load_folder(startup_folder)
            else: load_drives()
            save_settings(); close_settings()
        ttk.Button(button_row, text="应用", width=8, command=apply_settings).pack(side="right"); ttk.Button(button_row, text="取消", width=8, command=close_settings).pack(side="right", padx=(0, 8))
        settings_window.protocol("WM_DELETE_WINDOW", close_settings)

    def load_drives():
        nonlocal current_folder, current_folder_images
        current_folder = ""; current_folder_images = []; address_entry.delete(0, tk.END); address_entry.insert(0, "此电脑"); explorer.delete(*explorer.get_children())
        if not show_drives: update_next_button(); explorer.focus_set(); refresh_breadcrumb(); return
        cloud_locations = []; onedrive_path = find_onedrive_path() or onedrive_root; icloud_path = find_icloud_path() or icloud_root
        if show_onedrive: cloud_locations.append(("OneDrive", onedrive_path if os.path.isdir(onedrive_path) else "", "onedrive"))
        if show_icloud: cloud_locations.append(("iCloud", icloud_path if os.path.isdir(icloud_path) else "", "icloud"))
        for cloud_name, cloud_path, cloud_kind in cloud_locations: explorer.insert("", "end", text=cloud_name, image=get_cloud_icon(cloud_kind), values=(cloud_path, cloud_kind))
        for drive_letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            drive_path = f"{drive_letter}:\\"
            if os.path.isdir(drive_path):
                icon_kind = "system_drive" if f"{drive_letter}:" == system_drive else "drive"
                explorer.insert("", "end", text=f"{drive_letter}:  ", image=get_file_icon(drive_path, icon_kind), values=(drive_path, "folder"))
        if explorer.get_children(): first_item = explorer.get_children()[0]; explorer.selection_set(first_item); explorer.focus(first_item)
        explorer.focus_set(); refresh_breadcrumb()

    def open_onedrive_photo_gallery(cloud_kind="onedrive"):
        provider_name = "OneDrive" if cloud_kind == "onedrive" else "iCloud"
        photo_web_url = "https://onedrive.live.com/photos" if cloud_kind == "onedrive" else "https://www.icloud.com.cn/zh-cn"
        local_folder = find_onedrive_path() if cloud_kind == "onedrive" else find_icloud_path()
        if not local_folder or not os.path.isdir(local_folder):
            if cloud_kind == "onedrive": messagebox.showwarning("未找到 OneDrive", "未检测到本机 OneDrive 同步目录，请先打开并登录 OneDrive 桌面客户端。")
            else: messagebox.showwarning("未找到 iCloud", "未检测到本机 iCloud Drive 同步目录，请先安装并登录 iCloud for Windows。")
            return
        gallery = tk.Toplevel(root); gallery.title(f"{provider_name} 照片缩略图"); gallery.configure(bg=colors["bg"]); gallery.geometry("1220x700"); gallery.transient(root)
        set_window_icon(gallery)
        cache_dir = os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "DC照片查看器", "图片缓存")
        def clear_photo_cache():
            shutil.rmtree(cache_dir, ignore_errors=True)
        def close_gallery():
            clear_photo_cache(); gallery.destroy()
        gallery.protocol("WM_DELETE_WINDOW", close_gallery)
        tk.Label(gallery, text=f"{provider_name} 照片", font=("Microsoft YaHei UI", 14, "bold"), bg=colors["bg"], fg=colors["text"]).pack(anchor="w", padx=16, pady=(14, 2))
        tk.Label(gallery, text=f"请先打开并登录 {provider_name} 客户端；点击缩略图会把图片下载到「图片缓存」文件夹并在该文件夹中打开，关闭本窗口时会自动删除缓存。", bg=colors["bg"], fg=colors["text_dim"]).pack(anchor="w", padx=16, pady=(0, 8))
        control_row = tk.Frame(gallery, bg=colors["bg"]); control_row.pack(fill="x", padx=16, pady=(0, 8))
        ttk.Button(control_row, text=f"打开 {provider_name} 照片网页", command=lambda: webbrowser.open(photo_web_url)).pack(side="left")
        ttk.Button(control_row, text="清理缓存", command=clear_photo_cache).pack(side="left", padx=(8, 0))
        status_var = tk.StringVar(value="正在读取 OneDrive 照片列表…")
        tk.Label(gallery, textvariable=status_var, bg=colors["bg"], fg=colors["text_dim"], anchor="w").pack(fill="x", padx=16, pady=(0, 6))
        canvas_frame = tk.Frame(gallery, bg=colors["bg"]); canvas_frame.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        gallery_canvas = tk.Canvas(canvas_frame, bg=colors["panel"], highlightthickness=0)
        gallery_scrollbar = ttk.Scrollbar(canvas_frame, orient="vertical", command=gallery_canvas.yview)
        gallery_canvas.configure(yscrollcommand=gallery_scrollbar.set); gallery_scrollbar.pack(side="right", fill="y"); gallery_canvas.pack(side="left", fill="both", expand=True)
        grid_frame = tk.Frame(gallery_canvas, bg=colors["panel"]); grid_window = gallery_canvas.create_window((0, 0), window=grid_frame, anchor="nw")
        gallery_canvas.bind("<Configure>", lambda event: gallery_canvas.itemconfigure(grid_window, width=gallery_canvas.winfo_width()))
        grid_frame.bind("<Configure>", lambda event: gallery_canvas.configure(scrollregion=gallery_canvas.bbox("all")))
        def gallery_wheel(event): gallery_canvas.yview_scroll(int(-event.delta / 120) * 3, "units")
        gallery_canvas.bind("<MouseWheel>", gallery_wheel)
        def bind_gallery_wheel(widget):
            widget.bind("<MouseWheel>", gallery_wheel)
        image_extensions = (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp")
        photo_files = []
        for root_dir, dirs, files in os.walk(local_folder):
            dirs[:] = [d for d in dirs if not d.startswith(".")][:20]
            for file_name in files:
                if file_name.lower().endswith(image_extensions):
                    photo_files.append(os.path.join(root_dir, file_name))
                    if len(photo_files) >= 120: break
            if len(photo_files) >= 120: break
        if not photo_files:
            status_var.set("OneDrive 同步目录中没有找到图片文件。"); return
        def use_photo(photo_path):
            try:
                os.makedirs(cache_dir, exist_ok=True)
                cached_path = os.path.join(cache_dir, os.path.basename(photo_path))
                shutil.copy2(photo_path, cached_path)
                load_folder(cache_dir); ensure_folder_tab(cache_dir)
                add_images([cached_path]); show_image(image_paths.index(cached_path))
                status_var.set(f"已下载到「{cache_dir}」并在文件夹中打开；关闭窗口后会删除缓存。")
            except (OSError, ValueError) as error: messagebox.showerror("打开失败", f"无法读取该照片：\n{error}", parent=gallery)
        grid_columns = 5; thumbnail_cache_photos = []
        def add_photo_card(index, photo_path):
            try:
                with Image.open(photo_path) as source_image:
                    source_image.thumbnail((205, 140), Image.Resampling.LANCZOS); thumbnail_photo = ImageTk.PhotoImage(source_image.copy())
            except (OSError, SyntaxError, ValueError): return
            thumbnail_cache_photos.append(thumbnail_photo)
            card = tk.Frame(grid_frame, bg=colors["panel_alt"], highlightbackground=colors["border"], highlightthickness=1)
            row_index, column_index = divmod(index, grid_columns)
            card.grid(row=row_index, column=column_index, padx=10, pady=8, sticky="n")
            image_label = tk.Label(card, image=thumbnail_photo, bg=colors["panel_alt"], cursor="hand2"); image_label.pack(padx=6, pady=(6, 2))
            name_text = os.path.basename(photo_path)
            if len(name_text) > 22: name_text = name_text[:10] + "…" + name_text[-10:]
            name_label = tk.Label(card, text=name_text, bg=colors["panel_alt"], fg=colors["text"], font=("Microsoft YaHei UI", 9), cursor="hand2"); name_label.pack(padx=6, pady=(0, 6))
            for widget in (card, image_label, name_label):
                widget.bind("<Button-1>", lambda event, path=photo_path: use_photo(path)); bind_gallery_wheel(widget)
        def load_next_photo(index=0):
            if not gallery.winfo_exists(): return
            if index >= len(photo_files):
                status_var.set(f"共找到 {len(photo_files)} 张照片，点击缩略图即可下载并打开。"); return
            add_photo_card(index, photo_files[index])
            if index % 4 == 0: status_var.set(f"正在加载缩略图… {index + 1}/{len(photo_files)}")
            gallery.after(1, lambda: load_next_photo(index + 1))
        gallery.after(50, load_next_photo)

    def open_cloud_center(cloud_kind):
        provider_name = "OneDrive" if cloud_kind == "onedrive" else "iCloud"
        login_url = "https://skydrive.live.com/login" if cloud_kind == "onedrive" else "https://www.icloud.com/"
        local_folder = find_onedrive_path() if cloud_kind == "onedrive" else find_icloud_path()
        cloud_win = tk.Toplevel(root); cloud_win.title(f"{provider_name} 云端"); cloud_win.configure(bg=colors["bg"]); cloud_win.geometry("680x540"); cloud_win.transient(root)
        set_window_icon(cloud_win)
        header = tk.Frame(cloud_win, bg=colors["accent"]); header.pack(fill="x")
        tk.Label(header, text=f"{provider_name} 云端文件", font=("Microsoft YaHei UI", 14, "bold"), bg=colors["accent"], fg="#ffffff").pack(anchor="w", padx=16, pady=(12, 2))
        tk.Label(header, text="在浏览器登录后，可尝试在线获取云端文件列表", font=default_font, bg=colors["accent"], fg="#e8f0ff").pack(anchor="w", padx=16, pady=(0, 12))
        tk.Label(cloud_win, text="提示：使用云端列表功能可能会在本地产生缓存文件，可随时在「设置 → 清理缓存」中清理。", bg=colors["bg"], fg=colors["text_dim"], wraplength=640, justify="left").pack(anchor="w", padx=16, pady=(10, 6))
        button_frame = tk.Frame(cloud_win, bg=colors["bg"]); button_frame.pack(fill="x", padx=16, pady=4)
        ttk.Button(button_frame, text=f"打开 {provider_name}", command=lambda: webbrowser.open(login_url)).pack(side="left")
        ttk.Button(button_frame, text="获取云端文件列表", command=lambda: fetch_cloud_list()).pack(side="left", padx=(8, 0))
        ttk.Button(button_frame, text="照片缩略图", command=lambda: open_onedrive_photo_gallery(cloud_kind)).pack(side="left", padx=(8, 0))
        if local_folder and os.path.isdir(local_folder):
            def browse_local():
                cloud_win.destroy(); ensure_folder_tab(local_folder); load_folder(local_folder)
            ttk.Button(button_frame, text="浏览本地同步目录", command=browse_local).pack(side="left", padx=(8, 0))
        status_var = tk.StringVar(value="请先打开登录页面并完成登录，然后点击「获取云端文件列表」。")
        tk.Label(cloud_win, textvariable=status_var, bg=colors["bg"], fg=colors["text_dim"], anchor="w").pack(fill="x", padx=16, pady=(6, 2))
        progress_bar = ttk.Progressbar(cloud_win, maximum=100, mode="determinate"); progress_bar.pack(fill="x", padx=16, pady=(0, 8))
        tree_frame = tk.Frame(cloud_win, bg=colors["bg"]); tree_frame.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        cloud_win.lift(); cloud_win.focus_force()
        cloud_tree = ttk.Treeview(tree_frame, columns=("name", "type", "size", "modified"), show="headings")
        for column_id, column_text, column_width in (("name", "名称", 260), ("type", "类型", 70), ("size", "大小", 90), ("modified", "修改时间", 150)):
            cloud_tree.heading(column_id, text=column_text); cloud_tree.column(column_id, width=column_width, anchor="w")
        cloud_scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=cloud_tree.yview); cloud_tree.configure(yscrollcommand=cloud_scrollbar.set)
        cloud_scrollbar.pack(side="right", fill="y"); cloud_tree.pack(side="left", fill="both", expand=True)
        fetch_state = {"running": False}
        def fetch_cloud_list():
            if fetch_state["running"]: return
            fetch_state["running"] = True; result = {"done": False, "items": [], "error": None, "note": None}
            progress_bar["value"] = 0; status_var.set("正在连接云端服务器…")
            start_time = time.perf_counter()
            def collect_local_items(folder_path):
                items = []
                for entry_name in sorted(os.listdir(folder_path))[:200]:
                    entry_path = os.path.join(folder_path, entry_name)
                    try: entry_stat = os.stat(entry_path)
                    except OSError: continue
                    entry_type = "文件夹" if os.path.isdir(entry_path) else "文件"
                    entry_size = format_bytes(entry_stat.st_size) if entry_type == "文件" else "-"
                    items.append((entry_name, entry_type, entry_size, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(entry_stat.st_mtime))))
                return items
            def worker():
                try:
                    if cloud_kind == "onedrive":
                        api_url = "https://graph.microsoft.com/v1.0/me/drive/root/children?$select=name,size,folder,file,lastModifiedDateTime&$top=200"
                        api_request = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0 DC-Photo-Viewer", "Accept": "application/json"})
                        with urllib.request.urlopen(api_request, timeout=12) as api_response: payload = json.loads(api_response.read().decode("utf-8"))
                        items = []
                        for entry in payload.get("value", []):
                            entry_type = "文件夹" if "folder" in entry else "文件"
                            entry_size = format_bytes(entry.get("size", 0)) if entry_type == "文件" else "-"
                            items.append((entry.get("name", ""), entry_type, entry_size, str(entry.get("lastModifiedDateTime", "")).replace("T", " ")[:19]))
                        result["items"] = items
                    else:
                        icloud_request = urllib.request.Request("https://www.icloud.com/", headers={"User-Agent": "Mozilla/5.0 DC-Photo-Viewer"})
                        with urllib.request.urlopen(icloud_request, timeout=12) as icloud_response: icloud_response.read(2048)
                        if local_folder and os.path.isdir(local_folder):
                            result["items"] = collect_local_items(local_folder)
                            result["note"] = "iCloud 无公开在线列表接口，已显示本地 iCloud Drive 同步目录中的文件。"
                        else: result["error"] = "已连接 iCloud，但未在本机检测到 iCloud Drive 同步目录，无法读取云端文件列表。请先安装并登录 iCloud for Windows。"
                except urllib.error.HTTPError as error:
                    if error.code in (401, 403):
                        if cloud_kind == "onedrive" and local_folder and os.path.isdir(local_folder):
                            result["items"] = collect_local_items(local_folder)
                            result["note"] = f"在线访问需要程序授权（HTTP {error.code}：{error.reason}），已自动显示本地 OneDrive 同步目录中的文件。"
                        else: result["error"] = f"登录状态无效或无权限（HTTP {error.code}：{error.reason}）。请在浏览器完成 {provider_name} 登录，并确保本机已安装并登录 {provider_name} 同步客户端。"
                    else: result["error"] = f"服务器返回错误（HTTP {error.code}：{error.reason}）。"
                except urllib.error.URLError as error: result["error"] = f"网络连接失败：{getattr(error, 'reason', error)}"
                except (TimeoutError, OSError, ValueError) as error: result["error"] = f"获取失败：{error}"
                finally: result["done"] = True
            threading.Thread(target=worker, daemon=True).start()
            def poll():
                if not cloud_win.winfo_exists(): return
                elapsed = time.perf_counter() - start_time
                if result["done"]:
                    fetch_state["running"] = False; progress_bar["value"] = 100
                    if result["error"]:
                        status_var.set("获取云端文件列表失败"); messagebox.showerror("获取云端文件列表失败", result["error"], parent=cloud_win)
                    else:
                        cloud_tree.delete(*cloud_tree.get_children())
                        for item_row in result["items"]: cloud_tree.insert("", "end", values=item_row)
                        if result.get("note"): status_var.set(f"{result['note']}（共 {len(result['items'])} 个项目）")
                        else: status_var.set(f"已获取 {len(result['items'])} 个项目 · 用时 {elapsed:.1f} 秒")
                    return
                guessed = min(90, int(elapsed * 25) + 5)
                progress_bar["value"] = guessed
                eta = (elapsed / guessed) * (100 - guessed) if guessed > 0 else 0
                status_var.set(f"正在获取云端文件列表… {guessed}% · ETA: {max(0, eta):.1f} 秒")
                cloud_win.after(100, poll)
            poll()

    def open_explorer_item(event=None):
        selection = explorer.selection()
        if not selection: return
        item_id = selection[0]; item_path, kind = explorer.item(item_id, "values")
        if kind == "drives": load_drives(); return
        if kind in ("onedrive", "icloud"): open_onedrive_photo_gallery(kind); return
        if kind == "folder": ensure_folder_tab(item_path); load_folder(item_path); return
        if kind == "image": add_images([item_path]); show_image(image_paths.index(item_path))

    def open_explorer_image(event):
        item_id = explorer.identify_row(event.y)
        if not item_id: return
        item_path, kind = explorer.item(item_id, "values")
        if kind == "image": add_images([item_path]); show_image(image_paths.index(item_path))

    def update_control_states():
        has_image = current_index >= 0
        if zoom_out_button is None: return
        zoom_out_button.configure(state=tk.NORMAL if has_image and zoom_percent > min_zoom else tk.DISABLED)
        zoom_in_button.configure(state=tk.NORMAL if has_image and zoom_percent < max_zoom else tk.DISABLED)
        next_button.configure(state=tk.NORMAL if has_image and len(get_slideshow_images()) >= 2 else tk.DISABLED)
        if open_folder_button is not None: open_folder_button.configure(state=tk.NORMAL if has_image or current_folder else tk.DISABLED)
        zoom_scale.configure(state=tk.NORMAL if has_image else tk.DISABLED); zoom_entry.configure(state=tk.NORMAL if has_image else tk.DISABLED); favorite_button.configure(state=tk.NORMAL if has_image else tk.DISABLED)
        for button in (fit_button, actual_size_button, rotate_button, crop_button, info_button, clear_button):
            if button is not None: button.configure(state=tk.NORMAL if has_image else tk.DISABLED)

    def set_zoom(value):
        nonlocal zoom_percent, zoom_job, fit_mode
        fit_mode = False
        try: zoom_percent = max(min_zoom, min(max_zoom, int(float(value))))
        except (TypeError, ValueError): zoom_percent = 100
        if zoom_scale is not None:
            zoom_scale.set(zoom_percent); zoom_entry.configure(state=tk.NORMAL); zoom_entry.delete(0, tk.END); zoom_entry.insert(0, f"{zoom_percent}%")
        update_control_states()
        if zoom_job is not None: root.after_cancel(zoom_job)
        zoom_job = root.after(80, render_zoom)

    def render_zoom():
        nonlocal zoom_job; zoom_job = None; render_current_image()
    def wheel_zoom(event): set_zoom(zoom_percent + (20 if event.delta > 0 else -20))

    def start_drag(event):
        nonlocal drag_start
        if canvas_image_id is None or not image_canvas.find_withtag(canvas_image_id): return
        drag_start = (event.x, event.y); image_canvas.scan_mark(event.x, event.y)
    def drag_image(event):
        if drag_start is not None: image_canvas.scan_dragto(event.x, event.y, gain=1); schedule_viewport_rerender()
    def stop_drag(event):
        nonlocal drag_start; drag_start = None; schedule_viewport_rerender()

    def show_next_image():
        navigation_paths = get_slideshow_images()
        if len(navigation_paths) < 2: return
        current_path = image_paths[current_index] if 0 <= current_index < len(image_paths) else ""
        try: current_pos = navigation_paths.index(current_path)
        except ValueError: current_pos = -1
        next_index = current_pos + 1
        if next_index >= len(navigation_paths):
            if slideshow_loop: next_index = 0
            else: return
        add_images([navigation_paths[next_index]]); show_image(image_paths.index(navigation_paths[next_index]))

    def show_previous_image():
        navigation_paths = get_slideshow_images()
        if len(navigation_paths) < 2: return
        current_path = image_paths[current_index] if 0 <= current_index < len(image_paths) else ""
        try: current_pos = navigation_paths.index(current_path)
        except ValueError: current_pos = len(navigation_paths)
        previous_index = current_pos - 1
        if previous_index < 0:
            if slideshow_loop: previous_index = len(navigation_paths) - 1
            else: return
        add_images([navigation_paths[previous_index]]); show_image(image_paths.index(navigation_paths[previous_index]))

    def update_next_button():
        if next_button is not None and previous_button is not None:
            state = tk.NORMAL if len(get_slideshow_images()) >= 2 else tk.DISABLED
            next_button.configure(state=state); previous_button.configure(state=state)

    def fade_to_image(new_path):
        nonlocal canvas_image_id, canvas_image
        if not 0 <= current_index < len(image_paths):
            if new_path not in image_paths: add_images([new_path])
            show_image(image_paths.index(new_path)); return
        old_img = image_cache.get(image_paths[current_index])
        if old_img is None:
            show_image(image_paths.index(new_path)) if new_path in image_paths else None; return
        try:
            with Image.open(new_path) as src: new_img = src.copy()
        except Exception: return
        new_img = new_img.resize(old_img.size); old_rgb = old_img.convert("RGB"); new_rgb = new_img.convert("RGB"); steps = 6
        def step(i=0):
            if i > steps:
                if new_path not in image_paths: add_images([new_path])
                show_image(image_paths.index(new_path)); return
            alpha = i / steps; blended = Image.blend(old_rgb, new_rgb, alpha); photo = ImageTk.PhotoImage(blended)
            image_canvas.itemconfigure(canvas_image_id, image=photo); image_canvas.image = photo; root.after(40, lambda: step(i + 1))
        step()

    def open_in_new_tab():
        selection = explorer.selection()
        if not selection: return
        photo_path, kind = explorer.item(selection[0], "values")
        if kind == "folder": ensure_folder_tab(photo_path, force_new=True); load_folder(photo_path); return
        if kind != "image": return
        add_images([photo_path]); show_image(image_paths.index(photo_path), force_new_tab=True)

    explorer_menu = tk.Menu(root, tearoff=False)
    explorer_menu.add_command(label="打开", command=lambda: open_explorer_item(None)); explorer_menu.add_command(label="在新标签页打开", command=open_in_new_tab); explorer_menu.add_separator()
    explorer_menu.add_command(label="复制", command=lambda: copy_selected_files(False)); explorer_menu.add_command(label="剪切", command=lambda: copy_selected_files(True))
    explorer_menu.add_command(label="粘贴", command=paste_files); explorer_menu.add_command(label="删除", command=delete_selected_files); explorer_menu.add_separator()
    image_menu = tk.Menu(explorer_menu, tearoff=False)
    image_menu.add_command(label="顺时针旋转", command=rotate_right); image_menu.add_command(label="逆时针旋转", command=rotate_left)
    image_menu.add_command(label="水平翻转", command=flip_horizontal); image_menu.add_command(label="垂直翻转", command=flip_vertical)
    image_menu.add_separator(); image_menu.add_command(label="裁剪图片…", command=crop_image)
    image_menu.add_cascade(label="滤镜", menu=build_filter_menu(image_menu))
    image_menu.add_command(label="添加文字水印…", command=add_watermark)
    image_menu.add_separator(); image_menu.add_command(label="另存为...", command=save_image_as); image_menu.add_command(label="压缩并另存为…", command=compress_and_save); image_menu.add_command(label="导出为 PDF…", command=export_to_pdf)
    image_menu.add_command(label="设为桌面壁纸", command=set_as_wallpaper); image_menu.add_command(label="还原所有编辑", command=reset_all_edits)
    explorer_menu.add_cascade(label="图片操作", menu=image_menu)
    batch_menu = tk.Menu(explorer_menu, tearoff=False)
    batch_menu.add_command(label="全选图片", command=select_all_images); batch_menu.add_command(label="反选", command=invert_selection)
    batch_menu.add_command(label="批量重命名", command=batch_rename); batch_menu.add_command(label="批量转换格式", command=batch_convert)
    batch_menu.add_command(label="批量旋转", command=lambda: batch_rotate(True)); batch_menu.add_command(label="批量翻转", command=lambda: batch_flip(True))
    explorer_menu.add_cascade(label="批量操作", menu=batch_menu)
    def show_explorer_menu(event):
        item_id = explorer.identify_row(event.y)
        if item_id: explorer.selection_set(item_id); explorer.focus(item_id)
        explorer_menu.post(event.x_root, event.y_root)
    explorer.bind("<Button-3>", show_explorer_menu)

    context_menu = tk.Menu(root, tearoff=False)
    context_menu.add_command(label="复制", command=lambda: copy_selected_files(False)); context_menu.add_command(label="剪切", command=lambda: copy_selected_files(True))
    context_menu.add_command(label="粘贴", command=paste_files); context_menu.add_command(label="删除", command=delete_selected_files); context_menu.add_separator(); context_menu.add_command(label="在新标签页打开", command=open_in_new_tab); context_menu.add_separator()
    image_context_menu = tk.Menu(context_menu, tearoff=False)
    image_context_menu.add_command(label="顺时针旋转 90°", command=rotate_right); image_context_menu.add_command(label="逆时针旋转 90°", command=rotate_left)
    image_context_menu.add_command(label="水平翻转", command=flip_horizontal); image_context_menu.add_command(label="垂直翻转", command=flip_vertical)
    image_context_menu.add_separator(); image_context_menu.add_command(label="裁剪图片…", command=crop_image)
    image_context_menu.add_cascade(label="滤镜", menu=build_filter_menu(image_context_menu))
    image_context_menu.add_command(label="添加文字水印…", command=add_watermark)
    image_context_menu.add_separator(); image_context_menu.add_command(label="另存为…", command=save_image_as); image_context_menu.add_command(label="等比缩放并另存为…", command=resize_and_save)
    image_context_menu.add_command(label="压缩并另存为…", command=compress_and_save); image_context_menu.add_command(label="导出为 PDF…", command=export_to_pdf)
    image_context_menu.add_command(label="设为桌面壁纸", command=set_as_wallpaper); image_context_menu.add_command(label="还原所有编辑", command=reset_all_edits)
    image_context_menu.add_separator(); image_context_menu.add_command(label="图片信息", command=show_image_info); image_context_menu.add_command(label="EXIF 信息", command=show_exif_info)
    context_menu.add_cascade(label="图片操作", menu=image_context_menu); context_menu.add_command(label="适应窗口显示", command=fit_to_window); context_menu.add_command(label="实际大小 (100%)", command=actual_size); context_menu.add_separator()
    batch_context_menu = tk.Menu(context_menu, tearoff=False)
    batch_context_menu.add_command(label="全选图片", command=select_all_images); batch_context_menu.add_command(label="反选", command=invert_selection); batch_context_menu.add_separator()
    batch_context_menu.add_command(label="批量重命名…", command=batch_rename); batch_context_menu.add_command(label="批量转换格式…", command=batch_convert)
    batch_context_menu.add_command(label="批量顺时针旋转", command=lambda: batch_rotate(True)); batch_context_menu.add_command(label="批量逆时针旋转", command=lambda: batch_rotate(False))
    batch_context_menu.add_command(label="批量水平翻转", command=lambda: batch_flip(True)); batch_context_menu.add_command(label="批量垂直翻转", command=lambda: batch_flip(False))
    context_menu.add_cascade(label="批量操作", menu=batch_context_menu); context_menu.add_separator()
    sort_context_menu = tk.Menu(context_menu, tearoff=False)
    sort_context_menu.add_command(label="按名称", command=lambda: set_folder_sort_mode("name")); sort_context_menu.add_command(label="按大小", command=lambda: set_folder_sort_mode("size")); sort_context_menu.add_command(label="按修改日期", command=lambda: set_folder_sort_mode("date"))
    context_menu.add_cascade(label="排序方式", menu=sort_context_menu)
    recent_context_menu = tk.Menu(root, tearoff=False); recent_context_menu.add_command(label="删除记录", command=remove_recent_image)
    tab_context_menu = tk.Menu(root, tearoff=False); tab_context_menu.add_command(label="关闭标签", command=close_tab); tab_context_menu.add_command(label="重命名标签", command=rename_current_tab)
    def show_context_menu(event):
        item_id = explorer.identify_row(event.y)
        if item_id: explorer.selection_set(item_id); explorer.focus(item_id)
        context_menu.post(event.x_root, event.y_root)
    def close_context_menu(event): context_menu.unpost(); tab_context_menu.unpost(); recent_context_menu.unpost()
    def show_recent_context_menu(event):
        item_id = recent_list.identify_row(event.y)
        if not item_id: return
        recent_list.selection_set(item_id); recent_context_menu.post(event.x_root, event.y_root)
    def show_tab_context_menu(event):
        selected_tab = tab_notebook.index(f"@{event.x},{event.y}"); tab_id = tab_notebook.tabs()[selected_tab]
        if tab_id in tab_paths:
            tab_notebook.select(tab_id); tab_context_menu.entryconfigure("关闭标签", command=lambda: close_tab(tab_id)); tab_context_menu.entryconfigure("重命名标签", command=rename_current_tab); tab_context_menu.post(event.x_root, event.y_root)

    image_label.drop_target_register(DND_FILES); image_label.dnd_bind("<<Drop>>", lambda e: add_images(root.tk.splitlist(e.data)))
    image_label.bind("<MouseWheel>", wheel_zoom); image_label.bind("<ButtonPress-1>", start_drag); image_label.bind("<B1-Motion>", drag_image); image_label.bind("<ButtonRelease-1>", stop_drag); image_label.bind("<Button-3>", lambda event: image_context_menu.post(event.x_root, event.y_root))
    
    # 改成单击打开
    explorer.bind("<ButtonRelease-1>", open_explorer_item); explorer.bind("<Return>", lambda e: open_explorer_item(e)); explorer.bind("<KP_Enter>", lambda e: open_explorer_item(e)); explorer.bind("<Button-3>", show_context_menu)
    recent_list.bind("<ButtonRelease-1>", open_recent_image); recent_list.bind("<Button-3>", show_recent_context_menu)
    favorites_list.bind("<ButtonRelease-1>", open_favorite); address_entry.bind("<Return>", lambda event: open_address())
    tab_notebook.bind("<<NotebookTabChanged>>", select_tab_image); tab_notebook.bind("<Button-3>", show_tab_context_menu)

    shortcut_registry = {}; active_shortcut_bindings = {}
    def register_shortcut(shortcut_id, name, default_seq, callback, use_bind_all=False): shortcut_registry[shortcut_id] = {"name": name, "default": default_seq, "callback": callback, "bind_all": use_bind_all}
    def apply_shortcut_binding(shortcut_id, sequence):
        if shortcut_id in active_shortcut_bindings:
            old_seq, old_use_bind_all = active_shortcut_bindings[shortcut_id]
            try:
                if old_use_bind_all: root.unbind_all(old_seq)
                else: root.unbind(old_seq)
            except tk.TclError: pass
        if not sequence: active_shortcut_bindings.pop(shortcut_id, None); return
        entry_info = shortcut_registry[shortcut_id]; use_bind_all = entry_info["bind_all"]
        if use_bind_all: root.bind_all(sequence, entry_info["callback"])
        else: root.bind(sequence, entry_info["callback"])
        active_shortcut_bindings[shortcut_id] = (sequence, use_bind_all)
    def get_shortcut_sequence(shortcut_id): return shortcuts.get(shortcut_id, shortcut_registry[shortcut_id]["default"])

    register_shortcut("address_bar", "聚焦地址栏", "<Control-l>", lambda event: address_entry.focus_set())
    register_shortcut("prev_image", "上一张图片", "<Control-Left>", lambda event: show_previous_image() if current_index >= 0 else None)
    register_shortcut("next_image", "下一张图片", "<Control-Right>", lambda event: show_next_image() if current_index >= 0 else None)
    register_shortcut("toggle_favorite", "收藏/取消收藏", "<Control-f>", lambda event: toggle_favorite())
    register_shortcut("slideshow", "播放/停止幻灯片", "<F5>", lambda event: toggle_slideshow())
    register_shortcut("rename_tab", "重命名标签页", "<F2>", lambda event: rename_current_tab())
    register_shortcut("left_sidebar", "收起/展开左栏", "<F6>", lambda event: toggle_left_sidebar())
    register_shortcut("right_sidebar", "收起/展开右栏", "<F7>", lambda event: toggle_right_sidebar())
    register_shortcut("favorites_bar", "收起/展开收藏栏", "<F8>", lambda event: toggle_favorites_bar())
    register_shortcut("exit_fullscreen", "退出全屏/幻灯片", "<Escape>", lambda event: stop_slideshow() if slideshow_running else root.attributes("-fullscreen", False))
    register_shortcut("fit_window", "适应窗口显示", "<Control-0>", lambda event: fit_to_window())
    register_shortcut("actual_size", "实际大小显示", "<Control-1>", lambda event: actual_size())
    register_shortcut("rotate_image", "顺时针旋转图片", "<Control-r>", lambda event: rotate_right())
    register_shortcut("image_info", "图片信息", "<Control-i>", lambda event: show_image_info())
    register_shortcut("crop_image", "裁剪图片", "<Control-Shift-x>", lambda event: crop_image())
    register_shortcut("add_watermark", "添加文字水印", "<Control-Shift-w>", lambda event: add_watermark())
    register_shortcut("set_wallpaper", "设为桌面壁纸", "<Control-Shift-b>", lambda event: set_as_wallpaper())
    register_shortcut("nav_back", "文件浏览器后退", "<Alt-Left>", lambda event: go_back(), use_bind_all=True)
    register_shortcut("nav_forward", "文件浏览器前进", "<Alt-Right>", lambda event: go_forward(), use_bind_all=True)
    for sid in shortcut_registry: apply_shortcut_binding(sid, get_shortcut_sequence(sid))

    root.bind("<Button-1>", close_context_menu, add="+")
    back_button = ttk.Button(browser_header, text="←", width=3, command=go_back); back_button.pack(side="right", padx=(4, 0))
    forward_button = ttk.Button(browser_header, text="→", width=3, command=go_forward); forward_button.pack(side="right", padx=(4, 0))
    home_button = ttk.Button(browser_header, text="⌂", width=3, command=go_home); home_button.pack(side="right")
    close_selected_tab_button = ttk.Button(tab_bar, text="×", width=3, command=close_tab, state=tk.DISABLED); close_selected_tab_button.pack(side="left", padx=(4, 0))
    ttk.Button(tab_bar, text="+", width=3, command=add_home_tab).pack(side="left", padx=(4, 0))
    ttk.Button(tab_bar, text="重命名", command=rename_current_tab).pack(side="left", padx=(4, 0))
    close_tab_button = None; close_all_tabs_button = None
    clear_recent_button = ttk.Button(recent_header, text="清空", command=clear_recent_images, state=tk.DISABLED); clear_recent_button.pack(side="right")
    
    open_folder_button = None
    settings_button = ttk.Button(toolbar, image=get_shell_icon(316, 24), style="Compact.TButton", command=open_settings); settings_button.pack(side="right", padx=(6, 0))
    about_button = ttk.Button(toolbar, image=get_shell_icon(277, 24), style="Compact.TButton", command=show_about); about_button.pack(side="right", padx=(6, 0))
    Tooltip(settings_button, "设置"); Tooltip(about_button, "关于")
    favorites_button = ttk.Button(toolbar, text="收藏栏", style="Compact.TButton", command=toggle_favorites_bar); favorites_button.pack(side="right", padx=(4, 0))
    right_sidebar_button = ttk.Button(toolbar, text="右栏", style="Compact.TButton", command=toggle_right_sidebar); right_sidebar_button.pack(side="right", padx=(4, 0))
    left_sidebar_button = ttk.Button(toolbar, text="左栏", style="Compact.TButton", command=toggle_left_sidebar); left_sidebar_button.pack(side="right", padx=(4, 0))

    previous_button = ttk.Button(nav_inner1, style="Compact.TButton", text="上一个", image=get_navigation_icon("previous"), compound="left", command=show_previous_image, state=tk.DISABLED); previous_button.pack(side="left")
    slideshow_button = ttk.Button(nav_inner1, style="Compact.TButton", text="幻灯片", command=toggle_slideshow); slideshow_button.pack(side="left", padx=(6, 0))
    next_button = ttk.Button(nav_inner1, style="Compact.TButton", text="下一个", image=get_navigation_icon("next"), compound="left", command=show_next_image, state=tk.DISABLED); next_button.pack(side="left", padx=(6, 0))
    tk.Frame(nav_inner1, bg=colors["border"], width=1, height=22).pack(side="left", padx=6)
    zoom_out_button = ttk.Button(nav_inner1, style="Compact.TButton", text="－", width=3, command=lambda: set_zoom(zoom_percent - 20), state=tk.DISABLED); zoom_out_button.pack(side="left")
    zoom_entry = tk.Entry(nav_inner1, width=5, justify="center", bg=colors["panel"], fg=colors["text"], insertbackground=colors["text"], relief="flat", highlightthickness=1, highlightbackground=colors["border"], highlightcolor=colors["accent"], font=default_font); zoom_entry.pack(side="left", padx=(6, 0)); zoom_entry.configure(state=tk.DISABLED)
    zoom_scale = tk.Scale(nav_inner1, from_=min_zoom, to=max_zoom, orient="horizontal", length=140, width=14, sliderlength=18, showvalue=False, bg=colors["accent"], fg=colors["text"], troughcolor=colors["border"], highlightthickness=0, bd=1, sliderrelief="raised", activebackground=colors["hover"]); zoom_scale.pack(side="left", padx=(6, 0)); zoom_scale.configure(state=tk.DISABLED)
    zoom_in_button = ttk.Button(nav_inner1, style="Compact.TButton", text="＋", width=3, command=lambda: set_zoom(zoom_percent + 20), state=tk.DISABLED); zoom_in_button.pack(side="left", padx=(6, 0))
    zoom_scale.configure(command=set_zoom); zoom_entry.bind("<Return>", lambda event: set_zoom(zoom_entry.get().rstrip("%"))); zoom_scale.set(100); zoom_entry.insert(0, "100%")

    fit_button = ttk.Button(nav_inner1, style="Compact.TButton", text="适应窗口", command=toggle_fit_mode, state=tk.DISABLED); fit_button.pack(side="left")
    actual_size_button = ttk.Button(nav_inner1, style="Compact.TButton", text="实际大小", command=actual_size, state=tk.DISABLED); actual_size_button.pack(side="left", padx=(6, 0))
    tk.Frame(nav_inner1, bg=colors["border"], width=1, height=22).pack(side="left", padx=6)
    rotate_button = ttk.Button(nav_inner1, style="Compact.TButton", text="旋转", command=rotate_right, state=tk.DISABLED); rotate_button.pack(side="left")
    crop_button = ttk.Button(nav_inner1, style="Compact.TButton", text="裁剪", command=crop_image, state=tk.DISABLED); crop_button.pack(side="left", padx=(6, 0))
    info_button = ttk.Button(nav_inner1, style="Compact.TButton", text="信息", command=show_image_info, state=tk.DISABLED); info_button.pack(side="left", padx=(6, 0))
    clear_button = ttk.Button(nav_inner1, style="Compact.TButton", text="清除", command=clear_current_image, state=tk.DISABLED); clear_button.pack(side="left", padx=(6, 0))
    favorite_button = ttk.Button(nav_inner1, style="Compact.TButton", text="收藏", command=toggle_favorite, state=tk.DISABLED); favorite_button.pack(side="left", padx=(6, 0))

    def open_startup_arguments():
        startup_files = [os.path.abspath(argument.strip().strip('"')) for argument in sys.argv[1:] if argument.strip().strip('"')]
        startup_files = [path for path in startup_files if os.path.exists(path)]
        if not startup_files: return
        first_path = startup_files[0]
        if os.path.isdir(first_path): load_folder(first_path); return
        image_files = [path for path in startup_files if os.path.isfile(path)]
        if not image_files: return
        load_folder(os.path.dirname(image_files[0])); add_images(image_files)
        if image_files[0] in image_paths: show_image(image_paths.index(image_files[0]))

    def monitor_memory():
        if memory_monitor_enabled:
            usage = get_memory_usage_percent()
            if usage > memory_limit_percent:
                confirmed = messagebox.askyesno("内存占用过高", f"软件内存占用率达到 {usage:.1f}%，已超过限制 {memory_limit_percent}%。\n\n是否立即关闭软件？")
                if confirmed:
                    try: save_settings()
                    finally: root.destroy()
                    return
        root.after(5000, monitor_memory)

    refresh_favorites(); refresh_content_layout()
    if not left_sidebar_visible: left_sidebar_button.configure(text="左栏")
    if not right_sidebar_visible: right_sidebar_button.configure(text="右栏")
    if not favorites_visible: favorites_list.pack_forget(); favorites_button.configure(text="收藏栏")
    root.attributes("-fullscreen", fullscreen_mode); root.state("zoomed" if maximized_mode else "normal")
    load_recent_images(); update_recent_clear_button(); load_drives(); open_startup_arguments(); update_close_tab_buttons(); explorer.focus_set()
    root.protocol("WM_DELETE_WINDOW", lambda: (save_settings(), root.destroy()))
    root.after(5000, monitor_memory)
    root.after(350, show_startup_tip_window)
    root.mainloop()
if __name__ == "__main__":
    main()
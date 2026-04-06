import os
import json
import ctypes
from ctypes import wintypes
import string
import shutil
import subprocess
import threading
import queue
import time
import logging
import sys
from pathlib import Path
from typing import Optional, Dict, List, Tuple, Callable
from collections import Counter
from datetime import datetime
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

try:
    from PIL import Image, ImageTk
except Exception:
    Image = None
    ImageTk = None

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
#  Icon helpers
# ─────────────────────────────────────────────────────────────────────────────

TRADE_IMAGE_FILES: Dict[str, str] = {
    "ARCHITECTURAL": "arch.png",
    "STRUCTURAL": "struc.png",
    "MECHANICAL": "mech.png",
    "ELECTRICAL": "elec.png",
    "PLUMBING": "Plum.png",
    "FIRE PROTECTION": "fire.png",
}


def _asset_bases() -> List[Path]:
    bases: List[Path] = []
    if hasattr(sys, "_MEIPASS"):
        bases.append(Path(sys._MEIPASS))
    bases.append(Path(__file__).resolve().parent)
    return bases

def _resolve_app_icon() -> Optional[Path]:
    for base in _asset_bases():
        for icon_name in ("FILERY.ico", "FILER.ico"):
            icon_path = base / "ico" / icon_name
            if icon_path.exists():
                return icon_path
    return None


def _resolve_trade_image_path(trade_name: str) -> Optional[Path]:
    image_name = TRADE_IMAGE_FILES.get(trade_name.strip().upper())
    if not image_name:
        return None
    for base in _asset_bases():
        image_path = base / "ico" / image_name
        if image_path.exists():
            return image_path
    return None


def _resolve_file_icon_path(suffix: str) -> Optional[Path]:
    if not suffix:
        return None
    alias_map = {
        ".docx": ".doc",
        ".xlsx": ".xls",
        ".pptx": ".ppt",
        ".jpeg": ".jpg",
        ".tiff": ".tif",
    }
    normalized = alias_map.get(suffix.lower(), suffix.lower())
    file_name = normalized.lstrip('.') + ".ico"
    for base in _asset_bases():
        icon_path = base / "ico" / "icons" / file_name
        if icon_path.exists():
            return icon_path
    return None


def _resolve_folder_icon_path() -> Optional[Path]:
    for base in _asset_bases():
        icon_path = base / "ico" / "icons" / "folder.ico"
        if icon_path.exists():
            return icon_path
    return None


def _apply_window_icon(window: tk.Misc) -> None:
    icon_path = _resolve_app_icon()
    if not icon_path:
        return
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NQSTVFILER.App")
        except Exception:
            pass
    try:
        window.iconbitmap(str(icon_path))
    except Exception:
        pass
    if Image and ImageTk:
        try:
            icon_photo = ImageTk.PhotoImage(Image.open(icon_path))
            window.iconphoto(True, icon_photo)
            setattr(window, "_app_icon_photo", icon_photo)
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────────────
#  Utilities
# ─────────────────────────────────────────────────────────────────────────────

def get_available_drives() -> List[str]:
    if os.name != "nt":
        return ["/"]
    try:
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        drives = [
            f"{letter}:\\"
            for idx, letter in enumerate(string.ascii_uppercase)
            if bitmask & (1 << idx)
        ]
        return drives or ["C:\\"]
    except Exception:
        return ["C:\\"]


def format_bytes(value: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    size = float(max(value, 0))
    for unit in units:
        if size < 1024 or unit == units[-1]:
            if unit in {"B", "KB"}:
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{value} B"


def format_duration(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


class Tooltip:
    def __init__(self, widget: tk.Widget, text: str) -> None:
        self._widget = widget
        self._text = text
        self._tip: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._show)
        widget.bind("<Leave>", self._hide)

    def _show(self, _event=None) -> None:
        if self._tip:
            return
        x = self._widget.winfo_rootx() + 20
        y = self._widget.winfo_rooty() + self._widget.winfo_height() + 4
        self._tip = tk.Toplevel(self._widget)
        self._tip.wm_overrideredirect(True)
        self._tip.wm_geometry(f"+{x}+{y}")
        tk.Label(self._tip, text=self._text, bg="#fffbcc", fg="#1f2937",
                 font=("Consolas", 8), relief=tk.SOLID, bd=1,
                 wraplength=280, justify=tk.LEFT, padx=6, pady=4).pack()

    def _hide(self, _event=None) -> None:
        if self._tip:
            self._tip.destroy()
            self._tip = None


# ─────────────────────────────────────────────────────────────────────────────
#  Folder Picker Dialog
# ─────────────────────────────────────────────────────────────────────────────

def scan_dir(path: Path, folders_only: bool = False, limit: int = 3000):
    items: List[Tuple[str, bool]] = []
    truncated = False
    try:
        with os.scandir(path) as it:
            for idx, entry in enumerate(it):
                if idx >= limit:
                    truncated = True
                    break
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if folders_only and not is_dir:
                    continue
                items.append((entry.name, is_dir))
    except PermissionError:
        return items, truncated
    if folders_only:
        items.sort(key=lambda x: x[0].lower())
    else:
        items.sort(key=lambda x: (not x[1], x[0].lower()))
    return items, truncated


FILE_TYPE_GROUPS: Dict[str, List[str]] = {
    "EXE": [".exe", ".msi", ".bat", ".cmd", ".com"],
    "WORD": [".doc", ".docx", ".rtf", ".odt"],
    "XLS": [".xls", ".xlsx", ".xlsm", ".csv"],
    "PDF": [".pdf"],
    "CAD": [".dwg", ".dxf", ".rvt", ".ifc", ".step", ".stp", ".igs", ".iges"],
    "JPG": [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff", ".webp"],
}

ORGANIZER_FILE_STYLES: Dict[str, Tuple[str, str, str]] = {
    ".pdf": ("📕", "PDF", "type_pdf"),
    ".doc": ("📝", "Word document", "type_doc"),
    ".docx": ("📝", "Word document", "type_doc"),
    ".rtf": ("📝", "Rich text", "type_doc"),
    ".odt": ("📝", "Text document", "type_doc"),
    ".xls": ("📊", "Spreadsheet", "type_sheet"),
    ".xlsx": ("📊", "Spreadsheet", "type_sheet"),
    ".xlsm": ("📊", "Spreadsheet", "type_sheet"),
    ".csv": ("📊", "Spreadsheet", "type_sheet"),
    ".ppt": ("📽", "Presentation", "type_doc"),
    ".pptx": ("📽", "Presentation", "type_doc"),
    ".jpg": ("🖼", "Image", "type_image"),
    ".jpeg": ("🖼", "Image", "type_image"),
    ".png": ("🖼", "Image", "type_image"),
    ".gif": ("🖼", "Image", "type_image"),
    ".bmp": ("🖼", "Image", "type_image"),
    ".tif": ("🖼", "Image", "type_image"),
    ".tiff": ("🖼", "Image", "type_image"),
    ".webp": ("🖼", "Image", "type_image"),
    ".mp3": ("🎵", "Audio", "type_media"),
    ".wav": ("🎵", "Audio", "type_media"),
    ".flac": ("🎵", "Audio", "type_media"),
    ".mp4": ("🎬", "Video", "type_media"),
    ".mov": ("🎬", "Video", "type_media"),
    ".avi": ("🎬", "Video", "type_media"),
    ".mkv": ("🎬", "Video", "type_media"),
    ".zip": ("🗜", "Archive", "type_archive"),
    ".rar": ("🗜", "Archive", "type_archive"),
    ".7z": ("🗜", "Archive", "type_archive"),
    ".tar": ("🗜", "Archive", "type_archive"),
    ".gz": ("🗜", "Archive", "type_archive"),
    ".dwg": ("📐", "CAD drawing", "type_cad"),
    ".dxf": ("📐", "CAD drawing", "type_cad"),
    ".rvt": ("📐", "Revit model", "type_cad"),
    ".ifc": ("📐", "BIM model", "type_cad"),
    ".step": ("📐", "CAD model", "type_cad"),
    ".stp": ("📐", "CAD model", "type_cad"),
    ".igs": ("📐", "CAD model", "type_cad"),
    ".iges": ("📐", "CAD model", "type_cad"),
    ".exe": ("⚙", "Application", "type_exec"),
    ".msi": ("⚙", "Installer", "type_exec"),
    ".bat": ("⚙", "Script", "type_exec"),
    ".cmd": ("⚙", "Script", "type_exec"),
    ".py": ("💻", "Python file", "type_code"),
    ".pyw": ("💻", "Python file", "type_code"),
    ".js": ("💻", "JavaScript file", "type_code"),
    ".ts": ("💻", "TypeScript file", "type_code"),
    ".json": ("💻", "JSON file", "type_code"),
    ".html": ("💻", "HTML file", "type_code"),
    ".css": ("💻", "CSS file", "type_code"),
    ".md": ("📘", "Markdown file", "type_text"),
    ".txt": ("📄", "Text file", "type_text"),
    ".log": ("📄", "Log file", "type_text"),
}


def categorize_file_type(file_name: str) -> str:
    suffix = Path(file_name).suffix.lower()
    for label, extensions in FILE_TYPE_GROUPS.items():
        if suffix in extensions:
            return label
    return "OTHER"


def get_organizer_folder_icon(path: Path) -> str:
    anchor = path.anchor
    if anchor:
        try:
            if path == Path(anchor):
                return "🖴"
        except Exception:
            pass
    return "📁"


def get_organizer_item_style(path: Path, is_dir: bool) -> Tuple[str, str, str]:
    if is_dir:
        return get_organizer_folder_icon(path), "Folder", "folder"

    style = ORGANIZER_FILE_STYLES.get(path.suffix.lower())
    if style:
        return style

    suffix = path.suffix.lower()
    if suffix:
        return "📄", f"{suffix[1:].upper()} file", "type_text"
    return "📄", "File", "type_text"


def summarize_folder_types(path: Path, limit: int = 3000) -> Tuple[Counter, int, int, bool]:
    counts: Counter = Counter()
    folder_count = 0
    file_count = 0
    truncated = False
    try:
        with os.scandir(path) as it:
            for idx, entry in enumerate(it):
                if idx >= limit:
                    truncated = True
                    break
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if is_dir:
                    folder_count += 1
                else:
                    file_count += 1
                    counts[categorize_file_type(entry.name)] += 1
    except PermissionError:
        return counts, folder_count, file_count, truncated
    return counts, folder_count, file_count, truncated


def iter_dir_entries(path: Path) -> Tuple[List[Tuple[Path, bool]], bool]:
    items: List[Tuple[Path, bool]] = []
    try:
        with os.scandir(path) as it:
            for entry in it:
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                items.append((Path(entry.path), is_dir))
    except (PermissionError, FileNotFoundError, NotADirectoryError, OSError):
        return items, True
    return items, False


def _is_hidden_path(path: Path) -> bool:
    if path.name.startswith('.'):
        return True
    if os.name == 'nt':
        try:
            attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
            if attrs != -1:
                return bool(attrs & 0x2)
        except Exception:
            pass
    return False


def calculate_path_size(path: Path,
                        progress_callback: Optional[Callable[[Path, int], bool]] = None) -> int:
    try:
        if path.is_file():
            size = path.stat().st_size
            if progress_callback:
                if progress_callback(path, size) is False:
                    raise InterruptedError("Transfer cancelled")
            return size
        if not path.is_dir():
            return 0
    except OSError:
        return 0

    total = 0
    stack = [path]
    last_report = 0.0
    while stack:
        current = stack.pop()
        entries, _blocked = iter_dir_entries(current)
        for child, is_dir in entries:
            if is_dir:
                stack.append(child)
            else:
                try:
                    total += child.stat().st_size
                    if progress_callback:
                        now = time.perf_counter()
                        if now - last_report >= 0.2:
                            if progress_callback(child, total) is False:
                                raise InterruptedError("Transfer cancelled")
                            last_report = now
                except OSError:
                    continue
    if progress_callback:
        if progress_callback(path, total) is False:
            raise InterruptedError("Transfer cancelled")
    return total


def collect_dashboard_stats(
    path: Path,
    progress_callback: Optional[Callable[[Path, int, int, int], bool]] = None,
) -> Dict[str, object]:
    stats: Dict[str, object] = {
        "path": path,
        "files": 0,
        "folders": 0,
        "size": 0,
        "blocked": 0,
        "type_counts": Counter(),
        "type_sizes": Counter(),
        "child_sizes": Counter(),
        "largest_path": None,
        "largest_size": 0,
    }

    last_report = 0.0

    def report(current_path: Path) -> None:
        nonlocal last_report
        if not progress_callback:
            return
        now = time.perf_counter()
        if now - last_report < 0.15:
            return
        if progress_callback(
            current_path,
            int(stats["files"]),
            int(stats["folders"]),
            int(stats["size"]),
        ) is False:
            raise InterruptedError("Dashboard scan cancelled")
        last_report = now

    def record_file(file_path: Path, bucket_label: str) -> None:
        try:
            file_size = file_path.stat().st_size
        except OSError:
            return
        stats["files"] = int(stats["files"]) + 1
        stats["size"] = int(stats["size"]) + file_size
        file_type = categorize_file_type(file_path.name)
        stats["type_counts"][file_type] += 1
        stats["type_sizes"][file_type] += file_size
        stats["child_sizes"][bucket_label] += file_size
        if file_size > int(stats["largest_size"]):
            stats["largest_size"] = file_size
            stats["largest_path"] = file_path

    if path.is_file():
        record_file(path, path.name)
        if progress_callback:
            progress_callback(path, int(stats["files"]), int(stats["folders"]), int(stats["size"]))
        stats["child_sizes"] = stats["child_sizes"].most_common(6)
        return stats

    root_entries, blocked = iter_dir_entries(path)
    if blocked:
        stats["blocked"] = int(stats["blocked"]) + 1

    stack: List[Tuple[Path, str]] = []
    for child_path, is_dir in root_entries:
        bucket_label = child_path.name or str(child_path)
        if is_dir:
            stats["folders"] = int(stats["folders"]) + 1
            stack.append((child_path, bucket_label))
        else:
            record_file(child_path, bucket_label)
        report(child_path)

    while stack:
        current_dir, bucket_label = stack.pop()
        entries, blocked = iter_dir_entries(current_dir)
        if blocked:
            stats["blocked"] = int(stats["blocked"]) + 1
        for child_path, is_dir in entries:
            if is_dir:
                stats["folders"] = int(stats["folders"]) + 1
                stack.append((child_path, bucket_label))
            else:
                record_file(child_path, bucket_label)
            report(child_path)

    if progress_callback:
        progress_callback(path, int(stats["files"]), int(stats["folders"]), int(stats["size"]))
    stats["child_sizes"] = Counter(stats["child_sizes"]).most_common(6)
    return stats


def send_path_to_recycle_bin(path: Path) -> None:
    if os.name != "nt":
        raise OSError("Recycle Bin is only available on Windows.")

    FO_DELETE = 3
    FOF_SILENT = 0x0004
    FOF_NOCONFIRMATION = 0x0010
    FOF_ALLOWUNDO = 0x0040
    FOF_NOERRORUI = 0x0400

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", wintypes.WORD),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", wintypes.LPVOID),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    op = SHFILEOPSTRUCTW()
    op.wFunc = FO_DELETE
    op.pFrom = str(path) + "\0\0"
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT

    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if result != 0:
        raise OSError(result, f"Could not send '{path}' to the Recycle Bin.")
    if op.fAnyOperationsAborted:
        raise OSError(f"Recycle Bin operation was aborted for '{path}'.")


class FolderPickerDialog(tk.Toplevel):
    def __init__(self, parent, title="Select Folder", initial_path=None,
                 dark_mode: bool = True, colors: Optional[Dict[str, str]] = None):
        super().__init__(parent)
        _apply_window_icon(self)
        self.title(title)
        self.geometry("760x520")
        self.resizable(True, True)
        self.transient(parent)
        self.grab_set()

        self.result = None
        self.current_path = tk.StringVar()
        self._current: Path = Path("/")

        colors = colors or {}
        if dark_mode:
            bg       = colors.get("bg",     "#0d1b2a")
            panel_bg = colors.get("panel",  "#142133")
            blue     = colors.get("header", "#1e6fd9")
            dark     = colors.get("text",   "#e8edf4")
            muted    = colors.get("muted",  "#7a90a8")
            hover_bg = colors.get("hover",  "#1b2d42")
            entry_bg = colors.get("entry",  "#0f2338")
            nav_bg   = panel_bg
            border   = colors.get("border", "#1e3250")
        else:
            bg = "#f4f6fb"; panel_bg = "#e5e7eb"; blue = "#1f4f8f"
            dark = "#1f2937"; muted = "#4b5563"; hover_bg = "#d1d5db"
            entry_bg = "white"; nav_bg = "#eef1f6"; border = "#d4d8df"
        action_fg = "#f7fbff"
        self.configure(bg=bg)

        top = tk.Frame(self, bg=blue)
        top.pack(fill=tk.X)
        tk.Label(top, text="Browse Folder", font=("Trebuchet MS", 13, "bold"),
                 fg=action_fg, bg=blue).pack(side=tk.LEFT, padx=12, pady=10)

        body = tk.Frame(self, bg=bg)
        body.pack(fill=tk.BOTH, expand=True, padx=10, pady=(8, 8))

        side = tk.Frame(body, bg=panel_bg, width=190, relief=tk.FLAT)
        side.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))
        side.pack_propagate(False)
        side_top = tk.Frame(side, bg=blue, height=30)
        side_top.pack(fill=tk.X)
        side_top.pack_propagate(False)
        tk.Label(side_top, text="↪", font=("Trebuchet MS", 11, "bold"),
                 fg=action_fg, bg=blue).pack(side=tk.LEFT, padx=8, pady=4)
        tk.Label(side, text="Quick", font=("Trebuchet MS", 9, "bold"),
                 fg=muted, bg=panel_bg).pack(anchor=tk.W, padx=10, pady=(12, 4))
        desktop_path = Path.home() / "Desktop"
        if not desktop_path.exists():
            desktop_path = Path.home()
        tk.Button(side, text="▭ Desktop",
                  command=lambda: self._navigate(str(desktop_path)),
                  font=("Trebuchet MS", 10), bg=panel_bg, fg=dark,
                  activebackground=hover_bg, relief=tk.FLAT, bd=0,
                  anchor=tk.W, cursor="hand2").pack(fill=tk.X, padx=10, pady=(0, 6))
        tk.Button(side, text="⌂ Home",
                  command=lambda: self._navigate(str(Path.home())),
                  font=("Trebuchet MS", 10), bg=panel_bg, fg=dark,
                  activebackground=hover_bg, relief=tk.FLAT, bd=0,
                  anchor=tk.W, cursor="hand2").pack(fill=tk.X, padx=10, pady=(0, 10))

        tk.Label(side, text="Folders", font=("Trebuchet MS", 9, "bold"),
                 fg=muted, bg=panel_bg).pack(anchor=tk.W, padx=10, pady=(0, 4))
        side_list_wrap = tk.Frame(side, bg=panel_bg)
        side_list_wrap.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
        side_sb = tk.Scrollbar(side_list_wrap)
        side_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.sidebar_list = tk.Listbox(side_list_wrap, yscrollcommand=side_sb.set,
                                       font=("Trebuchet MS", 10), bg=panel_bg, fg=dark,
                                       relief=tk.FLAT, bd=0,
                                       selectbackground=hover_bg, selectforeground=dark,
                                       activestyle="none")
        self.sidebar_list.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        side_sb.config(command=self.sidebar_list.yview)
        self.sidebar_list.bind("<Double-Button-1>", self._on_sidebar_open)
        self.sidebar_paths: List[Path] = []

        right = tk.Frame(body, bg=bg)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._content_items: List[Tuple[str, bool]] = []
        self._graph_canvases: List[tk.Canvas] = []

        ctrl = tk.Frame(right, bg=bg)
        ctrl.pack(fill=tk.X, padx=10, pady=(8, 2))
        drives = get_available_drives()
        default_drive = Path.home().anchor or "C:\\"
        if default_drive not in drives and drives:
            default_drive = drives[0]
        self.drive_var = tk.StringVar(value=default_drive)
        tk.Label(ctrl, text="Drive:", font=("Consolas", 9), bg=bg, fg=dark).pack(side=tk.LEFT)
        drive_menu = ttk.Combobox(ctrl, textvariable=self.drive_var, values=drives,
                                  width=6, state="readonly", font=("Consolas", 9))
        drive_menu.pack(side=tk.LEFT, padx=(4, 12))
        drive_menu.bind("<<ComboboxSelected>>", lambda e: self._navigate(self.drive_var.get()))
        tk.Label(ctrl, text="Path:", font=("Consolas", 9), bg=bg, fg=dark).pack(side=tk.LEFT)
        path_entry = tk.Entry(ctrl, textvariable=self.current_path,
                              font=("Consolas", 9), relief=tk.FLAT, bg=entry_bg, fg=dark,
                              insertbackground=dark)
        path_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 6), ipady=4)
        path_entry.bind("<Return>", lambda e: self._navigate(self.current_path.get()))
        tk.Button(ctrl, text="Go", command=lambda: self._navigate(self.current_path.get()),
                  bg=blue, fg=action_fg, font=("Trebuchet MS", 9, "bold"),
                  relief=tk.FLAT, padx=8, pady=4, cursor="hand2").pack(side=tk.LEFT)

        nav = tk.Frame(right, bg=bg)
        nav.pack(fill=tk.X, padx=10, pady=(0, 4))
        tk.Button(nav, text="↑ Up", command=self._go_up,
                  bg=nav_bg, fg=dark, font=("Consolas", 9),
                  relief=tk.FLAT, padx=8, pady=3, cursor="hand2").pack(side=tk.LEFT)
        self.location_label = tk.Label(nav, text="", font=("Consolas", 8), bg=bg, fg=muted)
        self.location_label.pack(side=tk.LEFT, padx=10)

        content_card = tk.Frame(right, bg=entry_bg, relief=tk.SOLID, bd=1,
                                highlightthickness=1, highlightbackground=border)
        content_card.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))

        content_header = tk.Frame(content_card, bg=entry_bg)
        content_header.pack(fill=tk.X, padx=8, pady=(8, 4))
        tk.Label(content_header, text="Folder Contents", font=("Trebuchet MS", 10, "bold"),
                 bg=entry_bg, fg=dark).pack(side=tk.LEFT)
        self.summary_label = tk.Label(content_header, text="", font=("Consolas", 8),
                                      bg=entry_bg, fg=muted)
        self.summary_label.pack(side=tk.RIGHT)

        content_body = tk.Frame(content_card, bg=entry_bg)
        content_body.pack(fill=tk.BOTH, expand=True, padx=6, pady=(0, 6))

        list_frame = tk.Frame(content_body, bg=entry_bg)
        list_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))
        sb = tk.Scrollbar(list_frame)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.listbox = tk.Listbox(list_frame, yscrollcommand=sb.set,
                                  font=("Trebuchet MS", 10), bg=entry_bg, fg=dark,
                                  relief=tk.FLAT, bd=0,
                                  selectbackground=blue, selectforeground=action_fg)
        self.listbox.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)
        sb.config(command=self.listbox.yview)
        self.listbox.bind("<Double-Button-1>", self._on_double_click)

        graph_frame = tk.Frame(content_body, bg=panel_bg, width=220,
                               relief=tk.SOLID, bd=1, highlightthickness=1,
                               highlightbackground=border)
        graph_frame.pack(side=tk.LEFT, fill=tk.Y)
        graph_frame.pack_propagate(False)

        tk.Label(graph_frame, text="File Type Partition", font=("Trebuchet MS", 10, "bold"),
                 bg=panel_bg, fg=dark).pack(anchor=tk.W, padx=10, pady=(10, 2))
        tk.Label(graph_frame, text="Top-level items in current folder",
                 font=("Consolas", 8), bg=panel_bg, fg=muted).pack(anchor=tk.W, padx=10, pady=(0, 8))
        self.graph_host = tk.Frame(graph_frame, bg=panel_bg)
        self.graph_host.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))

        btn_row = tk.Frame(right, bg=bg)
        btn_row.pack(fill=tk.X, padx=10, pady=(0, 10))
        tk.Button(btn_row, text="Select This Folder", command=self._confirm,
                  bg=blue, fg=action_fg, font=("Trebuchet MS", 10, "bold"),
                  relief=tk.FLAT, pady=8, cursor="hand2"
                  ).pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))
        tk.Button(btn_row, text="Cancel", command=self.destroy,
                  bg=nav_bg, fg=dark, font=("Trebuchet MS", 10, "bold"),
                  relief=tk.FLAT, pady=8, cursor="hand2"
                  ).pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._refresh_sidebar()
        self._navigate(str(initial_path or default_drive))

    def _navigate(self, path: str) -> None:
        p = Path(path)
        if not p.exists() or not p.is_dir():
            messagebox.showwarning("Invalid Folder", f"Cannot open:\n{path}", parent=self)
            return
        self._current = p
        self.current_path.set(str(p))
        self.location_label.config(text=str(p))
        self.listbox.delete(0, tk.END)
        self._content_items = []
        try:
            items, truncated = scan_dir(p, folders_only=False, limit=3000)
            self._content_items = items
            if not items:
                self.listbox.insert(tk.END, "  (folder is empty)")
            for name, is_dir in items:
                prefix = "📁" if is_dir else "📄"
                self.listbox.insert(tk.END, f"  {prefix} {name}")
            counts, folder_count, file_count, graph_truncated = summarize_folder_types(p, limit=3000)
            if truncated or graph_truncated:
                self.location_label.config(text=f"{p}  (first 3000 shown)")
            self.summary_label.config(text=f"{folder_count} folders · {file_count} files")
            self._render_type_graph(counts, file_count, graph_truncated)
        except PermissionError:
            self.listbox.insert(tk.END, "  (access denied)")
            self.summary_label.config(text="Access denied")
            self._render_type_graph(Counter(), 0, False)

    def _refresh_sidebar(self) -> None:
        self.sidebar_list.delete(0, tk.END)
        self.sidebar_paths = []
        home = Path.home()
        preferred = ["Desktop", "Downloads", "Documents", "Music", "Movies"]
        ordered: List[Path] = []
        seen: set = set()
        for name in preferred:
            p = home / name
            if p.exists() and p.is_dir():
                ordered.append(p)
                seen.add(str(p).lower())
        try:
            for p in sorted(home.iterdir(), key=lambda x: x.name.lower()):
                if p.is_dir() and str(p).lower() not in seen:
                    ordered.append(p)
                    seen.add(str(p).lower())
                if len(ordered) >= 30:
                    break
        except Exception:
            pass
        for p in ordered:
            self.sidebar_list.insert(tk.END, f"▭ {p.name}")
            self.sidebar_paths.append(p)

    def _on_sidebar_open(self, _event=None) -> None:
        sel = self.sidebar_list.curselection()
        if sel and 0 <= sel[0] < len(self.sidebar_paths):
            self._navigate(str(self.sidebar_paths[sel[0]]))

    def _go_up(self) -> None:
        parent = self._current.parent
        if parent != self._current:
            self._navigate(str(parent))

    def _render_type_graph(self, counts: Counter, total_files: int, truncated: bool) -> None:
        for widget in self.graph_host.winfo_children():
            widget.destroy()

        if total_files == 0:
            msg = "No files in this folder" if not truncated else "No files in shown range"
            tk.Label(self.graph_host, text=msg, font=("Consolas", 8, "italic"),
                     bg=self.graph_host.cget("bg"), fg=self.location_label.cget("fg")
                     ).pack(anchor=tk.W, pady=(8, 0))
            return

        palette = {
            "EXE": "#ef4444",
            "WORD": "#2563eb",
            "XLS": "#16a34a",
            "PDF": "#dc2626",
            "CAD": "#f59e0b",
            "JPG": "#8b5cf6",
            "OTHER": "#64748b",
        }

        for label, count in counts.most_common():
            pct = (count / total_files) * 100 if total_files else 0
            row = tk.Frame(self.graph_host, bg=self.graph_host.cget("bg"))
            row.pack(fill=tk.X, pady=3)

            tk.Label(row, text=f"{label:<5} {count:>4}  {pct:>5.1f}%",
                     font=("Consolas", 8), bg=self.graph_host.cget("bg"),
                     fg=self.location_label.cget("fg"), anchor=tk.W
                     ).pack(anchor=tk.W)

            bar = tk.Canvas(row, height=16, bg=self.graph_host.cget("bg"),
                            highlightthickness=0)
            bar.pack(fill=tk.X, pady=(2, 0))
            bar.update_idletasks()
            width = max(bar.winfo_width(), 160)
            bar.create_rectangle(0, 2, width, 14, fill="#243447", outline="")
            fill_width = max(4, int(width * (count / total_files)))
            bar.create_rectangle(0, 2, fill_width, 14,
                                 fill=palette.get(label, "#64748b"), outline="")

        if truncated:
            tk.Label(self.graph_host, text="Showing first 3000 items only",
                     font=("Consolas", 8, "italic"), bg=self.graph_host.cget("bg"),
                     fg=self.location_label.cget("fg")).pack(anchor=tk.W, pady=(8, 0))

    def _on_double_click(self, _event=None) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if not (0 <= idx < len(self._content_items)):
            return
        name, is_dir = self._content_items[idx]
        if is_dir:
            self._navigate(str(self._current / name))

    def _confirm(self) -> None:
        sel = self.listbox.curselection()
        if sel:
            idx = sel[0]
            if 0 <= idx < len(self._content_items):
                name, is_dir = self._content_items[idx]
                candidate = self._current / name
                if is_dir and candidate.is_dir():
                    self.result = str(candidate)
                    self.destroy()
                    return
            else:
                name = self.listbox.get(idx).strip()
                candidate = self._current / name
                if candidate.is_dir():
                    self.result = str(candidate)
                    self.destroy()
                    return
        self.result = str(self._current)
        self.destroy()


# ─────────────────────────────────────────────────────────────────────────────
#  Add-trade dialog
# ─────────────────────────────────────────────────────────────────────────────

class AddTradeDialog(tk.Toplevel):
    def __init__(self, parent, bg, card_bg, text_dark, primary, soft_bg,
                 action_fg="white", existing_name="", existing_aliases=""):
        super().__init__(parent)
        _apply_window_icon(self)
        self.title("Add / Edit Trade")
        self.geometry("420x260")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.configure(bg=bg)

        self.result_name: Optional[str] = None
        self.result_aliases: Optional[List[str]] = None

        tk.Frame(self, bg=primary, height=40).pack(fill=tk.X)
        tk.Label(self, text="Trade Name (canonical, e.g. MECHANICAL):",
                 bg=bg, fg=text_dark, font=("Trebuchet MS", 9, "bold")
                 ).pack(anchor=tk.W, padx=16, pady=(14, 2))
        self.name_var = tk.StringVar(value=existing_name)
        tk.Entry(self, textvariable=self.name_var, bg=soft_bg, fg=text_dark,
                 relief=tk.FLAT, font=("Trebuchet MS", 10), insertbackground=text_dark
                 ).pack(fill=tk.X, padx=16, ipady=5)

        tk.Label(self, text="Aliases (comma-separated, include the canonical name):",
                 bg=bg, fg=text_dark, font=("Trebuchet MS", 9, "bold")
                 ).pack(anchor=tk.W, padx=16, pady=(10, 2))
        self.alias_var = tk.StringVar(value=existing_aliases)
        tk.Entry(self, textvariable=self.alias_var, bg=soft_bg, fg=text_dark,
                 relief=tk.FLAT, font=("Trebuchet MS", 10), insertbackground=text_dark
                 ).pack(fill=tk.X, padx=16, ipady=5)

        row = tk.Frame(self, bg=bg)
        row.pack(fill=tk.X, padx=16, pady=16)
        tk.Button(row, text="Save", command=self._save,
                  bg=primary, fg=action_fg, font=("Trebuchet MS", 10, "bold"),
                  relief=tk.FLAT, pady=7, cursor="hand2"
                  ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        tk.Button(row, text="Cancel", command=self.destroy,
                  bg=soft_bg, fg=text_dark, font=("Trebuchet MS", 10, "bold"),
                  relief=tk.FLAT, pady=7, cursor="hand2"
                  ).pack(side=tk.LEFT, fill=tk.X, expand=True)

    def _save(self) -> None:
        name = self.name_var.get().strip().upper()
        if not name:
            messagebox.showwarning("Missing Name", "Trade name cannot be empty.", parent=self)
            return
        aliases = [a.strip().upper() for a in self.alias_var.get().split(",") if a.strip()]
        if name not in aliases:
            aliases.insert(0, name)
        self.result_name    = name
        self.result_aliases = aliases
        self.destroy()


# ─────────────────────────────────────────────────────────────────────────────
#  Takeoff folder name constant
# ─────────────────────────────────────────────────────────────────────────────

TAKEOFF_FOLDER_NAME = "TAKE OFF SHEETS, EXCEL + PLANSWIFT - BLUE BEAM"

DEFAULT_TRADES: Dict[str, List[str]] = {
    "ARCHITECTURAL":   ["ARCHITECTURAL", "ARCH", "AR", "A", "ID"],
    "STRUCTURAL":      ["STRUCTURAL", "STRUC", "STR"],
    "MECHANICAL":      ["MECHANICAL", "MECH", "HVAC"],
    "ELECTRICAL":      ["ELECTRICAL", "ELEC"],
    "PLUMBING":        ["PLUMBING", "PLUM"],
    "FIRE PROTECTION": ["FIRE PROTECTION", "FIRE PROT", "FIRE"],
}

TRADE_COLOR_MAP: Dict[str, str] = {
    "ARCHITECTURAL":   "#4e73df",
    "STRUCTURAL":      "#6f42c1",
    "MECHANICAL":      "#c0392b",
    "ELECTRICAL":      "#d4ac0d",
    "PLUMBING":        "#1f8fce",
    "FIRE PROTECTION": "#e67e22",
}

TRADE_ICON_MAP: Dict[str, str] = {
    "ARCHITECTURAL":   "🏛",
    "STRUCTURAL":      "🏗",
    "MECHANICAL":      "⚙",
    "ELECTRICAL":      "⚡",
    "PLUMBING":        "🔧",
    "FIRE PROTECTION": "🔥",
}


# ─────────────────────────────────────────────────────────────────────────────
#  Main GUI  —  Folder Generator only
# ─────────────────────────────────────────────────────────────────────────────

class FolderGeneratorGUI:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("FILER  ·  Folder Generator + Organizer")
        self.root.geometry("1200x860")
        self.root.minsize(900, 660)
        self.root.resizable(True, True)
        _apply_window_icon(self.root)

        self.dark_mode = tk.BooleanVar(value=True)
        self._apply_theme_palette(True)
        self.root.configure(bg=self.bg_color)

        # Core state
        self.selected_path       = tk.StringVar()
        self.status_bar_var      = tk.StringVar(value="Hello! Welcome to FILER Folder Generator + Organizer.")
        self.auto_trade_var      = tk.BooleanVar(value=True)
        self._trade_selected:    Dict[str, tk.BooleanVar] = {}
        self._extra_folders:     List[str] = []
        self._trade_card_images: List[object] = []
        self._trade_image_cache: Dict[Tuple[str, int], object] = {}
        self.trade_alias_vars:   Dict[str, tk.StringVar] = {}
        self._active_main_tab    = "generator"

        # Organizer state
        self.organizer_drive_var       = tk.StringVar()
        self.organizer_root_var        = tk.StringVar()
        self.organizer_path_var        = tk.StringVar()
        self.organizer_other_path_var  = tk.StringVar()
        self.organizer_search_var      = tk.StringVar()
        self.organizer_show_hidden_var = tk.BooleanVar(value=False)
        self.organizer_summary_var     = tk.StringVar(value="Select a folder to begin organizing.")
        self.organizer_other_summary_var = tk.StringVar(value="Select a folder to begin organizing.")
        self.organizer_clipboard_var   = tk.StringVar(value="Clipboard: empty")
        self.organizer_selection_var   = tk.StringVar(value="No selection")
        self.dashboard_target_var      = tk.StringVar(value="")
        self.dashboard_status_var      = tk.StringVar(value="Select a folder or drive to analyze.")
        self.dashboard_size_var        = tk.StringVar(value="0 B")
        self.dashboard_files_var       = tk.StringVar(value="0 files")
        self.dashboard_folders_var     = tk.StringVar(value="0 folders")
        self.dashboard_largest_var     = tk.StringVar(value="No files yet")
        self.dashboard_blocked_var     = tk.StringVar(value="0 blocked")
        self._organizer_available_drives: List[str] = []
        self._organizer_current_dir: Optional[Path] = None
        self._organizer_other_current_dir: Optional[Path] = None
        self._organizer_history: List[Path] = []
        self._organizer_history_index = -1
        self._organizer_other_history: List[Path] = []
        self._organizer_other_history_index = -1
        self._organizer_item_map: Dict[str, Tuple[Path, bool]] = {}
        self._organizer_other_item_map: Dict[str, Tuple[Path, bool]] = {}
        self._organizer_tree_paths: Dict[str, Path] = {}
        self._organizer_root_iid: Optional[str] = None
        self._organizer_clipboard_paths: List[Path] = []
        self._organizer_clipboard_mode = "copy"
        self._organizer_file_icon_cache: Dict[str, object] = {}
        self._organizer_drag_paths: List[Path] = []
        self._organizer_drag_start: Optional[Tuple[int, int]] = None
        self._organizer_dragging = False
        self._organizer_drag_ghost: Optional[tk.Toplevel] = None
        self._organizer_drag_control_pressed = False
        self._organizer_suppress_tree_select = False
        self._organizer_history: List[Path] = []
        self._organizer_history_index = -1
        self._organizer_sort_key = "name"
        self._organizer_sort_reverse = False
        self._organizer_undo_stack: List[Dict[str, object]] = []
        self._organizer_transfer_queue: "queue.Queue[Tuple[str, Dict[str, object]]]" = queue.Queue()
        self._organizer_transfer_thread: Optional[threading.Thread] = None
        self._organizer_transfer_running = False
        self._organizer_transfer_started_at = 0.0
        self._organizer_transfer_context: Dict[str, object] = {}
        self._organizer_transfer_dialog: Optional[tk.Toplevel] = None
        self._organizer_transfer_pause_event = threading.Event()
        self._organizer_transfer_pause_event.set()
        self._organizer_transfer_cancel_event = threading.Event()
        self._organizer_transfer_process: Optional[subprocess.Popen] = None
        self._organizer_transfer_paused = False
        self._organizer_transfer_conflict_policy_value = "rename"
        self.organizer_transfer_conflict_var = tk.StringVar(value="Auto Rename")
        self._dashboard_queue: "queue.Queue[Tuple[str, Dict[str, object]]]" = queue.Queue()
        self._dashboard_thread: Optional[threading.Thread] = None
        self._dashboard_running = False
        self._dashboard_cancel_event = threading.Event()
        self._dashboard_last_stats: Optional[Dict[str, object]] = None

        # Trade config
        self._trade_config_path = Path(__file__).with_name("trades_config.json")
        self.custom_trade_map:  Dict[str, List[str]] = {}
        self._load_trade_config()

        self._apply_modern_style()
        self._build_menu()
        self._build_layout()
        self.root.bind("<Control-d>", lambda e: self._toggle_dark_mode())
        self._bind_global_shortcuts()

    # ── Theme ─────────────────────────────────────────────────────────────────

    def _apply_theme_palette(self, dark: bool) -> None:
        if dark:
            self.bg_color       = "#1a2330"
            self.card_bg        = "#223041"
            self.primary_color  = "#3f78b5"
            self.success_color  = "#5f9274"
            self.warning_color  = "#ba8a45"
            self.text_dark      = "#edf3fa"
            self.text_light     = "#a7b9cc"
            self.border_color   = "#4a5d73"
            self.soft_bg        = "#1f2d3c"
            self.sidebar_bg     = "#16202b"
            self.sidebar_accent = self.primary_color
            self.sidebar_muted  = "#90a5bb"
            self.sidebar_active = "#294055"
            self.accent2        = "#b87882"
            self.header_bg      = "#13202a"
            self.tab_active_bg  = "#223041"
            self.tab_idle_bg    = "#16202b"
            self.tab_active_fg  = "#edf3fa"
            self.tab_idle_fg    = "#a7b9cc"
            self.primary_text_color = "#f7fbff"
            self.selection_fg       = "#f7fbff"
        else:
            self.bg_color       = "#e8eef5"
            self.card_bg        = "#f7fbff"
            self.primary_color  = "#406f9f"
            self.success_color  = "#6f947f"
            self.warning_color  = "#ba9051"
            self.text_dark      = "#243547"
            self.text_light     = "#61768c"
            self.border_color   = "#bccbda"
            self.soft_bg        = "#dde7f0"
            self.sidebar_bg     = "#dfe8f1"
            self.sidebar_accent = self.primary_color
            self.sidebar_muted  = "#6f8498"
            self.sidebar_active = "#d1dde8"
            self.accent2        = "#b67c84"
            self.header_bg      = "#d8e2ec"
            self.tab_active_bg  = "#f8fafc"
            self.tab_idle_bg    = "#dde7f0"
            self.tab_active_fg  = "#253546"
            self.tab_idle_fg    = "#61768c"
            self.primary_text_color = "#f7fbff"
            self.selection_fg       = "#f7fbff"

    def _apply_modern_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TCombobox",
                        fieldbackground=self.soft_bg, background=self.soft_bg,
                        foreground=self.text_dark, bordercolor=self.border_color,
                        selectbackground=self.primary_color,
                        arrowsize=14, padding=6, relief="flat")
        style.map("TCombobox",
                  fieldbackground=[("readonly", self.soft_bg)],
                  selectbackground=[("readonly", self.primary_color)],
                  selectforeground=[("readonly", self.selection_fg)])
        style.configure("Treeview",
                        background=self.soft_bg,
                        foreground=self.text_dark,
                        fieldbackground=self.soft_bg,
                        bordercolor=self.border_color,
                        lightcolor=self.border_color,
                        darkcolor=self.border_color,
                        rowheight=26,
                        font=("Consolas", 9))
        style.configure("Treeview.Heading",
                        background=self.card_bg,
                        foreground=self.text_light,
                        bordercolor=self.border_color,
                        font=("Trebuchet MS", 8, "bold"))
        style.map("Treeview",
                  background=[("selected", self.primary_color)],
                  foreground=[("selected", self.selection_fg)])
        style.configure("Organizer.Treeview",
                        background=self.soft_bg,
                        foreground=self.text_dark,
                        fieldbackground=self.soft_bg,
                        bordercolor=self.border_color,
                        lightcolor=self.border_color,
                        darkcolor=self.border_color,
                        rowheight=30,
                        font=("Trebuchet MS", 10))
        style.configure("Organizer.Treeview.Heading",
                        background=self.card_bg,
                        foreground=self.text_light,
                        bordercolor=self.border_color,
                        font=("Trebuchet MS", 9, "bold"))
        style.map("Organizer.Treeview",
                  background=[("selected", self.primary_color)],
                  foreground=[("selected", self.selection_fg)])
        style.configure("TNotebook",
                        background=self.bg_color,
                        borderwidth=0,
                        tabmargins=[0, 0, 0, 0])
        style.configure("TNotebook.Tab",
                        background=self.tab_idle_bg,
                        foreground=self.tab_idle_fg,
                        padding=[16, 8],
                        font=("Trebuchet MS", 9, "bold"),
                        borderwidth=0)
        style.map("TNotebook.Tab",
                  background=[("selected", self.tab_active_bg),
                               ("active", self.soft_bg)],
                  foreground=[("selected", self.tab_active_fg),
                               ("active", self.text_dark)])

    def _toggle_dark_mode(self, flip: bool = True) -> None:
        if flip:
            self.dark_mode.set(not self.dark_mode.get())
        self._apply_theme_palette(self.dark_mode.get())
        self._apply_modern_style()
        self._build_menu()
        self._build_layout()

    # ── Menu ──────────────────────────────────────────────────────────────────

    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)

        fm = tk.Menu(menubar, tearoff=0)
        fm.add_command(label="Browse Working Folder", command=self.browse_folder)
        fm.add_separator()
        fm.add_command(label="Exit", command=self.root.quit)
        menubar.add_cascade(label="File", menu=fm)

        vm = tk.Menu(menubar, tearoff=0)
        vm.add_checkbutton(label="Dark Mode (Ctrl+D)", variable=self.dark_mode,
                           command=lambda: self._toggle_dark_mode(flip=False))
        menubar.add_cascade(label="View", menu=vm)

        hm = tk.Menu(menubar, tearoff=0)
        hm.add_command(label="Usage Tips", command=lambda: messagebox.showinfo("Tips",
            "1. Select a working folder first.\n"
            "2. Use the Organizer tab for file actions, shortcuts, and drag/drop.\n"
            "3. Enter a project/folder name.\n"
            "4. Toggle trades with the coloured tag buttons.\n"
            "5. Add extra subfolders as needed.\n"
            "6. Press Ctrl+D to toggle dark/light mode."))
        menubar.add_cascade(label="Help", menu=hm)
        self.root.config(menu=menubar)

    # ── Layout ────────────────────────────────────────────────────────────────

    def _build_layout(self) -> None:
        if hasattr(self, "_main_container") and self._main_container.winfo_exists():
            self._main_container.destroy()

        self.root.configure(bg=self.bg_color)
        self._main_container = tk.Frame(self.root, bg=self.bg_color)
        self._main_container.pack(fill=tk.BOTH, expand=True)

        # ── HEADER ────────────────────────────────────────────────────────
        header = tk.Frame(self._main_container, bg=self.header_bg, height=84)
        header.pack(fill=tk.X)
        header.pack_propagate(False)

        logo_zone = tk.Frame(header, bg=self.header_bg)
        logo_zone.pack(side=tk.LEFT, padx=(14, 0))
        tk.Label(logo_zone, text="◈", font=("Trebuchet MS", 18, "bold"),
                 fg=self.primary_color, bg=self.header_bg).pack(anchor=tk.W, pady=(16, 0))

        tk.Frame(header, bg=self.primary_color, width=4).pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12))

        title_zone = tk.Frame(header, bg=self.header_bg)
        title_zone.pack(side=tk.LEFT)
        tk.Label(title_zone, text="PROJECT FOLDER GENERATOR",
                 font=("Trebuchet MS", 8, "bold"), fg=self.primary_color,
                 bg=self.header_bg).pack(anchor=tk.W, pady=(12, 0))
        tk.Label(title_zone, text="FILER",
                 font=("Trebuchet MS", 16, "bold"),
                 fg=self.text_dark,
                 bg=self.header_bg).pack(anchor=tk.W)
        tk.Label(title_zone, text="Generate and organize project folders in one workspace",
                 font=("Consolas", 8), fg=self.text_light, bg=self.header_bg
                 ).pack(anchor=tk.W, pady=(0, 8))

        right_zone = tk.Frame(header, bg=self.header_bg)
        right_zone.pack(side=tk.RIGHT, padx=14)
        mode_icon = "☀" if self.dark_mode.get() else "◑"
        mode_lbl  = "LIGHT" if self.dark_mode.get() else "DARK"
        tk.Button(right_zone,
                  text=f"{mode_icon}  {mode_lbl} MODE",
                  command=self._toggle_dark_mode,
                  bg=self.primary_color,
                  fg=self.primary_text_color,
                  font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=10, pady=6, bd=0
                  ).pack(side=tk.RIGHT, pady=12)

        # Amber accent line
        tk.Frame(self._main_container, bg=self.warning_color, height=2).pack(fill=tk.X)

        # ── BODY ──────────────────────────────────────────────────────────
        body = tk.Frame(self._main_container, bg=self.bg_color)
        body.pack(fill=tk.BOTH, expand=True)

        self._build_sidebar(body)
        tk.Frame(body, bg=self.border_color, width=1).pack(side=tk.LEFT, fill=tk.Y)

        content = tk.Frame(body, bg=self.bg_color)
        content.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.main_notebook = ttk.Notebook(content)
        self.main_notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        self.main_notebook.bind("<<NotebookTabChanged>>", self._on_main_tab_changed)

        self.generator_tab = tk.Frame(self.main_notebook, bg=self.bg_color)
        self.dashboard_tab = tk.Frame(self.main_notebook, bg=self.bg_color)
        self.organizer_tab = tk.Frame(self.main_notebook, bg=self.bg_color)

        self.main_notebook.add(self.generator_tab, text="Folder Generator")
        self.main_notebook.add(self.dashboard_tab, text="Dashboard")
        self.main_notebook.add(self.organizer_tab, text="Organizer")

        self._build_main_content(self.generator_tab)
        self._build_dashboard_tab(self.dashboard_tab)
        self._build_organizer_tab(self.organizer_tab)

        if self._active_main_tab == "dashboard":
            self.main_notebook.select(self.dashboard_tab)
        elif self._active_main_tab == "organizer":
            self.main_notebook.select(self.organizer_tab)
        else:
            self.main_notebook.select(self.generator_tab)

        # ── STATUS BAR ────────────────────────────────────────────────────
        status_bar = tk.Frame(self._main_container, bg=self.header_bg, height=28)
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)
        status_bar.pack_propagate(False)
        self._status_dot = tk.Label(status_bar, text="●", font=("Consolas", 8),
                                     bg=self.header_bg, fg=self.text_light)
        self._status_dot.pack(side=tk.LEFT, padx=(10, 4))
        self._status_bar_label = tk.Label(
            status_bar, textvariable=self.status_bar_var,
            font=("Consolas", 8), bg=self.header_bg, fg=self.text_light, anchor=tk.W)
        self._status_bar_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(status_bar, text="v2.2 · Generator + Organizer", font=("Consolas", 8),
                 bg=self.header_bg, fg=self.sidebar_muted).pack(side=tk.RIGHT, padx=10)

    def _set_status(self, text: str, level: str = "info") -> None:
        colors = {"info": self.text_light, "done": self.success_color,
                  "error": self.accent2, "loading": self.warning_color}
        self.status_bar_var.set(text)
        fg = colors.get(level, self.text_light)
        if hasattr(self, "_status_bar_label") and self._status_bar_label.winfo_exists():
            self._status_bar_label.config(fg=fg)
        if hasattr(self, "_status_dot") and self._status_dot.winfo_exists():
            self._status_dot.config(fg=fg)

    def _on_main_tab_changed(self, _event=None) -> None:
        if not hasattr(self, "main_notebook"):
            return
        current = self.main_notebook.select()
        if current == str(self.dashboard_tab):
            self._active_main_tab = "dashboard"
        elif current == str(self.organizer_tab):
            self._active_main_tab = "organizer"
        else:
            self._active_main_tab = "generator"

    def _bind_global_shortcuts(self) -> None:
        bindings = {
            "<Control-z>": lambda e: self._organizer_shortcut_undo(),
            "<Control-Z>": lambda e: self._organizer_shortcut_undo(),
            "<Control-c>": lambda e: self._organizer_shortcut_copy(False),
            "<Control-x>": lambda e: self._organizer_shortcut_copy(True),
            "<Control-v>": lambda e: self._organizer_shortcut_paste(),
            "<Control-n>": lambda e: self._organizer_shortcut_new_file(),
            "<Control-Shift-N>": lambda e: self._organizer_shortcut_new_folder(),
            "<Control-Shift-n>": lambda e: self._organizer_shortcut_new_folder(),
            "<Delete>": lambda e: self._organizer_shortcut_delete(),
            "<F2>": lambda e: self._organizer_shortcut_rename(),
            "<Control-f>": lambda e: self._organizer_shortcut_focus_search(),
            "<Control-r>": lambda e: self._organizer_shortcut_refresh(),
            "<Control-a>": lambda e: self._organizer_shortcut_select_all(),
            "<Return>": lambda e: self._organizer_shortcut_open(),
            "<BackSpace>": lambda e: self._organizer_shortcut_go_up(),
            "<Alt-Left>": lambda e: self._organizer_shortcut_back(),
            "<Alt-Right>": lambda e: self._organizer_shortcut_forward(),
        }
        for sequence, handler in bindings.items():
            self.root.bind(sequence, handler, add="+")

    def _shortcut_text_focus(self) -> bool:
        focus = self.root.focus_get()
        if not focus:
            return False
        return focus.winfo_class() in {"Entry", "Text", "TEntry", "TCombobox", "Spinbox"}

    def _organizer_shortcuts_enabled(self, allow_text_focus: bool = False) -> bool:
        if self._active_main_tab != "organizer" or not hasattr(self, "organizer_tab"):
            return False
        focus = self.root.focus_get()
        if focus and not self._is_descendant(focus, self.organizer_tab):
            return False
        if not allow_text_focus and self._shortcut_text_focus():
            return False
        return True

    def _organizer_shortcut_copy(self, cut: bool) -> Optional[str]:
        if not self._organizer_shortcuts_enabled():
            return None
        self._organizer_copy_selected(cut=cut)
        return "break"

    def _organizer_shortcut_paste(self) -> Optional[str]:
        if not self._organizer_shortcuts_enabled():
            return None
        self._organizer_paste()
        return "break"

    def _organizer_shortcut_new_file(self) -> Optional[str]:
        if not self._organizer_shortcuts_enabled():
            return None
        self._organizer_create_new_file()
        return "break"

    def _organizer_shortcut_new_folder(self) -> Optional[str]:
        if not self._organizer_shortcuts_enabled():
            return None
        self._organizer_create_new_folder()
        return "break"

    def _organizer_shortcut_delete(self) -> Optional[str]:
        if not self._organizer_shortcuts_enabled():
            return None
        self._organizer_delete_selected()
        return "break"

    def _organizer_shortcut_rename(self) -> Optional[str]:
        if not self._organizer_shortcuts_enabled():
            return None
        self._organizer_rename_selected()
        return "break"

    def _organizer_shortcut_focus_search(self) -> Optional[str]:
        if not self._organizer_shortcuts_enabled(allow_text_focus=True):
            return None
        if hasattr(self, "_organizer_search_entry"):
            self._organizer_search_entry.focus_set()
            self._organizer_search_entry.select_range(0, tk.END)
        return "break"

    def _organizer_shortcut_refresh(self) -> Optional[str]:
        if not self._organizer_shortcuts_enabled(allow_text_focus=True):
            return None
        self._organizer_refresh()
        return "break"

    def _organizer_shortcut_undo(self) -> Optional[str]:
        if not self._organizer_shortcuts_enabled():
            return None
        self._organizer_undo_last_action()
        return "break"

    def _organizer_shortcut_select_all(self) -> Optional[str]:
        if not self._organizer_shortcuts_enabled():
            return None
        if hasattr(self, "organizer_items_tree"):
            children = self.organizer_items_tree.get_children()
            if children:
                self.organizer_items_tree.selection_set(children)
        return "break"

    def _organizer_shortcut_open(self) -> Optional[str]:
        if not self._organizer_shortcuts_enabled():
            return None
        self._organizer_open_selected()
        return "break"

    def _organizer_shortcut_go_up(self) -> Optional[str]:
        if not self._organizer_shortcuts_enabled():
            return None
        self._organizer_go_up()
        return "break"

    def _organizer_shortcut_back(self) -> Optional[str]:
        if not self._organizer_shortcuts_enabled(allow_text_focus=True):
            return None
        self._organizer_go_back()
        return "break"

    def _organizer_shortcut_forward(self) -> Optional[str]:
        if not self._organizer_shortcuts_enabled(allow_text_focus=True):
            return None
        self._organizer_go_forward()
        return "break"

    def _is_descendant(self, widget, ancestor) -> bool:
        current = widget
        while current is not None:
            if current == ancestor:
                return True
            parent_name = current.winfo_parent()
            if not parent_name:
                break
            try:
                current = current._nametowidget(parent_name)
            except Exception:
                break
        return False

    def _bind_tree_mousewheel(self, widget: tk.Widget, target: Optional[tk.Widget] = None) -> None:
        scroll_target = target or widget
        widget.bind("<MouseWheel>", lambda e, w=scroll_target: self._on_tree_mousewheel(e, w), add="+")
        widget.bind("<Button-4>", lambda e, w=scroll_target: self._on_tree_mousewheel_linux(e, w, -1), add="+")
        widget.bind("<Button-5>", lambda e, w=scroll_target: self._on_tree_mousewheel_linux(e, w, 1), add="+")

    def _on_tree_mousewheel(self, event, widget: tk.Widget) -> str:
        delta = event.delta
        if delta == 0:
            return "break"
        steps = int(-delta / 120)
        if steps == 0:
            steps = -1 if delta > 0 else 1
        widget.yview_scroll(steps, "units")
        return "break"

    def _on_tree_mousewheel_linux(self, _event, widget: tk.Widget, steps: int) -> str:
        widget.yview_scroll(steps, "units")
        return "break"

    # ── Sidebar ───────────────────────────────────────────────────────────────

    def _build_sidebar(self, parent: tk.Widget) -> None:
        sidebar = tk.Frame(parent, bg=self.sidebar_bg, width=220)
        sidebar.pack(side=tk.LEFT, fill=tk.Y)
        sidebar.pack_propagate(False)

        # Quick jump section
        hdr = tk.Frame(sidebar, bg=self.sidebar_bg)
        hdr.pack(fill=tk.X, pady=(12, 0))
        tk.Frame(hdr, bg=self.sidebar_accent, width=3).pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(hdr, text="  QUICK JUMP",
                 font=("Trebuchet MS", 8, "bold"), fg=self.sidebar_accent,
                 bg=self.sidebar_bg).pack(side=tk.LEFT, pady=6)

        desk = Path.home() / "Desktop"
        desk_target = str(desk if desk.exists() else Path.home())

        def _sidebar_btn(text, icon, cmd):
            f = tk.Frame(sidebar, bg=self.sidebar_bg, cursor="hand2")
            f.pack(fill=tk.X)
            def _enter(e):
                f.config(bg=self.sidebar_active)
                for w in f.winfo_children():
                    try: w.config(bg=self.sidebar_active)
                    except Exception: pass
            def _leave(e):
                f.config(bg=self.sidebar_bg)
                for w in f.winfo_children():
                    try: w.config(bg=self.sidebar_bg)
                    except Exception: pass
            f.bind("<Enter>", _enter); f.bind("<Leave>", _leave); f.bind("<Button-1>", lambda e: cmd())
            tk.Label(f, text=icon, font=("Trebuchet MS", 10),
                     bg=self.sidebar_bg, fg=self.sidebar_muted, width=3
                     ).pack(side=tk.LEFT, padx=(8, 0), pady=7)
            lbl = tk.Label(f, text=text, font=("Trebuchet MS", 9),
                           bg=self.sidebar_bg, fg=self.sidebar_muted, anchor=tk.W)
            lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 8))
            lbl.bind("<Button-1>", lambda e: cmd())
            lbl.bind("<Enter>", _enter); lbl.bind("<Leave>", _leave)

        _sidebar_btn("Desktop", "▭", lambda: self._set_working_folder(desk_target))
        _sidebar_btn("Browse…", "📂", self.browse_folder)
        _sidebar_btn("Home", "⌂", lambda: self._set_working_folder(str(Path.home())))

        # Current path section
        path_hdr = tk.Frame(sidebar, bg=self.sidebar_bg)
        path_hdr.pack(fill=tk.X, pady=(12, 0))
        tk.Frame(path_hdr, bg=self.sidebar_accent, width=3).pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(path_hdr, text="  WORKING FOLDER",
                 font=("Trebuchet MS", 8, "bold"), fg=self.sidebar_accent,
                 bg=self.sidebar_bg).pack(side=tk.LEFT, pady=6)

        self._sidebar_path_lbl = tk.Label(
            sidebar, textvariable=self.selected_path,
            bg=self.sidebar_bg, fg=self.sidebar_muted,
            justify=tk.LEFT, wraplength=195, anchor=tk.W,
            font=("Consolas", 8))
        self._sidebar_path_lbl.pack(fill=tk.X, padx=12, pady=(4, 0))

        self._sidebar_no_path_lbl = tk.Label(
            sidebar, text="No folder selected",
            bg=self.sidebar_bg, fg=self.sidebar_muted,
            font=("Consolas", 8, "italic"))
        self._sidebar_no_path_lbl.pack(fill=tk.X, padx=12, pady=(2, 12))

        # Trade summary section
        trades_hdr = tk.Frame(sidebar, bg=self.sidebar_bg)
        trades_hdr.pack(fill=tk.X, pady=(4, 0))
        tk.Frame(trades_hdr, bg=self.sidebar_accent, width=3).pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(trades_hdr, text="  ACTIVE TRADES",
                 font=("Trebuchet MS", 8, "bold"), fg=self.sidebar_accent,
                 bg=self.sidebar_bg).pack(side=tk.LEFT, pady=6)

        self._sidebar_trades_frame = tk.Frame(sidebar, bg=self.sidebar_bg)
        self._sidebar_trades_frame.pack(fill=tk.X, padx=10, pady=(4, 8))
        self._refresh_sidebar_trades()

        # Structure preview section
        struct_hdr = tk.Frame(sidebar, bg=self.sidebar_bg)
        struct_hdr.pack(fill=tk.X, pady=(4, 0))
        tk.Frame(struct_hdr, bg=self.sidebar_accent, width=3).pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(struct_hdr, text="  FOLDER PREVIEW",
                 font=("Trebuchet MS", 8, "bold"), fg=self.sidebar_accent,
                 bg=self.sidebar_bg).pack(side=tk.LEFT, pady=6)

        preview_wrap = tk.Frame(sidebar, bg=self.sidebar_bg)
        preview_wrap.pack(fill=tk.BOTH, expand=True, padx=8, pady=(4, 8))
        self._sidebar_preview_text = tk.Text(
            preview_wrap, bg=self.sidebar_bg, fg=self.sidebar_muted,
            font=("Consolas", 8), relief=tk.FLAT, bd=0,
            state=tk.DISABLED, wrap=tk.NONE, height=12)
        self._sidebar_preview_text.pack(fill=tk.BOTH, expand=True)
        self._update_structure_preview()

    def _refresh_sidebar_trades(self) -> None:
        if not hasattr(self, "_sidebar_trades_frame"):
            return
        for w in self._sidebar_trades_frame.winfo_children():
            w.destroy()
        trades = list(self.custom_trade_map.keys())
        if not trades:
            tk.Label(self._sidebar_trades_frame, text="No trades configured.",
                     bg=self.sidebar_bg, fg=self.sidebar_muted,
                     font=("Consolas", 8, "italic")).pack(anchor=tk.W)
            return
        for t in trades:
            colour = self.primary_color
            icon   = TRADE_ICON_MAP.get(t, "📁")
            trade_photo = self._get_trade_photo(t, size=15)
            is_on  = self._trade_selected.get(t, tk.BooleanVar(value=True)).get()
            row = tk.Frame(self._sidebar_trades_frame, bg=self.sidebar_bg)
            row.pack(fill=tk.X, pady=1)
            dot = tk.Canvas(row, width=8, height=8, bg=self.sidebar_bg, highlightthickness=0)
            dot.pack(side=tk.LEFT, padx=(0, 5))
            dot.create_oval(0, 0, 8, 8, fill=colour if is_on else self.border_color, outline="")
            if trade_photo:
                icon_label = tk.Label(row, image=trade_photo, bg=self.sidebar_bg)
                icon_label.image = trade_photo
                icon_label.pack(side=tk.LEFT, padx=(0, 5))
                text = t
            else:
                text = f"{icon} {t}"
            tk.Label(row, text=text, font=("Consolas", 8),
                     bg=self.sidebar_bg, fg=colour if is_on else self.border_color,
                     anchor=tk.W).pack(side=tk.LEFT, fill=tk.X, expand=True)

    def _update_structure_preview(self) -> None:
        if not hasattr(self, "_sidebar_preview_text"):
            return
        name = getattr(self, "_preview_folder_name", "") or "<Project Name>"
        trades = [t for t, v in self._trade_selected.items() if v.get()] if self._trade_selected else list(self.custom_trade_map.keys())
        extras = getattr(self, "_extra_folders", [])

        lines = [f"📁 {name}/"]
        today = datetime.now().strftime("%y%m%d")

        if trades:
            lines.append("  📁 DRAWINGS/")
            for t in trades[:4]:
                lines.append(f"    📁 {t}/")
                lines.append(f"      📁 {today}/")
            if len(trades) > 4:
                lines.append(f"    … +{len(trades)-4} more")

            lines.append("  📁 TAKE OFF SHEETS…/")
            for t in trades[:2]:
                lines.append(f"    📁 {t}/")
            if len(trades) > 2:
                lines.append(f"    … +{len(trades)-2} more")

        lines.append("  📁 COST PLAN/")
        lines.append("    📁 DRAFTS/")
        lines.append("    📁 SUBMITTED/")

        for ef in extras:
            lines.append(f"  📁 {ef}/")

        self._sidebar_preview_text.config(state=tk.NORMAL)
        self._sidebar_preview_text.delete("1.0", tk.END)
        self._sidebar_preview_text.insert("1.0", "\n".join(lines))
        self._sidebar_preview_text.config(state=tk.DISABLED)

    # ── Main Content ──────────────────────────────────────────────────────────

    def _build_main_content(self, parent: tk.Frame) -> None:
        P = 14

        # Scrollable main area
        outer = tk.Frame(parent, bg=self.bg_color)
        outer.pack(fill=tk.BOTH, expand=True)
        sb = tk.Scrollbar(outer, orient=tk.VERTICAL)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        canvas = tk.Canvas(outer, bg=self.bg_color, highlightthickness=0, yscrollcommand=sb.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.config(command=canvas.yview)
        inner = tk.Frame(canvas, bg=self.bg_color)
        win = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: (
            canvas.configure(scrollregion=canvas.bbox("all")),
            canvas.itemconfig(win, width=canvas.winfo_width())))
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(win, width=e.width))
        canvas.bind("<MouseWheel>",
            lambda e: canvas.yview_scroll(int(-1 * e.delta / 120), "units"))

        def card():
            wrapper = tk.Frame(inner, bg=self.bg_color)
            wrapper.pack(fill=tk.X, padx=P, pady=(0, 10))
            tk.Frame(wrapper, bg=self.primary_color, width=3).pack(side=tk.LEFT, fill=tk.Y)
            c = tk.Frame(wrapper, bg=self.card_bg,
                         highlightthickness=1, highlightbackground=self.border_color)
            c.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            return c

        def section_title(text):
            row = tk.Frame(inner, bg=self.bg_color)
            row.pack(fill=tk.X, padx=P, pady=(14, 4))
            tk.Label(row, text=text.upper(),
                     font=("Trebuchet MS", 9, "bold"),
                     bg=self.bg_color, fg=self.text_light).pack(side=tk.LEFT)
            tk.Frame(row, bg=self.border_color, height=1
                     ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0), pady=6)

        # ── Section 1: Working Folder ──────────────────────────────────────
        section_title("Working Folder")
        wf = card()
        wf_hdr = tk.Frame(wf, bg=self.soft_bg)
        wf_hdr.pack(fill=tk.X)
        tk.Label(wf_hdr, text="SELECT WHERE TO CREATE YOUR PROJECT",
                 font=("Trebuchet MS", 7, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(anchor=tk.W, padx=12, pady=6)

        path_row = tk.Frame(wf, bg=self.card_bg)
        path_row.pack(fill=tk.X, padx=12, pady=(10, 4))
        tk.Label(path_row, text="CURRENT PATH:", font=("Trebuchet MS", 7, "bold"),
                 bg=self.card_bg, fg=self.text_light).pack(anchor=tk.W)
        tk.Label(path_row, textvariable=self.selected_path,
                 font=("Consolas", 9), bg=self.card_bg, fg=self.text_dark,
                 wraplength=560, justify=tk.LEFT).pack(anchor=tk.W, pady=(2, 0))

        browse_btn = tk.Button(wf, text="▶  BROWSE FOLDER", command=self.browse_folder,
                               bg=self.primary_color, fg=self.primary_text_color,
                               font=("Trebuchet MS", 9, "bold"),
                               relief=tk.FLAT, cursor="hand2", pady=9, bd=0)
        browse_btn.pack(fill=tk.X, padx=12, pady=(6, 8))
        Tooltip(browse_btn, "Choose the parent folder where your new project will be created.")

        folder_contents_wrap = tk.Frame(wf, bg=self.card_bg)
        folder_contents_wrap.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))

        folder_contents_head = tk.Frame(folder_contents_wrap, bg=self.card_bg)
        folder_contents_head.pack(fill=tk.X, pady=(0, 4))
        tk.Label(folder_contents_head, text="CURRENT FOLDER CONTENTS:",
                 font=("Trebuchet MS", 7, "bold"),
                 bg=self.card_bg, fg=self.text_light).pack(side=tk.LEFT)
        self._folder_contents_summary_lbl = tk.Label(
            folder_contents_head, text="",
            font=("Consolas", 8), bg=self.card_bg, fg=self.text_light)
        self._folder_contents_summary_lbl.pack(side=tk.RIGHT)

        folder_contents_body = tk.Frame(folder_contents_wrap, bg=self.soft_bg,
                                        highlightthickness=1, highlightbackground=self.border_color)
        folder_contents_body.pack(fill=tk.BOTH, expand=True)

        folder_contents_list_wrap = tk.Frame(folder_contents_body, bg=self.soft_bg)
        folder_contents_list_wrap.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

        folder_contents_sb = tk.Scrollbar(folder_contents_list_wrap)
        folder_contents_sb.pack(side=tk.RIGHT, fill=tk.Y)

        self._folder_contents_listbox = tk.Listbox(
            folder_contents_list_wrap,
            yscrollcommand=folder_contents_sb.set,
            font=("Consolas", 9),
            bg=self.soft_bg,
            fg=self.text_dark,
            relief=tk.FLAT,
            bd=0,
            activestyle="none",
            selectbackground=self.primary_color,
            selectforeground=self.primary_text_color,
        )
        self._folder_contents_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        folder_contents_sb.config(command=self._folder_contents_listbox.yview)
        self._folder_contents_items: List[Tuple[str, bool]] = []
        self._folder_contents_listbox.bind("<Double-Button-1>", self._open_selected_working_folder_item)

        folder_contents_actions = tk.Frame(folder_contents_wrap, bg=self.card_bg)
        folder_contents_actions.pack(fill=tk.X)
        tk.Button(folder_contents_actions, text="↻ Refresh",
                  command=self._refresh_working_folder_contents,
                  bg=self.soft_bg, fg=self.text_dark,
                  font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=10, pady=5).pack(side=tk.LEFT)
        tk.Button(folder_contents_actions, text="📂 Open Selected Folder",
                  command=self._open_selected_working_folder_item,
                  bg=self.primary_color, fg=self.primary_text_color,
                  font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=10, pady=5).pack(side=tk.LEFT, padx=(6, 0))

        self._refresh_working_folder_contents()

        # ── Section 2: Project Folder Name ────────────────────────────────
        section_title("Project / Folder Name")
        nb = card()

        tk.Label(nb, text="FOLDER NAME:", font=("Trebuchet MS", 7, "bold"),
                 bg=self.card_bg, fg=self.text_light).pack(anchor=tk.W, padx=12, pady=(10, 2))
        self.custom_folder_entry = tk.Entry(
            nb, font=("Consolas", 11), relief=tk.FLAT,
            bg=self.soft_bg, fg=self.text_dark, insertbackground=self.text_dark,
            highlightthickness=1, highlightcolor=self.primary_color,
            highlightbackground=self.border_color)
        self.custom_folder_entry.pack(fill=tk.X, padx=12, pady=(0, 4), ipady=8)
        self.custom_folder_entry.bind("<Return>", lambda e: self.create_custom_folder())
        self.custom_folder_entry.bind("<KeyRelease>", self._on_name_changed)

        self.preview_label = tk.Label(nb, text="", font=("Consolas", 8),
                                      bg=self.card_bg, fg=self.success_color)
        self.preview_label.pack(anchor=tk.W, padx=12, pady=(0, 10))

        # ── Section 3: Trade Subfolders ───────────────────────────────────
        section_title("Trade Subfolders")
        tb = card()
        tb_hdr = tk.Frame(tb, bg=self.soft_bg)
        tb_hdr.pack(fill=tk.X)
        tk.Label(tb_hdr, text="TOGGLE TRADES TO INCLUDE IN THE GENERATED STRUCTURE",
                 font=("Trebuchet MS", 7, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(anchor=tk.W, padx=12, pady=6)

        auto_row = tk.Frame(tb, bg=self.card_bg)
        auto_row.pack(anchor=tk.W, padx=12, pady=(8, 4))
        tk.Checkbutton(auto_row, text="  Auto-create standard trade subfolders (DRAWINGS + TAKE OFF SHEETS)",
                       variable=self.auto_trade_var, font=("Trebuchet MS", 9, "bold"),
                       bg=self.card_bg, fg=self.text_dark,
                       selectcolor=self.soft_bg, activebackground=self.card_bg,
                       command=self._on_trade_toggle).pack(side=tk.LEFT)

        self.trade_display_frame = tk.Frame(tb, bg=self.card_bg)
        self.trade_display_frame.pack(anchor=tk.W, padx=12, pady=(2, 4), fill=tk.X)
        self._build_trade_tags()

        # Trade mgmt buttons
        trade_mgmt = tk.Frame(tb, bg=self.card_bg)
        trade_mgmt.pack(fill=tk.X, padx=12, pady=(4, 10))
        tk.Button(trade_mgmt, text="＋  Add Trade", command=self._add_trade,
                  bg=self.success_color, fg=self.primary_text_color, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, padx=10, pady=5, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(trade_mgmt, text="－  Remove Trade", command=self._remove_trade,
                  bg=self.accent2, fg=self.primary_text_color, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, padx=10, pady=5, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(trade_mgmt, text="⟳  Reset Defaults", command=self._reset_trades,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, padx=10, pady=5, cursor="hand2").pack(side=tk.LEFT)

        # ── Section 4: Quick Add Trade ────────────────────────────────────
        section_title("Quick Add Trade")
        qat = card()
        qat_hdr = tk.Frame(qat, bg=self.soft_bg)
        qat_hdr.pack(fill=tk.X)
        tk.Label(qat_hdr, text="ADD A NEW TRADE TO THE ORGANIZER",
                 font=("Trebuchet MS", 7, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(anchor=tk.W, padx=12, pady=6)

        qa_row = tk.Frame(qat, bg=self.card_bg)
        qa_row.pack(fill=tk.X, padx=12, pady=(10, 4))
        tk.Label(qa_row, text="Trade name:", font=("Consolas", 8),
                 bg=self.card_bg, fg=self.text_light).pack(side=tk.LEFT)
        self._new_trade_name_var = tk.StringVar()
        nte = tk.Entry(qa_row, textvariable=self._new_trade_name_var, font=("Consolas", 9),
                       relief=tk.FLAT, bg=self.soft_bg, fg=self.text_dark,
                       insertbackground=self.text_dark, width=18)
        nte.pack(side=tk.LEFT, padx=(4, 12), ipady=4)
        Tooltip(nte, "Full trade name e.g. SKETCHUP")

        tk.Label(qa_row, text="Short code:", font=("Consolas", 8),
                 bg=self.card_bg, fg=self.text_light).pack(side=tk.LEFT)
        self._new_trade_code_var = tk.StringVar()
        tce = tk.Entry(qa_row, textvariable=self._new_trade_code_var, font=("Consolas", 9),
                       relief=tk.FLAT, bg=self.soft_bg, fg=self.text_dark,
                       insertbackground=self.text_dark, width=8)
        tce.pack(side=tk.LEFT, padx=(4, 12), ipady=4)
        Tooltip(tce, "Short alias e.g. SKE")

        # Colour swatches
        self._new_trade_colour_var = tk.StringVar(value=self.primary_color)
        swatch_colours = [self.primary_color, self.bg_color]
        swatch_row = tk.Frame(qa_row, bg=self.card_bg)
        swatch_row.pack(side=tk.LEFT, padx=(0, 10))
        for hex_col in swatch_colours:
            sw = tk.Canvas(swatch_row, width=16, height=16, bg=self.card_bg,
                           highlightthickness=0, cursor="hand2")
            sw.pack(side=tk.LEFT, padx=1)
            sw.create_rectangle(0, 0, 16, 16, fill=hex_col, outline="")
            sw.bind("<Button-1>", lambda e, c=hex_col, s=sw: (
                self._new_trade_colour_var.set(c),
                [x.config(highlightthickness=0) for x in swatch_row.winfo_children()],
                s.config(highlightthickness=2, highlightbackground="black")))

        tk.Button(qa_row, text="Add Trade", command=self._add_quick_trade,
                  bg=self.primary_color, fg=self.primary_text_color, font=("Trebuchet MS", 9, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=8, pady=4).pack(side=tk.LEFT)

        # ── Section 5: Extra Subfolders ───────────────────────────────────
        section_title("Extra Subfolders")
        ef_card = card()
        ef_hdr = tk.Frame(ef_card, bg=self.soft_bg)
        ef_hdr.pack(fill=tk.X)
        tk.Label(ef_hdr, text="ADD CUSTOM NON-TRADE SUBFOLDERS",
                 font=("Trebuchet MS", 7, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(anchor=tk.W, padx=12, pady=6)

        self._extra_tags_frame = tk.Frame(ef_card, bg=self.card_bg)
        self._extra_tags_frame.pack(fill=tk.X, padx=12, pady=(8, 4))
        self._refresh_extra_tags()

        ef_input_row = tk.Frame(ef_card, bg=self.card_bg)
        ef_input_row.pack(fill=tk.X, padx=12, pady=(0, 12))
        tk.Label(ef_input_row, text="Folder name:", font=("Consolas", 8),
                 bg=self.card_bg, fg=self.text_light).pack(side=tk.LEFT)
        self._extra_folder_var = tk.StringVar()
        ef_entry = tk.Entry(ef_input_row, textvariable=self._extra_folder_var,
                            font=("Consolas", 9), relief=tk.FLAT,
                            bg=self.soft_bg, fg=self.text_dark,
                            insertbackground=self.text_dark, width=22)
        ef_entry.pack(side=tk.LEFT, padx=(4, 8), ipady=4)
        ef_entry.bind("<Return>", lambda e: self._add_extra_folder())
        tk.Button(ef_input_row, text="+ Add",
                  command=self._add_extra_folder,
                  bg=self.success_color, fg=self.primary_text_color,
                  font=("Trebuchet MS", 9, "bold"), relief=tk.FLAT,
                  cursor="hand2", padx=8, pady=4).pack(side=tk.LEFT)

        # ── Section 6: Create Button ──────────────────────────────────────
        section_title("Create")
        create_card = card()

        # Preview text
        self._create_preview_lbl = tk.Label(
            create_card, text="",
            font=("Consolas", 8), bg=self.card_bg, fg=self.text_light,
            wraplength=580, justify=tk.LEFT)
        self._create_preview_lbl.pack(anchor=tk.W, padx=12, pady=(10, 4))

        create_btn = tk.Button(
            create_card,
            text="▶  CREATE PROJECT FOLDER",
            command=self.create_custom_folder,
            bg=self.primary_color, fg=self.primary_text_color,
            font=("Trebuchet MS", 11, "bold"),
            relief=tk.FLAT, cursor="hand2", pady=13, bd=0)
        create_btn.pack(fill=tk.X, padx=12, pady=(0, 12))
        Tooltip(create_btn, "Creates the project folder with all selected trade and extra subfolders.")

        self._update_create_preview()

    # ── Dashboard Tab ────────────────────────────────────────────────────────

    def _build_dashboard_tab(self, parent: tk.Frame) -> None:
        shell = tk.Frame(parent, bg=self.bg_color)
        shell.pack(fill=tk.BOTH, expand=True)

        control_card = tk.Frame(shell, bg=self.card_bg,
                                highlightthickness=1, highlightbackground=self.border_color)
        control_card.pack(fill=tk.X, padx=10, pady=(10, 8))

        head = tk.Frame(control_card, bg=self.soft_bg)
        head.pack(fill=tk.X)
        tk.Label(head, text="DASHBOARD",
                 font=("Trebuchet MS", 10, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(side=tk.LEFT, padx=12, pady=6)
        tk.Label(head, textvariable=self.dashboard_status_var,
                 font=("Consolas", 8), bg=self.soft_bg, fg=self.text_light
                 ).pack(side=tk.RIGHT, padx=12)

        target_row = tk.Frame(control_card, bg=self.card_bg)
        target_row.pack(fill=tk.X, padx=12, pady=(10, 8))
        tk.Label(target_row, text="Target:", font=("Consolas", 9, "bold"),
                 bg=self.card_bg, fg=self.text_light).pack(side=tk.LEFT)
        tk.Label(target_row, textvariable=self.dashboard_target_var,
                 font=("Consolas", 9), bg=self.card_bg, fg=self.text_dark,
                 anchor=tk.W, justify=tk.LEFT
                 ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 12))

        button_row = tk.Frame(control_card, bg=self.card_bg)
        button_row.pack(fill=tk.X, padx=12, pady=(0, 12))
        tk.Button(button_row, text="Organizer Folder", command=self._dashboard_use_organizer_folder,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=8, pady=4).pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(button_row, text="Working Folder", command=self._dashboard_use_working_folder,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=8, pady=4).pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(button_row, text="Current Drive", command=self._dashboard_use_current_drive,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=8, pady=4).pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(button_row, text="Browse", command=self._dashboard_browse_target,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=8, pady=4).pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(button_row, text="Refresh", command=self._dashboard_refresh_current_target,
                  bg=self.primary_color, fg=self.primary_text_color,
                  font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=10, pady=4).pack(side=tk.RIGHT)
        tk.Button(button_row, text="Stop", command=self._dashboard_stop_scan,
                  bg=self.warning_color, fg=self.primary_text_color,
                  font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=10, pady=4).pack(side=tk.RIGHT, padx=(0, 6))

        stats_row = tk.Frame(shell, bg=self.bg_color)
        stats_row.pack(fill=tk.X, padx=10, pady=(0, 8))

        def stat_card(title: str, value_var: tk.StringVar) -> None:
            card = tk.Frame(stats_row, bg=self.card_bg,
                            highlightthickness=1, highlightbackground=self.border_color)
            card.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))
            tk.Label(card, text=title, font=("Trebuchet MS", 8, "bold"),
                     bg=self.card_bg, fg=self.text_light).pack(anchor=tk.W, padx=10, pady=(8, 2))
            tk.Label(card, textvariable=value_var, font=("Consolas", 10, "bold"),
                     bg=self.card_bg, fg=self.text_dark,
                     anchor=tk.W, justify=tk.LEFT, wraplength=180
                     ).pack(anchor=tk.W, padx=10, pady=(0, 8))

        stat_card("TOTAL SIZE", self.dashboard_size_var)
        stat_card("FILES", self.dashboard_files_var)
        stat_card("FOLDERS", self.dashboard_folders_var)
        stat_card("LARGEST FILE", self.dashboard_largest_var)
        stat_card("BLOCKED", self.dashboard_blocked_var)

        chart_row = tk.Frame(shell, bg=self.bg_color)
        chart_row.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))

        pie_card = tk.Frame(chart_row, bg=self.card_bg,
                            highlightthickness=1, highlightbackground=self.border_color)
        pie_card.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))
        tk.Label(pie_card, text="FILE TYPE PIE",
                 font=("Trebuchet MS", 10, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(fill=tk.X, padx=0, pady=0)
        self.dashboard_pie_canvas = tk.Canvas(
            pie_card, bg=self.card_bg, highlightthickness=0, height=280
        )
        self.dashboard_pie_canvas.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        bar_card = tk.Frame(chart_row, bg=self.card_bg,
                            highlightthickness=1, highlightbackground=self.border_color)
        bar_card.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tk.Label(bar_card, text="TOP SIZE BREAKDOWN",
                 font=("Trebuchet MS", 10, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(fill=tk.X, padx=0, pady=0)
        self.dashboard_bar_canvas = tk.Canvas(
            bar_card, bg=self.card_bg, highlightthickness=0, height=280
        )
        self.dashboard_bar_canvas.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        details_card = tk.Frame(shell, bg=self.card_bg,
                                highlightthickness=1, highlightbackground=self.border_color)
        details_card.pack(fill=tk.BOTH, expand=False, padx=10, pady=(0, 10))
        tk.Label(details_card, text="DETAILS",
                 font=("Trebuchet MS", 10, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(fill=tk.X)
        self.dashboard_details_text = tk.Text(
            details_card, height=10, bg=self.card_bg, fg=self.text_dark,
            font=("Consolas", 8), relief=tk.FLAT, bd=0, wrap=tk.WORD, state=tk.DISABLED
        )
        self.dashboard_details_text.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        if self._dashboard_last_stats:
            self._dashboard_render_stats(self._dashboard_last_stats)
        else:
            self._dashboard_render_placeholder("Choose a folder or drive to analyze.")

    def _dashboard_chart_palette(self) -> List[str]:
        if self.dark_mode.get():
            return ["#4f86c6", "#6aa88d", "#d0a35b", "#bf7d86", "#8a95c6", "#70a7b7"]
        return ["#4d7fb8", "#6f9d84", "#c5954f", "#ba7a82", "#7e87bc", "#5f95a7"]

    def _dashboard_set_details(self, text: str) -> None:
        if not hasattr(self, "dashboard_details_text"):
            return
        self.dashboard_details_text.config(state=tk.NORMAL)
        self.dashboard_details_text.delete("1.0", tk.END)
        self.dashboard_details_text.insert("1.0", text)
        self.dashboard_details_text.config(state=tk.DISABLED)

    def _dashboard_render_placeholder(self, message: str) -> None:
        for var, value in [
            (self.dashboard_size_var, "0 B"),
            (self.dashboard_files_var, "0 files"),
            (self.dashboard_folders_var, "0 folders"),
            (self.dashboard_largest_var, "No files yet"),
            (self.dashboard_blocked_var, "0 blocked"),
        ]:
            var.set(value)
        if hasattr(self, "dashboard_pie_canvas"):
            self.dashboard_pie_canvas.delete("all")
            self.dashboard_pie_canvas.create_text(
                150, 130, text=message, fill=self.text_light,
                font=("Consolas", 9), width=240
            )
        if hasattr(self, "dashboard_bar_canvas"):
            self.dashboard_bar_canvas.delete("all")
            self.dashboard_bar_canvas.create_text(
                210, 130, text=message, fill=self.text_light,
                font=("Consolas", 9), width=320
            )
        self._dashboard_set_details(message)

    def _dashboard_browse_target(self) -> None:
        dlg = FolderPickerDialog(
            self.root, "Select Dashboard Folder",
            self.dashboard_target_var.get().strip() or self.organizer_root_var.get().strip() or None,
            dark_mode=self.dark_mode.get(),
            colors={
                "bg": self.bg_color,
                "panel": self.card_bg,
                "header": self.primary_color,
                "text": self.text_dark,
                "muted": self.text_light,
                "hover": self.soft_bg,
                "entry": self.soft_bg,
                "border": self.border_color,
            },
        )
        self.root.wait_window(dlg)
        if dlg.result:
            self._dashboard_start_scan(Path(dlg.result))

    def _dashboard_use_organizer_folder(self) -> None:
        target = self._organizer_current_dir
        if not target:
            root_text = self.organizer_root_var.get().strip() or self.selected_path.get().strip()
            target = Path(root_text) if root_text else None
        if not target:
            messagebox.showwarning("Dashboard", "Select an Organizer folder first.", parent=self.root)
            return
        self._dashboard_start_scan(target)

    def _dashboard_use_working_folder(self) -> None:
        base = self.selected_path.get().strip()
        if not base:
            messagebox.showwarning("Dashboard", "Select a working folder first.", parent=self.root)
            return
        self._dashboard_start_scan(Path(base))

    def _dashboard_use_current_drive(self) -> None:
        drive = self.organizer_drive_var.get().strip()
        if not drive:
            drives = get_available_drives()
            drive = drives[0] if drives else ""
        if not drive:
            messagebox.showwarning("Dashboard", "No drive is available to analyze.", parent=self.root)
            return
        self._dashboard_start_scan(Path(drive))

    def _dashboard_refresh_current_target(self) -> None:
        target_text = self.dashboard_target_var.get().strip()
        if not target_text:
            self._dashboard_use_organizer_folder()
            return
        self._dashboard_start_scan(Path(target_text))

    def _dashboard_stop_scan(self) -> None:
        if not self._dashboard_running:
            return
        self._dashboard_cancel_event.set()
        self.dashboard_status_var.set("Stopping dashboard scan...")

    def _dashboard_start_scan(self, path: Path) -> None:
        if self._dashboard_running:
            messagebox.showinfo("Dashboard Busy", "A dashboard scan is already running.", parent=self.root)
            return
        if not path.exists():
            messagebox.showwarning("Dashboard", f"Cannot open:\n{path}", parent=self.root)
            return
        self.dashboard_target_var.set(str(path))
        self.dashboard_status_var.set("Scanning storage data...")
        self._dashboard_cancel_event.clear()
        self._dashboard_queue = queue.Queue()
        self._dashboard_running = True
        self._dashboard_render_placeholder("Scanning... please wait.")
        self._dashboard_thread = threading.Thread(
            target=self._dashboard_worker, args=(Path(path),), daemon=True
        )
        self._dashboard_thread.start()
        self.root.after(150, self._dashboard_poll_queue)

    def _dashboard_worker(self, path: Path) -> None:
        try:
            def progress(current_path: Path, files: int, folders: int, size: int) -> bool:
                self._dashboard_queue.put((
                    "progress",
                    {
                        "current_path": str(current_path),
                        "files": files,
                        "folders": folders,
                        "size": size,
                    },
                ))
                return not self._dashboard_cancel_event.is_set()

            stats = collect_dashboard_stats(path, progress_callback=progress)
            self._dashboard_queue.put(("complete", {"stats": stats, "cancelled": False}))
        except InterruptedError:
            self._dashboard_queue.put(("complete", {"stats": None, "cancelled": True}))
        except Exception as exc:
            logger.exception("Dashboard scan failed for %s", path)
            self._dashboard_queue.put((
                "complete",
                {"stats": None, "cancelled": False, "error": str(exc) or type(exc).__name__},
            ))

    def _dashboard_poll_queue(self) -> None:
        while True:
            try:
                event, payload = self._dashboard_queue.get_nowait()
            except queue.Empty:
                break

            if event == "progress":
                current_path = str(payload.get("current_path", "") or "")
                files = int(payload.get("files", 0) or 0)
                folders = int(payload.get("folders", 0) or 0)
                size = int(payload.get("size", 0) or 0)
                self.dashboard_status_var.set(
                    f"Scanning {files} file(s), {folders} folder(s), {format_bytes(size)}   {current_path}"
                )
            elif event == "complete":
                self._dashboard_running = False
                self._dashboard_thread = None
                cancelled = bool(payload.get("cancelled", False))
                error = str(payload.get("error", "") or "")
                stats = payload.get("stats")
                if cancelled:
                    self.dashboard_status_var.set("Dashboard scan stopped.")
                elif error:
                    self.dashboard_status_var.set(f"Dashboard scan failed: {error}")
                    self._dashboard_render_placeholder("Could not analyze this location.")
                elif isinstance(stats, dict):
                    self._dashboard_last_stats = stats
                    self.dashboard_status_var.set("Dashboard ready.")
                    self._dashboard_render_stats(stats)

        if self._dashboard_running:
            self.root.after(150, self._dashboard_poll_queue)

    def _dashboard_render_stats(self, stats: Dict[str, object]) -> None:
        total_size = int(stats.get("size", 0) or 0)
        total_files = int(stats.get("files", 0) or 0)
        total_folders = int(stats.get("folders", 0) or 0)
        blocked = int(stats.get("blocked", 0) or 0)
        largest_path = stats.get("largest_path")
        largest_size = int(stats.get("largest_size", 0) or 0)

        self.dashboard_size_var.set(format_bytes(total_size))
        self.dashboard_files_var.set(f"{total_files:,} files")
        self.dashboard_folders_var.set(f"{total_folders:,} folders")
        if isinstance(largest_path, Path) and largest_size > 0:
            self.dashboard_largest_var.set(f"{largest_path.name} ({format_bytes(largest_size)})")
        else:
            self.dashboard_largest_var.set("No files found")
        self.dashboard_blocked_var.set(f"{blocked:,} blocked")

        self._dashboard_draw_pie_chart(stats)
        self._dashboard_draw_bar_chart(stats)

        path_text = str(stats.get("path", ""))
        detail_lines = [
            f"Path: {path_text}",
            f"Total size: {format_bytes(total_size)}",
            f"Files: {total_files:,}",
            f"Folders: {total_folders:,}",
            f"Blocked locations: {blocked:,}",
            "",
            "File type breakdown:",
        ]
        type_counts: Counter = stats.get("type_counts", Counter())
        type_sizes: Counter = stats.get("type_sizes", Counter())
        if type_counts:
            for label, count in type_counts.most_common():
                detail_lines.append(
                    f"  {label:<5}  {count:>6} files   {format_bytes(int(type_sizes.get(label, 0)))}"
                )
        else:
            detail_lines.append("  No files found.")

        detail_lines.append("")
        detail_lines.append("Top root items by size:")
        child_sizes = list(stats.get("child_sizes", []) or [])
        if child_sizes:
            for name, size in child_sizes:
                detail_lines.append(f"  {name:<24} {format_bytes(int(size))}")
        else:
            detail_lines.append("  No root items found.")
        self._dashboard_set_details("\n".join(detail_lines))

    def _dashboard_draw_pie_chart(self, stats: Dict[str, object]) -> None:
        if not hasattr(self, "dashboard_pie_canvas"):
            return
        canvas = self.dashboard_pie_canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), 320)
        height = max(canvas.winfo_height(), 260)
        type_sizes: Counter = stats.get("type_sizes", Counter())
        total = sum(int(v) for _k, v in type_sizes.items())
        if total <= 0:
            canvas.create_text(
                width / 2, height / 2,
                text="No file size data available.", fill=self.text_light,
                font=("Consolas", 9),
            )
            return

        entries = list(type_sizes.most_common(5))
        remaining = total - sum(int(value) for _label, value in entries)
        if remaining > 0:
            entries.append(("OTHER", remaining))

        bbox = (18, 18, min(width, 240), min(height, 220))
        start = 0.0
        colors = self._dashboard_chart_palette()
        for index, (label, value) in enumerate(entries):
            extent = (float(value) / float(total)) * 360.0
            canvas.create_arc(
                bbox, start=start, extent=extent,
                fill=colors[index % len(colors)], outline=self.card_bg, width=2,
            )
            start += extent

        legend_x = bbox[2] + 20
        legend_y = 24
        for index, (label, value) in enumerate(entries):
            color = colors[index % len(colors)]
            canvas.create_rectangle(legend_x, legend_y, legend_x + 12, legend_y + 12, fill=color, outline="")
            canvas.create_text(
                legend_x + 18, legend_y + 6,
                text=f"{label}  {format_bytes(int(value))}",
                anchor=tk.W, fill=self.text_dark, font=("Consolas", 8),
            )
            legend_y += 22

    def _dashboard_draw_bar_chart(self, stats: Dict[str, object]) -> None:
        if not hasattr(self, "dashboard_bar_canvas"):
            return
        canvas = self.dashboard_bar_canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), 420)
        height = max(canvas.winfo_height(), 260)
        entries = list(stats.get("child_sizes", []) or [])
        if not entries:
            canvas.create_text(
                width / 2, height / 2,
                text="No child size data available.", fill=self.text_light,
                font=("Consolas", 9),
            )
            return

        max_value = max(int(value) for _name, value in entries) or 1
        left = 110
        right = width - 90
        top = 20
        row_height = max(28, int((height - 40) / max(1, len(entries))))
        colors = self._dashboard_chart_palette()

        for index, (name, value) in enumerate(entries):
            value = int(value)
            y0 = top + (index * row_height)
            y1 = y0 + 16
            bar_width = int((value / max_value) * max(20, right - left))
            color = colors[index % len(colors)]
            label = name if len(name) <= 18 else f"{name[:15]}..."
            canvas.create_text(left - 8, y0 + 8, text=label, anchor=tk.E,
                               fill=self.text_dark, font=("Consolas", 8))
            canvas.create_rectangle(left, y0, left + bar_width, y1, fill=color, outline="")
            canvas.create_text(right + 8, y0 + 8, text=format_bytes(value), anchor=tk.W,
                               fill=self.text_dark, font=("Consolas", 8))

    # ── Organizer Tab ────────────────────────────────────────────────────────

    def _build_organizer_tab(self, parent: tk.Frame) -> None:
        outer = tk.Frame(parent, bg=self.bg_color)
        outer.pack(fill=tk.BOTH, expand=True)

        organizer_scrollbar = tk.Scrollbar(outer, orient=tk.VERTICAL, width=10)
        organizer_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        shell_canvas = tk.Canvas(
            outer, bg=self.bg_color, highlightthickness=0,
            yscrollcommand=organizer_scrollbar.set)
        shell_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        organizer_scrollbar.config(command=shell_canvas.yview)

        shell = tk.Frame(shell_canvas, bg=self.bg_color)
        shell_id = shell_canvas.create_window((0, 0), window=shell, anchor="nw")

        shell.bind("<Configure>", lambda event: shell_canvas.configure(scrollregion=shell_canvas.bbox("all")))

        def _on_canvas_configure(event):
            height = max(event.height, shell.winfo_reqheight())
            shell_canvas.itemconfig(shell_id, width=event.width, height=height)
            shell_canvas.configure(scrollregion=shell_canvas.bbox("all"))

        shell_canvas.bind("<Configure>", _on_canvas_configure)
        shell_canvas.bind("<MouseWheel>", lambda ev: shell_canvas.yview_scroll(int(-1 * ev.delta / 120), "units"))
        shell_canvas.bind("<Button-4>", lambda ev: shell_canvas.yview_scroll(-1, "units"))
        shell_canvas.bind("<Button-5>", lambda ev: shell_canvas.yview_scroll(1, "units"))

        controls = tk.Frame(shell, bg=self.card_bg,
                            highlightthickness=1, highlightbackground=self.border_color)
        controls.pack(fill=tk.X, padx=10, pady=(8, 6))

        title_row = tk.Frame(controls, bg=self.soft_bg)
        title_row.pack(fill=tk.X)
        tk.Label(title_row, text="ORGANIZER",
                 font=("Trebuchet MS", 10, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(side=tk.LEFT, padx=10, pady=8)

        status_row = tk.Frame(controls, bg=self.soft_bg)
        status_row.pack(fill=tk.X, padx=10, pady=(0, 8))
        tk.Label(status_row, text="Drive:",
                 font=("Consolas", 9, "bold"),
                 bg=self.soft_bg, fg=self.text_light).pack(side=tk.LEFT)
        self._organizer_drive_combo = ttk.Combobox(
            status_row, textvariable=self.organizer_drive_var,
            width=10, state="readonly", font=("Consolas", 9))
        self._organizer_drive_combo.pack(side=tk.LEFT, padx=(6, 4))
        self._organizer_drive_combo.bind("<<ComboboxSelected>>", self._organizer_on_drive_selected)
        tk.Button(status_row, text="↻",
                  command=self._organizer_refresh_drive_list,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=8, pady=4
                  ).pack(side=tk.LEFT, padx=(0, 12))

        tk.Label(status_row, text="Root:",
                 font=("Consolas", 9, "bold"),
                 bg=self.soft_bg, fg=self.text_light).pack(side=tk.LEFT)
        tk.Label(status_row, textvariable=self.organizer_root_var,
                 font=("Consolas", 9), bg=self.soft_bg, fg=self.text_dark,
                 anchor=tk.W, wraplength=430).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 0))

        tk.Label(status_row, text="Duplicates:",
                 font=("Consolas", 8, "bold"),
                 bg=self.soft_bg, fg=self.text_light).pack(side=tk.RIGHT, padx=(12, 4))
        self._organizer_conflict_combo = ttk.Combobox(
            status_row, textvariable=self.organizer_transfer_conflict_var,
            values=["Auto Rename", "Skip", "Replace"],
            width=12, state="readonly", font=("Consolas", 8))
        self._organizer_conflict_combo.pack(side=tk.RIGHT, padx=(0, 10))
        self._organizer_conflict_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._organizer_update_conflict_policy()
        )
        tk.Label(status_row, textvariable=self.organizer_clipboard_var,
                 font=("Consolas", 9), bg=self.soft_bg, fg=self.text_light
                 ).pack(side=tk.RIGHT)

        toolbar = tk.Frame(controls, bg=self.card_bg)
        toolbar.pack(fill=tk.X, padx=10, pady=(0, 8))

        nav_group = tk.Frame(toolbar, bg=self.card_bg)
        nav_group.pack(side=tk.LEFT)
        self._organizer_back_btn = tk.Button(
            nav_group, text="← Back", command=self._organizer_go_back,
            bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
            relief=tk.FLAT, cursor="hand2", padx=8, pady=4, state=tk.DISABLED)
        self._organizer_back_btn.pack(side=tk.LEFT, padx=(0, 4))
        self._organizer_forward_btn = tk.Button(
            nav_group, text="Forward →", command=self._organizer_go_forward,
            bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
            relief=tk.FLAT, cursor="hand2", padx=8, pady=4, state=tk.DISABLED)
        self._organizer_forward_btn.pack(side=tk.LEFT, padx=(0, 4))
        tk.Button(nav_group, text="↑ Up", command=self._organizer_go_up,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=8, pady=4).pack(side=tk.LEFT, padx=(0, 4))
        tk.Button(nav_group, text="↻ Refresh", command=self._organizer_refresh,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=8, pady=4).pack(side=tk.LEFT)
        self._organizer_undo_btn = tk.Button(
            nav_group, text="↶ Undo", command=self._organizer_undo_last_action,
            bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
            relief=tk.FLAT, cursor="hand2", padx=8, pady=4, state=tk.DISABLED)
        self._organizer_undo_btn.pack(side=tk.LEFT, padx=(4, 0))

        action_group = tk.Frame(toolbar, bg=self.card_bg)
        action_group.pack(side=tk.RIGHT)
        self._organizer_transfer_toolbar_btn = tk.Button(
            action_group, text="Transfer", command=self._organizer_show_transfer_status,
            bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
            relief=tk.FLAT, cursor="hand2", padx=8, pady=4
        )
        self._organizer_transfer_toolbar_btn.pack(side=tk.RIGHT, padx=(4, 0))
        for text, cmd, bg, fg in [
            ("Browse Root", self._organizer_pick_root, self.soft_bg, self.text_dark),
            ("Use Working", self._organizer_use_working_folder, self.soft_bg, self.text_dark),
            ("Set Working", self._organizer_set_as_working_folder, self.success_color, self.primary_text_color),
            ("New Folder", self._organizer_create_new_folder, self.primary_color, self.primary_text_color),
            ("Paste", self._organizer_paste, self.soft_bg, self.text_dark),
        ]:
            tk.Button(action_group, text=text, command=cmd,
                      bg=bg, fg=fg, font=("Trebuchet MS", 8, "bold"),
                      relief=tk.FLAT, cursor="hand2", padx=8, pady=4
                      ).pack(side=tk.RIGHT, padx=(4, 0))

        pane = tk.PanedWindow(shell, orient=tk.HORIZONTAL, bg=self.bg_color,
                              sashwidth=6, sashrelief=tk.FLAT)
        pane.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))

        location_panel = tk.Frame(shell, bg=self.card_bg,
                                  highlightthickness=1, highlightbackground=self.border_color)
        location_panel.pack(fill=tk.X, padx=10, pady=(0, 8))
        location_panel.columnconfigure(1, weight=1)

        tk.Label(location_panel, text="Path:", font=("Consolas", 9, "bold"),
                 bg=self.card_bg, fg=self.text_light).grid(row=0, column=0, sticky="w", padx=10, pady=(10, 4))
        self._organizer_path_entry = tk.Entry(
            location_panel, textvariable=self.organizer_path_var,
            font=("Consolas", 10), relief=tk.FLAT,
            bg=self.soft_bg, fg=self.text_dark, insertbackground=self.text_dark)
        self._organizer_path_entry.grid(row=0, column=1, sticky="ew", padx=(6, 6), pady=(10, 4), ipady=4)
        self._organizer_path_entry.bind("<Return>", lambda e: self._organizer_go_to_path())
        tk.Button(location_panel, text="Go", command=self._organizer_go_to_path,
                  bg=self.primary_color, fg=self.primary_text_color, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=10, pady=4
                  ).grid(row=0, column=2, sticky="e", padx=(0, 10), pady=(10, 4))

        tk.Label(location_panel, text="Other:", font=("Consolas", 9, "bold"),
                 bg=self.card_bg, fg=self.text_light).grid(row=1, column=0, sticky="w", padx=10, pady=(0, 4))
        self._organizer_other_path_entry = tk.Entry(
            location_panel, textvariable=self.organizer_other_path_var,
            font=("Consolas", 10), relief=tk.FLAT,
            bg=self.soft_bg, fg=self.text_dark, insertbackground=self.text_dark)
        self._organizer_other_path_entry.grid(row=1, column=1, sticky="ew", padx=(6, 6), pady=(0, 4), ipady=4)
        self._organizer_other_path_entry.bind("<Return>", lambda e: self._organizer_go_to_other_path())
        other_controls = tk.Frame(location_panel, bg=self.card_bg)
        other_controls.grid(row=1, column=2, sticky="e", padx=(0, 10), pady=(0, 4))
        tk.Button(other_controls, text="Go Other", command=self._organizer_go_to_other_path,
                  bg=self.primary_color, fg=self.primary_text_color, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=10, pady=4).pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(other_controls, text="Browse Other", command=self._organizer_pick_other_root,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=10, pady=4).pack(side=tk.LEFT)

        tk.Label(location_panel, text="Find:", font=("Consolas", 9, "bold"),
                 bg=self.card_bg, fg=self.text_light).grid(row=2, column=0, sticky="w", padx=10, pady=(0, 8))
        self._organizer_search_entry = tk.Entry(
            location_panel, textvariable=self.organizer_search_var,
            font=("Consolas", 10), relief=tk.FLAT,
            bg=self.soft_bg, fg=self.text_dark, insertbackground=self.text_dark)
        self._organizer_search_entry.grid(row=2, column=1, sticky="ew", padx=(6, 6), pady=(0, 8), ipady=4)
        self._organizer_search_entry.bind("<KeyRelease>", lambda e: self._organizer_refresh_items())
        tk.Button(location_panel, text="Clear", command=self._organizer_clear_search,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", padx=8, pady=4).grid(row=2, column=2, sticky="e", padx=(0, 10), pady=(0, 8))

        tk.Label(location_panel, text="Show hidden:", font=("Consolas", 9, "bold"),
                 bg=self.card_bg, fg=self.text_light).grid(row=3, column=0, sticky="w", padx=10, pady=(0, 8))
        tk.Checkbutton(location_panel,
                       text="Show hidden files",
                       variable=self.organizer_show_hidden_var,
                       command=self._organizer_refresh_hidden_view,
                       bg=self.card_bg, fg=self.text_dark,
                       activebackground=self.card_bg,
                       selectcolor=self.card_bg,
                       font=("Consolas", 9),
                       relief=tk.FLAT,
                       anchor="w",
                       borderwidth=0,
                       highlightthickness=0
                       ).grid(row=3, column=1, columnspan=2, sticky="w", padx=(6, 10), pady=(0, 8))

        tk.Label(location_panel, text="Location:", font=("Consolas", 9, "bold"),
                 bg=self.card_bg, fg=self.text_light).grid(row=4, column=0, sticky="w", padx=10, pady=(0, 10))
        self._organizer_breadcrumb_frame = tk.Frame(
            location_panel, bg=self.soft_bg,
            highlightthickness=1, highlightbackground=self.border_color)
        self._organizer_breadcrumb_frame.grid(row=4, column=1, columnspan=2, sticky="ew", padx=(6, 10), pady=(0, 10), ipady=1)

        right = tk.Frame(pane, bg=self.card_bg,
                         highlightthickness=1, highlightbackground=self.border_color)
        right2 = tk.Frame(pane, bg=self.card_bg,
                          highlightthickness=1, highlightbackground=self.border_color)
        pane.add(right, minsize=520, width=520)
        pane.add(right2, minsize=520, width=520)

        right_head = tk.Frame(right, bg=self.soft_bg)
        right_head.pack(fill=tk.X)
        tk.Label(right_head, text="CURRENT FOLDER",
                 font=("Trebuchet MS", 10, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(side=tk.LEFT, padx=12, pady=6)
        tk.Label(right_head, textvariable=self.organizer_summary_var,
                 font=("Consolas", 9), bg=self.soft_bg, fg=self.text_light
                 ).pack(side=tk.RIGHT, padx=12)

        right_body = tk.Frame(right, bg=self.card_bg)
        right_body.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        right_sb = tk.Scrollbar(right_body, orient=tk.VERTICAL, width=10)
        right_sb.pack(side=tk.RIGHT, fill=tk.Y)
        right_xsb = tk.Scrollbar(right_body, orient=tk.HORIZONTAL, width=10)
        right_xsb.pack(side=tk.BOTTOM, fill=tk.X)
        self.organizer_items_tree = ttk.Treeview(
            right_body, columns=("type", "size", "modified"),
            show="tree headings", selectmode="extended",
            yscrollcommand=right_sb.set, xscrollcommand=right_xsb.set,
            style="Organizer.Treeview")
        self.organizer_items_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        right_sb.config(command=self.organizer_items_tree.yview)
        right_xsb.config(command=self.organizer_items_tree.xview)
        self.organizer_items_tree.heading("#0", text="Name",
                                          command=lambda: self._organizer_set_sort("name"))
        self.organizer_items_tree.heading("type", text="Type",
                                          command=lambda: self._organizer_set_sort("type"))
        self.organizer_items_tree.heading("size", text="Size",
                                          command=lambda: self._organizer_set_sort("size"))
        self.organizer_items_tree.heading("modified", text="Modified",
                                          command=lambda: self._organizer_set_sort("modified"))
        self.organizer_items_tree.column("#0", width=440, anchor=tk.W)
        self.organizer_items_tree.column("type", width=140, anchor=tk.W)
        self.organizer_items_tree.column("size", width=120, anchor=tk.E)
        self.organizer_items_tree.column("modified", width=180, anchor=tk.W)
        self.organizer_items_tree.bind("<<TreeviewSelect>>", self._organizer_items_selected)
        self.organizer_items_tree.bind("<Double-Button-1>", self._organizer_open_selected)
        self.organizer_items_tree.bind("<Button-3>", self._organizer_context_menu)
        self.organizer_items_tree.bind("<ButtonPress-1>", self._organizer_start_drag)
        self.organizer_items_tree.bind("<B1-Motion>", self._organizer_drag_motion)
        self.organizer_items_tree.bind("<ButtonRelease-1>", self._organizer_end_drag)
        self.organizer_items_tree.bind("<Control-c>", lambda e: self._organizer_shortcut_copy(False))
        self.organizer_items_tree.bind("<Control-x>", lambda e: self._organizer_shortcut_copy(True))
        self.organizer_items_tree.bind("<Control-v>", lambda e: self._organizer_shortcut_paste())
        self._bind_tree_mousewheel(self.organizer_items_tree)
        self._bind_tree_mousewheel(right_body, self.organizer_items_tree)
        self._bind_tree_mousewheel(right_sb, self.organizer_items_tree)
        self._bind_tree_mousewheel(right_xsb, self.organizer_items_tree)

        right2_head = tk.Frame(right2, bg=self.soft_bg)
        right2_head.pack(fill=tk.X)
        tk.Label(right2_head, text="OTHER FOLDER",
                 font=("Trebuchet MS", 10, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(side=tk.LEFT, padx=12, pady=6)
        other_nav = tk.Frame(right2_head, bg=self.soft_bg)
        other_nav.pack(side=tk.RIGHT, padx=12)
        self._organizer_other_back_btn = tk.Button(
            other_nav, text="← Back", command=self._organizer_other_go_back,
            bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
            relief=tk.FLAT, cursor="hand2", padx=8, pady=4, state=tk.DISABLED)
        self._organizer_other_back_btn.pack(side=tk.LEFT, padx=(0, 4))
        self._organizer_other_up_btn = tk.Button(
            other_nav, text="↑ Up", command=self._organizer_other_go_up,
            bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
            relief=tk.FLAT, cursor="hand2", padx=8, pady=4)
        self._organizer_other_up_btn.pack(side=tk.LEFT)
        tk.Label(right2_head, textvariable=self.organizer_other_summary_var,
                 font=("Consolas", 9), bg=self.soft_bg, fg=self.text_light
                 ).pack(side=tk.RIGHT, padx=12)

        right2_body = tk.Frame(right2, bg="#f5f5f5")
        right2_body.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        right2_sb = tk.Scrollbar(right2_body, orient=tk.VERTICAL, width=10)
        right2_sb.pack(side=tk.RIGHT, fill=tk.Y)
        right2_xsb = tk.Scrollbar(right2_body, orient=tk.HORIZONTAL, width=10)
        right2_xsb.pack(side=tk.BOTTOM, fill=tk.X)
        self.organizer_items_tree_b = ttk.Treeview(
            right2_body, columns=("type", "size", "modified"),
            show="tree headings", selectmode="extended",
            yscrollcommand=right2_sb.set, xscrollcommand=right2_xsb.set,
            style="Organizer.Treeview")
        self.organizer_items_tree_b.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        right2_sb.config(command=self.organizer_items_tree_b.yview)
        right2_xsb.config(command=self.organizer_items_tree_b.xview)
        self.organizer_items_tree_b.heading("#0", text="Name",
                                           command=lambda: self._organizer_set_sort("name"))
        self.organizer_items_tree_b.heading("type", text="Type",
                                           command=lambda: self._organizer_set_sort("type"))
        self.organizer_items_tree_b.heading("size", text="Size",
                                           command=lambda: self._organizer_set_sort("size"))
        self.organizer_items_tree_b.heading("modified", text="Modified",
                                           command=lambda: self._organizer_set_sort("modified"))
        self.organizer_items_tree_b.column("#0", width=440, anchor=tk.W)
        self.organizer_items_tree_b.column("type", width=140, anchor=tk.W)
        self.organizer_items_tree_b.column("size", width=120, anchor=tk.E)
        self.organizer_items_tree_b.column("modified", width=180, anchor=tk.W)
        self.organizer_items_tree_b.bind("<<TreeviewSelect>>", self._organizer_items_selected)
        self.organizer_items_tree_b.bind("<Double-Button-1>", self._organizer_open_selected)
        self.organizer_items_tree_b.bind("<Button-3>", self._organizer_context_menu)
        self.organizer_items_tree_b.bind("<ButtonPress-1>", self._organizer_start_drag)
        self.organizer_items_tree_b.bind("<B1-Motion>", self._organizer_drag_motion)
        self.organizer_items_tree_b.bind("<ButtonRelease-1>", self._organizer_end_drag)
        self.organizer_items_tree_b.bind("<Control-c>", lambda e: self._organizer_shortcut_copy(False))
        self.organizer_items_tree_b.bind("<Control-x>", lambda e: self._organizer_shortcut_copy(True))
        self.organizer_items_tree_b.bind("<Control-v>", lambda e: self._organizer_shortcut_paste())
        self._bind_tree_mousewheel(self.organizer_items_tree_b)
        self._bind_tree_mousewheel(right2_body, self.organizer_items_tree_b)
        self._bind_tree_mousewheel(right2_sb, self.organizer_items_tree_b)
        self._bind_tree_mousewheel(right2_xsb, self.organizer_items_tree_b)

        highlight_bg = self.primary_color
        cut_fg = self.border_color
        type_colors = {
            "type_pdf": "#c0392b",      # red for PDFs
            "type_doc": "#2980b9",      # blue for Word docs/presentations
            "type_sheet": "#27ae60",    # green for spreadsheets
            "type_image": "#d35400",    # orange for images
            "type_archive": self.text_dark,
            "type_exec": self.text_dark,
            "type_code": self.text_dark,
            "type_media": self.text_dark,
            "type_cad": self.text_dark,
            "type_text": self.text_dark,
        }
        for tree in (self.organizer_items_tree, self.organizer_items_tree_b):
            tree.tag_configure("folder", foreground=self.primary_color)
            tree.tag_configure("highlight", background=highlight_bg)
            tree.tag_configure("cut", foreground=cut_fg)
            for tag_name, color in type_colors.items():
                tree.tag_configure(tag_name, foreground=color)
        self._organizer_refresh_column_titles()

        details = tk.Frame(right, bg=self.card_bg,
                           highlightthickness=1, highlightbackground=self.border_color)
        details.pack(fill=tk.X, padx=8, pady=(0, 4))
        tk.Label(details, textvariable=self.organizer_selection_var,
                 font=("Consolas", 8), bg=self.card_bg, fg=self.text_light,
                 anchor=tk.W, justify=tk.LEFT
                 ).pack(fill=tk.X, padx=10, pady=4)

        self.organizer_context_menu_widget = tk.Menu(self.root, tearoff=0)
        self.organizer_context_menu_widget.add_command(label="Undo", command=self._organizer_undo_last_action)
        self.organizer_context_menu_widget.add_separator()
        self.organizer_context_menu_widget.add_command(label="Open", command=self._organizer_open_selected)
        self.organizer_context_menu_widget.add_command(label="New File", command=self._organizer_create_new_file)
        self.organizer_context_menu_widget.add_command(label="New Folder", command=self._organizer_create_new_folder)
        self.organizer_context_menu_widget.add_separator()
        self.organizer_context_menu_widget.add_command(label="Copy", command=lambda: self._organizer_copy_selected(False))
        self.organizer_context_menu_widget.add_command(label="Cut", command=lambda: self._organizer_copy_selected(True))
        self.organizer_context_menu_widget.add_command(label="Paste", command=self._organizer_paste)
        self.organizer_context_menu_widget.add_separator()
        self.organizer_context_menu_widget.add_command(label="Rename", command=self._organizer_rename_selected)
        self.organizer_context_menu_widget.add_command(label="Delete", command=self._organizer_delete_selected)
        self.organizer_context_menu_widget.add_separator()
        self.organizer_context_menu_widget.add_command(label="Set As Working Folder", command=self._organizer_set_as_working_folder)
        self.organizer_context_menu_widget.add_command(label="Refresh", command=self._organizer_refresh)

        initial_path = (
            self.organizer_path_var.get().strip()
            or self.organizer_root_var.get().strip()
            or self.selected_path.get().strip()
            or str(Path.home())
        )
        self._organizer_refresh_drive_list()
        self._organizer_update_undo_button()
        self._organizer_navigate(Path(initial_path), reset_root=not bool(self.organizer_root_var.get()), announce=False)
        self.organizer_other_path_var.set(str(Path(initial_path)))
        self._organizer_other_current_dir = Path(initial_path)
        self._organizer_refresh_items_b()

        # Bind Control key events to root for drag operations
        self.root.bind("<KeyPress-Control_L>", lambda e: self._organizer_drag_control_press())
        self.root.bind("<KeyPress-Control_R>", lambda e: self._organizer_drag_control_press())
        self.root.bind("<KeyRelease-Control_L>", lambda e: self._organizer_drag_control_release())
        self.root.bind("<KeyRelease-Control_R>", lambda e: self._organizer_drag_control_release())

    def _open_path(self, path: Path) -> None:
        try:
            if os.name == "nt":
                os.startfile(str(path))
            elif sys.platform == "darwin":
                os.system(f'open "{path}"')
            else:
                os.system(f'xdg-open "{path}"')
        except Exception as exc:
            messagebox.showerror("Open Failed", str(exc), parent=self.root)

    def _norm_fs_path(self, path: str) -> str:
        return os.path.normcase(os.path.normpath(str(path)))

    def _paths_equal(self, left: Path, right: Path) -> bool:
        return self._norm_fs_path(str(left)) == self._norm_fs_path(str(right))

    def _is_subpath(self, child: Path, parent: Path) -> bool:
        try:
            child_norm = self._norm_fs_path(str(child))
            parent_norm = self._norm_fs_path(str(parent))
            return os.path.commonpath([child_norm, parent_norm]) == parent_norm
        except Exception:
            return False

    def _organizer_pick_root(self) -> None:
        dlg = FolderPickerDialog(
            self.root, "Select Organizer Root",
            self.organizer_root_var.get() or self.selected_path.get() or None,
            dark_mode=self.dark_mode.get(),
            colors={
                "bg": self.bg_color,
                "panel": self.card_bg,
                "header": self.primary_color,
                "text": self.text_dark,
                "muted": self.text_light,
                "hover": self.soft_bg,
                "entry": self.soft_bg,
                "border": self.border_color,
            },
        )
        self.root.wait_window(dlg)
        if dlg.result:
            self._organizer_navigate(Path(dlg.result), reset_root=True)

    def _organizer_refresh_drive_list(self) -> None:
        drives = get_available_drives()
        self._organizer_available_drives = drives

        current_drive = ""
        if self._organizer_current_dir:
            current_drive = self._organizer_current_dir.anchor or str(self._organizer_current_dir)
        elif self.organizer_path_var.get().strip():
            current_drive = Path(self.organizer_path_var.get().strip()).anchor or self.organizer_path_var.get().strip()
        elif self.organizer_root_var.get().strip():
            current_drive = Path(self.organizer_root_var.get().strip()).anchor or self.organizer_root_var.get().strip()

        if not current_drive and drives:
            current_drive = drives[0]
        if drives and current_drive not in drives:
            current_drive = drives[0]

        if hasattr(self, "_organizer_drive_combo"):
            self._organizer_drive_combo.config(values=drives, state="readonly" if drives else tk.DISABLED)

        self.organizer_drive_var.set(current_drive if current_drive else "")

    def _organizer_on_drive_selected(self, _event=None) -> None:
        drive = self.organizer_drive_var.get().strip()
        if not drive:
            return
        target = Path(drive)
        if not target.exists() or not target.is_dir():
            messagebox.showwarning("Drive Unavailable", f"Cannot open:\n{drive}", parent=self.root)
            self._organizer_refresh_drive_list()
            return
        self._organizer_navigate(target, reset_root=True)

    def _organizer_use_working_folder(self) -> None:
        base = self.selected_path.get().strip()
        if not base:
            messagebox.showwarning("Working Folder", "Select a working folder first.", parent=self.root)
            return
        self._organizer_navigate(Path(base), reset_root=True)

    def _organizer_go_to_path(self) -> None:
        path = self.organizer_path_var.get().strip()
        if path:
            self._organizer_navigate(Path(path))

    def _organizer_refresh_hidden_view(self) -> None:
        self._organizer_refresh_items()
        self._organizer_refresh_items_b()

    def _organizer_go_up(self) -> None:
        current = self._organizer_current_dir
        if current and current.parent != current:
            self._organizer_navigate(current.parent)

    def _organizer_refresh(self) -> None:
        self._organizer_refresh_drive_list()
        current = self._organizer_current_dir
        root_text = self.organizer_root_var.get().strip()
        root_path = Path(root_text) if root_text else None

        if current and current.exists() and current.is_dir():
            self._organizer_navigate(current, reset_root=False, announce=False)
            return
        if root_path and root_path.exists() and root_path.is_dir():
            self._organizer_navigate(root_path, reset_root=False, announce=False)
            return

        fallback = Path(self.selected_path.get().strip()) if self.selected_path.get().strip() else Path.home()
        if not fallback.exists() or not fallback.is_dir():
            fallback = Path.home()
        self._organizer_navigate(fallback, reset_root=True, announce=False)

    def _organizer_clear_search(self) -> None:
        self.organizer_search_var.set("")
        self._organizer_refresh_items()

    def _organizer_go_back(self) -> None:
        if self._organizer_history_index <= 0:
            return
        self._organizer_history_index -= 1
        target = self._organizer_history[self._organizer_history_index]
        self._organizer_navigate(target, reset_root=False, announce=False, record_history=False)

    def _organizer_go_forward(self) -> None:
        if self._organizer_history_index >= len(self._organizer_history) - 1:
            return
        self._organizer_history_index += 1
        target = self._organizer_history[self._organizer_history_index]
        self._organizer_navigate(target, reset_root=False, announce=False, record_history=False)

    def _organizer_push_history(self, path: Path) -> None:
        if self._organizer_history and self._paths_equal(self._organizer_history[self._organizer_history_index], path):
            return
        if self._organizer_history_index < len(self._organizer_history) - 1:
            self._organizer_history = self._organizer_history[:self._organizer_history_index + 1]
        self._organizer_history.append(path)
        self._organizer_history_index = len(self._organizer_history) - 1
        self._organizer_update_history_buttons()

    def _organizer_update_history_buttons(self) -> None:
        if hasattr(self, "_organizer_back_btn"):
            self._organizer_back_btn.config(
                state=tk.NORMAL if self._organizer_history_index > 0 else tk.DISABLED
            )
        if hasattr(self, "_organizer_forward_btn"):
            self._organizer_forward_btn.config(
                state=tk.NORMAL if self._organizer_history_index < len(self._organizer_history) - 1 else tk.DISABLED
            )

    def _organizer_update_breadcrumbs(self, path: Path) -> None:
        if not hasattr(self, "_organizer_breadcrumb_frame"):
            return
        frame = self._organizer_breadcrumb_frame
        for widget in frame.winfo_children():
            widget.destroy()

        root_text = self.organizer_root_var.get().strip()
        root_path = Path(root_text) if root_text else path

        try:
            relative_parts = path.relative_to(root_path).parts if not self._paths_equal(path, root_path) else ()
        except Exception:
            relative_parts = ()

        breadcrumbs: List[Tuple[str, Path]] = [(root_path.name or str(root_path), root_path)]
        current = root_path
        for part in relative_parts:
            current = current / part
            breadcrumbs.append((part, current))

        for index, (label, crumb_path) in enumerate(breadcrumbs):
            is_last = index == len(breadcrumbs) - 1
            btn = tk.Button(
                frame, text=label, command=lambda p=crumb_path: self._organizer_navigate(p),
                bg=self.primary_color if is_last else self.soft_bg,
                fg=self.primary_text_color if is_last else self.text_dark,
                font=("Consolas", 8, "bold" if is_last else "normal"),
                relief=tk.FLAT, cursor="hand2", padx=8, pady=3
            )
            btn.pack(side=tk.LEFT, padx=(4 if index == 0 else 0, 0), pady=3)
            if not is_last:
                tk.Label(frame, text="›", font=("Consolas", 9, "bold"),
                         bg=self.soft_bg, fg=self.text_light).pack(side=tk.LEFT, padx=4)

    def _get_organizer_file_icon(self, path: Path) -> Optional[object]:
        if not Image or not ImageTk:
            return None
        suffix = path.suffix.lower()
        if not suffix:
            return None
        if suffix in self._organizer_file_icon_cache:
            return self._organizer_file_icon_cache[suffix]

        icon_path = _resolve_file_icon_path(suffix)
        if not icon_path:
            return None

        try:
            image = Image.open(icon_path).convert("RGBA")
            resample_attr = getattr(Image, "Resampling", None)
            resample = resample_attr.LANCZOS if resample_attr else Image.LANCZOS
            image = image.resize((16, 16), resample)
            photo = ImageTk.PhotoImage(image)
            self._organizer_file_icon_cache[suffix] = photo
            return photo
        except Exception:
            return None

    def _get_organizer_folder_icon_image(self) -> Optional[object]:
        if not Image or not ImageTk:
            return None
        cache_key = "folder"
        if cache_key in self._organizer_file_icon_cache:
            return self._organizer_file_icon_cache[cache_key]

        icon_path = _resolve_folder_icon_path()
        if not icon_path:
            return None

        try:
            image = Image.open(icon_path).convert("RGBA")
            resample_attr = getattr(Image, "Resampling", None)
            resample = resample_attr.LANCZOS if resample_attr else Image.LANCZOS
            image = image.resize((16, 16), resample)
            photo = ImageTk.PhotoImage(image)
            self._organizer_file_icon_cache[cache_key] = photo
            return photo
        except Exception:
            return None

    def _organizer_navigate(self, path: Path, reset_root: bool = False,
                            announce: bool = True, record_history: bool = True) -> None:
        if not path.exists() or not path.is_dir():
            messagebox.showwarning("Invalid Folder", f"Cannot open:\n{path}", parent=self.root)
            return

        root_changed = False

        if reset_root or not self.organizer_root_var.get().strip():
            self.organizer_root_var.set(str(path))
            root_changed = True
        else:
            current_root = Path(self.organizer_root_var.get())
            if not self._paths_equal(path, current_root) and not self._is_subpath(path, current_root):
                self.organizer_root_var.set(str(path))
                root_changed = True

        self._organizer_current_dir = path
        self.organizer_path_var.set(str(path))
        if not self.dashboard_target_var.get().strip():
            self.dashboard_target_var.set(str(path))
        self._organizer_refresh_drive_list()
        if root_changed:
            self._organizer_history = []
            self._organizer_history_index = -1
        if record_history:
            self._organizer_push_history(path)
        else:
            self._organizer_update_history_buttons()
        self._organizer_update_breadcrumbs(path)
        self._organizer_refresh_tree()
        self._organizer_refresh_items()
        if announce:
            self._set_status(f"Organizer folder: {path}", "info")

    def _organizer_refresh_tree(self) -> None:
        if not hasattr(self, "organizer_folder_tree"):
            return
        root_text = self.organizer_root_var.get().strip()
        if not root_text:
            return
        root_path = Path(root_text)
        if not root_path.exists() or not root_path.is_dir():
            return

        tree = self.organizer_folder_tree
        tree.delete(*tree.get_children())
        self._organizer_tree_paths = {}

        label = root_path.name or str(root_path)
        root_icon = get_organizer_folder_icon(root_path)
        self._organizer_root_iid = tree.insert("", tk.END, text=f"{root_icon} {label}", open=True)
        self._organizer_tree_paths[self._organizer_root_iid] = root_path
        self._organizer_insert_tree_children(self._organizer_root_iid, root_path)
        self._organizer_select_tree_path(self._organizer_current_dir or root_path)

    def _organizer_insert_tree_children(self, parent_iid: str, path: Path) -> None:
        if not hasattr(self, "organizer_folder_tree"):
            return
        tree = self.organizer_folder_tree
        tree.delete(*tree.get_children(parent_iid))
        entries_with_kind, _blocked = iter_dir_entries(path)
        subdirs = sorted(
            [item for item, is_dir in entries_with_kind if is_dir],
            key=lambda item: item.name.lower(),
        )

        for subdir in subdirs:
            folder_icon = get_organizer_folder_icon(subdir)
            iid = tree.insert(parent_iid, tk.END, text=f"{folder_icon} {subdir.name}", open=False)
            self._organizer_tree_paths[iid] = subdir
            child_entries, _blocked = iter_dir_entries(subdir)
            has_children = any(is_dir for _child, is_dir in child_entries)
            if has_children:
                tree.insert(iid, tk.END, text="...")

    def _organizer_tree_open_node(self, _event=None) -> None:
        if not hasattr(self, "organizer_folder_tree"):
            return
        iid = self.organizer_folder_tree.focus()
        path = self._organizer_tree_paths.get(iid)
        if path:
            self._organizer_insert_tree_children(iid, path)

    def _organizer_tree_selected(self, _event=None) -> None:
        if self._organizer_suppress_tree_select or not hasattr(self, "organizer_folder_tree"):
            return
        selection = self.organizer_folder_tree.selection()
        if not selection:
            return
        path = self._organizer_tree_paths.get(selection[0])
        if not path:
            return
        if hasattr(self, "organizer_items_tree"):
            self.organizer_items_tree.selection_remove(*self.organizer_items_tree.selection())
        self._organizer_current_dir = path
        self.organizer_path_var.set(str(path))
        self._organizer_refresh_drive_list()
        self._organizer_update_breadcrumbs(path)
        self._organizer_push_history(path)
        self._organizer_refresh_items()

    def _organizer_select_tree_path(self, path: Path) -> None:
        if not hasattr(self, "organizer_folder_tree") or not self._organizer_root_iid:
            return
        root_path = Path(self.organizer_root_var.get())
        if not self._paths_equal(path, root_path) and not self._is_subpath(path, root_path):
            return

        tree = self.organizer_folder_tree
        current_iid = self._organizer_root_iid

        if not self._paths_equal(path, root_path):
            try:
                relative_parts = path.relative_to(root_path).parts
            except Exception:
                relative_parts = ()
            for part in relative_parts:
                self._organizer_insert_tree_children(current_iid, self._organizer_tree_paths[current_iid])
                next_iid = None
                for child_iid in tree.get_children(current_iid):
                    child_path = self._organizer_tree_paths.get(child_iid)
                    if child_path and child_path.name == part:
                        next_iid = child_iid
                        tree.item(current_iid, open=True)
                        current_iid = child_iid
                        break
                if next_iid is None:
                    break

        self._organizer_suppress_tree_select = True
        try:
            tree.selection_set(current_iid)
            tree.focus(current_iid)
            tree.see(current_iid)
        finally:
            self._organizer_suppress_tree_select = False

    def _organizer_set_sort(self, key: str) -> None:
        if self._organizer_sort_key == key:
            self._organizer_sort_reverse = not self._organizer_sort_reverse
        else:
            self._organizer_sort_key = key
            self._organizer_sort_reverse = False
        self._organizer_refresh_column_titles()
        self._organizer_refresh_items()

    def _organizer_refresh_column_titles(self) -> None:
        if not hasattr(self, "organizer_items_tree"):
            return
        arrow = " ↓" if self._organizer_sort_reverse else " ↑"
        labels = {
            "name": "Name",
            "type": "Type",
            "size": "Size",
            "modified": "Modified",
        }
        for tree in [self.organizer_items_tree] + ([self.organizer_items_tree_b] if hasattr(self, "organizer_items_tree_b") else []):
            tree.heading(
                "#0",
                text=labels["name"] + (arrow if self._organizer_sort_key == "name" else ""),
                command=lambda: self._organizer_set_sort("name"),
            )
            for col in ("type", "size", "modified"):
                tree.heading(
                    col,
                    text=labels[col] + (arrow if self._organizer_sort_key == col else ""),
                    command=lambda c=col: self._organizer_set_sort(c),
                )

    def _organizer_items_selected(self, _event=None) -> None:
        paths = self._organizer_selected_paths()
        if not paths:
            self.organizer_selection_var.set("No selection")
            return
        if len(paths) > 1:
            folder_count = sum(1 for path in paths if path.is_dir())
            file_count = len(paths) - folder_count
            self.organizer_selection_var.set(
                f"Selected {len(paths)} item(s) · {folder_count} folder(s) · {file_count} file(s)"
            )
            return

        path = paths[0]
        if path.is_dir():
            try:
                child_count = sum(1 for _ in path.iterdir())
            except Exception:
                child_count = 0
            self.organizer_selection_var.set(
                f"Folder: {path.name} · {child_count} item(s) · {path}"
            )
            return

        try:
            stat = path.stat()
            modified = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
            self.organizer_selection_var.set(
                f"File: {path.name} · {format_bytes(stat.st_size)} · Modified {modified}"
            )
        except Exception:
            self.organizer_selection_var.set(f"File: {path.name}")

    def _organizer_refresh_items(self) -> None:
        if not hasattr(self, "organizer_items_tree"):
            return

        current = self._organizer_current_dir
        if not current or not current.exists() or not current.is_dir():
            fallback = Path(self.organizer_root_var.get() or self.selected_path.get() or Path.home())
            if fallback.exists() and fallback.is_dir():
                current = fallback
                self._organizer_current_dir = fallback

        tree = self.organizer_items_tree
        tree.delete(*tree.get_children())
        self._organizer_item_map = {}
        self._organizer_item_image_refs = {}

        if not current or not current.exists() or not current.is_dir():
            self.organizer_summary_var.set("No folder selected")
            return

        self.organizer_path_var.set(str(current))
        query = self.organizer_search_var.get().strip().lower()
        clipboard_norms = {self._norm_fs_path(str(p)) for p in self._organizer_clipboard_paths}

        entries_with_kind, blocked = iter_dir_entries(current)
        if blocked:
            self.organizer_summary_var.set("Access denied")
            return
        if not self.organizer_show_hidden_var.get():
            entries_with_kind = [pair for pair in entries_with_kind if not _is_hidden_path(pair[0])]
        entry_kind = {item: is_dir for item, is_dir in entries_with_kind}

        def _entry_sort_key(item: Path):
            try:
                stat = item.stat()
            except Exception:
                stat = None
            is_dir = entry_kind.get(item, False)
            key = self._organizer_sort_key
            if key == "size":
                return 0 if is_dir else (stat.st_size if stat else 0)
            if key == "modified":
                return stat.st_mtime if stat else 0
            if key == "type":
                return ((item.suffix.lower() or "folder") if not is_dir else "folder", item.name.lower())
            return item.name.lower()
        dirs = [item for item, is_dir in entries_with_kind if is_dir]
        files = [item for item, is_dir in entries_with_kind if not is_dir]
        dirs.sort(key=_entry_sort_key, reverse=self._organizer_sort_reverse)
        files.sort(key=_entry_sort_key, reverse=self._organizer_sort_reverse)
        entries = dirs + files

        folder_count = 0
        file_count = 0
        highlight_count = 0

        for entry in entries:
            is_dir = entry_kind.get(entry, False)
            if is_dir:
                folder_count += 1
            else:
                file_count += 1

            try:
                stat = entry.stat()
                modified = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
                size_text = "" if is_dir else format_bytes(stat.st_size)
            except Exception:
                modified = ""
                size_text = ""

            icon, type_label, style_tag = get_organizer_item_style(entry, is_dir)
            tags: List[str] = [style_tag]
            if query and query in entry.name.lower():
                tags.append("highlight")
                highlight_count += 1
            if self._norm_fs_path(str(entry)) in clipboard_norms and self._organizer_clipboard_mode == "move":
                tags.append("cut")

            item_image = None
            if is_dir:
                item_image = self._get_organizer_folder_icon_image()
            else:
                item_image = self._get_organizer_file_icon(entry)

            if item_image is not None:
                iid = tree.insert("", tk.END, text=entry.name,
                                  image=item_image,
                                  values=(type_label, size_text, modified),
                                  tags=tuple(tags))
                self._organizer_item_image_refs[iid] = item_image
            else:
                label = f"{icon} {entry.name}"
                iid = tree.insert("", tk.END, text=label,
                                  values=(type_label, size_text, modified),
                                  tags=tuple(tags))
            self._organizer_item_map[iid] = (entry, is_dir)

        summary = f"{folder_count} folders · {file_count} files"
        if query:
            summary += f" · {highlight_count} highlighted"
        self.organizer_summary_var.set(summary)
        self._organizer_items_selected()

    def _organizer_navigate_other(self, path: Path, record_history: bool = True) -> None:
        if not path.exists() or not path.is_dir():
            messagebox.showwarning("Invalid Folder", f"Cannot open:\n{path}", parent=self.root)
            return
        self._organizer_other_current_dir = path
        self.organizer_other_path_var.set(str(path))
        if record_history:
            self._organizer_other_push_history(path)
        self._organizer_refresh_items_b()
        self._organizer_update_other_history_buttons()
        self._set_status(f"Organizer other folder: {path}", "info")

    def _organizer_other_go_up(self) -> None:
        current = self._organizer_other_current_dir
        if current and current.parent != current:
            self._organizer_navigate_other(current.parent)

    def _organizer_other_go_back(self) -> None:
        if self._organizer_other_history_index <= 0:
            return
        self._organizer_other_history_index -= 1
        target = self._organizer_other_history[self._organizer_other_history_index]
        self._organizer_navigate_other(target, record_history=False)

    def _organizer_other_push_history(self, path: Path) -> None:
        if self._organizer_other_history and self._paths_equal(self._organizer_other_history[self._organizer_other_history_index], path):
            return
        if self._organizer_other_history_index < len(self._organizer_other_history) - 1:
            self._organizer_other_history = self._organizer_other_history[:self._organizer_other_history_index + 1]
        self._organizer_other_history.append(path)
        self._organizer_other_history_index = len(self._organizer_other_history) - 1
        self._organizer_update_other_history_buttons()

    def _organizer_update_other_history_buttons(self) -> None:
        if hasattr(self, "_organizer_other_back_btn"):
            self._organizer_other_back_btn.config(
                state=tk.NORMAL if self._organizer_other_history_index > 0 else tk.DISABLED
            )

    def _organizer_go_to_other_path(self) -> None:
        path_text = self.organizer_other_path_var.get().strip()
        if not path_text:
            return
        self._organizer_navigate_other(Path(path_text))

    def _organizer_pick_other_root(self) -> None:
        dlg = FolderPickerDialog(
            self.root, "Select Other Folder",
            self.organizer_other_path_var.get().strip() or self.organizer_root_var.get().strip() or self.selected_path.get().strip() or None,
            dark_mode=self.dark_mode.get(),
            colors={
                "bg": self.bg_color,
                "panel": self.card_bg,
                "header": self.primary_color,
                "text": self.text_dark,
                "muted": self.text_light,
                "hover": self.soft_bg,
                "entry": self.soft_bg,
                "border": self.border_color,
            },
        )
        self.root.wait_window(dlg)
        if dlg.result:
            self._organizer_navigate_other(Path(dlg.result))

    def _organizer_refresh_items_b(self) -> None:
        if not hasattr(self, "organizer_items_tree_b"):
            return

        current = self._organizer_other_current_dir
        if not current or not current.exists() or not current.is_dir():
            fallback = Path(self.organizer_other_path_var.get().strip() or self.organizer_root_var.get().strip() or self.selected_path.get().strip() or Path.home())
            if fallback.exists() and fallback.is_dir():
                current = fallback
                self._organizer_other_current_dir = fallback

        tree = self.organizer_items_tree_b
        tree.delete(*tree.get_children())
        self._organizer_other_item_map = {}
        self._organizer_other_item_image_refs = {}

        if not current or not current.exists() or not current.is_dir():
            self.organizer_other_summary_var.set("No folder selected")
            return

        self.organizer_other_path_var.set(str(current))
        query = ""
        clipboard_norms = {self._norm_fs_path(str(p)) for p in self._organizer_clipboard_paths}

        entries_with_kind, blocked = iter_dir_entries(current)
        if blocked:
            self.organizer_other_summary_var.set("Access denied")
            return
        if not self.organizer_show_hidden_var.get():
            entries_with_kind = [pair for pair in entries_with_kind if not _is_hidden_path(pair[0])]
        entry_kind = {item: is_dir for item, is_dir in entries_with_kind}

        def _entry_sort_key(item: Path):
            try:
                stat = item.stat()
            except Exception:
                stat = None
            is_dir = entry_kind.get(item, False)
            key = self._organizer_sort_key
            if key == "size":
                return 0 if is_dir else (stat.st_size if stat else 0)
            if key == "modified":
                return stat.st_mtime if stat else 0
            if key == "type":
                return ((item.suffix.lower() or "folder") if not is_dir else "folder", item.name.lower())
            return item.name.lower()

        dirs = [item for item, is_dir in entries_with_kind if is_dir]
        files = [item for item, is_dir in entries_with_kind if not is_dir]
        dirs.sort(key=_entry_sort_key, reverse=self._organizer_sort_reverse)
        files.sort(key=_entry_sort_key, reverse=self._organizer_sort_reverse)
        entries = dirs + files

        folder_count = 0
        file_count = 0

        for entry in entries:
            is_dir = entry_kind.get(entry, False)
            if is_dir:
                folder_count += 1
            else:
                file_count += 1

            try:
                stat = entry.stat()
                modified = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
                size_text = "" if is_dir else format_bytes(stat.st_size)
            except Exception:
                modified = ""
                size_text = ""

            icon, type_label, style_tag = get_organizer_item_style(entry, is_dir)
            tags: List[str] = [style_tag]
            if self._norm_fs_path(str(entry)) in clipboard_norms and self._organizer_clipboard_mode == "move":
                tags.append("cut")

            item_image = None
            if is_dir:
                item_image = self._get_organizer_folder_icon_image()
            else:
                item_image = self._get_organizer_file_icon(entry)

            if item_image is not None:
                iid = tree.insert("", tk.END, text=entry.name,
                                  image=item_image,
                                  values=(type_label, size_text, modified),
                                  tags=tuple(tags))
                self._organizer_other_item_image_refs[iid] = item_image
            else:
                label = f"{icon} {entry.name}"
                iid = tree.insert("", tk.END, text=label,
                                  values=(type_label, size_text, modified),
                                  tags=tuple(tags))
            self._organizer_other_item_map[iid] = (entry, is_dir)

        summary = f"{folder_count} folders · {file_count} files"
        self.organizer_other_summary_var.set(summary)

    def _organizer_open_selected(self, _event=None) -> None:
        paths = self._organizer_selected_paths()
        if not paths:
            return
        path = paths[0]
        if path.is_dir():
            focus = self.root.focus_get()
            if focus and hasattr(self, "organizer_items_tree_b") and self._is_descendant(focus, self.organizer_items_tree_b):
                self._organizer_navigate_other(path)
            else:
                self._organizer_navigate(path, announce=False)
        else:
            self._open_path(path)

    def _organizer_context_menu(self, event) -> None:
        tree = event.widget if hasattr(event, "widget") and isinstance(event.widget, ttk.Treeview) else self.organizer_items_tree
        if not isinstance(tree, ttk.Treeview):
            return
        row = tree.identify_row(event.y)
        tree.focus_set()
        if row:
            if row not in tree.selection():
                tree.selection_set(row)
        else:
            tree.selection_remove(*tree.selection())
        try:
            self.organizer_context_menu_widget.tk_popup(event.x_root, event.y_root)
        finally:
            self.organizer_context_menu_widget.grab_release()

    def _organizer_tree_context_menu(self, event) -> None:
        if not hasattr(self, "organizer_folder_tree"):
            return
        tree = self.organizer_folder_tree
        row = tree.identify_row(event.y)
        if not row:
            return
        tree.focus_set()
        tree.selection_set(row)
        try:
            self.organizer_context_menu_widget.tk_popup(event.x_root, event.y_root)
        finally:
            self.organizer_context_menu_widget.grab_release()

    def _organizer_selected_paths(self) -> List[Path]:
        focus = self.root.focus_get()
        if focus and hasattr(self, "organizer_folder_tree") and self._is_descendant(focus, self.organizer_folder_tree):
            sel = self.organizer_folder_tree.selection()
            if sel and sel[0] in self._organizer_tree_paths:
                return [self._organizer_tree_paths[sel[0]]]
        if focus and hasattr(self, "organizer_items_tree") and self._is_descendant(focus, self.organizer_items_tree):
            item_selection = list(self.organizer_items_tree.selection())
            if item_selection:
                paths: List[Path] = []
                for iid in item_selection:
                    if iid in self._organizer_item_map:
                        paths.append(self._organizer_item_map[iid][0])
                if paths:
                    return paths
        if focus and hasattr(self, "organizer_items_tree_b") and self._is_descendant(focus, self.organizer_items_tree_b):
            item_selection = list(self.organizer_items_tree_b.selection())
            if item_selection:
                paths = []
                for iid in item_selection:
                    if iid in self._organizer_other_item_map:
                        paths.append(self._organizer_other_item_map[iid][0])
                if paths:
                    return paths
        return []

    def _organizer_selected_destination(self) -> Optional[Path]:
        focus = self.root.focus_get()
        if focus and hasattr(self, "organizer_folder_tree") and self._is_descendant(focus, self.organizer_folder_tree):
            sel = self.organizer_folder_tree.selection()
            if sel:
                return self._organizer_tree_paths.get(sel[0])
        if focus and hasattr(self, "organizer_items_tree") and self._is_descendant(focus, self.organizer_items_tree):
            sel = self.organizer_items_tree.selection()
            if len(sel) == 1 and sel[0] in self._organizer_item_map:
                path, is_dir = self._organizer_item_map[sel[0]]
                if is_dir:
                    return path
            return self._organizer_current_dir
        if focus and hasattr(self, "organizer_items_tree_b") and self._is_descendant(focus, self.organizer_items_tree_b):
            sel = self.organizer_items_tree_b.selection()
            if len(sel) == 1 and sel[0] in self._organizer_other_item_map:
                path, is_dir = self._organizer_other_item_map[sel[0]]
                if is_dir:
                    return path
            return self._organizer_other_current_dir
        return self._organizer_current_dir

    def _organizer_update_undo_button(self) -> None:
        if hasattr(self, "_organizer_undo_btn") and self._organizer_undo_btn.winfo_exists():
            self._organizer_undo_btn.config(
                state=tk.NORMAL if self._organizer_undo_stack else tk.DISABLED
            )
        if hasattr(self, "organizer_context_menu_widget"):
            try:
                self.organizer_context_menu_widget.entryconfig(
                    "Undo", state=tk.NORMAL if self._organizer_undo_stack else tk.DISABLED
                )
            except Exception:
                pass

    def _organizer_push_undo_action(self, action: Dict[str, object]) -> None:
        self._organizer_undo_stack.append(action)
        if len(self._organizer_undo_stack) > 25:
            self._organizer_undo_stack.pop(0)
        self._organizer_update_undo_button()

    def _organizer_delete_path(self, path: Path, recycle: bool = True) -> str:
        if not path.exists():
            return "missing"

        if recycle and os.name == "nt":
            try:
                send_path_to_recycle_bin(path)
                return "recycled"
            except Exception as exc:
                logger.warning("Recycle Bin fallback for %s: %s", path, exc)

        if path.is_dir():
            shutil.rmtree(str(path))
        else:
            path.unlink()
        return "deleted"

    def _organizer_undo_last_action(self) -> None:
        if not self._organizer_undo_stack:
            self._set_status("Nothing to undo.", "info")
            self._organizer_update_undo_button()
            return

        action = self._organizer_undo_stack.pop()
        self._organizer_update_undo_button()

        kind = str(action.get("kind", ""))
        undone = 0
        skipped = 0
        errors = 0

        try:
            if kind == "move":
                for source, target in reversed(action.get("pairs", [])):
                    try:
                        if not isinstance(source, Path) or not isinstance(target, Path):
                            skipped += 1
                            continue
                        if not target.exists() or source.exists():
                            skipped += 1
                            continue
                        source.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(target), str(source))
                        undone += 1
                    except Exception:
                        errors += 1
            elif kind == "copy":
                for target in reversed(action.get("targets", [])):
                    try:
                        if not isinstance(target, Path) or not target.exists():
                            skipped += 1
                            continue
                        self._organizer_delete_path(target, recycle=True)
                        undone += 1
                    except Exception:
                        errors += 1
            elif kind == "rename":
                for current_path, original_path in reversed(action.get("pairs", [])):
                    try:
                        if not isinstance(current_path, Path) or not isinstance(original_path, Path):
                            skipped += 1
                            continue
                        if not current_path.exists() or original_path.exists():
                            skipped += 1
                            continue
                        current_path.rename(original_path)
                        if self._organizer_current_dir and self._paths_equal(current_path, self._organizer_current_dir):
                            self._organizer_current_dir = original_path
                        undone += 1
                    except Exception:
                        errors += 1
            elif kind == "create":
                for created_path in reversed(action.get("paths", [])):
                    try:
                        if not isinstance(created_path, Path) or not created_path.exists():
                            skipped += 1
                            continue
                        self._organizer_delete_path(created_path, recycle=True)
                        undone += 1
                    except Exception:
                        errors += 1
            else:
                skipped += 1
        finally:
            self._organizer_refresh()

        label = str(action.get("label", "action"))
        level = "done" if errors == 0 else "error"
        self._set_status(
            f"Undo {label}: restored {undone}. Skipped: {skipped}. Errors: {errors}.",
            level,
        )

    def _organizer_transfer_is_busy(self) -> bool:
        return bool(
            self._organizer_transfer_running
            and self._organizer_transfer_thread
            and self._organizer_transfer_thread.is_alive()
        )

    def _organizer_can_use_robocopy(self, src: Path, target: Path) -> bool:
        if os.name != "nt":
            return False
        available = getattr(self, "_organizer_robocopy_available_cache", None)
        if available is None:
            available = shutil.which("robocopy") is not None
            self._organizer_robocopy_available_cache = available
        if not available:
            return False
        if src.is_dir():
            return True
        return src.name == target.name

    def _organizer_same_volume(self, left: Path, right: Path) -> bool:
        try:
            right_probe = right if right.exists() else right.parent
            return left.stat().st_dev == right_probe.stat().st_dev
        except Exception:
            return self._norm_fs_path(left.anchor) == self._norm_fs_path(right.anchor)

    def _organizer_measure_target_bytes(self, path: Path) -> int:
        if not path.exists():
            return 0
        return calculate_path_size(path)

    def _organizer_show_transfer_dialog(self) -> None:
        if self._organizer_transfer_dialog and self._organizer_transfer_dialog.winfo_exists():
            self._organizer_transfer_dialog.deiconify()
            self._organizer_transfer_dialog.lift()
            return

        self._organizer_transfer_title_var = tk.StringVar(value="Preparing transfer...")
        self._organizer_transfer_item_var = tk.StringVar(value="Scanning files...")
        self._organizer_transfer_stats_var = tk.StringVar(value="")
        self._organizer_transfer_speed_var = tk.StringVar(value="")
        self._organizer_transfer_method_var = tk.StringVar(value="")
        self._organizer_transfer_error_var = tk.StringVar(value="No transfer errors.")
        self._organizer_transfer_progress_var = tk.DoubleVar(value=0.0)

        dlg = tk.Toplevel(self.root)
        _apply_window_icon(dlg)
        dlg.title("Transfer Progress")
        dlg.geometry("620x340")
        dlg.resizable(False, False)
        dlg.configure(bg=self.bg_color)
        dlg.protocol("WM_DELETE_WINDOW", self._organizer_close_transfer_dialog)

        self._organizer_transfer_dialog = dlg

        head = tk.Frame(dlg, bg=self.primary_color, height=36)
        head.pack(fill=tk.X)
        head.pack_propagate(False)
        tk.Label(head, text="FILE TRANSFER",
                 font=("Trebuchet MS", 10, "bold"),
                 bg=self.primary_color, fg=self.primary_text_color).pack(side=tk.LEFT, padx=12, pady=8)

        body = tk.Frame(dlg, bg=self.card_bg,
                        highlightthickness=1, highlightbackground=self.border_color)
        body.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)

        tk.Label(body, textvariable=self._organizer_transfer_title_var,
                 font=("Trebuchet MS", 11, "bold"),
                 bg=self.card_bg, fg=self.text_dark, anchor=tk.W
                 ).pack(fill=tk.X, padx=12, pady=(12, 4))
        tk.Label(body, textvariable=self._organizer_transfer_item_var,
                 font=("Consolas", 9), bg=self.card_bg, fg=self.text_light,
                 anchor=tk.W, justify=tk.LEFT, wraplength=500
                 ).pack(fill=tk.X, padx=12, pady=(0, 8))

        controls_row = tk.Frame(body, bg=self.card_bg)
        controls_row.pack(fill=tk.X, padx=12, pady=(0, 8))
        tk.Label(controls_row, text="Duplicates:",
                 font=("Consolas", 8, "bold"), bg=self.card_bg, fg=self.text_light
                 ).pack(side=tk.LEFT)
        self._organizer_transfer_conflict_combo = ttk.Combobox(
            controls_row,
            textvariable=self.organizer_transfer_conflict_var,
            values=["Auto Rename", "Skip", "Replace"],
            width=14,
            state="readonly",
            font=("Consolas", 8),
        )
        self._organizer_transfer_conflict_combo.pack(side=tk.LEFT, padx=(6, 16))
        self._organizer_transfer_conflict_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._organizer_update_conflict_policy()
        )
        tk.Label(controls_row, text="Transfer can keep running in the background.",
                 font=("Consolas", 8), bg=self.card_bg, fg=self.text_light
                 ).pack(side=tk.LEFT)

        ttk.Progressbar(body, variable=self._organizer_transfer_progress_var,
                        maximum=100, mode="determinate").pack(fill=tk.X, padx=12, pady=(0, 10))

        tk.Label(body, textvariable=self._organizer_transfer_stats_var,
                 font=("Consolas", 9), bg=self.card_bg, fg=self.text_dark,
                 anchor=tk.W).pack(fill=tk.X, padx=12)
        tk.Label(body, textvariable=self._organizer_transfer_speed_var,
                 font=("Consolas", 9), bg=self.card_bg, fg=self.text_dark,
                 anchor=tk.W).pack(fill=tk.X, padx=12, pady=(4, 0))
        tk.Label(body, textvariable=self._organizer_transfer_method_var,
                 font=("Consolas", 8), bg=self.card_bg, fg=self.text_light,
                 anchor=tk.W).pack(fill=tk.X, padx=12, pady=(4, 10))

        err_frame = tk.Frame(body, bg=self.soft_bg,
                             highlightthickness=1, highlightbackground=self.border_color)
        err_frame.pack(fill=tk.X, padx=12, pady=(0, 10))
        tk.Label(err_frame, text="Last Issue:",
                 font=("Consolas", 8, "bold"), bg=self.soft_bg, fg=self.text_light,
                 anchor=tk.W).pack(fill=tk.X, padx=8, pady=(6, 2))
        tk.Label(err_frame, textvariable=self._organizer_transfer_error_var,
                 font=("Consolas", 8), bg=self.soft_bg, fg=self.text_dark,
                 justify=tk.LEFT, wraplength=580, anchor=tk.W
                 ).pack(fill=tk.X, padx=8, pady=(0, 6))

        btn_row = tk.Frame(body, bg=self.card_bg)
        btn_row.pack(fill=tk.X, padx=12, pady=(0, 10))

        self._organizer_transfer_pause_btn = tk.Button(
            btn_row, text="Pause", command=self._organizer_toggle_pause_transfer,
            bg=self.warning_color, fg=self.primary_text_color, font=("Trebuchet MS", 8, "bold"),
            relief=tk.FLAT, cursor="hand2", padx=12, pady=5
        )
        self._organizer_transfer_pause_btn.pack(side=tk.LEFT, padx=(0, 6))

        self._organizer_transfer_stop_btn = tk.Button(
            btn_row, text="Stop", command=self._organizer_cancel_transfer,
            bg=self.accent2, fg=self.primary_text_color, font=("Trebuchet MS", 8, "bold"),
            relief=tk.FLAT, cursor="hand2", padx=12, pady=5
        )
        self._organizer_transfer_stop_btn.pack(side=tk.LEFT)

        self._organizer_transfer_close_btn = tk.Button(
            btn_row, text="Minimize", command=self._organizer_minimize_transfer_dialog,
            bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
            relief=tk.FLAT, cursor="hand2", padx=12, pady=5
        )
        self._organizer_transfer_close_btn.pack(side=tk.RIGHT)

        self._organizer_update_conflict_policy()
        self._organizer_update_transfer_buttons(finished=not self._organizer_transfer_is_busy())

    def _organizer_close_transfer_dialog(self) -> None:
        if self._organizer_transfer_dialog and self._organizer_transfer_dialog.winfo_exists():
            if self._organizer_transfer_is_busy():
                self._organizer_transfer_dialog.withdraw()
            else:
                self._organizer_transfer_dialog.destroy()
                self._organizer_transfer_dialog = None

    def _organizer_minimize_transfer_dialog(self) -> None:
        if self._organizer_transfer_dialog and self._organizer_transfer_dialog.winfo_exists():
            self._organizer_transfer_dialog.iconify()

    def _organizer_show_transfer_status(self) -> None:
        if self._organizer_transfer_dialog and self._organizer_transfer_dialog.winfo_exists():
            self._organizer_transfer_dialog.deiconify()
            self._organizer_transfer_dialog.lift()
            self._organizer_transfer_dialog.focus_force()
            return
        if self._organizer_transfer_is_busy():
            self._organizer_show_transfer_dialog()
            return
        messagebox.showinfo(
            "Transfer Status",
            "No Organizer file transfer is currently running.",
            parent=self.root,
        )

    def _organizer_update_conflict_policy(self) -> None:
        label = self.organizer_transfer_conflict_var.get().strip()
        mapping = {
            "Auto Rename": "rename",
            "Skip": "skip",
            "Replace": "replace",
        }
        self._organizer_transfer_conflict_policy_value = mapping.get(label, "rename")

    def _organizer_update_transfer_buttons(self, finished: bool = False) -> None:
        busy = self._organizer_transfer_is_busy()
        if hasattr(self, "_organizer_transfer_pause_btn") and self._organizer_transfer_pause_btn.winfo_exists():
            self._organizer_transfer_pause_btn.config(
                text="Resume" if self._organizer_transfer_paused else "Pause",
                state=tk.DISABLED if finished else tk.NORMAL,
            )
        if hasattr(self, "_organizer_transfer_stop_btn") and self._organizer_transfer_stop_btn.winfo_exists():
            self._organizer_transfer_stop_btn.config(
                state=tk.DISABLED if finished else tk.NORMAL
            )
        if hasattr(self, "_organizer_transfer_close_btn") and self._organizer_transfer_close_btn.winfo_exists():
            self._organizer_transfer_close_btn.config(text="Close" if finished else "Minimize")
        for attr_name in ("_organizer_transfer_conflict_combo", "_organizer_conflict_combo"):
            combo = getattr(self, attr_name, None)
            if combo and combo.winfo_exists():
                combo.configure(state="disabled" if busy else "readonly")
        if hasattr(self, "_organizer_transfer_toolbar_btn") and self._organizer_transfer_toolbar_btn.winfo_exists():
            self._organizer_transfer_toolbar_btn.config(
                text="Transfer Running" if busy else "Transfer",
                bg=self.warning_color if busy else self.soft_bg,
                fg=self.primary_text_color if busy else self.text_dark,
            )

    def _organizer_toggle_pause_transfer(self) -> None:
        if not self._organizer_transfer_is_busy():
            return
        if self._organizer_transfer_pause_event.is_set():
            self._organizer_transfer_pause_event.clear()
            self._organizer_transfer_paused = True
            self._set_status("Transfer paused.", "loading")
        else:
            self._organizer_transfer_pause_event.set()
            self._organizer_transfer_paused = False
            self._set_status("Transfer resumed.", "loading")
        self._organizer_update_transfer_buttons(finished=False)

    def _organizer_abort_transfer_process(self) -> None:
        proc = self._organizer_transfer_process
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self._organizer_transfer_process = None

    def _organizer_cancel_transfer(self) -> None:
        if not self._organizer_transfer_is_busy():
            return
        self._organizer_transfer_cancel_event.set()
        self._organizer_transfer_pause_event.set()
        self._organizer_transfer_paused = False
        self._organizer_abort_transfer_process()
        self._organizer_transfer_error_var.set("Transfer stop requested. Waiting for the current step to exit...")
        self._organizer_update_transfer_buttons(finished=False)
        self._set_status("Stopping transfer...", "loading")

    def _organizer_wait_for_transfer_slot(self, phase: str, action: str, current_item: str,
                                          item_index: int, total_items: int,
                                          done_bytes: int, total_bytes: int,
                                          method: str) -> bool:
        while not self._organizer_transfer_pause_event.is_set():
            if self._organizer_transfer_cancel_event.is_set():
                return False
            self._organizer_transfer_queue.put((
                "progress",
                {
                    "phase": phase,
                    "action": action,
                    "current_item": current_item,
                    "item_index": item_index,
                    "total_items": total_items,
                    "done_bytes": done_bytes,
                    "total_bytes": total_bytes,
                    "method": method,
                },
            ))
            time.sleep(0.15)
        return not self._organizer_transfer_cancel_event.is_set()

    def _organizer_describe_transfer_error(self, src: Path, target: Optional[Path], exc: Exception) -> str:
        target_text = f" -> {target}" if target else ""
        winerror = getattr(exc, "winerror", None)
        if isinstance(exc, PermissionError) or winerror in {32, 33}:
            return f"Locked or open file: {src}{target_text}. Close the file in other programs and try again."
        if isinstance(exc, FileExistsError):
            return f"Duplicate target already exists: {target or src}"
        text = str(exc).strip() or type(exc).__name__
        lowered = text.lower()
        if (
            "used by another process" in lowered
            or "sharing violation" in lowered
            or "access is denied" in lowered
        ):
            return f"Locked or open file: {src}{target_text}. Close the file in other programs and try again."
        if "already exists" in lowered or "cannot create a file when that file already exists" in lowered:
            return f"Duplicate target already exists: {target or src}"
        return f"{src}{target_text}: {text}"

    def _organizer_update_transfer_display(self, payload: Dict[str, object], finished: bool = False) -> None:
        if not self._organizer_transfer_dialog or not self._organizer_transfer_dialog.winfo_exists():
            return

        phase = str(payload.get("phase", "transfer") or "transfer")
        total_items = int(payload.get("total_items", 0) or 0)
        item_index = int(payload.get("item_index", 0) or 0)
        total_bytes = int(payload.get("total_bytes", 0) or 0)
        done_bytes = int(payload.get("done_bytes", 0) or 0)
        current_item = str(payload.get("current_item", "") or "Preparing transfer...")
        action = str(payload.get("action", "Transfer"))
        method = str(payload.get("method", "") or "")
        latest_error = str(payload.get("latest_error", "") or "")

        elapsed = max(0.001, time.perf_counter() - self._organizer_transfer_started_at)
        speed = (done_bytes / elapsed) if done_bytes > 0 else 0.0
        eta = ((total_bytes - done_bytes) / speed) if speed > 0 and total_bytes > done_bytes else 0.0

        if phase == "scan":
            pct = min(100.0, (item_index / total_items) * 100.0) if total_items else 0.0
        elif total_bytes > 0:
            pct = min(100.0, (done_bytes / total_bytes) * 100.0)
        elif total_items > 0:
            pct = min(100.0, (item_index / total_items) * 100.0)
        else:
            pct = 0.0

        self._organizer_transfer_progress_var.set(pct)
        self._organizer_transfer_title_var.set(
            f"{action} {item_index}/{total_items}" if total_items else action
        )
        self._organizer_transfer_item_var.set(current_item)
        if phase == "scan":
            self._organizer_transfer_stats_var.set(
                f"Read {format_bytes(done_bytes)} so far   Source {item_index} of {total_items}"
            )
        elif total_bytes > 0:
            self._organizer_transfer_stats_var.set(
                f"{format_bytes(done_bytes)} / {format_bytes(total_bytes)}   ({pct:.1f}%)"
            )
        else:
            self._organizer_transfer_stats_var.set(
                f"Processed {item_index} of {total_items} item(s)"
            )

        speed_text = format_bytes(int(speed)) + "/s" if speed > 0 else "0 B/s"
        eta_text = format_duration(eta) if speed > 0 and total_bytes > done_bytes else "00:00"
        if phase == "scan":
            self._organizer_transfer_speed_var.set(
                f"Elapsed: {format_duration(elapsed)}   Reading speed: {speed_text}"
            )
        else:
            self._organizer_transfer_speed_var.set(
                f"Elapsed: {format_duration(elapsed)}   ETA: {eta_text}   Speed: {speed_text}"
            )
        self._organizer_transfer_method_var.set(
            f"Method: {method}" if method else ""
        )
        if latest_error:
            self._organizer_transfer_error_var.set(latest_error)

        level = "done" if finished and int(payload.get("errors", 0) or 0) == 0 else (
            "error" if finished and int(payload.get("errors", 0) or 0) > 0 else "loading"
        )
        if phase == "scan":
            self._set_status(f"Reading files... {format_bytes(done_bytes)} scanned at {speed_text}", level)
        else:
            self._set_status(
                f"{action} {format_bytes(done_bytes)} of {format_bytes(total_bytes)} at {speed_text}",
                level,
            )

        self._organizer_update_transfer_buttons(finished=finished)

    def _organizer_begin_transfer(self, sources: List[Path], dest_dir: Path, mode: str,
                                  clipboard_cleanup: bool = False) -> None:
        if self._organizer_transfer_is_busy():
            self._organizer_show_transfer_dialog()
            messagebox.showinfo(
                "Transfer In Progress",
                "Another Organizer transfer is already running.",
                parent=self.root,
            )
            return
        if not sources:
            return

        self._organizer_transfer_queue = queue.Queue()
        self._organizer_transfer_running = True
        self._organizer_transfer_started_at = time.perf_counter()
        self._organizer_transfer_pause_event.set()
        self._organizer_transfer_cancel_event.clear()
        self._organizer_transfer_paused = False
        self._organizer_transfer_process = None
        self._organizer_update_conflict_policy()
        self._organizer_transfer_context = {
            "mode": mode,
            "clipboard_cleanup": clipboard_cleanup,
            "conflict_policy": self._organizer_transfer_conflict_policy_value,
            "dest_dir": dest_dir,
        }
        self._organizer_show_transfer_dialog()
        self._organizer_transfer_error_var.set("No transfer errors.")
        self._organizer_update_transfer_display({
            "phase": "scan",
            "action": "Reading files",
            "current_item": "Preparing transfer plan...",
            "item_index": 0,
            "total_items": len(sources),
            "done_bytes": 0,
            "total_bytes": 0,
            "method": "Scanning",
        })

        self._organizer_transfer_thread = threading.Thread(
            target=self._organizer_transfer_worker,
            args=(list(sources), dest_dir, mode, clipboard_cleanup),
            daemon=True,
        )
        self._organizer_transfer_thread.start()
        self.root.after(120, self._organizer_poll_transfer_queue)

    def _organizer_poll_transfer_queue(self) -> None:
        while True:
            try:
                event, payload = self._organizer_transfer_queue.get_nowait()
            except queue.Empty:
                break

            if event in {"started", "progress"}:
                self._organizer_update_transfer_display(payload, finished=False)
            elif event == "complete":
                self._organizer_transfer_running = False
                completed = list(payload.get("completed", []) or [])
                mode = str(payload.get("mode", "copy"))
                clipboard_cleanup = bool(payload.get("clipboard_cleanup", False))
                errors = int(payload.get("errors", 0) or 0)
                cancelled = bool(payload.get("cancelled", False))
                replace_used = bool(payload.get("replace_used", False))
                latest_error = str(payload.get("latest_error", "") or "")
                if completed and replace_used:
                    replace_note = "Replace mode was used. Undo is disabled for overwritten items."
                    latest_error = f"{latest_error}  {replace_note}".strip() if latest_error else replace_note
                    payload = dict(payload)
                    payload["latest_error"] = latest_error

                if completed and not replace_used:
                    if mode == "move":
                        self._organizer_push_undo_action({
                            "kind": "move",
                            "label": "move",
                            "pairs": completed,
                        })
                    else:
                        self._organizer_push_undo_action({
                            "kind": "copy",
                            "label": "copy",
                            "targets": [target for _src, target in completed],
                        })

                if clipboard_cleanup and mode == "move":
                    completed_norms = {self._norm_fs_path(str(src)) for src, _target in completed}
                    self._organizer_clipboard_paths = [
                        path for path in self._organizer_clipboard_paths
                        if self._norm_fs_path(str(path)) not in completed_norms
                    ]
                    self._organizer_update_clipboard_label()

                self._organizer_refresh()
                # Also refresh other folder if it was involved in the transfer
                if hasattr(self, '_organizer_other_current_dir') and self._organizer_other_current_dir:
                    dest_dir = self._organizer_transfer_context.get("dest_dir")
                    if dest_dir:
                        dest_dir_str = str(dest_dir)
                        other_dir_str = str(self._organizer_other_current_dir)
                        # Refresh if destination is in other folder
                        if dest_dir_str == other_dir_str or dest_dir_str.startswith(other_dir_str + os.sep):
                            self._organizer_refresh_items_b()
                        # Also refresh if any source was from other folder
                        elif completed:
                            for src_path, _ in completed:
                                # Check both the source path itself and its parent directory
                                src_str = str(src_path)
                                src_parent_str = str(src_path.parent)
                                if (src_str == other_dir_str or src_str.startswith(other_dir_str + os.sep) or
                                    src_parent_str == other_dir_str or src_parent_str.startswith(other_dir_str + os.sep)):
                                    self._organizer_refresh_items_b()
                                    break
                if latest_error:
                    self._organizer_transfer_error_var.set(latest_error)
                self._organizer_update_transfer_display(payload, finished=True)

                moved = int(payload.get("moved", 0) or 0)
                skipped = int(payload.get("skipped", 0) or 0)
                action = str(payload.get("action", "Transfer"))
                if cancelled:
                    self._set_status(
                        f"{action} stopped. Completed: {moved}. Skipped: {skipped}. Errors: {errors}.",
                        "error" if errors else "info",
                    )
                else:
                    self._set_status(
                        f"{action} complete. Items: {moved}. Skipped: {skipped}. Errors: {errors}.",
                        "done" if errors == 0 else "error",
                    )

        if self._organizer_transfer_is_busy():
            self.root.after(120, self._organizer_poll_transfer_queue)
        else:
            self._organizer_transfer_running = False
            self._organizer_transfer_thread = None

    def _organizer_transfer_worker(self, sources: List[Path], dest_dir: Path, mode: str,
                                   clipboard_cleanup: bool) -> None:
        action = "Copying" if mode == "copy" else "Moving"
        conflict_policy = str(self._organizer_transfer_context.get("conflict_policy", "rename") or "rename")
        moved = 0
        skipped = 0
        errors = 0
        cancelled = False
        latest_error = ""
        replace_used = False
        completed: List[Tuple[Path, Path]] = []
        reserved_targets: set = set()
        plan: List[Tuple[Path, Path, int, str]] = []
        scanned_bytes = 0
        try:
            for source_index, src in enumerate(sources, start=1):
                try:
                    if not self._organizer_wait_for_transfer_slot(
                        "scan", "Reading files", f"Reading: {src}",
                        source_index, len(sources), scanned_bytes, 0, "Paused",
                    ):
                        cancelled = True
                        break
                    self._organizer_transfer_queue.put((
                        "progress",
                        {
                            "phase": "scan",
                            "action": "Reading files",
                            "current_item": f"Reading: {src}",
                            "item_index": source_index,
                            "total_items": len(sources),
                            "done_bytes": scanned_bytes,
                            "total_bytes": 0,
                            "method": "Scanning",
                        },
                    ))
                    if not src.exists():
                        skipped += 1
                        continue
                    if mode == "move" and self._paths_equal(src.parent, dest_dir):
                        skipped += 1
                        continue
                    if src.is_dir() and self._is_subpath(dest_dir, src):
                        skipped += 1
                        continue
                    target, target_mode = self._organizer_prepare_target_path(
                        src, dest_dir, reserved_targets, conflict_policy
                    )
                    if target is None:
                        skipped += 1
                        latest_error = f"Duplicate skipped: {src.name}"
                        self._organizer_transfer_queue.put((
                            "progress",
                            {
                                "phase": "scan",
                                "action": "Reading files",
                                "current_item": f"Skipping duplicate: {src.name}",
                                "item_index": source_index,
                                "total_items": len(sources),
                                "done_bytes": scanned_bytes,
                                "total_bytes": 0,
                                "method": "Duplicate skipped",
                                "latest_error": latest_error,
                            },
                        ))
                        continue
                    reserved_targets.add(self._norm_fs_path(str(target)))

                    def scan_report(current_path: Path, partial_bytes: int) -> bool:
                        if not self._organizer_wait_for_transfer_slot(
                            "scan", "Reading files", f"Reading: {current_path}",
                            source_index, len(sources), scanned_bytes + partial_bytes, 0, "Paused",
                        ):
                            return False
                        self._organizer_transfer_queue.put((
                            "progress",
                            {
                                "phase": "scan",
                                "action": "Reading files",
                                "current_item": f"Reading: {current_path}",
                                "item_index": source_index,
                                "total_items": len(sources),
                                "done_bytes": scanned_bytes + partial_bytes,
                                "total_bytes": 0,
                                "method": "Scanning",
                            },
                        ))
                        return True

                    size = calculate_path_size(src, progress_callback=scan_report)
                    scanned_bytes += size
                    plan.append((src, target, size, target_mode))
                except InterruptedError:
                    cancelled = True
                    break
                except Exception:
                    logger.exception("Transfer planning failed for %s", src)
                    latest_error = self._organizer_describe_transfer_error(src, None, sys.exc_info()[1])
                    errors += 1

            total_bytes = sum(size for _src, _target, size, _target_mode in plan)
            total_items = len(plan)
            done_bytes = 0
            self._organizer_transfer_queue.put((
                "started",
                {
                    "phase": "transfer",
                    "action": action,
                        "current_item": "Starting transfer...",
                        "item_index": 0,
                        "total_items": total_items,
                        "done_bytes": 0,
                        "total_bytes": total_bytes,
                        "method": f"Preparing ({conflict_policy})",
                        "latest_error": latest_error,
                    },
                ))

            for index, (src, target, size, target_mode) in enumerate(plan, start=1):
                if not self._organizer_wait_for_transfer_slot(
                    "transfer", action, str(src), index, total_items, done_bytes, total_bytes, "Paused",
                ):
                    cancelled = True
                    break
                local_done = 0

                def report(bytes_for_item: int, method_name: str) -> None:
                    nonlocal local_done
                    local_done = max(local_done, bytes_for_item)
                    self._organizer_transfer_queue.put((
                        "progress",
                        {
                            "phase": "transfer",
                            "action": action,
                            "current_item": str(src),
                            "item_index": index,
                            "total_items": total_items,
                            "done_bytes": done_bytes + min(local_done, size),
                            "total_bytes": total_bytes,
                            "method": method_name,
                            "latest_error": latest_error,
                        },
                    ))

                def control(bytes_for_item: int, method_name: str) -> bool:
                    return self._organizer_wait_for_transfer_slot(
                        "transfer", action, str(src), index, total_items,
                        done_bytes + min(bytes_for_item, size), total_bytes, method_name,
                    )

                replace_backup: Optional[Path] = None

                def restore_replace_target() -> None:
                    if target.exists():
                        try:
                            self._organizer_delete_path(target, recycle=False)
                        except Exception:
                            logger.exception("Failed to clean partial target %s", target)
                    if replace_backup and replace_backup.exists():
                        try:
                            shutil.move(str(replace_backup), str(target))
                        except Exception:
                            logger.exception("Failed to restore replaced target %s", target)

                try:
                    if target_mode == "replace" and target.exists():
                        replace_used = True
                        replace_backup = self._organizer_create_replace_backup_path(target)
                        shutil.move(str(target), str(replace_backup))
                    if mode == "move" and self._organizer_same_volume(src, dest_dir):
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(src), str(target))
                        report(size, "Fast move")
                    elif self._organizer_can_use_robocopy(src, target):
                        self._organizer_run_robocopy_transfer(src, target, mode, size, report, control)
                    else:
                        self._organizer_run_python_transfer(src, target, mode, report, control)

                    if replace_backup and replace_backup.exists():
                        try:
                            self._organizer_delete_path(replace_backup, recycle=False)
                        except Exception as exc:
                            logger.exception("Failed to remove replace backup %s", replace_backup)
                            latest_error = (
                                f"Transfer finished, but the old replaced item was kept as backup: "
                                f"{replace_backup.name} ({exc})"
                            )
                    done_bytes += size
                    moved += 1
                    completed.append((src, target))
                    self._organizer_transfer_queue.put((
                        "progress",
                        {
                            "phase": "transfer",
                            "action": action,
                            "current_item": str(target),
                            "item_index": index,
                            "total_items": total_items,
                            "done_bytes": done_bytes,
                            "total_bytes": total_bytes,
                            "method": "Completed",
                            "latest_error": latest_error,
                        },
                    ))
                except InterruptedError:
                    restore_replace_target()
                    cancelled = True
                    break
                except Exception:
                    restore_replace_target()
                    logger.exception("Transfer failed for %s", src)
                    latest_error = self._organizer_describe_transfer_error(src, target, sys.exc_info()[1])
                    self._organizer_transfer_queue.put((
                        "progress",
                        {
                            "phase": "transfer",
                            "action": action,
                            "current_item": str(src),
                            "item_index": index,
                            "total_items": total_items,
                            "done_bytes": done_bytes,
                            "total_bytes": total_bytes,
                            "method": "Error",
                            "latest_error": latest_error,
                        },
                    ))
                    errors += 1

            self._organizer_transfer_queue.put((
                "complete",
                {
                    "phase": "transfer",
                    "action": action,
                    "current_item": "Transfer finished.",
                    "item_index": total_items,
                    "total_items": total_items,
                    "done_bytes": done_bytes,
                    "total_bytes": total_bytes,
                    "method": "ROBOCOPY / buffered copy",
                    "mode": mode,
                    "clipboard_cleanup": clipboard_cleanup,
                    "completed": completed,
                    "moved": moved,
                    "skipped": skipped,
                    "errors": errors,
                    "cancelled": cancelled,
                    "replace_used": replace_used,
                    "latest_error": latest_error,
                },
            ))
        except Exception as exc:
            logger.exception("Unhandled Organizer transfer worker failure")
            self._organizer_transfer_queue.put((
                "complete",
                {
                    "phase": "transfer",
                    "action": action,
                    "current_item": f"Transfer failed: {type(exc).__name__}: {exc}",
                    "item_index": len(plan),
                    "total_items": len(plan),
                    "done_bytes": scanned_bytes,
                    "total_bytes": scanned_bytes,
                    "method": "Error",
                    "mode": mode,
                    "clipboard_cleanup": clipboard_cleanup,
                    "completed": completed,
                    "moved": moved,
                    "skipped": skipped,
                    "errors": max(1, errors),
                    "cancelled": cancelled,
                    "replace_used": replace_used,
                    "latest_error": f"{type(exc).__name__}: {exc}",
                },
            ))

    def _organizer_run_python_transfer(self, src: Path, target: Path, mode: str, report, control) -> None:
        copy_succeeded = False
        try:
            if src.is_dir():
                self._organizer_copy_directory_buffered(src, target, report, control)
            else:
                self._organizer_copy_file_buffered(src, target, report, control)
            
            copy_succeeded = True
            
            # Copy phase completed successfully
            # Now handle deletion for move operations
            if mode == "move":
                if src.is_dir():
                    if src.exists():
                        shutil.rmtree(str(src))
                else:
                    if src.exists():
                        src.unlink()
                    
        except Exception:
            # Only clean up target if copy phase failed, not if delete phase failed
            if not copy_succeeded and target.exists():
                try:
                    self._organizer_delete_path(target, recycle=False)
                except Exception:
                    logger.exception("Failed to clean partial transfer target %s", target)
            raise

    def _organizer_copy_file_buffered(self, src: Path, target: Path, report, control) -> int:
        copied = 0
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(src, "rb") as source_handle, open(target, "wb") as target_handle:
            while True:
                if not control(copied, "Buffered copy"):
                    raise InterruptedError("Transfer cancelled")
                chunk = source_handle.read(8 * 1024 * 1024)
                if not chunk:
                    break
                target_handle.write(chunk)
                copied += len(chunk)
                report(copied, "Buffered copy")
        shutil.copystat(str(src), str(target))
        report(copied, "Buffered copy")
        return copied

    def _organizer_copy_directory_buffered(self, src: Path, target: Path, report, control) -> int:
        total_copied = 0
        target.mkdir(parents=True, exist_ok=True)
        for current_root, dirs, files in os.walk(src):
            if not control(total_copied, "Buffered copy"):
                raise InterruptedError("Transfer cancelled")
            current_path = Path(current_root)
            relative = current_path.relative_to(src)
            target_root = target / relative if relative.parts else target
            target_root.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copystat(str(current_path), str(target_root))
            except Exception:
                pass
            for dir_name in dirs:
                (target_root / dir_name).mkdir(parents=True, exist_ok=True)
            for file_name in files:
                src_file = current_path / file_name
                target_file = target_root / file_name
                start_bytes = total_copied

                def file_report(file_bytes: int, method_name: str) -> None:
                    report(start_bytes + file_bytes, method_name)

                total_copied += self._organizer_copy_file_buffered(src_file, target_file, file_report, control)
        report(total_copied, "Buffered copy")
        return total_copied

    def _organizer_run_robocopy_transfer(self, src: Path, target: Path, mode: str,
                                         total_size: int, report, control) -> None:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if src.is_dir():
            args = [
                "robocopy", str(src), str(target), "/E", "/R:1", "/W:1",
                "/MT:16", "/J", "/NFL", "/NDL", "/NJH", "/NJS", "/XJ"
            ]
            if mode == "move":
                args.append("/MOVE")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            args = [
                "robocopy", str(src.parent), str(target.parent), src.name,
                "/R:1", "/W:1", "/MT:16", "/J", "/NFL", "/NDL", "/NJH", "/NJS"
            ]
            if mode == "move":
                args.append("/MOV")

        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
        self._organizer_transfer_process = proc
        output = ""
        try:
            while proc.poll() is None:
                copied_now = min(total_size, self._organizer_measure_target_bytes(target))
                if self._organizer_transfer_cancel_event.is_set():
                    self._organizer_abort_transfer_process()
                    raise InterruptedError("Transfer cancelled")
                if not self._organizer_transfer_pause_event.is_set():
                    report(copied_now, "ROBOCOPY (pause after current step)")
                else:
                    report(copied_now, "ROBOCOPY")
                time.sleep(0.35)

            if proc.stdout is not None:
                output = proc.stdout.read()

            report(total_size, "ROBOCOPY")
            if proc.returncode is None:
                proc.wait()
            if proc.returncode >= 8:
                raise RuntimeError(f"ROBOCOPY failed with exit code {proc.returncode}.\n{output.strip()}")
        finally:
            self._organizer_transfer_process = None
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except Exception:
                    pass


    def _organizer_update_clipboard_label(self) -> None:
        if not self._organizer_clipboard_paths:
            self.organizer_clipboard_var.set("Clipboard: empty")
            return
        action = "Cut" if self._organizer_clipboard_mode == "move" else "Copied"
        self.organizer_clipboard_var.set(f"Clipboard: {action} {len(self._organizer_clipboard_paths)} item(s)")

    def _organizer_copy_selected(self, cut: bool = False) -> None:
        paths = self._organizer_selected_paths()
        if not paths:
            return
        self._organizer_clipboard_paths = paths
        self._organizer_clipboard_mode = "move" if cut else "copy"
        self._organizer_update_clipboard_label()
        self._organizer_refresh_items()
        action = "Cut" if cut else "Copied"
        self._set_status(f"{action} {len(paths)} item(s) to organizer clipboard.", "info")

    def _organizer_paste(self) -> None:
        if not self._organizer_clipboard_paths:
            messagebox.showinfo("Paste", "Clipboard is empty.", parent=self.root)
            return
        dest = self._organizer_selected_destination()
        if not dest:
            messagebox.showwarning("Paste", "Select a destination folder first.", parent=self.root)
            return
        self._organizer_begin_transfer(
            self._organizer_clipboard_paths, dest, self._organizer_clipboard_mode,
            clipboard_cleanup=(self._organizer_clipboard_mode == "move"),
        )

    def _organizer_unique_destination_path(self, target: Path, reserved_norms: Optional[set] = None) -> Path:
        reserved_norms = reserved_norms or set()
        if not target.exists() and self._norm_fs_path(str(target)) not in reserved_norms:
            return target
        index = 1
        while True:
            candidate = target.with_name(f"{target.stem}_{index}{target.suffix}")
            if not candidate.exists() and self._norm_fs_path(str(candidate)) not in reserved_norms:
                return candidate
            index += 1

    def _organizer_create_replace_backup_path(self, target: Path) -> Path:
        candidate = target.with_name(f"~FILER_REPLACE_BACKUP~{target.name}")
        if not candidate.exists():
            return candidate
        index = 1
        while True:
            candidate = target.with_name(f"~FILER_REPLACE_BACKUP~{index}_{target.name}")
            if not candidate.exists():
                return candidate
            index += 1

    def _organizer_prepare_target_path(self, src: Path, dest_dir: Path,
                                       reserved_norms: set,
                                       conflict_policy: str) -> Tuple[Optional[Path], str]:
        desired = dest_dir / src.name
        desired_norm = self._norm_fs_path(str(desired))
        if desired_norm in reserved_norms:
            return self._organizer_unique_destination_path(desired, reserved_norms), "rename"

        if desired.exists():
            if conflict_policy == "skip":
                return None, "skip"
            if conflict_policy == "replace":
                return desired, "replace"
            return self._organizer_unique_destination_path(desired, reserved_norms), "rename"

        return desired, "keep"

    def _organizer_transfer(self, sources: List[Path], dest_dir: Path, mode: str) -> List[Tuple[Path, Path]]:
        if not sources:
            return []
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            messagebox.showerror("Destination Error", f"Could not access destination:\n{exc}", parent=self.root)
            return []

        moved = 0
        skipped = 0
        errors = 0
        completed: List[Tuple[Path, Path]] = []

        for src in sources:
            try:
                if not src.exists():
                    skipped += 1
                    continue
                if mode == "move" and self._paths_equal(src.parent, dest_dir):
                    skipped += 1
                    continue
                if src.is_dir() and self._is_subpath(dest_dir, src):
                    skipped += 1
                    continue
                target = self._organizer_unique_destination_path(dest_dir / src.name)
                if mode == "copy":
                    if src.is_dir():
                        shutil.copytree(str(src), str(target))
                    else:
                        shutil.copy2(str(src), str(target))
                else:
                    shutil.move(str(src), str(target))
                moved += 1
                completed.append((src, target))
            except Exception:
                errors += 1

        if completed:
            if mode == "move":
                self._organizer_push_undo_action({
                    "kind": "move",
                    "label": "move",
                    "pairs": completed,
                })
            elif mode == "copy":
                self._organizer_push_undo_action({
                    "kind": "copy",
                    "label": "copy",
                    "targets": [target for _src, target in completed],
                })

        self._organizer_refresh()
        action = "Copied" if mode == "copy" else "Moved"
        self._set_status(f"{action} {moved} item(s). Skipped: {skipped}. Errors: {errors}.",
                         "done" if errors == 0 else "error")
        return completed

    def _organizer_prompt_name(self, title: str, prompt: str, initial: str = "") -> Optional[str]:
        name = simpledialog.askstring(title, prompt, parent=self.root, initialvalue=initial)
        if name is None:
            return None
        cleaned = name.strip()
        if not cleaned:
            return None
        if any(ch in cleaned for ch in r'\/:*?"<>|'):
            messagebox.showwarning("Invalid Name", r'Cannot contain: \ / : * ? " < > |', parent=self.root)
            return None
        return cleaned

    def _organizer_create_new_file(self) -> None:
        dest = self._organizer_selected_destination()
        if not dest:
            return
        name = self._organizer_prompt_name("New File", "Enter the new file name:", "New File.txt")
        if not name:
            return
        try:
            target = dest / name
            if target.exists():
                messagebox.showinfo("Already Exists", f"'{name}' already exists.", parent=self.root)
                return
            target.write_text("", encoding="utf-8")
            self._organizer_push_undo_action({
                "kind": "create",
                "label": "create",
                "paths": [target],
            })
            self._organizer_refresh()
            self._set_status(f"Created file: {target.name}", "done")
        except Exception as exc:
            messagebox.showerror("Create File", str(exc), parent=self.root)

    def _organizer_create_new_folder(self) -> None:
        dest = self._organizer_selected_destination()
        if not dest:
            return
        name = self._organizer_prompt_name("New Folder", "Enter the new folder name:", "New Folder")
        if not name:
            return
        try:
            target = dest / name
            if target.exists():
                messagebox.showinfo("Already Exists", f"'{name}' already exists.", parent=self.root)
                return
            target.mkdir(parents=True, exist_ok=False)
            self._organizer_push_undo_action({
                "kind": "create",
                "label": "create",
                "paths": [target],
            })
            self._organizer_refresh()
            self._set_status(f"Created folder: {target.name}", "done")
        except Exception as exc:
            messagebox.showerror("Create Folder", str(exc), parent=self.root)

    def _organizer_rename_selected(self) -> None:
        paths = self._organizer_selected_paths()
        if len(paths) != 1:
            messagebox.showinfo("Rename", "Select one file or folder to rename.", parent=self.root)
            return
        source = paths[0]
        new_name = self._organizer_prompt_name("Rename", "Enter the new name:", source.name)
        if not new_name or new_name == source.name:
            return
        target = source.with_name(new_name)
        if target.exists():
            messagebox.showinfo("Already Exists", f"'{new_name}' already exists.", parent=self.root)
            return
        try:
            source.rename(target)
            if self._organizer_current_dir and self._paths_equal(source, self._organizer_current_dir):
                self._organizer_current_dir = target
            self._organizer_push_undo_action({
                "kind": "rename",
                "label": "rename",
                "pairs": [(target, source)],
            })
            self._organizer_refresh()
            self._set_status(f"Renamed to {new_name}", "done")
        except Exception as exc:
            messagebox.showerror("Rename", str(exc), parent=self.root)

    def _organizer_delete_selected(self) -> None:
        paths = self._organizer_selected_paths()
        if not paths:
            return
        label = "\n".join(str(path.name or path) for path in paths[:6])
        if len(paths) > 6:
            label += f"\n... and {len(paths) - 6} more"
        if not messagebox.askyesno(
            "Delete Items",
            f"Delete {len(paths)} selected item(s)?\n\n{label}\n\nItems will be sent to the Recycle Bin when possible.",
            parent=self.root,
        ):
            return

        deleted = 0
        recycled = 0
        errors = 0
        for path in paths:
            try:
                result = self._organizer_delete_path(path, recycle=True)
                if result == "recycled":
                    recycled += 1
                deleted += 1
            except Exception:
                errors += 1

        self._organizer_refresh()
        self._set_status(f"Removed {deleted} item(s). Recycled: {recycled}. Errors: {errors}.",
                         "done" if errors == 0 else "error")

    def _organizer_set_as_working_folder(self) -> None:
        dest = self._organizer_selected_destination() or self._organizer_current_dir
        if dest and dest.exists() and dest.is_dir():
            self._set_working_folder(str(dest))

    def _organizer_open_current_in_explorer(self) -> None:
        current = self._organizer_current_dir
        if current:
            self._open_path(current)

    def _organizer_start_drag(self, event) -> None:
        tree = event.widget
        if not hasattr(tree, 'identify_row'):
            return
        row = tree.identify_row(event.y)
        if not row:
            return
        tree.focus_set()
        if row not in tree.selection():
            tree.selection_set(row)
        self._organizer_drag_paths = []
        self._organizer_dragging = False
        self._organizer_drag_start = (event.x_root, event.y_root)
        # Reset control key state at start of drag to avoid stale state
        self._organizer_drag_control_pressed = False

    def _organizer_drag_motion(self, event) -> None:
        if not self._organizer_drag_start:
            return
        tree = event.widget
        if not hasattr(tree, 'identify_row'):
            return
        dx = abs(event.x_root - self._organizer_drag_start[0])
        dy = abs(event.y_root - self._organizer_drag_start[1])
        if not self._organizer_dragging and (dx < 4 and dy < 4):
            return

        if not self._organizer_dragging:
            self._organizer_dragging = True
            self._organizer_drag_paths = []
            item_map = self._organizer_item_map
            if hasattr(self, "organizer_items_tree_b") and tree == self.organizer_items_tree_b:
                item_map = self._organizer_other_item_map

            for iid in tree.selection():
                if iid in item_map:
                    self._organizer_drag_paths.append(item_map[iid][0])

        if not self._organizer_drag_paths:
            return

        if self._organizer_drag_ghost is None:
            self._organizer_drag_ghost = tk.Toplevel(self.root)
            self._organizer_drag_ghost.overrideredirect(True)
            self._organizer_drag_ghost.attributes("-topmost", True)
            tk.Label(
                self._organizer_drag_ghost,
                text=f"Dragging {len(self._organizer_drag_paths)} item(s)",
                bg=self.warning_color, fg=self.primary_text_color,
                font=("Consolas", 8, "bold"), padx=6, pady=2
            ).pack()

        self._organizer_drag_ghost.geometry(f"+{event.x_root + 12}+{event.y_root + 12}")

    def _organizer_end_drag(self, event) -> None:
        if self._organizer_drag_ghost is not None:
            self._organizer_drag_ghost.destroy()
            self._organizer_drag_ghost = None

        if not self._organizer_dragging:
            self._organizer_drag_paths = []
            self._organizer_drag_start = None
            self._organizer_drag_control_pressed = False
            return

        if self._organizer_drag_paths:
            destination = self._organizer_drop_destination(event)
            if destination:
                # Check actual Control key state from event, not the pressed flag
                # Tk event.state: bit 2 = Control (value 4)
                is_control_pressed = bool(event.state & 0x4)
                mode = "copy" if is_control_pressed else "move"
                self._organizer_begin_transfer(self._organizer_drag_paths, destination, mode)

        self._organizer_drag_paths = []
        self._organizer_drag_start = None
        self._organizer_dragging = False
        self._organizer_drag_control_pressed = False

    def _organizer_drag_control_press(self) -> None:
        self._organizer_drag_control_pressed = True

    def _organizer_drag_control_release(self) -> None:
        self._organizer_drag_control_pressed = False

    def _organizer_drop_destination(self, event) -> Optional[Path]:
        target = self.root.winfo_containing(event.x_root, event.y_root)
        if target and hasattr(self, "organizer_folder_tree") and self._is_descendant(target, self.organizer_folder_tree):
            tree = self.organizer_folder_tree
            row = tree.identify_row(event.y_root - tree.winfo_rooty())
            if row and row in self._organizer_tree_paths:
                return self._organizer_tree_paths[row]
        if target and hasattr(self, "organizer_items_tree") and self._is_descendant(target, self.organizer_items_tree):
            tree = self.organizer_items_tree
            row = tree.identify_row(event.y_root - tree.winfo_rooty())
            if row and row in self._organizer_item_map:
                path, is_dir = self._organizer_item_map[row]
                if is_dir:
                    return path
            return self._organizer_current_dir
        if target and hasattr(self, "organizer_items_tree_b") and self._is_descendant(target, self.organizer_items_tree_b):
            tree = self.organizer_items_tree_b
            row = tree.identify_row(event.y_root - tree.winfo_rooty())
            if row and row in self._organizer_other_item_map:
                path, is_dir = self._organizer_other_item_map[row]
                if is_dir:
                    return path
            return self._organizer_other_current_dir
        return None

    # ── Trade helpers ─────────────────────────────────────────────────────────

    def _get_trade_photo(self, trade_name: str, size: int = 16):
        if not (Image and ImageTk):
            return None
        key = (trade_name.strip().upper(), size)
        cached = self._trade_image_cache.get(key)
        if cached:
            return cached
        image_path = _resolve_trade_image_path(trade_name)
        if not image_path:
            return None
        try:
            image = Image.open(image_path).convert("RGBA")
            resample_attr = getattr(Image, "Resampling", None)
            resample = resample_attr.LANCZOS if resample_attr else Image.LANCZOS
            image = image.resize((size, size), resample)
            photo = ImageTk.PhotoImage(image)
        except Exception:
            return None
        self._trade_image_cache[key] = photo
        return photo

    def _build_trade_tags(self) -> None:
        if not hasattr(self, "trade_display_frame"):
            return
        for w in self.trade_display_frame.winfo_children():
            w.destroy()

        old_keys = set(self._trade_selected.keys())
        new_keys = set(self.custom_trade_map.keys())
        for k in old_keys - new_keys:
            del self._trade_selected[k]

        row = self.trade_display_frame
        for t in self.custom_trade_map.keys():
            colour = self.primary_color
            trade_photo = self._get_trade_photo(t, size=16)
            if t not in self._trade_selected:
                self._trade_selected[t] = tk.BooleanVar(value=True)
            var = self._trade_selected[t]

            tag_frame = tk.Frame(row, bg=colour if var.get() else self.border_color, cursor="hand2")
            tag_frame.pack(side=tk.LEFT, padx=(0, 5), pady=3)
            icon = TRADE_ICON_MAP.get(t, "📁")
            check_lbl = tk.Label(tag_frame,
                                 text=f"  {t}  " if trade_photo else (
                                     f"  {icon} {t}  " if var.get() else f"  ✗ {t}  "
                                 ),
                                 font=("Trebuchet MS", 8, "bold"),
                                 bg=colour if var.get() else self.border_color,
                                 fg=self.primary_text_color if var.get() else self.bg_color,
                                 relief=tk.FLAT,
                                 image=trade_photo if trade_photo else "",
                                 compound=tk.LEFT)
            if trade_photo:
                check_lbl.image = trade_photo
            check_lbl.pack(ipady=4)

            def _toggle(v=var, tf=tag_frame, lbl=check_lbl, c=colour, trade=t, photo=trade_photo):
                v.set(not v.get())
                on = v.get()
                ico = TRADE_ICON_MAP.get(trade, "📁")
                bg_ = c if on else self.border_color
                tf.config(bg=bg_)
                lbl.config(
                    bg=bg_,
                    fg=self.primary_text_color if on else self.bg_color,
                    text=f"  {trade}  " if photo else (
                        f"  {ico} {trade}  " if on else f"  ✗ {trade}  "
                    ),
                )
                self._refresh_sidebar_trades()
                self._update_structure_preview()
                self._update_create_preview()

            tag_frame.bind("<Button-1>", lambda e, fn=_toggle: fn())
            check_lbl.bind("<Button-1>", lambda e, fn=_toggle: fn())

        if not self.auto_trade_var.get():
            self.trade_display_frame.pack_forget()

    def _on_trade_toggle(self) -> None:
        if self.auto_trade_var.get():
            self.trade_display_frame.pack(anchor=tk.W, padx=12, pady=(2, 4), fill=tk.X)
        else:
            self.trade_display_frame.pack_forget()
        self._update_structure_preview()
        self._update_create_preview()

    def _on_name_changed(self, _event=None) -> None:
        name = self.custom_folder_entry.get().strip()
        base = self.selected_path.get()
        if name and base:
            self.preview_label.config(text=f"Will create: {Path(base) / name}")
        else:
            self.preview_label.config(text="")
        self._preview_folder_name = name
        self._update_structure_preview()
        self._update_create_preview()

    def _update_create_preview(self) -> None:
        if not hasattr(self, "_create_preview_lbl"):
            return
        name = self.custom_folder_entry.get().strip() if hasattr(self, "custom_folder_entry") else ""
        base = self.selected_path.get()
        if not name or not base:
            self._create_preview_lbl.config(text="Enter a folder name and select a working folder to continue.")
            return
        trades = [t for t, v in self._trade_selected.items() if v.get()] if self.auto_trade_var.get() else []
        extras = self._extra_folders
        summary = f"Creating: {Path(base) / name}\n"
        if trades:
            summary += f"Trades: {', '.join(trades)}\n"
        else:
            summary += "No trade subfolders (auto-create disabled)\n"
        if extras:
            summary += f"Extra subfolders: {', '.join(extras)}"
        self._create_preview_lbl.config(text=summary)

    def _refresh_working_folder_contents(self) -> None:
        if not hasattr(self, "_folder_contents_listbox"):
            return

        self._folder_contents_listbox.delete(0, tk.END)
        self._folder_contents_items = []

        selected = self.selected_path.get().strip()
        if not selected:
            self._folder_contents_listbox.insert(tk.END, "Select a working folder to view its contents.")
            if hasattr(self, "_folder_contents_summary_lbl"):
                self._folder_contents_summary_lbl.config(text="No folder selected")
            return

        path = Path(selected)
        if not path.exists() or not path.is_dir():
            self._folder_contents_listbox.insert(tk.END, "Selected path is not available.")
            if hasattr(self, "_folder_contents_summary_lbl"):
                self._folder_contents_summary_lbl.config(text="Unavailable")
            return

        try:
            items, truncated = scan_dir(path, folders_only=False, limit=500)
        except Exception:
            items, truncated = [], False

        self._folder_contents_items = items

        folder_count = sum(1 for _, is_dir in items if is_dir)
        file_count = sum(1 for _, is_dir in items if not is_dir)

        if not items:
            self._folder_contents_listbox.insert(tk.END, "  (folder is empty)")
        else:
            for name, is_dir in items:
                prefix = "📁" if is_dir else "📄"
                self._folder_contents_listbox.insert(tk.END, f"  {prefix} {name}")

        summary = f"{folder_count} folders · {file_count} files"
        if truncated:
            summary += " · first 500 shown"
        if hasattr(self, "_folder_contents_summary_lbl"):
            self._folder_contents_summary_lbl.config(text=summary)

    def _open_selected_working_folder_item(self, _event=None) -> None:
        if not hasattr(self, "_folder_contents_listbox"):
            return

        sel = self._folder_contents_listbox.curselection()
        if not sel:
            return

        idx = sel[0]
        if not (0 <= idx < len(self._folder_contents_items)):
            return

        name, is_dir = self._folder_contents_items[idx]
        target = Path(self.selected_path.get()) / name
        if is_dir:
            self._set_working_folder(str(target))
        else:
            self._open_path(target)

    # ── Trade mgmt ────────────────────────────────────────────────────────────

    def _add_trade(self) -> None:
        dlg = AddTradeDialog(self.root, self.bg_color, self.card_bg,
                             self.text_dark, self.primary_color, self.soft_bg,
                             self.primary_text_color)
        self.root.wait_window(dlg)
        if dlg.result_name:
            self.custom_trade_map[dlg.result_name] = dlg.result_aliases
            self._save_trade_config()
            self._build_trade_tags()
            self._refresh_sidebar_trades()
            self._update_structure_preview()
            self._set_status(f"Trade '{dlg.result_name}' added.", "done")

    def _remove_trade(self) -> None:
        if not self.custom_trade_map:
            return
        trades = list(self.custom_trade_map.keys())
        dlg = tk.Toplevel(self.root)
        _apply_window_icon(dlg)
        dlg.title("Remove Trade")
        dlg.geometry("300x240")
        dlg.transient(self.root)
        dlg.grab_set()
        dlg.configure(bg=self.bg_color)
        tk.Label(dlg, text="Select trade to remove:", bg=self.bg_color,
                 fg=self.text_dark, font=("Trebuchet MS", 10, "bold")).pack(pady=(14, 6))
        lb = tk.Listbox(dlg, font=("Trebuchet MS", 10), bg=self.soft_bg, fg=self.text_dark,
                        relief=tk.FLAT, selectbackground=self.primary_color,
                        selectforeground=self.primary_text_color)
        lb.pack(fill=tk.BOTH, expand=True, padx=14)
        for t in trades:
            lb.insert(tk.END, t)

        def _do():
            sel = lb.curselection()
            if not sel:
                return
            name = trades[sel[0]]
            del self.custom_trade_map[name]
            if name in self._trade_selected:
                del self._trade_selected[name]
            self._save_trade_config()
            self._build_trade_tags()
            self._refresh_sidebar_trades()
            self._update_structure_preview()
            self._set_status(f"Trade '{name}' removed.", "info")
            dlg.destroy()

        row = tk.Frame(dlg, bg=self.bg_color)
        row.pack(fill=tk.X, padx=14, pady=10)
        tk.Button(row, text="Remove", command=_do, bg=self.primary_color, fg=self.primary_text_color,
                  font=("Trebuchet MS", 9, "bold"), relief=tk.FLAT, pady=6,
                  cursor="hand2").pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        tk.Button(row, text="Cancel", command=dlg.destroy, bg=self.soft_bg, fg=self.text_dark,
                  font=("Trebuchet MS", 9, "bold"), relief=tk.FLAT, pady=6,
                  cursor="hand2").pack(side=tk.LEFT, fill=tk.X, expand=True)

    def _reset_trades(self) -> None:
        self.custom_trade_map = {k: list(v) for k, v in DEFAULT_TRADES.items()}
        self._trade_selected = {}
        self._save_trade_config()
        self._build_trade_tags()
        self._refresh_sidebar_trades()
        self._update_structure_preview()
        self._set_status("Trade mapping reset to defaults.", "info")

    def _add_quick_trade(self) -> None:
        name   = self._new_trade_name_var.get().strip().upper()
        code   = self._new_trade_code_var.get().strip().upper()
        colour = self._new_trade_colour_var.get()
        if not name:
            messagebox.showwarning("Missing Name", "Please enter a trade name.", parent=self.root)
            return
        if not code:
            code = name[:4]
        aliases = [name]
        if code and code != name:
            aliases.append(code)
        if name in self.custom_trade_map:
            messagebox.showinfo("Already Exists", f"Trade '{name}' already exists.", parent=self.root)
            return
        self.custom_trade_map[name] = aliases
        TRADE_COLOR_MAP[name] = colour
        self._save_trade_config()
        self._build_trade_tags()
        self._refresh_sidebar_trades()
        self._update_structure_preview()
        self._new_trade_name_var.set("")
        self._new_trade_code_var.set("")
        self._set_status(f"Trade '{name}' (code: {code}) added.", "done")
        messagebox.showinfo("Trade Added",
                            f"✅  '{name}' added.\n\nShort code: {code}\n"
                            f"Files containing '{code}' will sort to this trade's folder.",
                            parent=self.root)

    # ── Extra folders ─────────────────────────────────────────────────────────

    def _add_extra_folder(self) -> None:
        name = self._extra_folder_var.get().strip().upper()
        if not name:
            return
        if any(ch in name for ch in r'\/:*?"<>|'):
            messagebox.showwarning("Invalid Name", r'Cannot contain: \ / : * ? " < > |', parent=self.root)
            return
        if name in self._extra_folders:
            messagebox.showinfo("Duplicate", f"'{name}' is already added.", parent=self.root)
            return
        self._extra_folders.append(name)
        self._extra_folder_var.set("")
        self._refresh_extra_tags()
        self._update_structure_preview()
        self._update_create_preview()

    def _refresh_extra_tags(self) -> None:
        if not hasattr(self, "_extra_tags_frame"):
            return
        for w in self._extra_tags_frame.winfo_children():
            w.destroy()
        if not self._extra_folders:
            tk.Label(self._extra_tags_frame, text="No extra folders added yet.",
                     font=("Consolas", 8, "italic"),
                     bg=self.card_bg, fg=self.text_light).pack(side=tk.LEFT)
            return
        for fname in list(self._extra_folders):
            tag = tk.Frame(self._extra_tags_frame, bg=self.primary_color, cursor="hand2")
            tag.pack(side=tk.LEFT, padx=(0, 5), pady=2)
            tk.Label(tag, text=f"  📂 {fname}  ",
                     font=("Trebuchet MS", 8, "bold"),
                     bg=self.primary_color, fg=self.primary_text_color).pack(side=tk.LEFT, ipady=4)
            rm = tk.Label(tag, text=" ✕ ", font=("Trebuchet MS", 8, "bold"),
                          bg=self.border_color, fg=self.bg_color, cursor="hand2")
            rm.pack(side=tk.LEFT, ipady=4)
            rm.bind("<Button-1>", lambda e, n=fname: self._remove_extra_folder(n))

    def _remove_extra_folder(self, name: str) -> None:
        if name in self._extra_folders:
            self._extra_folders.remove(name)
            self._refresh_extra_tags()
            self._update_structure_preview()
            self._update_create_preview()

    # ── Trade config persistence ──────────────────────────────────────────────

    def _load_trade_config(self) -> None:
        default = {k: list(v) for k, v in DEFAULT_TRADES.items()}
        if not self._trade_config_path.exists():
            self.custom_trade_map = default
        else:
            try:
                data = json.loads(self._trade_config_path.read_text(encoding="utf-8"))
                loaded: Dict[str, List[str]] = {}
                if isinstance(data, dict):
                    for k, v in data.items():
                        key  = str(k).strip().upper()
                        vals = [str(x).strip().upper() for x in (v or []) if str(x).strip()]
                        if key:
                            if key not in vals:
                                vals.insert(0, key)
                            loaded[key] = vals
                self.custom_trade_map = loaded or default
            except Exception:
                self.custom_trade_map = default

    def _save_trade_config(self) -> None:
        try:
            self._trade_config_path.write_text(
                json.dumps(self.custom_trade_map, indent=2), encoding="utf-8")
        except Exception as e:
            messagebox.showerror("Save Trade Mapping", f"Could not save:\n{e}")

    # ── Folder actions ────────────────────────────────────────────────────────

    def browse_folder(self) -> None:
        dlg = FolderPickerDialog(self.root, "Select Working Folder",
                                 self.selected_path.get() or None,
                                 dark_mode=self.dark_mode.get(),
                                 colors={
                                     "bg":     self.bg_color,
                                     "panel":  self.card_bg,
                                     "header": self.primary_color,
                                     "text":   self.text_dark,
                                     "muted":  self.text_light,
                                     "hover":  self.soft_bg,
                                     "entry":  self.soft_bg,
                                     "border": self.border_color,
                                 })
        self.root.wait_window(dlg)
        if dlg.result:
            self._set_working_folder(dlg.result)

    def _set_working_folder(self, path: str) -> None:
        p = Path(path)
        if not p.exists() or not p.is_dir():
            return
        self.selected_path.set(str(p))
        self._set_status(f"Working folder: {p}", "info")
        self._update_create_preview()
        self._refresh_working_folder_contents()
        if hasattr(self, "organizer_items_tree") and not self.organizer_root_var.get().strip():
            self._organizer_navigate(p, reset_root=True, announce=False)

    def create_custom_folder(self) -> None:
        base_path = self.selected_path.get()
        if not base_path:
            messagebox.showwarning("Select Folder", "Please choose a working folder first.")
            return
        folder_name = self.custom_folder_entry.get().strip()
        if not folder_name:
            messagebox.showwarning("Name Required", "Please enter a folder name.")
            return
        if any(ch in folder_name for ch in r'\/:*?"<>|'):
            messagebox.showerror("Invalid Name", r'Cannot contain: \ / : * ? " < > |')
            return
        new_path = Path(base_path) / folder_name
        if new_path.exists():
            messagebox.showwarning("Already Exists", f"'{folder_name}' already exists here.")
            return

        use_trades = self.auto_trade_var.get()
        if use_trades and self._trade_selected:
            trades = [t for t, v in self._trade_selected.items() if v.get()]
        elif use_trades:
            trades = list(self.custom_trade_map.keys())
        else:
            trades = []

        extra_folders = list(self._extra_folders)

        try:
            new_path.mkdir(parents=True)
            today = datetime.now().strftime("%y%m%d")

            # Standard structure
            structure: Dict[str, Dict] = {}
            if trades:
                structure["DRAWINGS"]          = {t: [today] for t in trades}
                structure[TAKEOFF_FOLDER_NAME] = {t: [today] for t in trades}
            structure["COST PLAN"] = {"DRAFTS": [], "SUBMITTED": []}

            for head, sub_dict in structure.items():
                head_p = new_path / head
                head_p.mkdir(exist_ok=True)
                for sub, date_items in sub_dict.items():
                    sub_p = head_p / sub
                    sub_p.mkdir(exist_ok=True)
                    for item in date_items:
                        (sub_p / item).mkdir(exist_ok=True)

            for ef in extra_folders:
                (new_path / ef).mkdir(exist_ok=True)

            self.custom_folder_entry.delete(0, tk.END)
            self.preview_label.config(text="")
            self._preview_folder_name = ""
            self._update_structure_preview()
            self._update_create_preview()
            self._refresh_working_folder_contents()
            self._set_status(f"Project folder '{folder_name}' created successfully.", "done")

            trade_list = "\n".join(f"    • {t}" for t in trades) if trades else "    (none)"
            extra_list = "\n".join(f"    • {f}" for f in extra_folders) if extra_folders else "    (none)"
            messagebox.showinfo("Folder Created",
                f"✅  '{folder_name}' created at:\n{new_path}\n\n"
                f"Trades included:\n{trade_list}\n\n"
                f"Extra subfolders:\n{extra_list}")
        except PermissionError:
            messagebox.showerror("Permission Denied", "No permission to create folder here.")
        except Exception as e:
            messagebox.showerror("Error", str(e))


# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    root = tk.Tk()
    app  = FolderGeneratorGUI(root)
    root.mainloop()

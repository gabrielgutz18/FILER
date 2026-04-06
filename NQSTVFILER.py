
import os
import shutil
import re
import string
import json
import ctypes
import time
import logging
import tempfile
import sys
from pathlib import Path
from typing import Optional, Dict, List, Tuple, Callable
from threading import Thread
from datetime import datetime
import tkinter as tk
from tkinter import messagebox, ttk, filedialog

try:
    from PIL import Image, ImageTk
except Exception:
    Image = None
    ImageTk = None

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except Exception:
    DND_FILES = None
    TkinterDnD = None

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


def _resolve_app_icon() -> Optional[Path]:
    bases: List[Path] = []
    if hasattr(sys, "_MEIPASS"):
        bases.append(Path(sys._MEIPASS))
    bases.append(Path(__file__).resolve().parent)
    for base in bases:
        for icon_name in ("FILERY.ico", "FILER.ico"):
            icon_path = base / "ico" / icon_name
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



def format_bytes(value: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    size = float(value)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{int(size)} {unit}" if unit in {"B", "KB"} else f"{size:.1f} {unit}"
        size /= 1024
    return f"{value} B"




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
#  Pie Chart
# ─────────────────────────────────────────────────────────────────────────────

import math

class PieChart(tk.Canvas):
    def __init__(self, parent, data: List[Tuple[str, float, str]],
                 size: int = 160, donut: bool = True,
                 bg: str = "#ffffff", title: str = "",
                 animate: bool = True, **kw):
        super().__init__(parent, width=size, height=size,
                         bg=bg, highlightthickness=0, **kw)
        self._data    = data
        self._size    = size
        self._donut   = donut
        self._bg      = bg
        self._title   = title
        self._animate = animate
        self._anim_id = None
        self._drawn_extent = 0.0
        self._draw()

    def update_data(self, data: List[Tuple[str, float, str]], title: str = "") -> None:
        if self._anim_id:
            self.after_cancel(self._anim_id)
            self._anim_id = None
        self._data  = data
        self._title = title
        self._drawn_extent = 0.0
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        s  = self._size
        cx = cy = s / 2
        r  = s * 0.44
        ri = r * 0.55 if self._donut else 0
        total = sum(v for _, v, _ in self._data) if self._data else 0
        if total == 0:
            self.create_oval(cx - r, cy - r, cx + r, cy + r,
                             outline="#e5e7eb", width=2, fill="#f9fafb")
            self.create_text(cx, cy, text="No data", fill="#9ca3af",
                             font=("Consolas", 9))
            return
        if self._animate:
            self._draw_animated(cx, cy, r, ri, total, target=360.0)
        else:
            self._draw_static(cx, cy, r, ri, total, extent=360.0)

    def _draw_static(self, cx, cy, r, ri, total, extent=360.0) -> None:
        start  = 90.0
        slices = []
        for label, value, colour in self._data:
            if value <= 0:
                continue
            sweep = (value / total) * extent
            slices.append((label, value, colour, start, sweep))
            start -= sweep
        for label, value, colour, s_angle, sweep in slices:
            self.create_arc(cx - r, cy - r, cx + r, cy + r,
                            start=s_angle, extent=sweep,
                            fill=colour, outline=self._bg, width=2)
        if self._donut and ri > 0:
            self.create_oval(cx - ri, cy - ri, cx + ri, cy + ri,
                             fill=self._bg, outline=self._bg)
        if self._title:
            lines = self._title.split("\n")
            y0 = cy - (len(lines) - 1) * 8
            for i, ln in enumerate(lines):
                self.create_text(cx, y0 + i * 16, text=ln,
                                 fill="#1f2937",
                                 font=("Trebuchet MS", 8, "bold") if i == 0 else ("Consolas", 7))

    def _draw_animated(self, cx, cy, r, ri, total, target=360.0,
                       step=12.0, delay=16) -> None:
        self._draw_static(cx, cy, r, ri, total, extent=self._drawn_extent)
        if self._drawn_extent < target:
            self._drawn_extent = min(self._drawn_extent + step, target)
            self._anim_id = self.after(delay,
                lambda: self._draw_animated(cx, cy, r, ri, total, target, step, delay))
        else:
            self._anim_id = None

    @staticmethod
    def make_legend(parent, data: List[Tuple[str, float, str]],
                    bg: str, fg: str) -> tk.Frame:
        total = sum(v for _, v, _ in data) if data else 1
        frame = tk.Frame(parent, bg=bg)
        for label, value, colour in data:
            pct = (value / total * 100) if total else 0
            row = tk.Frame(frame, bg=bg)
            row.pack(fill=tk.X, pady=1)
            tk.Canvas(row, width=12, height=12, bg=bg,
                      highlightthickness=0).pack(side=tk.LEFT, padx=(0, 4))
            row.winfo_children()[0].create_rectangle(0, 0, 12, 12, fill=colour, outline="")
            tk.Label(row, text=f"{label}",
                     bg=bg, fg=fg, font=("Consolas", 8),
                     anchor=tk.W).pack(side=tk.LEFT, fill=tk.X, expand=True)
            tk.Label(row, text=f"{pct:.1f}%",
                     bg=bg, fg=fg, font=("Trebuchet MS", 8, "bold"),
                     anchor=tk.E).pack(side=tk.RIGHT)
        return frame


# ─────────────────────────────────────────────────────────────────────────────
#  Folder Analyser
# ─────────────────────────────────────────────────────────────────────────────

class FolderAnalyzer:
    MAX_DEEP_SCAN_FILES = 3000
    EXT_GROUPS: Dict[str, Tuple[str, str]] = {
        ".pdf":  ("Documents", "#4e73df"),
        ".doc":  ("Documents", "#4e73df"), ".docx": ("Documents", "#4e73df"),
        ".txt":  ("Documents", "#4e73df"), ".xlsx": ("Documents", "#4e73df"),
        ".xls":  ("Documents", "#4e73df"), ".pptx": ("Documents", "#4e73df"),
        ".csv":  ("Documents", "#4e73df"), ".odt":  ("Documents", "#4e73df"),
        ".jpg":  ("Images", "#1cc88a"),   ".jpeg": ("Images", "#1cc88a"),
        ".png":  ("Images", "#1cc88a"),   ".gif":  ("Images", "#1cc88a"),
        ".bmp":  ("Images", "#1cc88a"),   ".svg":  ("Images", "#1cc88a"),
        ".webp": ("Images", "#1cc88a"),   ".tiff": ("Images", "#1cc88a"),
        ".mp4":  ("Video", "#f6c23e"),    ".avi":  ("Video", "#f6c23e"),
        ".mov":  ("Video", "#f6c23e"),    ".mkv":  ("Video", "#f6c23e"),
        ".wmv":  ("Video", "#f6c23e"),    ".flv":  ("Video", "#f6c23e"),
        ".mp3":  ("Audio", "#e74a3b"),    ".wav":  ("Audio", "#e74a3b"),
        ".flac": ("Audio", "#e74a3b"),    ".aac":  ("Audio", "#e74a3b"),
        ".m4a":  ("Audio", "#e74a3b"),    ".ogg":  ("Audio", "#e74a3b"),
        ".zip":  ("Archives", "#858796"), ".rar":  ("Archives", "#858796"),
        ".7z":   ("Archives", "#858796"), ".tar":  ("Archives", "#858796"),
        ".gz":   ("Archives", "#858796"),
        ".py":   ("Code", "#36b9cc"),     ".js":   ("Code", "#36b9cc"),
        ".html": ("Code", "#36b9cc"),     ".css":  ("Code", "#36b9cc"),
        ".ts":   ("Code", "#36b9cc"),     ".java": ("Code", "#36b9cc"),
        ".cpp":  ("Code", "#36b9cc"),     ".go":   ("Code", "#36b9cc"),
        ".dwg":  ("CAD/Plan", "#fd7e14"), ".dxf":  ("CAD/Plan", "#fd7e14"),
        ".rvt":  ("CAD/Plan", "#fd7e14"), ".ifc":  ("CAD/Plan", "#fd7e14"),
        ".psw":  ("CAD/Plan", "#fd7e14"), ".pln":  ("CAD/Plan", "#fd7e14"),
    }

    @classmethod
    def analyse_folder(cls, path: Path) -> Dict:
        group_counts: Dict[str, int] = {}
        group_colour: Dict[str, str] = {}
        total_files = 0
        total_size  = 0
        subfolders: List[Tuple] = []

        try:
            entries = list(path.iterdir())
        except (PermissionError, OSError):
            entries = []

        for entry in entries:
            try:
                if entry.is_file(follow_symlinks=False):
                    total_files += 1
                    try:
                        total_size += entry.stat().st_size
                    except OSError:
                        pass
                    ext = entry.suffix.lower()
                    label, colour = cls.EXT_GROUPS.get(ext, ("Other", "#adb5bd"))
                    group_counts[label] = group_counts.get(label, 0) + 1
                    group_colour[label] = colour
                elif entry.is_dir(follow_symlinks=False):
                    sub = cls._deep_subfolder(entry)
                    subfolders.append(sub)
            except OSError:
                continue

        groups = sorted(
            [(label, group_counts[label], group_colour[label]) for label in group_counts],
            key=lambda x: -x[1]
        )

        if not groups and subfolders:
            merged_gc: Dict[str, int] = {}
            merged_gcol: Dict[str, str] = {}
            for _, _, _, sub_grps in subfolders:
                for lbl, n, col in sub_grps:
                    merged_gc[lbl]   = merged_gc.get(lbl, 0) + n
                    merged_gcol[lbl] = col
            groups = sorted(
                [(l, merged_gc[l], merged_gcol[l]) for l in merged_gc],
                key=lambda x: -x[1]
            )
            total_files = sum(gc for _, gc, _, _ in subfolders)
            total_size  = sum(sz for _, _, sz, _ in subfolders)

        ext_counts: Dict[str, int] = {}
        for entry in entries:
            try:
                if entry.is_file(follow_symlinks=False):
                    e = entry.suffix.lower() or "(none)"
                    ext_counts[e] = ext_counts.get(e, 0) + 1
            except OSError:
                pass
        top_exts = sorted(ext_counts.items(), key=lambda x: -x[1])[:6]

        subfolders.sort(key=lambda x: (x[1] == 0, x[0].lower()))

        return {
            "total_files":     total_files,
            "total_size":      total_size,
            "groups":          groups,
            "subfolders":      subfolders,
            "top_exts":        top_exts,
            "subfolder_count": len(subfolders),
        }

    @classmethod
    def _deep_subfolder(cls, path: Path) -> Tuple:
        count = 0
        size  = 0
        gc: Dict[str, int]   = {}
        gcol: Dict[str, str] = {}
        try:
            # Fast bounded scan: avoid freezing on huge/network folders.
            for root, dirs, files in os.walk(path, topdown=True, onerror=lambda _e: None):
                dirs.sort(key=lambda x: x.lower())
                files.sort(key=lambda x: x.lower())
                for fn in files:
                    fp = Path(root) / fn
                    count += 1
                    try:
                        size += fp.stat().st_size
                    except OSError:
                        pass
                    ext = fp.suffix.lower()
                    label, colour = cls.EXT_GROUPS.get(ext, ("Other", "#adb5bd"))
                    gc[label]   = gc.get(label, 0) + 1
                    gcol[label] = colour
                    if count >= cls.MAX_DEEP_SCAN_FILES:
                        break
                if count >= cls.MAX_DEEP_SCAN_FILES:
                    break
        except (PermissionError, OSError):
            pass
        groups = sorted([(l, gc[l], gcol[l]) for l in gc], key=lambda x: -x[1])
        return (path.name, count, size, groups)


# ─────────────────────────────────────────────────────────────────────────────
#  Core organizer logic
# ─────────────────────────────────────────────────────────────────────────────

class FileOrganizer:
    def __init__(self, target_directory: str, custom_trades: Optional[Dict[str, List[str]]] = None) -> None:
        self.target_directory = Path(target_directory)
        if not self.target_directory.exists():
            raise ValueError(f"Directory does not exist: {target_directory}")
        if not self.target_directory.is_dir():
            raise ValueError(f"Path is not a directory: {target_directory}")

        self.file_categories: Dict[str, List[str]] = {
            "Images":    [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg", ".webp", ".tiff"],
            "Documents": [".pdf", ".doc", ".docx", ".txt", ".xlsx", ".pptx", ".xls", ".csv", ".odt"],
            "Videos":    [".mp4", ".avi", ".mov", ".mkv", ".flv", ".wmv", ".webm"],
            "Audio":     [".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg"],
            "Archives":  [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2"],
            "Code":      [".py", ".js", ".html", ".css", ".java", ".cpp", ".ts", ".go", ".rs"],
            "CAD":       [".dwg", ".dxf", ".dwf", ".dtm", ".rvt", ".ifc"],
            "Planning":  [".psq", ".psx", ".bbx", ".psw", ".pln"],
            "Other":     [],
        }

        default_trades = {
            "ARCH": "ARCH", "ARCHITECTURAL": "ARCH", "A": "ARCH", "AR": "ARCH", "ID": "ARCH",
            "STRUC": "STRUC", "STRUCTURAL": "STRUC",
            "MECH": "MECH", "MECHANICAL": "MECH", "HVAC": "MECH",
            "ELEC": "ELEC", "ELECTRICAL": "ELEC",
            "PLUM": "PLUM", "PLUMBING": "PLUM",
            "FIRE": "FIRE PROT", "FIRE PROT": "FIRE PROT", "FIRE PROTECTION": "FIRE PROT",
        }
        if custom_trades:
            self.trades: Dict[str, str] = {}
            for canonical, aliases in custom_trades.items():
                for alias in aliases:
                    self.trades[alias.upper()] = canonical.upper()
        else:
            self.trades = default_trades

    def organize(self, dry_run: bool = False) -> Dict[str, int]:
        moved = skipped = errors = 0
        for p in list(self.target_directory.glob("*")):
            if not p.is_file():
                continue
            try:
                result = self._move_file(p, dry_run=dry_run)
                if result:
                    moved += 1
                else:
                    skipped += 1
            except Exception as e:
                errors += 1
                logger.error(f"Could not move {p.name}: {e}")
        return {"moved": moved, "skipped": skipped, "errors": errors}

    def organize_folders(self, dry_run: bool = False) -> Dict[str, int]:
        moved = skipped = errors = 0
        for item in list(self.target_directory.glob("*")):
            if not item.is_dir():
                continue
            pat = self._get_pattern_folder(item.name)
            if pat and pat != item.name:
                parent = self.target_directory / pat
                dest = parent / item.name
                try:
                    if dest == item or dest.exists():
                        skipped += 1
                        continue
                    if not dry_run:
                        parent.mkdir(exist_ok=True)
                        shutil.move(str(item), str(dest))
                    moved += 1
                except Exception as e:
                    errors += 1
                    logger.error(f"Could not move {item.name}: {e}")
        return {"moved": moved, "skipped": skipped, "errors": errors}

    def _move_file(self, fp: Path, dry_run: bool = False) -> bool:
        trade_key = self._get_trade_folder(fp.name)
        cat = (
            trade_key
            or self._get_pattern_folder(fp.name)
            or self._get_category(fp.suffix.lower())
        )
        cat_path = self.target_directory / cat

        if trade_key:
            today = datetime.now().strftime("%y%m%d")
            new_name = f"{trade_key}_{today}{fp.suffix}"
        else:
            new_name = fp.name

        dest = cat_path / new_name
        if dest == fp:
            return False

        if dest.exists():
            i = 1
            stem = Path(new_name).stem
            while dest.exists():
                dest = cat_path / f"{stem}_{i}{fp.suffix}"
                i += 1

        if not dry_run:
            cat_path.mkdir(exist_ok=True)
            shutil.move(str(fp), str(dest))
        return True

    def _get_trade_folder(self, fn: str) -> Optional[str]:
        fl = fn.upper()
        for alias, canonical in self.trades.items():
            if re.search(rf"(?<![A-Z]){re.escape(alias)}(?![A-Z])", fl):
                return canonical
        return None

    def _get_pattern_folder(self, fn: str) -> Optional[str]:
        m = re.match(r"^([A-Z]+-\d{2})", fn, re.IGNORECASE)
        return m.group(1).upper() if m else None

    def _get_category(self, ext: str) -> str:
        for cat, exts in self.file_categories.items():
            if ext in exts:
                return cat
        return "0. OTHER FILES"


# ─────────────────────────────────────────────────────────────────────────────
#  Advanced reorganizer
# ─────────────────────────────────────────────────────────────────────────────

class AdvancedProjectReorganizer:
    TAKEOFF_FOLDER_NAME = "TAKE OFF SHEETS, EXCEL + PLANSWIFT - BLUE BEAM"
    TAKEOFF_FOLDER_ALIASES = {
        "TAKEOFF",
        "TAKE OFF",
        "TAKEOFF SHEETS",
        "TAKE OFF SHEETS",
        "EXCEL",
        "PLANSWIFT",
        "BLUEBEAM",
        "BLUE BEAM",
        "TAKE OFF SHEETS, EXCEL + PLANSWIFT - BLUE BEAM",
    }
    OTHER_FOLDER_NAME = "0. OTHER FILES"
    DEFAULT_TRADES: Dict[str, List[str]] = {
        "ARCHITECTURAL": ["ARCHITECTURAL", "ARCH", "AR", "A", "ID"],
        "STRUCTURAL": ["STRUCTURAL", "STRUC", "STR"],
        "MECHANICAL": ["MECHANICAL", "MECH", "HVAC"],
        "ELECTRICAL": ["ELECTRICAL", "ELEC"],
        "PLUMBING": ["PLUMBING", "PLUM"],
        "FIRE PROTECTION": ["FIRE PROTECTION", "FIRE PROT", "FIRE"],
    }
    TAKEOFF_KEYWORDS = ["TAKEOFF", "PLANSWIFT", "BLUEBEAM", "TAKE OFF", "MTO"]
    TAKEOFF_EXTENSIONS = {".xlsx", ".xls", ".xlsm", ".xlsb", ".psw", ".pln"}
    COST_KEYWORDS = ["COST", "BOQ", "BILL OF QUANTITIES", "COST PLAN", "ESTIMATE"]
    SUBMITTED_KEYWORDS = ["SUBMITTED", "SUBMIT"]
    FINAL_KEYWORDS = ["FINISHED", "FINISH", "FINAL", "COMPLETE", "APPROVED"]
    BID_KEYWORDS = ["BID", "TENDER", "PROPOSAL", "QUOTATION", "QUOTE"]
    MAX_FILE_SIZE_MB = 50

    def __init__(self, main_dir: str, trades: Optional[Dict[str, List[str]]] = None) -> None:
        self.main_dir = Path(main_dir)
        if not self.main_dir.exists() or not self.main_dir.is_dir():
            raise ValueError(f"Main directory is invalid: {main_dir}")

        source_trades = trades or self.DEFAULT_TRADES
        self.trades: Dict[str, List[str]] = {}
        self.trade_alias_map: Dict[str, str] = {}
        for canonical, aliases in source_trades.items():
            canonical_name = canonical.strip().upper()
            normalised_aliases: List[str] = []
            for alias in aliases:
                alias_upper = alias.strip().upper()
                if alias_upper and alias_upper not in normalised_aliases:
                    normalised_aliases.append(alias_upper)
            if canonical_name not in normalised_aliases:
                normalised_aliases.insert(0, canonical_name)
            self.trades[canonical_name] = normalised_aliases
            for alias_upper in normalised_aliases:
                self.trade_alias_map[alias_upper] = canonical_name

        self._sorted_aliases = sorted(
            self.trade_alias_map.items(),
            key=lambda item: (-len(item[0]), item[0]),
        )

    def is_date_folder(self, name: str) -> bool:
        upper_name = name.strip().upper()
        if not upper_name:
            return False
        patterns = (
            r"^\d{6}$",
            r"^\d{8}$",
            r"^\d{4}[-_/]\d{1,2}[-_/]\d{1,2}$",
            r"^\d{1,2}[-_/]\d{4}$",
            r"^(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|SEPT|OCT|NOV|DEC)[A-Z]*[\s_-]?\d{2,4}$",
        )
        return any(re.fullmatch(pattern, upper_name) for pattern in patterns)

    def is_trade_folder(self, name: str) -> Optional[str]:
        upper_name = name.strip().upper()
        if not upper_name:
            return None
        if upper_name in self.trade_alias_map:
            return self.trade_alias_map[upper_name]
        return self.detect_trade(upper_name)

    def detect_trade(self, text: str) -> Optional[str]:
        text_upper = text.upper()
        for alias, canonical in self._sorted_aliases:
            if re.search(rf"(?<![A-Z]){re.escape(alias)}(?![A-Z])", text_upper):
                return canonical
        return None

    def detect_trade_from_file(self, file_path: Path) -> Optional[str]:
        candidates = [
            file_path.name,
            file_path.parent.name if file_path.parent != file_path else "",
            file_path.parent.parent.name if file_path.parent.parent != file_path.parent else "",
        ]
        for text in candidates:
            trade = self.detect_trade(text)
            if trade:
                return trade
        return None

    def is_takeoff_trigger(self, name_upper: str, suffix: str) -> bool:
        return suffix in self.TAKEOFF_EXTENSIONS or any(keyword in name_upper for keyword in self.TAKEOFF_KEYWORDS)

    def is_cost_trigger(self, name_upper: str) -> bool:
        return any(keyword in name_upper for keyword in self.COST_KEYWORDS)

    def detect_cost_subcategory(self, text: str) -> str:
        text_upper = text.upper()
        if any(keyword in text_upper for keyword in self.BID_KEYWORDS):
            return "BID"
        if any(keyword in text_upper for keyword in self.FINAL_KEYWORDS):
            return "FINAL"
        if any(keyword in text_upper for keyword in self.SUBMITTED_KEYWORDS):
            return "SUBMITTED"
        return "DRAFTS"

    def quick_detect(self, file_path: Path) -> Tuple[Optional[str], Optional[str]]:
        name_upper = file_path.name.upper()
        suffix = file_path.suffix.lower()
        trade = self.detect_trade_from_file(file_path)

        if suffix == ".zip":
            return "ZIP", "ZIP"
        if self.is_cost_trigger(name_upper):
            return (trade, "COST PLAN") if trade else (None, "OTHER")
        if self.is_takeoff_trigger(name_upper, suffix):
            return (trade, self.TAKEOFF_FOLDER_NAME) if trade else (None, "OTHER")
        if trade:
            return trade, "DRAWINGS"
        return None, "OTHER"

    def _safe_move(self, src: Path, dest: Path) -> bool:
        if src == dest:
            return False

        def _files_identical(left: Path, right: Path) -> bool:
            try:
                if not left.exists() or not right.exists():
                    return False
                if left.stat().st_size != right.stat().st_size:
                    return False
                with left.open("rb") as left_handle, right.open("rb") as right_handle:
                    while True:
                        left_chunk = left_handle.read(1024 * 1024)
                        right_chunk = right_handle.read(1024 * 1024)
                        if left_chunk != right_chunk:
                            return False
                        if not left_chunk:
                            return True
            except Exception:
                return False

        target = dest
        counter = 1
        while target.exists():
            if _files_identical(src, target):
                try:
                    src.unlink(missing_ok=True)
                    return True
                except Exception as exc:
                    logger.error(f"Duplicate cleanup failed {src}: {exc}")
                    return False
            target = dest.with_name(f"{dest.stem}_{counter}{dest.suffix}")
            counter += 1

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(target))
            return True
        except Exception as exc:
            logger.error(f"Move failed {src} -> {target}: {exc}")
            return False

    def merge_alias_folders(self, parent_path: Path) -> None:
        if not parent_path.exists():
            return
        for item in list(parent_path.iterdir()):
            if not item.is_dir():
                continue
            canonical = self.is_trade_folder(item.name)
            if not canonical or item.name.upper() == canonical:
                continue
            canonical_folder = parent_path / canonical
            canonical_folder.mkdir(parents=True, exist_ok=True)
            for file_path in list(item.rglob("*")):
                if file_path.is_file():
                    self._safe_move(file_path, canonical_folder / file_path.relative_to(item))
            if not any(entry.is_file() for entry in item.rglob("*")):
                try:
                    shutil.rmtree(item)
                except Exception:
                    pass

    def merge_takeoff_aliases(self, project_path: Path, canonical_takeoff: Path) -> None:
        canonical_takeoff.mkdir(parents=True, exist_ok=True)
        alias_names = {name.upper() for name in self.TAKEOFF_FOLDER_ALIASES}
        canonical_name = canonical_takeoff.name.upper()
        for item in list(project_path.iterdir()):
            if not item.is_dir():
                continue
            item_name = item.name.upper()
            if item_name not in alias_names or item_name == canonical_name:
                continue
            for file_path in list(item.rglob("*")):
                if file_path.is_file():
                    self._safe_move(file_path, canonical_takeoff / file_path.relative_to(item))
            if not any(entry.is_file() for entry in item.rglob("*")):
                try:
                    shutil.rmtree(item)
                except Exception:
                    pass

    def remove_non_date_subfolders(self, folder_path: Path) -> None:
        if not folder_path.exists():
            return
        if folder_path.name.upper() not in {"DRAWINGS", self.TAKEOFF_FOLDER_NAME.upper()}:
            return
        for trade_folder in list(folder_path.iterdir()):
            if not trade_folder.is_dir() or trade_folder.name.upper() not in self.trades:
                continue
            for subfolder in list(trade_folder.iterdir()):
                if not subfolder.is_dir():
                    continue
                if self.is_date_folder(subfolder.name):
                    continue
                if subfolder.name.upper() in self.trades:
                    continue
                for file_path in list(subfolder.rglob("*")):
                    if file_path.is_file():
                        self._safe_move(file_path, trade_folder / file_path.name)
                if not any(entry.is_file() for entry in subfolder.rglob("*")):
                    try:
                        shutil.rmtree(subfolder)
                    except Exception:
                        pass

    def _build_destination(self, file_path: Path, drawings_path: Path, takeoff_path: Path,
                           costplan_path: Path, zip_path: Path, other_path: Path) -> Path:
        file_name = file_path.name
        trade, category = self.quick_detect(file_path)
        if category == "ZIP":
            return zip_path / file_name
        if category == "OTHER" or not trade:
            return other_path / file_name
        if category == "COST PLAN":
            return costplan_path / self.detect_cost_subcategory(file_name) / file_name

        base_path = drawings_path if category == "DRAWINGS" else takeoff_path
        target = base_path / trade
        parent_name = file_path.parent.name
        if self.is_date_folder(parent_name):
            return target / parent_name / file_name
        parent_trade = self.is_trade_folder(parent_name)
        if parent_trade:
            return target / parent_trade / file_name
        return target / file_name

    def _iter_project_files(self, project_path: Path, protected_folders_upper: set):
        for root, dirs, files in os.walk(project_path):
            root_path = Path(root)
            dirs[:] = [directory for directory in dirs if directory.upper() not in protected_folders_upper]
            if root_path != project_path and any(part.upper() in protected_folders_upper for part in root_path.parts):
                continue
            for file_name in files:
                yield root_path / file_name

    def run(self, dry_run: bool = False) -> Dict[str, int]:
        projects = 0
        moved = 0
        errors = 0

        protected_folders_upper = {
            "DRAWINGS",
            "COST PLAN",
            "ZIP",
            self.OTHER_FOLDER_NAME.upper(),
            self.TAKEOFF_FOLDER_NAME.upper(),
            *{name.upper() for name in self.TAKEOFF_FOLDER_ALIASES},
        }

        def _looks_like_single_project(path: Path) -> bool:
            try:
                child_dirs = [item for item in path.iterdir() if item.is_dir()]
            except Exception:
                return False
            names_upper = {item.name.upper() for item in child_dirs}
            if names_upper & protected_folders_upper:
                return True
            trade_names_upper = set(self.trades.keys()) | set(self.trade_alias_map.keys())
            return bool(names_upper & trade_names_upper)

        if _looks_like_single_project(self.main_dir):
            project_paths = [self.main_dir]
        else:
            project_paths = [path for path in self.main_dir.iterdir() if path.is_dir()]

        for project_path in project_paths:
            projects += 1
            drawings_path = project_path / "DRAWINGS"
            takeoff_path = project_path / self.TAKEOFF_FOLDER_NAME
            costplan_path = project_path / "COST PLAN"
            zip_path = project_path / "ZIP"
            other_path = project_path / self.OTHER_FOLDER_NAME

            if not dry_run:
                for base_path in (drawings_path, takeoff_path):
                    base_path.mkdir(parents=True, exist_ok=True)
                    for trade in self.trades:
                        (base_path / trade).mkdir(parents=True, exist_ok=True)
                costplan_path.mkdir(parents=True, exist_ok=True)
                for name in ("DRAFTS", "SUBMITTED", "FINAL", "BID"):
                    (costplan_path / name).mkdir(parents=True, exist_ok=True)
                zip_path.mkdir(parents=True, exist_ok=True)
                other_path.mkdir(parents=True, exist_ok=True)

                self.merge_takeoff_aliases(project_path, takeoff_path)
                self.merge_alias_folders(drawings_path)
                self.merge_alias_folders(takeoff_path)

            for file_path in self._iter_project_files(project_path, protected_folders_upper):
                try:
                    destination = self._build_destination(
                        file_path, drawings_path, takeoff_path, costplan_path, zip_path, other_path
                    )
                except Exception as exc:
                    errors += 1
                    logger.error(f"Routing failed {file_path}: {exc}")
                    continue

                if dry_run:
                    logger.info(f"[DRY RUN] {file_path} -> {destination}")
                    moved += 1
                    continue

                if self._safe_move(file_path, destination):
                    moved += 1
                else:
                    errors += 1

            if not dry_run:
                self.merge_takeoff_aliases(project_path, takeoff_path)
                self.merge_alias_folders(drawings_path)
                self.merge_alias_folders(takeoff_path)
                self.remove_non_date_subfolders(drawings_path)
                self.remove_non_date_subfolders(takeoff_path)

                allowed_names = {"DRAWINGS", self.TAKEOFF_FOLDER_NAME, "COST PLAN", "ZIP", self.OTHER_FOLDER_NAME}
                for item in project_path.iterdir():
                    if item.is_dir() and item.name not in allowed_names:
                        if not any(file_path.is_file() for file_path in item.rglob("*")):
                            try:
                                shutil.rmtree(item)
                            except Exception:
                                pass

        return {"projects": projects, "moved": moved, "errors": errors}


# ???????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????????
#  Folder / File picker dialogs
# ─────────────────────────────────────────────────────────────────────────────

class FolderPickerDialog(tk.Toplevel):
    def __init__(self, parent, title="Select Folder", initial_path=None,
                 dark_mode: bool = False, colors: Optional[Dict[str, str]] = None):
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
            bg = colors.get("bg", "#0d1b2a")
            panel_bg = colors.get("panel", "#142133")
            blue = colors.get("header", "#1e6fd9")
            dark = colors.get("text", "#e8edf4")
            muted = colors.get("muted", "#7a90a8")
            hover_bg = colors.get("hover", "#1b2d42")
            entry_bg = colors.get("entry", "#0f2338")
            nav_bg = panel_bg
            border = colors.get("border", "#1e3250")
        else:
            bg = "#f4f6fb"
            panel_bg = "#e5e7eb"
            blue = "#1f4f8f"
            dark = "#1f2937"
            muted = "#4b5563"
            hover_bg = "#d1d5db"
            entry_bg = "white"
            nav_bg = "#eef1f6"
            border = "#d4d8df"
        self.configure(bg=bg)

        top = tk.Frame(self, bg=blue)
        top.pack(fill=tk.X)
        tk.Label(top, text="Browse Folder", font=("Trebuchet MS", 13, "bold"),
                 fg="white", bg=blue).pack(side=tk.LEFT, padx=12, pady=10)

        body = tk.Frame(self, bg=bg)
        body.pack(fill=tk.BOTH, expand=True, padx=10, pady=(8, 8))

        side = tk.Frame(body, bg=panel_bg, width=190, relief=tk.FLAT)
        side.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))
        side.pack_propagate(False)
        side_top = tk.Frame(side, bg="#df5d53", height=30)
        side_top.pack(fill=tk.X)
        side_top.pack_propagate(False)
        tk.Label(side_top, text="↪", font=("Trebuchet MS", 11, "bold"),
                 fg="white", bg="#df5d53").pack(side=tk.LEFT, padx=8, pady=4)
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
                  bg=blue, fg="white", font=("Trebuchet MS", 9, "bold"),
                  relief=tk.FLAT, padx=8, pady=4, cursor="hand2").pack(side=tk.LEFT)

        nav = tk.Frame(right, bg=bg)
        nav.pack(fill=tk.X, padx=10, pady=(0, 4))
        tk.Button(nav, text="↑ Up", command=self._go_up,
                  bg=nav_bg, fg=dark, font=("Consolas", 9),
                  relief=tk.FLAT, padx=8, pady=3, cursor="hand2").pack(side=tk.LEFT)
        self.location_label = tk.Label(nav, text="", font=("Consolas", 8),
                                       bg=bg, fg=muted)
        self.location_label.pack(side=tk.LEFT, padx=10)

        list_frame = tk.Frame(right, bg=entry_bg, relief=tk.SOLID, bd=1,
                              highlightthickness=1, highlightbackground=border)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))
        sb = tk.Scrollbar(list_frame)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.listbox = tk.Listbox(list_frame, yscrollcommand=sb.set,
                                  font=("Trebuchet MS", 10), bg=entry_bg, fg=dark,
                                  relief=tk.FLAT, bd=0,
                                  selectbackground=blue, selectforeground="white")
        self.listbox.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        sb.config(command=self.listbox.yview)
        self.listbox.bind("<Double-Button-1>", self._on_double_click)
        self.listbox.bind("<<ListboxSelect>>", self._on_select)

        btn_row = tk.Frame(right, bg=bg)
        btn_row.pack(fill=tk.X, padx=10, pady=(0, 10))
        self.select_btn = tk.Button(btn_row, text="Select This Folder",
                                    command=self._confirm,
                                    bg="#8f6f15", fg="white",
                                    font=("Trebuchet MS", 10, "bold"),
                                    relief=tk.FLAT, pady=8, cursor="hand2")
        self.select_btn.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))
        tk.Button(btn_row, text="Cancel", command=self.destroy,
                  bg="#e74c3c", fg="white", font=("Trebuchet MS", 10, "bold"),
                  relief=tk.FLAT, pady=8, cursor="hand2").pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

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
        try:
            folders, truncated = scan_dir(p, folders_only=True, limit=3000)
            if not folders:
                self.listbox.insert(tk.END, "  (no subfolders)")
            for name, _ in folders:
                self.listbox.insert(tk.END, f"  {name}")
            if truncated:
                self.location_label.config(text=f"{p}  (first 3000 shown)")
        except PermissionError:
            self.listbox.insert(tk.END, "  (access denied)")

    def _refresh_sidebar(self) -> None:
        self.sidebar_list.delete(0, tk.END)
        self.sidebar_paths = []
        home = Path.home()
        preferred = ["Desktop", "Downloads", "Documents", "Music", "Movies", "Dropbox", "Google Drive"]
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

    def _on_double_click(self, _event=None) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        name = self.listbox.get(sel[0]).strip()
        if not name.startswith("("):
            self._navigate(str(self._current / name))

    def _on_select(self, _event=None) -> None:
        pass

    def _confirm(self) -> None:
        sel = self.listbox.curselection()
        if sel:
            name = self.listbox.get(sel[0]).strip()
            if not name.startswith("("):
                candidate = self._current / name
                if candidate.is_dir():
                    self.result = str(candidate)
                    self.destroy()
                    return
        self.result = str(self._current)
        self.destroy()


class FilePickerDialog(tk.Toplevel):
    def __init__(self, parent, initial_path=None):
        super().__init__(parent)
        _apply_window_icon(self)
        self.title("Pick a File")
        self.geometry("520x460")
        self.resizable(True, True)
        self.transient(parent)
        self.grab_set()

        self.result = None
        self.current_path = tk.StringVar()
        self._current: Path = Path("/")
        self._items: List[Tuple[Path, bool]] = []

        bg = "#1f2329"; blue = "#b8921f"; dark = "#e5e7eb"
        self.configure(bg=bg)

        top = tk.Frame(self, bg=blue)
        top.pack(fill=tk.X)
        tk.Label(top, text="Pick a File", font=("Trebuchet MS", 13, "bold"),
                 fg="white", bg=blue).pack(side=tk.LEFT, padx=12, pady=10)

        ctrl = tk.Frame(self, bg=bg)
        ctrl.pack(fill=tk.X, padx=10, pady=(8, 2))
        drives = get_available_drives()
        default_drive = Path.home().anchor or "C:\\"
        if default_drive not in drives and drives:
            default_drive = drives[0]
        self.drive_var = tk.StringVar(value=default_drive)
        tk.Label(ctrl, text="Drive:", font=("Consolas", 9), bg=bg, fg=dark).pack(side=tk.LEFT)
        ttk.Combobox(ctrl, textvariable=self.drive_var, values=drives, width=6,
                     state="readonly", font=("Consolas", 9)).pack(side=tk.LEFT, padx=(4, 12))
        tk.Label(ctrl, text="Path:", font=("Consolas", 9), bg=bg, fg=dark).pack(side=tk.LEFT)
        path_entry = tk.Entry(ctrl, textvariable=self.current_path,
                              font=("Consolas", 9), relief=tk.FLAT, bg="#2b3038", fg=dark)
        path_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 6), ipady=4)
        path_entry.bind("<Return>", lambda e: self._navigate(self.current_path.get()))
        tk.Button(ctrl, text="Go", command=lambda: self._navigate(self.current_path.get()),
                  bg=blue, fg="white", font=("Trebuchet MS", 9, "bold"),
                  relief=tk.FLAT, padx=8, pady=4, cursor="hand2").pack(side=tk.LEFT)

        nav = tk.Frame(self, bg=bg)
        nav.pack(fill=tk.X, padx=10, pady=(0, 4))
        tk.Button(nav, text="↑ Up", command=self._go_up,
                  bg="#343b45", fg=dark, font=("Consolas", 9),
                  relief=tk.FLAT, padx=8, pady=3, cursor="hand2").pack(side=tk.LEFT)
        self.location_label = tk.Label(nav, text="", font=("Consolas", 8), bg=bg, fg="#9ca3af")
        self.location_label.pack(side=tk.LEFT, padx=10)

        list_frame = tk.Frame(self, bg="#2b3038", relief=tk.SOLID, bd=1,
                              highlightthickness=1, highlightbackground="#414a57")
        list_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))
        sb = tk.Scrollbar(list_frame)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.listbox = tk.Listbox(list_frame, yscrollcommand=sb.set,
                                  font=("Trebuchet MS", 10), bg="#2b3038", fg=dark,
                                  relief=tk.FLAT, bd=0,
                                  selectbackground=blue, selectforeground="white")
        self.listbox.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        sb.config(command=self.listbox.yview)
        self.listbox.bind("<Double-Button-1>", self._on_double_click)
        self.listbox.bind("<<ListboxSelect>>", self._on_select_update)

        btn_row = tk.Frame(self, bg=bg)
        btn_row.pack(fill=tk.X, padx=10, pady=(0, 10))
        self.select_btn = tk.Button(btn_row, text="Select File",
                                    command=self._confirm,
                                    bg="#8f6f15", fg="white",
                                    font=("Trebuchet MS", 10, "bold"),
                                    relief=tk.FLAT, pady=8, cursor="hand2",
                                    state=tk.DISABLED)
        self.select_btn.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))
        tk.Button(btn_row, text="Cancel", command=self.destroy,
                  bg="#e74c3c", fg="white", font=("Trebuchet MS", 10, "bold"),
                  relief=tk.FLAT, pady=8, cursor="hand2").pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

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
        self._items = []
        try:
            entries, _ = scan_dir(p, folders_only=False, limit=3000)
            for name, is_dir in entries:
                full = self._current / name
                self.listbox.insert(tk.END, f"  [DIR]  {name}" if is_dir else f"  [FILE] {name}")
                self._items.append((full, is_dir))
        except PermissionError:
            self.listbox.insert(tk.END, "  (access denied)")
        self.select_btn.config(state=tk.DISABLED)

    def _go_up(self) -> None:
        parent = self._current.parent
        if parent != self._current:
            self._navigate(str(parent))

    def _on_double_click(self, _event=None) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        entry, is_dir = self._items[sel[0]]
        if is_dir:
            self._navigate(str(entry))
        else:
            self.result = str(entry)
            self.destroy()

    def _on_select_update(self, _event=None) -> None:
        sel = self.listbox.curselection()
        if sel:
            _, is_dir = self._items[sel[0]]
            self.select_btn.config(state=tk.DISABLED if is_dir else tk.NORMAL)

    def _confirm(self) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        entry, is_dir = self._items[sel[0]]
        if not is_dir:
            self.result = str(entry)
            self.destroy()


# ─────────────────────────────────────────────────────────────────────────────
#  Add-trade dialog
# ─────────────────────────────────────────────────────────────────────────────

class AddTradeDialog(tk.Toplevel):
    def __init__(self, parent, bg: str, card_bg: str, text_dark: str,
                 primary: str, soft_bg: str,
                 existing_name: str = "", existing_aliases: str = ""):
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
                 bg=bg, fg=text_dark, font=("Trebuchet MS", 9, "bold")).pack(anchor=tk.W, padx=16, pady=(14, 2))
        self.name_var = tk.StringVar(value=existing_name)
        tk.Entry(self, textvariable=self.name_var, bg=soft_bg, fg=text_dark,
                 relief=tk.FLAT, font=("Trebuchet MS", 10), insertbackground=text_dark
                 ).pack(fill=tk.X, padx=16, ipady=5)

        tk.Label(self, text="Aliases (comma-separated, include the canonical name):",
                 bg=bg, fg=text_dark, font=("Trebuchet MS", 9, "bold")).pack(anchor=tk.W, padx=16, pady=(10, 2))
        self.alias_var = tk.StringVar(value=existing_aliases)
        tk.Entry(self, textvariable=self.alias_var, bg=soft_bg, fg=text_dark,
                 relief=tk.FLAT, font=("Trebuchet MS", 10), insertbackground=text_dark
                 ).pack(fill=tk.X, padx=16, ipady=5)

        row = tk.Frame(self, bg=bg)
        row.pack(fill=tk.X, padx=16, pady=16)
        tk.Button(row, text="Save", command=self._save,
                  bg=primary, fg="white", font=("Trebuchet MS", 10, "bold"),
                  relief=tk.FLAT, pady=7, cursor="hand2").pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        tk.Button(row, text="Cancel", command=self.destroy,
                  bg="#e74c3c", fg="white", font=("Trebuchet MS", 10, "bold"),
                  relief=tk.FLAT, pady=7, cursor="hand2").pack(side=tk.LEFT, fill=tk.X, expand=True)

    def _save(self) -> None:
        name = self.name_var.get().strip().upper()
        if not name:
            messagebox.showwarning("Missing Name", "Trade name cannot be empty.", parent=self)
            return
        raw = self.alias_var.get()
        aliases = [a.strip().upper() for a in raw.split(",") if a.strip()]
        if name not in aliases:
            aliases.insert(0, name)
        self.result_name    = name
        self.result_aliases = aliases
        self.destroy()


# ─────────────────────────────────────────────────────────────────────────────
#  Folder Detail Dialog
# ─────────────────────────────────────────────────────────────────────────────

class FolderDetailDialog(tk.Toplevel):
    _EXT_ICONS: Dict[str, Tuple[str, str]] = {
        ".pdf":  ("📄", "#e74c3c"), ".doc":  ("📝", "#2980b9"),
        ".docx": ("📝", "#2980b9"), ".xlsx": ("📊", "#1f7a4d"),
        ".xls":  ("📊", "#1f7a4d"), ".pptx": ("📊", "#e67e22"),
        ".txt":  ("📋", "#6b7280"), ".csv":  ("📋", "#059669"),
        ".json": ("📋", "#7c3aed"), ".xml":  ("📋", "#9a3412"),
        ".jpg":  ("🖼", "#ec4899"), ".jpeg": ("🖼", "#ec4899"),
        ".png":  ("🖼", "#ec4899"), ".gif":  ("🖼", "#f59e0b"),
        ".bmp":  ("🖼", "#64748b"), ".svg":  ("🖼", "#0ea5e9"),
        ".mp4":  ("🎬", "#7c3aed"), ".avi":  ("🎬", "#7c3aed"),
        ".mov":  ("🎬", "#7c3aed"), ".mkv":  ("🎬", "#7c3aed"),
        ".mp3":  ("🎵", "#db2777"), ".wav":  ("🎵", "#db2777"),
        ".flac": ("🎵", "#db2777"), ".aac":  ("🎵", "#db2777"),
        ".zip":  ("🗜", "#92400e"), ".rar":  ("🗜", "#92400e"),
        ".7z":   ("🗜", "#92400e"), ".tar":  ("🗜", "#92400e"),
        ".py":   ("💻", "#0369a1"), ".js":   ("💻", "#b45309"),
        ".html": ("💻", "#dc2626"), ".css":  ("💻", "#2563eb"),
        ".ts":   ("💻", "#1d4ed8"), ".java": ("💻", "#b91c1c"),
        ".dwg":  ("📐", "#0f766e"), ".dxf":  ("📐", "#0f766e"),
        ".rvt":  ("📐", "#0f766e"), ".ifc":  ("📐", "#0f766e"),
    }

    def __init__(self, parent: tk.Widget, start_path: Path,
                 bg: str, card_bg: str, soft_bg: str,
                 primary: str, text_dark: str, text_light: str,
                 border: str, success: str):
        super().__init__(parent)
        _apply_window_icon(self)

        self._bg         = bg
        self._card_bg    = card_bg
        self._soft_bg    = soft_bg
        self._primary    = primary
        self._text_dark  = text_dark
        self._text_light = text_light
        self._border     = border
        self._success    = success

        self._history: List[Path] = []
        self._current: Path = start_path

        self.title(f"📁  {start_path.name}")
        self.geometry("920x680")
        self.minsize(700, 500)
        self.resizable(True, True)
        self.configure(bg=bg)
        self.transient(parent)

        self._build_chrome()
        self._navigate(start_path, push_history=False)

    def _build_chrome(self) -> None:
        top = tk.Frame(self, bg=self._primary, height=50)
        top.pack(fill=tk.X)
        top.pack_propagate(False)

        self._back_btn = tk.Button(
            top, text="←", font=("Trebuchet MS", 12, "bold"),
            bg=self._primary, fg="white", relief=tk.FLAT,
            activebackground="#163d72", activeforeground="white",
            cursor="hand2", padx=10, command=self._go_back,
            state=tk.DISABLED)
        self._back_btn.pack(side=tk.LEFT, padx=(8, 0))

        self._breadcrumb_frame = tk.Frame(top, bg=self._primary)
        self._breadcrumb_frame.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)

        tk.Button(top, text="✕  Close", font=("Trebuchet MS", 9, "bold"),
                  bg="#dc2626", fg="white", relief=tk.FLAT, cursor="hand2",
                  padx=10, pady=6, command=self.destroy
                  ).pack(side=tk.RIGHT, padx=8, pady=8)

        tk.Button(top, text="↺  Refresh", font=("Consolas", 9),
                  bg="#1e3f6e", fg="white", relief=tk.FLAT, cursor="hand2",
                  padx=8, pady=6,
                  command=lambda: self._navigate(self._current, push_history=False)
                  ).pack(side=tk.RIGHT, padx=(0, 4), pady=8)

        bot = tk.Frame(self, bg=self._soft_bg, height=44)
        bot.pack(fill=tk.X, side=tk.BOTTOM)
        bot.pack_propagate(False)

        self._path_var = tk.StringVar(value="")
        tk.Label(bot, textvariable=self._path_var,
                 font=("Consolas", 8), bg=self._soft_bg, fg=self._text_light,
                 anchor=tk.W).pack(side=tk.LEFT, padx=12, fill=tk.X, expand=True)

        self._content = tk.Frame(self, bg=self._bg)
        self._content.pack(fill=tk.BOTH, expand=True)

        self._open_btn = tk.Button(
            bot, text="📂  Open in Explorer",
            font=("Trebuchet MS", 9, "bold"),
            bg=self._primary, fg="white", relief=tk.FLAT,
            cursor="hand2", padx=10, pady=6,
            command=self._open_in_explorer)
        self._open_btn.pack(side=tk.RIGHT, padx=(0, 8), pady=6)

    def _navigate(self, path: Path, push_history: bool = True) -> None:
        if not path.exists() or not path.is_dir():
            messagebox.showwarning("Folder not found", f"Cannot open:\n{path}", parent=self)
            return
        if push_history and self._current != path:
            self._history.append(self._current)
        self._current = path
        self._back_btn.config(state=tk.NORMAL if self._history else tk.DISABLED)
        self._path_var.set(str(path))
        self.title(f"📁  {path.name}")
        self._update_breadcrumb(path)

        for w in self._content.winfo_children():
            w.destroy()

        spinner = tk.Label(self._content, text="⏳  Loading…",
                           font=("Trebuchet MS", 12), bg=self._bg,
                           fg=self._text_light)
        spinner.pack(expand=True)

        Thread(target=self._load_path, args=(path,), daemon=True).start()

    def _load_path(self, path: Path) -> None:
        result = FolderAnalyzer.analyse_folder(path)
        self.after(0, lambda: self._render_content(path, result))

    def _go_back(self) -> None:
        if self._history:
            prev = self._history.pop()
            self._navigate(prev, push_history=False)

    def _update_breadcrumb(self, path: Path) -> None:
        for w in self._breadcrumb_frame.winfo_children():
            w.destroy()
        parts = list(path.parts)
        if len(parts) > 4:
            tk.Label(self._breadcrumb_frame, text="… /",
                     font=("Consolas", 9), bg=self._primary,
                     fg="#94b3d4").pack(side=tk.LEFT)
            parts = parts[-4:]

        for i, part in enumerate(parts):
            full_parts = list(path.parts)
            seg_path = Path(*full_parts[:len(full_parts) - len(parts) + i + 1])

            is_last = (i == len(parts) - 1)
            fg   = "white" if is_last else "#94b3d4"
            font = ("Consolas", 9, "bold") if is_last else ("Consolas", 9)
            lbl  = tk.Label(self._breadcrumb_frame, text=part,
                            font=font, bg=self._primary, fg=fg,
                            cursor="hand2" if not is_last else "")
            lbl.pack(side=tk.LEFT)
            if not is_last:
                lbl.bind("<Button-1>",
                         lambda e, p=seg_path: self._navigate(p))
                tk.Label(self._breadcrumb_frame, text=" / ",
                         font=("Consolas", 9), bg=self._primary,
                         fg="#94b3d4").pack(side=tk.LEFT)

    def _render_content(self, path: Path, result: Dict) -> None:
        for w in self._content.winfo_children():
            w.destroy()

        left = tk.Frame(self._content, bg=self._card_bg, width=240)
        left.pack(side=tk.LEFT, fill=tk.Y, padx=(10, 0), pady=10)
        left.pack_propagate(False)

        tk.Label(left, text="Contents Summary",
                 font=("Trebuchet MS", 10, "bold"),
                 bg=self._card_bg, fg=self._text_dark
                 ).pack(pady=(12, 4))

        total_f = result["total_files"]
        groups  = result["groups"]

        if groups:
            pie_data = [(g[0], g[1], g[2]) for g in groups]
            PieChart(left, pie_data, size=180, donut=True,
                     bg=self._card_bg,
                     title=f"{total_f}\nfiles",
                     animate=True).pack(pady=(4, 8))
            leg = tk.Frame(left, bg=self._card_bg)
            leg.pack(fill=tk.X, padx=12)
            tot = total_f or 1
            for label, n, colour in groups:
                pct = n / tot * 100
                r   = tk.Frame(leg, bg=self._card_bg)
                r.pack(fill=tk.X, pady=2)
                sw  = tk.Canvas(r, width=12, height=12, bg=self._card_bg,
                                highlightthickness=0)
                sw.pack(side=tk.LEFT, padx=(0, 5))
                sw.create_rectangle(0, 0, 12, 12, fill=colour, outline="")
                tk.Label(r, text=label, font=("Consolas", 8),
                         bg=self._card_bg, fg=self._text_dark, anchor=tk.W
                         ).pack(side=tk.LEFT, fill=tk.X, expand=True)
                tk.Label(r, text=f"{n}  ({pct:.1f}%)",
                         font=("Trebuchet MS", 8, "bold"),
                         bg=self._card_bg, fg=colour, anchor=tk.E
                         ).pack(side=tk.RIGHT)
        else:
            PieChart(left, [], size=180, donut=True,
                     bg=self._card_bg, animate=False).pack(pady=(4, 8))
            tk.Label(left, text="No files here",
                     font=("Consolas", 9, "italic"),
                     bg=self._card_bg, fg=self._text_light).pack()

        tk.Frame(left, bg=self._border, height=1).pack(fill=tk.X, padx=12, pady=8)
        tk.Label(left, text="Total size",
                 font=("Consolas", 8), bg=self._card_bg,
                 fg=self._text_light).pack(anchor=tk.W, padx=12)
        tk.Label(left, text=format_bytes(result["total_size"]),
                 font=("Trebuchet MS", 11, "bold"), bg=self._card_bg,
                 fg=self._text_dark).pack(anchor=tk.W, padx=12)

        n_subs = len(result["subfolders"])
        tk.Label(left, text=f"{n_subs} subfolder{'s' if n_subs != 1 else ''}",
                 font=("Consolas", 8), bg=self._card_bg,
                 fg=self._text_light).pack(anchor=tk.W, padx=12, pady=(4, 0))

        right = tk.Frame(self._content, bg=self._bg)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=10, pady=10)

        search_row = tk.Frame(right, bg=self._bg)
        search_row.pack(fill=tk.X, pady=(0, 6))
        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._filter_list())
        tk.Label(search_row, text="🔍", font=("Trebuchet MS", 10),
                 bg=self._bg, fg=self._text_light).pack(side=tk.LEFT)
        tk.Entry(search_row, textvariable=self._search_var,
                 font=("Consolas", 9), bg=self._card_bg,
                 fg=self._text_dark, relief=tk.FLAT, insertbackground=self._text_dark
                 ).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5, padx=(4, 0))

        sort_row = tk.Frame(right, bg=self._bg)
        sort_row.pack(fill=tk.X, pady=(0, 4))
        tk.Label(sort_row, text="Sort:", font=("Consolas", 8),
                 bg=self._bg, fg=self._text_light).pack(side=tk.LEFT)
        self._sort_var = tk.StringVar(value="Name")
        for opt in ["Name", "Size", "Modified", "Type"]:
            tk.Radiobutton(sort_row, text=opt, variable=self._sort_var,
                           value=opt, font=("Consolas", 8),
                           bg=self._bg, fg=self._text_dark,
                           selectcolor=self._card_bg,
                           activebackground=self._bg,
                           command=self._filter_list
                           ).pack(side=tk.LEFT, padx=4)

        hdr_row = tk.Frame(right, bg=self._soft_bg)
        hdr_row.pack(fill=tk.X)
        for txt, w, anchor in [
            ("", 30, tk.W), ("Name", 300, tk.W),
            ("Type", 90, tk.W), ("Size", 80, tk.E), ("Modified", 130, tk.W)
        ]:
            tk.Label(hdr_row, text=txt if txt else "", width=w // 8,
                     font=("Trebuchet MS", 8, "bold"),
                     bg=self._soft_bg, fg=self._text_light,
                     anchor=anchor, pady=4).pack(side=tk.LEFT, padx=2)

        list_wrap = tk.Frame(right, bg=self._bg)
        list_wrap.pack(fill=tk.BOTH, expand=True)
        vsb = tk.Scrollbar(list_wrap, orient=tk.VERTICAL)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        self._list_canvas = tk.Canvas(list_wrap, bg=self._bg,
                                      highlightthickness=0,
                                      yscrollcommand=vsb.set)
        self._list_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.config(command=self._list_canvas.yview)
        self._list_inner = tk.Frame(self._list_canvas, bg=self._bg)
        self._list_win   = self._list_canvas.create_window(
            (0, 0), window=self._list_inner, anchor="nw")
        self._list_inner.bind("<Configure>", lambda e: (
            self._list_canvas.configure(
                scrollregion=self._list_canvas.bbox("all")),
            self._list_canvas.itemconfig(
                self._list_win, width=self._list_canvas.winfo_width())))
        self._list_canvas.bind("<Configure>", lambda e: (
            self._list_canvas.itemconfig(self._list_win, width=e.width)))
        self._list_canvas.bind("<MouseWheel>",
            lambda e: self._list_canvas.yview_scroll(
                int(-1 * e.delta / 120), "units"))

        self._all_items: List[Dict] = []

        try:
            real_subdirs = sorted(
                [e for e in path.iterdir() if e.is_dir(follow_symlinks=False)],
                key=lambda e: e.name.lower())
        except (PermissionError, OSError):
            real_subdirs = []

        sub_lookup: Dict[str, Tuple] = {s[0]: s for s in result["subfolders"]}

        for entry in real_subdirs:
            sub_data = sub_lookup.get(entry.name)
            if sub_data:
                _, cnt, sz, grps = sub_data
            else:
                cnt, sz, grps = 0, 0, []
            try:
                sub_sub_count = sum(1 for e in entry.iterdir()
                                    if e.is_dir(follow_symlinks=False))
            except OSError:
                sub_sub_count = 0
            self._all_items.append({
                "is_dir":    True,
                "name":      entry.name,
                "size":      sz,
                "count":     cnt,
                "sub_count": sub_sub_count,
                "groups":    grps,
                "modified":  self._get_mtime(entry),
                "ext":       "",
                "path":      entry,
            })

        try:
            for entry in sorted(path.iterdir(), key=lambda e: e.name.lower()):
                if entry.is_file(follow_symlinks=False):
                    try:
                        st  = entry.stat()
                        mod = datetime.fromtimestamp(st.st_mtime)
                        sz  = st.st_size
                    except OSError:
                        mod = datetime.min
                        sz  = 0
                    self._all_items.append({
                        "is_dir":   False,
                        "name":     entry.name,
                        "size":     sz,
                        "modified": mod,
                        "ext":      entry.suffix.lower(),
                        "path":     entry,
                    })
        except PermissionError:
            pass

        self._filter_list()

    def _get_mtime(self, path: Path) -> datetime:
        try:
            return datetime.fromtimestamp(path.stat().st_mtime)
        except OSError:
            return datetime.min

    def _filter_list(self) -> None:
        query = self._search_var.get().lower().strip() if hasattr(self, "_search_var") else ""
        sort  = self._sort_var.get() if hasattr(self, "_sort_var") else "Name"

        items = [i for i in self._all_items
                 if not query or query in i["name"].lower()]

        dirs  = [i for i in items if i["is_dir"]]
        files = [i for i in items if not i["is_dir"]]
        key   = {"Name":     lambda x: x["name"].lower(),
                 "Size":     lambda x: -x["size"],
                 "Modified": lambda x: x["modified"],
                 "Type":     lambda x: x["ext"].lower()}.get(sort, lambda x: x["name"].lower())
        dirs.sort(key=key)
        files.sort(key=key)
        ordered = dirs + files

        for w in self._list_inner.winfo_children():
            w.destroy()

        if not ordered:
            tk.Label(self._list_inner, text="No items found.",
                     font=("Consolas", 9, "italic"),
                     bg=self._bg, fg=self._text_light
                     ).pack(pady=20)
            return

        for idx, item in enumerate(ordered):
            self._build_list_row(self._list_inner, item, idx)

    def _build_list_row(self, parent: tk.Frame, item: Dict, idx: int) -> None:
        # FIX: capture colours as locals so hover callbacks always use correct values
        row_bg = self._card_bg if idx % 2 == 0 else self._bg
        hover  = self._soft_bg

        row = tk.Frame(parent, bg=row_bg, cursor="hand2")
        row.pack(fill=tk.X, pady=0)

        def _set_bg_safe(widget, colour):
            """Recursively set bg, skipping widgets that don't support it."""
            try:
                widget.config(bg=colour)
            except tk.TclError:
                pass
            for child in widget.winfo_children():
                _set_bg_safe(child, colour)

        def _enter(_e, _row=row, _hover=hover):
            _set_bg_safe(_row, _hover)

        def _leave(_e, _row=row, _bg=row_bg):
            _set_bg_safe(_row, _bg)

        row.bind("<Enter>", _enter)
        row.bind("<Leave>", _leave)

        if item["is_dir"]:
            ico, ico_colour = "📁", self._primary
            ext_label  = "Folder"
            file_count = item.get("count", 0)
            sub_sub    = item.get("sub_count", 0)
            if file_count > 0 and sub_sub > 0:
                size_label = f"{file_count} files, {sub_sub} folders"
            elif file_count > 0:
                size_label = f"{file_count} file{'s' if file_count != 1 else ''}"
            elif sub_sub > 0:
                size_label = f"{sub_sub} subfolder{'s' if sub_sub != 1 else ''}"
            else:
                size_label = "Empty"
        else:
            ext = item["ext"]
            ico, ico_colour = self._EXT_ICONS.get(ext, ("📄", "#6b7280"))
            ext_label  = ext.lstrip(".").upper() if ext else "File"
            size_label = format_bytes(item["size"])

        mod_str = item["modified"].strftime("%Y-%m-%d  %H:%M") \
                  if item["modified"] != datetime.min else "—"

        tk.Label(row, text=ico, font=("Trebuchet MS", 11),
                 bg=row_bg, fg=ico_colour, width=3
                 ).pack(side=tk.LEFT, padx=(6, 0), pady=5)

        short = item["name"] if len(item["name"]) <= 38 else item["name"][:36] + "…"
        nl    = tk.Label(row, text=short, font=("Consolas", 9),
                         bg=row_bg, fg=self._text_dark, anchor=tk.W, width=38)
        nl.pack(side=tk.LEFT, padx=(4, 0))
        if len(item["name"]) > 38:
            Tooltip(nl, item["name"])

        tk.Label(row, text=ext_label, font=("Consolas", 8),
                 bg=row_bg, fg=ico_colour, anchor=tk.W, width=10
                 ).pack(side=tk.LEFT, padx=4)

        tk.Label(row, text=size_label, font=("Consolas", 8),
                 bg=row_bg, fg=self._text_light, anchor=tk.E, width=10
                 ).pack(side=tk.LEFT, padx=4)

        tk.Label(row, text=mod_str, font=("Consolas", 8),
                 bg=row_bg, fg=self._text_light, anchor=tk.W
                 ).pack(side=tk.LEFT, padx=6, fill=tk.X, expand=True)

        def _click(_e, it=item):
            if it["is_dir"]:
                self._navigate(it["path"])
            else:
                self._open_file(it["path"])

        for w in [row] + list(row.winfo_children()):
            try:
                w.bind("<Button-1>",        _click)
                w.bind("<Enter>",           _enter)
                w.bind("<Leave>",           _leave)
                w.bind("<Double-Button-1>", _click)
            except Exception:
                pass

        tk.Frame(parent, bg=self._border, height=1).pack(fill=tk.X)

    def _open_file(self, path: Path) -> None:
        try:
            if os.name == "nt":
                os.startfile(str(path))
            elif hasattr(os, "uname") and os.uname().sysname == "Darwin":
                os.system(f'open "{path}"')
            else:
                os.system(f'xdg-open "{path}"')
        except Exception as e:
            messagebox.showerror("Cannot Open File", str(e), parent=self)

    def _open_in_explorer(self) -> None:
        p = self._current
        try:
            if os.name == "nt":
                os.startfile(str(p))
            elif hasattr(os, "uname") and os.uname().sysname == "Darwin":
                os.system(f'open "{p}"')
            else:
                os.system(f'xdg-open "{p}"')
        except Exception as e:
            messagebox.showerror("Cannot Open", str(e), parent=self)


# ─────────────────────────────────────────────────────────────────────────────
#  Main GUI
# ─────────────────────────────────────────────────────────────────────────────

class FileOrganizerGUI:
    _UNDO_STACK_MAX = 1

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("FILER  ·  v2")
        self.root.geometry("1060x820")
        self.root.minsize(800, 600)
        self.root.resizable(True, True)
        self._set_window_icon()

        self.dark_mode = tk.BooleanVar(value=True)
        self._apply_theme_palette(True)
        self.root.configure(bg=self.bg_color)

        self.selected_path         = tk.StringVar()
        self.organize_type         = tk.StringVar(value="files")
        self.project_root_var      = tk.StringVar(value="No project root selected")
        self.advanced_status_var   = tk.StringVar(value="Advanced reorganizer is idle.")
        self.sidebar_status_var    = tk.StringVar(value="Ready.")
        self.storage_total_var     = tk.StringVar(value="Total: -")
        self.storage_used_var      = tk.StringVar(value="Used: -")
        self.storage_free_var      = tk.StringVar(value="Free: -")
        self.quick_action_var      = tk.StringVar(value="Quick Actions")
        self.dry_run_var           = tk.BooleanVar(value=False)
        self.status_bar_var        = tk.StringVar(value="Hello! Welcome to FILER.")
        self._file_source_path: Optional[str] = None
        self._preview_request_id   = 0
        self._layout_sync_pending  = False
        self.storage_canvas        = None
        self.storage_arc           = None
        self.storage_percent_text  = None
        self._trade_card_images: List[object] = []
        self.trade_alias_vars: Dict[str, tk.StringVar] = {}
        self._undo_records: List[Tuple[Path, Path]] = []
        self._extra_folders: List[str] = []
        self._trade_selected: Dict[str, tk.BooleanVar] = {}
        self._dnd_enabled = False
        self.manager_source_var    = tk.StringVar(value="")
        self.manager_dest_var      = tk.StringVar(value="")
        self.manager_copy_on_drag  = tk.BooleanVar(value=False)
        self._manager_source_items: List[Tuple[str, Path, bool]] = []
        self._manager_dest_items: List[Tuple[str, Path]] = []
        self._manager_drag_paths: List[Path] = []
        self._manager_drag_ghost: Optional[tk.Toplevel] = None
        self._manager_dest_scan_token = 0
        self._manager_tabs: List[Dict[str, object]] = []
        self._manager_tab_by_listbox: Dict[tk.Listbox, Dict[str, object]] = {}
        self._manager_clipboard_paths: List[Path] = []
        self._manager_clipboard_mode: str = "copy"
        self._manager_dest_tree_paths: Dict[str, Path] = {}
        self.dashboard_copy_on_drag = tk.BooleanVar(value=False)
        self._dash_item_map: Dict[str, Tuple[Path, bool]] = {}
        self._dash_drag_paths: List[Path] = []
        self._dash_drag_ghost: Optional[tk.Toplevel] = None
        self._dash_dragging = False
        self._dash_drag_start: Optional[Tuple[int, int]] = None
        self._dash_clipboard_paths: List[Path] = []
        self._dash_clipboard_mode: str = "copy"
        self._dash_contents_scan_token = 0

        if TkinterDnD:
            try:
                TkinterDnD._require(self.root)
                self._dnd_enabled = True
            except Exception:
                self._dnd_enabled = False

        self._trade_config_path = Path(__file__).with_name("trades_config.json")
        ico_dir = Path(__file__).with_name("ico")
        self.trade_icon_map: Dict[str, Path] = {
            "ARCHITECTURAL":   ico_dir / "arch.png",
            "STRUCTURAL":      ico_dir / "struc.png",
            "MECHANICAL":      ico_dir / "mech.png",
            "ELECTRICAL":      ico_dir / "elec.png",
            "PLUMBING":        ico_dir / "Plum.png",
            "FIRE PROTECTION": ico_dir / "fire.png",
        }
        self.trade_color_map: Dict[str, str] = {
            "ARCHITECTURAL":   "#4e73df",
            "STRUCTURAL":      "#6f42c1",
            "MECHANICAL":      "#c0392b",
            "ELECTRICAL":      "#d4ac0d",
            "PLUMBING":        "#1f8fce",
            "FIRE PROTECTION": "#e67e22",
        }
        self.custom_trade_map: Dict[str, List[str]] = {}
        self._load_trade_config()

        self._apply_modern_style()
        self._build_menu()
        self._build_layout()

        # Keyboard shortcut: Ctrl+D toggles dark/light mode
        self.root.bind("<Control-d>", lambda e: self._toggle_dark_mode())

    def _set_window_icon(self) -> None:
        """Use custom icon instead of default Tk/Python window icon."""
        _apply_window_icon(self.root)

    # ── Theme ─────────────────────────────────────────────────────────────────

    def _apply_theme_palette(self, dark: bool) -> None:
        if dark:
            self.bg_color        = "#0d1b2a"
            self.card_bg         = "#142133"
            self.primary_color   = "#1e6fd9"
            self.success_color   = "#0ea87a"
            self.warning_color   = "#f0a500"
            self.text_dark       = "#e8edf4"
            self.text_light      = "#7a90a8"
            self.border_color    = "#1e3250"
            self.soft_bg         = "#0f2338"
            self.sidebar_bg      = "#0a1624"
            self.sidebar_accent  = "#f0a500"
            self.sidebar_muted   = "#4e6a85"
            self.sidebar_active  = "#1b2d42"
            self.accent2         = "#e84545"
            self.header_bg       = "#081320"
            self.tab_active_bg   = "#142133"
            self.tab_inactive_bg = "#0a1624"
            self.tab_active_fg   = "#e8edf4"
            self.tab_inactive_fg = "#4e6a85"
        else:
            self.bg_color        = "#f0f4f9"
            self.card_bg         = "#ffffff"
            self.primary_color   = "#1450a3"
            self.success_color   = "#0a7a58"
            self.warning_color   = "#c47a00"
            self.text_dark       = "#0d1b2a"
            self.text_light      = "#5b7a9a"
            self.border_color    = "#ccd6e3"
            self.soft_bg         = "#e8eef6"
            self.sidebar_bg      = "#0d1b2a"
            self.sidebar_accent  = "#f0a500"
            self.sidebar_muted   = "#7a96b4"
            self.sidebar_active  = "#1b2d42"
            self.accent2         = "#d63333"
            self.header_bg       = "#0d1b2a"
            self.tab_active_bg   = "#ffffff"
            self.tab_inactive_bg = "#e8eef6"
            self.tab_active_fg   = "#0d1b2a"
            self.tab_inactive_fg = "#5b7a9a"

    def _apply_modern_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure("TCombobox",
                        fieldbackground=self.soft_bg, background=self.soft_bg,
                        foreground=self.text_dark, bordercolor=self.border_color,
                        lightcolor=self.border_color, darkcolor=self.border_color,
                        selectbackground=self.primary_color,
                        arrowsize=14, padding=6, relief="flat")
        style.map("TCombobox",
                  fieldbackground=[("readonly", self.soft_bg)],
                  selectbackground=[("readonly", self.primary_color)],
                  selectforeground=[("readonly", "white")])

        style.configure("Treeview",
                        background=self.sidebar_bg,
                        foreground=self.sidebar_muted,
                        fieldbackground=self.sidebar_bg,
                        borderwidth=0, rowheight=26,
                        font=("Consolas", 9))
        style.configure("Treeview.Heading",
                        background=self.sidebar_bg,
                        foreground=self.sidebar_muted,
                        font=("Trebuchet MS", 8, "bold"))
        style.map("Treeview",
                  background=[("selected", self.sidebar_active)],
                  foreground=[("selected", self.sidebar_accent)])

        style.configure("TNotebook",
                        background=self.bg_color,
                        borderwidth=0, tabmargins=[0, 0, 0, 0])
        style.configure("TNotebook.Tab",
                        background=self.tab_inactive_bg,
                        foreground=self.tab_inactive_fg,
                        padding=[18, 9],
                        font=("Trebuchet MS", 9, "bold"),
                        borderwidth=0, relief="flat")
        style.map("TNotebook.Tab",
                  background=[("selected", self.tab_active_bg),
                               ("active",   self.sidebar_active)],
                  foreground=[("selected", self.tab_active_fg),
                               ("active",   self.text_dark)],
                  expand=[("selected", [0, 0, 0, 2])])

        style.configure("Vertical.TScrollbar",
                        background=self.soft_bg,
                        troughcolor=self.bg_color,
                        bordercolor=self.bg_color,
                        arrowcolor=self.text_light,
                        width=8, relief="flat")
        style.map("Vertical.TScrollbar",
                  background=[("active", self.primary_color)])

    def _toggle_dark_mode(self, flip: bool = True) -> None:
        """Apply palette + style first, then rebuild layout, then refresh dashboard.

        flip=True is used by direct triggers (header button / Ctrl+D).
        Menu checkbutton already flips the variable, so it passes flip=False.
        """
        if flip:
            self.dark_mode.set(not self.dark_mode.get())

        self._apply_theme_palette(self.dark_mode.get())
        self._apply_modern_style()
        self._build_menu()
        self._build_layout()
        # FIX: refresh dashboard AFTER layout is fully built so new theme colours are used
        self.root.after(150, self.refresh_dashboard)

    # ── Menu ──────────────────────────────────────────────────────────────────

    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)

        fm = tk.Menu(menubar, tearoff=0)
        fm.add_command(label="Browse Working Folder",    command=self.browse_folder)
        fm.add_command(label="Select Project Root",      command=self.browse_project_root)
        fm.add_separator()
        fm.add_command(label="Exit",                     command=self.root.quit)
        menubar.add_cascade(label="File", menu=fm)

        am = tk.Menu(menubar, tearoff=0)
        am.add_command(label="Organize Files",           command=self.organize_files)
        am.add_command(label="Organize Folders",         command=self.organize_folders)
        am.add_separator()
        am.add_command(label="Undo Last Move",           command=self._undo_last)
        am.add_separator()
        am.add_command(label="Refresh Folder List",      command=self.refresh_folders_list)
        am.add_command(label="Refresh File Dropdown",    command=self.refresh_file_dropdown)
        menubar.add_cascade(label="Actions", menu=am)

        advm = tk.Menu(menubar, tearoff=0)
        advm.add_command(label="Select Project Root",       command=self.browse_project_root)
        advm.add_command(label="Run Advanced Reorganizer",  command=self.run_advanced_reorganizer)
        advm.add_command(label="Dry Run (preview only)",    command=self._dry_run_advanced)
        menubar.add_cascade(label="Advanced", menu=advm)

        vm = tk.Menu(menubar, tearoff=0)
        vm.add_checkbutton(label="Dark Mode (Ctrl+D)", variable=self.dark_mode,
                           command=lambda: self._toggle_dark_mode(flip=False))
        menubar.add_cascade(label="View", menu=vm)

        hm = tk.Menu(menubar, tearoff=0)
        hm.add_command(label="Usage Tips", command=lambda: messagebox.showinfo("Tips",
            "1. Select a working folder first.\n"
            "2. Dry Run previews without moving files.\n"
            "3. Use Add Trade to add custom trades.\n"
            "4. Undo reverses the last file operation.\n"
            "5. Press Ctrl+D to toggle dark/light mode."))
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
        self._header_logo_photo = None
        logo_paths = [
            Path(r"C:\Users\Admin\Documents\VSCODE\PYTHON\ico\FILERY.ico"),
            Path(__file__).resolve().with_name("ico") / "FILERY.ico",
            Path(__file__).resolve().with_name("ico") / "FILER.ico",
        ]
        logo_img_path = next((p for p in logo_paths if p.exists()), None)
        if Image and ImageTk and logo_img_path:
            try:
                logo_img = Image.open(logo_img_path).convert("RGBA").resize((44, 44))
                self._header_logo_photo = ImageTk.PhotoImage(logo_img)
                tk.Label(logo_zone, image=self._header_logo_photo, bg=self.header_bg).pack(
                    anchor=tk.W, pady=(12, 0)
                )
            except Exception:
                tk.Label(logo_zone, text="◈", font=("Trebuchet MS", 12, "bold"),
                         fg=self.primary_color, bg=self.header_bg).pack(anchor=tk.W, pady=(12, 0))
        else:
            tk.Label(logo_zone, text="◈", font=("Trebuchet MS", 12, "bold"),
                     fg=self.primary_color, bg=self.header_bg).pack(anchor=tk.W, pady=(12, 0))

        stripe = tk.Frame(header, bg=self.primary_color, width=4)
        stripe.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12))

        title_zone = tk.Frame(header, bg=self.header_bg)
        title_zone.pack(side=tk.LEFT)
        tk.Label(title_zone, text="FILE & FOLDER ORGANIZER",
                 font=("Trebuchet MS", 8, "bold"), fg=self.primary_color,
                 bg=self.header_bg).pack(anchor=tk.W, pady=(8, 0))
        tk.Label(title_zone, text="FILER",
                 font=("Trebuchet MS", 16, "bold"),
                 fg=self.text_dark if self.dark_mode.get() else "#ffffff",
                 bg=self.header_bg).pack(anchor=tk.W, pady=(0, 0))
        tk.Label(title_zone, text="Hello! Welcome to FILER",
                 font=("Consolas", 8),
                 fg=self.text_light,
                 bg=self.header_bg).pack(anchor=tk.W, pady=(0, 8))

        right_zone = tk.Frame(header, bg=self.header_bg)
        right_zone.pack(side=tk.RIGHT, padx=14)
        mode_icon = "☀" if self.dark_mode.get() else "◑"
        mode_lbl  = "LIGHT" if self.dark_mode.get() else "DARK"
        dm_btn = tk.Button(right_zone,
                           text=f"{mode_icon}  {mode_lbl} MODE",
                           command=self._toggle_dark_mode,
                           bg=self.sidebar_active if self.dark_mode.get() else "#1b2d42",
                           fg=self.sidebar_muted,
                           font=("Trebuchet MS", 8, "bold"),
                           relief=tk.FLAT, cursor="hand2",
                           padx=10, pady=6, bd=0)
        dm_btn.pack(side=tk.RIGHT, pady=12)

        # Add "Open Folder" shortcut button in header
        if self.selected_path.get():
            open_btn = tk.Button(right_zone,
                                 text="📂  Open Folder",
                                 command=self._open_working_folder_in_explorer,
                                 bg=self.sidebar_active,
                                 fg=self.sidebar_muted,
                                 font=("Trebuchet MS", 8, "bold"),
                                 relief=tk.FLAT, cursor="hand2",
                                 padx=10, pady=6, bd=0)
            open_btn.pack(side=tk.RIGHT, pady=12, padx=(0, 8))

        amber_line = tk.Frame(self._main_container, bg=self.warning_color, height=2)
        amber_line.pack(fill=tk.X)

        # ── BODY ──────────────────────────────────────────────────────────
        body = tk.Frame(self._main_container, bg=self.bg_color)
        body.pack(fill=tk.BOTH, expand=True)
        self._build_main_sidebar(body)

        content = tk.Frame(body, bg=self.bg_color)
        content.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.content_frame = content

        self.canvas = None
        self.inner = tk.Frame(content, bg=self.bg_color)
        self.inner.pack(fill=tk.BOTH, expand=True)
        self.root.bind("<MouseWheel>", self._on_global_mousewheel)

        # ── STATUS BAR ────────────────────────────────────────────────────
        status_bar = tk.Frame(self._main_container, bg=self.header_bg, height=28)
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)
        status_bar.pack_propagate(False)

        self._status_dot = tk.Label(status_bar, text="●",
                                     font=("Consolas", 8),
                                     bg=self.header_bg, fg=self.text_light)
        self._status_dot.pack(side=tk.LEFT, padx=(10, 4))
        self._status_bar_label = tk.Label(
            status_bar, textvariable=self.status_bar_var,
            font=("Consolas", 8), bg=self.header_bg, fg=self.text_light,
            anchor=tk.W)
        self._status_bar_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(status_bar, text="v2.1", font=("Consolas", 8),
                 bg=self.header_bg, fg=self.sidebar_muted).pack(side=tk.RIGHT, padx=10)

        self._build_ui()
        self._refresh_main_sidebar()
        # FIX: restore storage meter after layout rebuild
        self._update_storage_meter(self.selected_path.get() or None)

    def _set_status(self, text: str, level: str = "info") -> None:
        colors = {
            "info":    self.text_light,
            "done":    self.success_color,
            "error":   self.accent2,
            "loading": self.warning_color,
        }
        self.status_bar_var.set(text)
        fg = colors.get(level, self.text_light)
        # FIX: always update both label and dot with correct post-toggle colours
        if hasattr(self, "_status_bar_label") and self._status_bar_label.winfo_exists():
            self._status_bar_label.config(fg=fg)
        if hasattr(self, "_status_dot") and self._status_dot.winfo_exists():
            self._status_dot.config(fg=fg)

    def _open_working_folder_in_explorer(self) -> None:
        path = self.selected_path.get()
        if not path:
            return
        try:
            if os.name == "nt":
                os.startfile(path)
            elif hasattr(os, "uname") and os.uname().sysname == "Darwin":
                os.system(f'open "{path}"')
            else:
                os.system(f'xdg-open "{path}"')
        except Exception as e:
            messagebox.showerror("Cannot Open", str(e))

    def _open_path(self, path: Path) -> None:
        try:
            if os.name == "nt":
                os.startfile(str(path))
            elif hasattr(os, "uname") and os.uname().sysname == "Darwin":
                os.system(f'open "{path}"')
            else:
                os.system(f'xdg-open "{path}"')
        except Exception as e:
            messagebox.showerror("Cannot Open", str(e))

    # ── Sidebar ───────────────────────────────────────────────────────────────

    def _build_main_sidebar(self, parent: tk.Widget) -> None:
        sidebar = tk.Frame(parent, bg=self.sidebar_bg, width=220)
        sidebar.pack(side=tk.LEFT, fill=tk.Y)
        sidebar.pack_propagate(False)

        qj_header = tk.Frame(sidebar, bg=self.sidebar_bg)
        qj_header.pack(fill=tk.X, padx=0, pady=(12, 0))
        tk.Frame(qj_header, bg=self.sidebar_accent, width=3).pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(qj_header, text="  QUICK JUMP",
                 font=("Trebuchet MS", 8, "bold"), fg=self.sidebar_accent,
                 bg=self.sidebar_bg).pack(side=tk.LEFT, pady=6)

        desk = Path.home() / "Desktop"
        desk_target = str(desk if desk.exists() else Path.home())

        def _sidebar_btn(text, icon, cmd):
            f = tk.Frame(sidebar, bg=self.sidebar_bg, cursor="hand2")
            f.pack(fill=tk.X)
            def _enter(e, _f=f):
                _f.config(bg=self.sidebar_active)
                for w in _f.winfo_children():
                    try: w.config(bg=self.sidebar_active)
                    except Exception: pass
            def _leave(e, _f=f):
                _f.config(bg=self.sidebar_bg)
                for w in _f.winfo_children():
                    try: w.config(bg=self.sidebar_bg)
                    except Exception: pass
            f.bind("<Enter>", _enter)
            f.bind("<Leave>", _leave)
            f.bind("<Button-1>", lambda e: cmd())
            tk.Label(f, text=icon, font=("Trebuchet MS", 10),
                     bg=self.sidebar_bg, fg=self.sidebar_muted, width=3).pack(side=tk.LEFT, padx=(8, 0), pady=7)
            lbl = tk.Label(f, text=text, font=("Trebuchet MS", 9),
                           bg=self.sidebar_bg, fg=self.sidebar_muted, anchor=tk.W)
            lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 8))
            lbl.bind("<Button-1>", lambda e: cmd())
            lbl.bind("<Enter>", _enter)
            lbl.bind("<Leave>", _leave)
            return f

        _sidebar_btn("Desktop", "▭", lambda: self._set_working_folder(desk_target))
        _sidebar_btn("Browse…", "📂", self.browse_folder)

        fol_header = tk.Frame(sidebar, bg=self.sidebar_bg)
        fol_header.pack(fill=tk.X, pady=(10, 0))
        tk.Frame(fol_header, bg=self.sidebar_accent, width=3).pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(fol_header, text="  FOLDERS",
                 font=("Trebuchet MS", 8, "bold"), fg=self.sidebar_accent,
                 bg=self.sidebar_bg).pack(side=tk.LEFT, pady=6)

        tw = tk.Frame(sidebar, bg=self.sidebar_bg)
        tw.pack(fill=tk.BOTH, expand=True, padx=6, pady=(4, 6))
        sb = tk.Scrollbar(tw, orient=tk.VERTICAL)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.main_sidebar_tree = ttk.Treeview(tw, show="tree", selectmode="browse",
                                               yscrollcommand=sb.set)
        self.main_sidebar_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.config(command=self.main_sidebar_tree.yview)
        self.main_sidebar_tree.bind("<<TreeviewOpen>>",   self._sidebar_open_node)
        self.main_sidebar_tree.bind("<<TreeviewSelect>>", self._sidebar_select_node)

        status_hdr = tk.Frame(sidebar, bg=self.sidebar_bg)
        status_hdr.pack(fill=tk.X)
        tk.Frame(status_hdr, bg=self.sidebar_accent, width=3).pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(status_hdr, text="  STATUS",
                 font=("Trebuchet MS", 8, "bold"), fg=self.sidebar_accent,
                 bg=self.sidebar_bg).pack(side=tk.LEFT, pady=6)

        self._sidebar_status_lbl = tk.Label(
            sidebar, textvariable=self.sidebar_status_var,
            bg=self.sidebar_bg, fg=self.sidebar_muted,
            justify=tk.LEFT, wraplength=195, anchor=tk.W,
            font=("Consolas", 8))
        self._sidebar_status_lbl.pack(fill=tk.X, padx=12, pady=(4, 12))

        tk.Frame(parent, bg=self.border_color, width=1).pack(side=tk.LEFT, fill=tk.Y)

        self.sidebar_node_paths: Dict[str, Path] = {}

    def _set_sidebar_status(self, text: str, level: str = "info") -> None:
        colours = {"info": self.sidebar_muted, "loading": self.primary_color,
                   "done": self.success_color, "error": "#b42318"}
        self.sidebar_status_var.set(text)
        if hasattr(self, "_sidebar_status_lbl") and self._sidebar_status_lbl.winfo_exists():
            self._sidebar_status_lbl.config(fg=colours.get(level, self.sidebar_muted))

    def _refresh_main_sidebar(self) -> None:
        if not hasattr(self, "main_sidebar_tree"):
            return
        for item in self.main_sidebar_tree.get_children():
            self.main_sidebar_tree.delete(item)
        self.sidebar_node_paths = {}
        home = Path.home()
        preferred = ["Downloads", "Documents", "Music", "Desktop"]
        for name in preferred:
            p = home / name
            if p.exists() and p.is_dir():
                node = self.main_sidebar_tree.insert("", tk.END, text=name)
                self.sidebar_node_paths[node] = p
                if self._sidebar_has_subdirs(p):
                    self.main_sidebar_tree.insert(node, tk.END, text="…")

    def _sidebar_has_subdirs(self, path: Path) -> bool:
        try:
            with os.scandir(path) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            return True
                    except OSError:
                        continue
        except Exception:
            pass
        return False

    def _sidebar_open_node(self, _event=None) -> None:
        selected = self.main_sidebar_tree.focus()
        if not selected:
            return
        base_path = self.sidebar_node_paths.get(selected)
        if not base_path:
            return
        children = self.main_sidebar_tree.get_children(selected)
        if len(children) == 1 and self.main_sidebar_tree.item(children[0], "text") in ("…", "..."):
            self.main_sidebar_tree.delete(children[0])
            try:
                subdirs = sorted([p for p in base_path.iterdir() if p.is_dir()],
                                 key=lambda p: p.name.lower())
            except Exception:
                subdirs = []
            for sub in subdirs[:100]:
                child = self.main_sidebar_tree.insert(selected, tk.END, text=sub.name)
                self.sidebar_node_paths[child] = sub
                if self._sidebar_has_subdirs(sub):
                    self.main_sidebar_tree.insert(child, tk.END, text="…")

    def _sidebar_select_node(self, _event=None) -> None:
        selected = self.main_sidebar_tree.focus()
        if not selected:
            return
        path = self.sidebar_node_paths.get(selected)
        if path and path.exists() and path.is_dir():
            self._set_working_folder(str(path))

    def _set_working_folder(self, path: str) -> None:
        p = Path(path)
        if not p.exists() or not p.is_dir():
            return
        old = self.selected_path.get()
        self.selected_path.set(str(p))
        # Keep manager source/destination in sync unless user already chose a different path.
        if hasattr(self, "manager_source_var"):
            if not self.manager_source_var.get() or self._norm_fs_path(self.manager_source_var.get()) == self._norm_fs_path(old):
                self.manager_source_var.set(str(p))
                self._manager_refresh_source_list()
        if hasattr(self, "manager_dest_var"):
            if not self.manager_dest_var.get() or self._norm_fs_path(self.manager_dest_var.get()) == self._norm_fs_path(old):
                self.manager_dest_var.set(str(p))
                self._manager_refresh_dest_list()
        if self.project_root_var.get() == "No project root selected":
            self.project_root_var.set(str(p))
        self.refresh_folders_list()
        self._update_preview()
        self.refresh_file_dropdown()
        self._update_storage_meter(str(p))
        self._set_status(f"Working folder: {p}", "info")
        self.root.after(100, self.refresh_dashboard)

    # ── Scroll ────────────────────────────────────────────────────────────────

    def _is_descendant(self, widget, ancestor) -> bool:
        cur = widget
        while cur is not None:
            if cur == ancestor:
                return True
            pname = cur.winfo_parent()
            if not pname:
                break
            try:
                cur = cur._nametowidget(pname)
            except Exception:
                break
        return False

    def _on_global_mousewheel(self, event) -> None:
        pw = self.root.winfo_containing(event.x_root, event.y_root) or event.widget
        steps = int(-1 * event.delta / 120) or (-1 if event.delta > 0 else 1)
        if isinstance(pw, (tk.Text, tk.Listbox)):
            pw.yview_scroll(steps, "units")
            return "break"
        if isinstance(pw, (tk.Scrollbar, ttk.Scrollbar, ttk.Combobox)):
            return
        if self._is_descendant(pw, self.content_frame) and self.canvas:
            self.canvas.yview_scroll(steps, "units")
            return "break"

    # ── Trade config helpers ──────────────────────────────────────────────────

    def _default_trade_map(self) -> Dict[str, List[str]]:
        return {k: list(v) for k, v in AdvancedProjectReorganizer.DEFAULT_TRADES.items()}

    def _format_trade_map(self, trade_map: Dict[str, List[str]]) -> str:
        return "\n".join(f"{k}: {', '.join(v)}" for k, v in trade_map.items())

    def _parse_trade_map(self, raw: str) -> Dict[str, List[str]]:
        parsed: Dict[str, List[str]] = {}
        for line in raw.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" not in line:
                raise ValueError(f"Invalid line (missing ':'): {line}")
            canonical, aliases_text = line.split(":", 1)
            canonical = canonical.strip().upper()
            aliases = [a.strip().upper() for a in aliases_text.split(",") if a.strip()]
            if not canonical:
                raise ValueError("Trade name cannot be empty.")
            if canonical not in aliases:
                aliases.insert(0, canonical)
            parsed[canonical] = aliases
        if not parsed:
            raise ValueError("No valid trade mapping found.")
        return parsed

    def _load_trade_config(self) -> None:
        default = self._default_trade_map()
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
        self.default_trades = list(self.custom_trade_map.keys())

    def _save_trade_config(self) -> None:
        try:
            self._trade_config_path.write_text(
                json.dumps(self.custom_trade_map, indent=2), encoding="utf-8")
        except Exception as e:
            messagebox.showerror("Save Trade Mapping", f"Could not save:\n{e}")

    def _collect_trade_map_from_cards(self) -> Dict[str, List[str]]:
        if not getattr(self, "trade_alias_vars", None):
            return {}
        parsed: Dict[str, List[str]] = {}
        for canonical, var in self.trade_alias_vars.items():
            aliases = [a.strip().upper() for a in (var.get() or "").split(",") if a.strip()]
            key = canonical.strip().upper()
            if not key:
                continue
            if key not in aliases:
                aliases.insert(0, key)
            parsed[key] = aliases
        return parsed

    def _apply_trade_config(self) -> bool:
        try:
            parsed: Dict[str, List[str]] = {}
            raw_text = self.trade_config_text.get("1.0", tk.END) if hasattr(self, "trade_config_text") else ""
            if raw_text.strip():
                parsed = self._parse_trade_map(raw_text)
            else:
                parsed = self._collect_trade_map_from_cards()
            if not parsed:
                raise ValueError("No valid trade mapping found.")
            self.custom_trade_map = parsed
            self.default_trades   = list(parsed.keys())
            if hasattr(self, "trade_config_text"):
                self.trade_config_text.delete("1.0", tk.END)
                self.trade_config_text.insert("1.0", self._format_trade_map(parsed))
            self._build_trade_tags()
            self._render_trade_cards()
            self._set_status("Trade mapping applied.", "done")
            return True
        except Exception as e:
            messagebox.showerror("Invalid Trade Mapping", str(e))
            return False

    def _apply_and_save_trade_config(self) -> None:
        if self._apply_trade_config():
            self._save_trade_config()
            messagebox.showinfo("Trade Mapping", "Trade mapping saved.")

    def _reset_trade_config(self) -> None:
        self.custom_trade_map = self._default_trade_map()
        self.default_trades   = list(self.custom_trade_map.keys())
        if hasattr(self, "trade_config_text"):
            self.trade_config_text.delete("1.0", tk.END)
            self.trade_config_text.insert("1.0", self._format_trade_map(self.custom_trade_map))
        self._build_trade_tags()
        self._render_trade_cards()
        self._save_trade_config()
        self._set_status("Trade mapping reset to defaults.", "info")

    def _add_trade(self) -> None:
        dlg = AddTradeDialog(self.root, self.bg_color, self.card_bg,
                             self.text_dark, self.primary_color, self.soft_bg)
        self.root.wait_window(dlg)
        if dlg.result_name:
            self.custom_trade_map[dlg.result_name] = dlg.result_aliases
            self.default_trades = list(self.custom_trade_map.keys())
            self._build_trade_tags()
            self._render_trade_cards()
            if hasattr(self, "trade_config_text"):
                self.trade_config_text.delete("1.0", tk.END)
                self.trade_config_text.insert("1.0", self._format_trade_map(self.custom_trade_map))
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
                        relief=tk.FLAT, selectbackground=self.primary_color, selectforeground="white")
        lb.pack(fill=tk.BOTH, expand=True, padx=14)
        for t in trades:
            lb.insert(tk.END, t)
        def _do_remove():
            sel = lb.curselection()
            if not sel:
                return
            name = trades[sel[0]]
            del self.custom_trade_map[name]
            self.default_trades = list(self.custom_trade_map.keys())
            self._build_trade_tags()
            self._render_trade_cards()
            if hasattr(self, "trade_config_text"):
                self.trade_config_text.delete("1.0", tk.END)
                self.trade_config_text.insert("1.0", self._format_trade_map(self.custom_trade_map))
            self._set_status(f"Trade '{name}' removed.", "info")
            dlg.destroy()
        row = tk.Frame(dlg, bg=self.bg_color)
        row.pack(fill=tk.X, padx=14, pady=10)
        tk.Button(row, text="Remove", command=_do_remove, bg="#dc2626", fg="white",
                  font=("Trebuchet MS", 9, "bold"), relief=tk.FLAT, pady=6, cursor="hand2"
                  ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        tk.Button(row, text="Cancel", command=dlg.destroy, bg=self.soft_bg, fg=self.text_dark,
                  font=("Trebuchet MS", 9, "bold"), relief=tk.FLAT, pady=6, cursor="hand2"
                  ).pack(side=tk.LEFT, fill=tk.X, expand=True)

    def _on_alias_card_change(self, _event=None) -> None:
        card_map = self._collect_trade_map_from_cards()
        if card_map:
            self.custom_trade_map = card_map
            self.default_trades   = list(card_map.keys())
            if hasattr(self, "trade_config_text"):
                self.trade_config_text.delete("1.0", tk.END)
                self.trade_config_text.insert("1.0", self._format_trade_map(card_map))
            self._build_trade_tags()

    def _hex_to_rgb(self, hex_color: str) -> Tuple[int, int, int]:
        v = hex_color.lstrip("#")
        return tuple(int(v[i:i+2], 16) for i in (0, 2, 4)) if len(v) == 6 else (120, 120, 120)

    def _resolve_trade_visual_key(self, trade_name: str) -> str:
        t = trade_name.upper()
        for key in self.trade_icon_map:
            if key in t or t in key:
                return key
        return t

    def _render_trade_cards(self) -> None:
        if not hasattr(self, "trade_cards_frame"):
            return
        for w in self.trade_cards_frame.winfo_children():
            w.destroy()
        self._trade_card_images = []
        self.trade_alias_vars   = {}

        trades = list(self.custom_trade_map.items())
        if not trades:
            tk.Label(self.trade_cards_frame, text="No trades configured.",
                     bg=self.card_bg, fg=self.text_light).pack(anchor=tk.W, padx=6, pady=6)
            return

        cols = 2
        for c in range(cols):
            self.trade_cards_frame.grid_columnconfigure(c, weight=1)

        for idx, (trade, aliases) in enumerate(trades):
            r, c = divmod(idx, cols)
            visual_key = self._resolve_trade_visual_key(trade)
            color      = self.trade_color_map.get(visual_key, "#6b7280")
            icon_path  = self.trade_icon_map.get(visual_key)

            card = tk.Frame(self.trade_cards_frame, bg=self.card_bg,
                            relief=tk.SOLID, bd=1,
                            highlightthickness=2, highlightbackground=color)
            card.grid(row=r, column=c, sticky="nsew", padx=6, pady=6)

            img_lbl = tk.Label(card, bg=self.card_bg)
            img_lbl.pack(side=tk.LEFT, padx=8, pady=8)
            if Image and ImageTk and icon_path and icon_path.exists():
                try:
                    base  = Image.open(icon_path).convert("RGBA").resize((56, 56))
                    tint  = Image.new("RGBA", base.size, self._hex_to_rgb(color) + (255,))
                    mixed = Image.blend(base, tint, 0.35)
                    photo = ImageTk.PhotoImage(mixed)
                    img_lbl.configure(image=photo)
                    self._trade_card_images.append(photo)
                except Exception:
                    img_lbl.configure(text=trade[:2], fg=color, font=("Trebuchet MS", 13, "bold"))
            else:
                img_lbl.configure(text=trade[:2], fg=color, font=("Trebuchet MS", 13, "bold"))

            col_f = tk.Frame(card, bg=self.card_bg)
            col_f.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(2, 8), pady=8)
            tk.Label(col_f, text=trade, bg=self.card_bg, fg=color,
                     font=("Trebuchet MS", 10, "bold"), anchor=tk.W).pack(fill=tk.X)
            tk.Label(col_f, text="Aliases:", bg=self.card_bg, fg=self.text_light,
                     font=("Consolas", 8), anchor=tk.W).pack(fill=tk.X, pady=(2, 0))
            alias_var = tk.StringVar(value=", ".join(aliases))
            self.trade_alias_vars[trade.upper()] = alias_var
            ent = tk.Entry(col_f, textvariable=alias_var, bg=self.soft_bg,
                           fg=self.text_dark, relief=tk.FLAT, font=("Consolas", 8))
            ent.pack(fill=tk.X, pady=(2, 0), ipady=3)
            ent.bind("<FocusOut>", self._on_alias_card_change)
            ent.bind("<Return>",   self._on_alias_card_change)

        # FIX: set canvas window width immediately after rendering cards
        if hasattr(self, "trade_cards_canvas") and self.trade_cards_canvas.winfo_exists():
            self.trade_cards_canvas.update_idletasks()
            self.trade_cards_canvas.configure(
                scrollregion=self.trade_cards_canvas.bbox("all"))
            w = self.trade_cards_canvas.winfo_width()
            if w > 1:
                self.trade_cards_canvas.itemconfig(self._trade_cards_window, width=w)

    # ── Main UI ───────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        P = 14
        notebook = ttk.Notebook(self.inner)
        notebook.pack(fill=tk.BOTH, expand=True, padx=0, pady=0)

        tab_dashboard = tk.Frame(notebook, bg=self.bg_color)
        tab_organize  = tk.Frame(notebook, bg=self.bg_color)
        tab_files     = tk.Frame(notebook, bg=self.bg_color)
        tab_manager   = tk.Frame(notebook, bg=self.bg_color)
        tab_advanced  = tk.Frame(notebook, bg=self.bg_color)

        notebook.add(tab_dashboard, text="  DASHBOARD  ")
        notebook.add(tab_organize,  text="  ORGANIZE  ")
        notebook.add(tab_files,     text="  FILES  ")
        notebook.add(tab_manager,   text="  MANAGER  ")
        notebook.add(tab_advanced,  text="  TRADES  ")

        def card(parent, pady=(0, 10)):
            wrapper = tk.Frame(parent, bg=self.bg_color)
            wrapper.pack(fill=tk.X, padx=P, pady=pady)
            stripe = tk.Frame(wrapper, bg=self.primary_color, width=3)
            stripe.pack(side=tk.LEFT, fill=tk.Y)
            inner = tk.Frame(wrapper, bg=self.card_bg,
                             highlightthickness=1,
                             highlightbackground=self.border_color)
            inner.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            return inner

        def section_title(parent, text):
            row = tk.Frame(parent, bg=self.bg_color)
            row.pack(fill=tk.X, padx=P, pady=(14, 4))
            tk.Label(row, text=text.upper(),
                     font=("Trebuchet MS", 9, "bold"),
                     bg=self.bg_color, fg=self.text_light
                     ).pack(side=tk.LEFT)
            tk.Frame(row, bg=self.border_color, height=1
                     ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0), pady=6)

        # ── Dashboard tab ─────────────────────────────────────────────────────
        dash_outer = tk.Frame(tab_dashboard, bg=self.bg_color)
        dash_outer.pack(fill=tk.BOTH, expand=True)
        dash_sb = tk.Scrollbar(dash_outer, orient=tk.VERTICAL)
        dash_sb.pack(side=tk.RIGHT, fill=tk.Y)
        dash_canvas = tk.Canvas(dash_outer, bg=self.bg_color,
                                highlightthickness=0, yscrollcommand=dash_sb.set)
        dash_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        dash_sb.config(command=dash_canvas.yview)
        # FIX: store reference to dash_inner so _apply_dashboard_data can check bg
        self._dash_canvas  = dash_canvas
        dash_inner = tk.Frame(dash_canvas, bg=self.bg_color)
        self._dash_inner   = dash_inner   # <-- keep reference for theme-aware updates
        _dash_win  = dash_canvas.create_window((0, 0), window=dash_inner, anchor="nw")
        dash_inner.bind("<Configure>", lambda e: (
            dash_canvas.configure(scrollregion=dash_canvas.bbox("all")),
            dash_canvas.itemconfig(_dash_win, width=dash_canvas.winfo_width() or 740)
        ))
        dash_canvas.bind("<Configure>", lambda e: (
            dash_canvas.itemconfig(_dash_win, width=e.width),
            dash_canvas.configure(scrollregion=dash_canvas.bbox("all"))
        ))
        dash_canvas.bind("<MouseWheel>",
            lambda e: dash_canvas.yview_scroll(int(-1 * e.delta / 120), "units"))

        def dcard(pady=(0, 10)):
            wrapper = tk.Frame(dash_inner, bg=self.bg_color)
            wrapper.pack(fill=tk.X, padx=P, pady=pady)
            stripe = tk.Frame(wrapper, bg=self.primary_color, width=3)
            stripe.pack(side=tk.LEFT, fill=tk.Y)
            inner = tk.Frame(wrapper, bg=self.card_bg,
                             highlightthickness=1,
                             highlightbackground=self.border_color)
            inner.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            return inner

        def dtitle(text):
            row = tk.Frame(dash_inner, bg=self.bg_color)
            row.pack(fill=tk.X, padx=P, pady=(14, 4))
            tk.Label(row, text=text.upper(),
                     font=("Trebuchet MS", 9, "bold"),
                     bg=self.bg_color, fg=self.text_light
                     ).pack(side=tk.LEFT)
            tk.Frame(row, bg=self.border_color, height=1
                     ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0), pady=6)

        # ── KPI row ───────────────────────────────────────────────────────────
        dtitle("Overview")
        kpi_frame = tk.Frame(dash_inner, bg=self.bg_color)
        kpi_frame.pack(fill=tk.X, padx=P, pady=(0, 8))

        kpi_defs = [
            ("TOTAL FILES",  "dash_kpi_files",   self.primary_color,  "📄"),
            ("FOLDERS",      "dash_kpi_folders",  self.success_color,  "📁"),
            ("TOTAL SIZE",   "dash_kpi_size",    self.warning_color,  "💾"),
            ("FILE TYPES",   "dash_kpi_types",   "#8b5cf6",           "🗂"),
        ]
        for c in range(4):
            kpi_frame.grid_columnconfigure(c, weight=1)

        self._dash_kpi_vars: Dict[str, tk.StringVar] = {}
        for col, (label, key, colour, icon) in enumerate(kpi_defs):
            var = tk.StringVar(value="—")
            self._dash_kpi_vars[key] = var
            kcard = tk.Frame(kpi_frame, bg=self.card_bg,
                             highlightthickness=1,
                             highlightbackground=self.border_color)
            kcard.grid(row=0, column=col, sticky="nsew",
                       padx=(0 if col == 0 else 4, 4 if col < 3 else 0))
            bar = tk.Frame(kcard, bg=colour, height=4)
            bar.pack(fill=tk.X)
            ico_row = tk.Frame(kcard, bg=self.card_bg)
            ico_row.pack(fill=tk.X, padx=10, pady=(10, 2))
            tk.Label(ico_row, text=icon, font=("Trebuchet MS", 16),
                     bg=self.card_bg, fg=colour).pack(side=tk.LEFT)
            tk.Label(kcard, textvariable=var,
                     font=("Trebuchet MS", 18, "bold"), bg=self.card_bg, fg=self.text_dark
                     ).pack(anchor=tk.W, padx=10)
            tk.Label(kcard, text=label, font=("Trebuchet MS", 7, "bold"),
                     bg=self.card_bg, fg=colour).pack(anchor=tk.W, padx=10, pady=(0, 10))

        # ── Disk + Folder pie row ─────────────────────────────────────────────
        dtitle("Disk & Folder Breakdown")
        pie_row_frame = dcard()
        pie_row       = tk.Frame(pie_row_frame, bg=self.card_bg)
        pie_row.pack(fill=tk.BOTH, padx=12, pady=12)

        disk_col = tk.Frame(pie_row, bg=self.card_bg)
        disk_col.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12))
        tk.Label(disk_col, text="DISK USAGE", font=("Trebuchet MS", 7, "bold"),
                 bg=self.card_bg, fg=self.primary_color).pack()
        # FIX: create storage canvas with current card_bg
        self.storage_canvas = tk.Canvas(disk_col, width=130, height=130,
                                        bg=self.card_bg, highlightthickness=0)
        self.storage_canvas.pack()
        self.storage_canvas.create_oval(10, 10, 120, 120, outline=self.border_color, width=12)
        self.storage_arc = self.storage_canvas.create_arc(
            10, 10, 120, 120, start=90, extent=0, style=tk.ARC,
            outline=self.primary_color, width=12)
        self.storage_percent_text = self.storage_canvas.create_text(
            65, 56, text="0%", fill=self.text_dark, font=("Trebuchet MS", 15, "bold"))
        self.storage_canvas.create_text(
            65, 76, text="USED", fill=self.text_light, font=("Trebuchet MS", 7, "bold"))
        disk_info = tk.Frame(disk_col, bg=self.card_bg)
        disk_info.pack(pady=(4, 0))
        for var in [self.storage_total_var, self.storage_used_var, self.storage_free_var]:
            tk.Label(disk_info, textvariable=var, font=("Consolas", 8),
                     bg=self.card_bg, fg=self.text_light).pack(anchor=tk.W)

        tk.Frame(pie_row, bg=self.border_color, width=1).pack(side=tk.LEFT, fill=tk.Y, padx=10)

        type_col = tk.Frame(pie_row, bg=self.card_bg)
        type_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tk.Label(type_col, text="FILE TYPES IN WORKING FOLDER",
                 font=("Trebuchet MS", 7, "bold"), bg=self.card_bg, fg=self.primary_color).pack(anchor=tk.W)
        self._folder_pie_frame = tk.Frame(type_col, bg=self.card_bg)
        self._folder_pie_frame.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        self._folder_pie: Optional[PieChart] = None
        self._folder_legend_frame: Optional[tk.Frame] = None
        self._build_folder_pie_placeholder()

        # ── Working folder path card ──────────────────────────────────────────
        dtitle("Working Folder")
        path_box = dcard()
        path_inner = tk.Frame(path_box, bg=self.card_bg)
        path_inner.pack(fill=tk.X, padx=12, pady=(12, 6))
        tk.Label(path_inner, text="CURRENT PATH:", font=("Trebuchet MS", 7, "bold"),
                 bg=self.card_bg, fg=self.primary_color).pack(anchor=tk.W)
        tk.Label(path_inner, textvariable=self.selected_path, fg=self.text_dark,
                 wraplength=520, font=("Consolas", 9), bg=self.card_bg,
                 justify=tk.LEFT).pack(anchor=tk.W, pady=(2, 0))
        path_btn_row = tk.Frame(path_box, bg=self.card_bg)
        path_btn_row.pack(fill=tk.X, padx=12, pady=(0, 12))
        btn = tk.Button(path_btn_row, text="▶  BROWSE FOLDER", command=self.browse_folder,
                        bg=self.primary_color, fg="white", font=("Trebuchet MS", 9, "bold"),
                        relief=tk.FLAT, cursor="hand2", pady=9, bd=0)
        btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        Tooltip(btn, "Choose the folder you want to work with.")
        tk.Button(path_btn_row, text="↻  REFRESH",
                  command=self.refresh_dashboard,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 9, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=9, bd=0
                  ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        # FIX: also add "Open in Explorer" next to refresh
        tk.Button(path_btn_row, text="📂  OPEN",
                  command=self._open_working_folder_in_explorer,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 9, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=9, bd=0
                  ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 0))

        # ── Subfolder Pie Grid ────────────────────────────────────────────────
        dtitle("Folder Contents — Pie Chart per Folder")
        self._subfolder_grid_box = dcard(pady=(0, 10))
        self._subfolder_grid_box.config(relief=tk.FLAT, bd=0, highlightthickness=0)
        # FIX: set bg to self.bg_color (not hard-coded), store as attr for later refresh
        self._subfolder_grid_inner = tk.Frame(self._subfolder_grid_box, bg=self.bg_color)
        self._subfolder_grid_inner.pack(fill=tk.BOTH, expand=True)
        tk.Label(self._subfolder_grid_inner, text="Select a working folder to see per-folder charts.",
                 font=("Consolas", 9, "italic"), bg=self.bg_color, fg=self.text_light
                 ).pack(padx=14, pady=10)

        # ── Create Project Folder ─────────────────────────────────────────────
        dtitle("Folder Contents")
        contents_box = dcard(pady=(0, 10))
        contents_top = tk.Frame(contents_box, bg=self.card_bg)
        contents_top.pack(fill=tk.X, padx=12, pady=(10, 6))
        tk.Button(contents_top, text="Refresh",
                  command=self._dashboard_refresh_contents_list,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0
                  ).pack(side=tk.LEFT, padx=(0, 6))
        tk.Checkbutton(contents_top, text="Copy on drag", variable=self.dashboard_copy_on_drag,
                       font=("Trebuchet MS", 8, "bold"), bg=self.card_bg, fg=self.text_dark,
                       selectcolor=self.soft_bg, activebackground=self.card_bg
                       ).pack(side=tk.LEFT)
        tk.Button(contents_top, text="Copy Selected",
                  command=lambda: self._dashboard_move_selected(copy_only=True),
                  bg=self.primary_color, fg="white", font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0
                  ).pack(side=tk.RIGHT, padx=(6, 0))
        tk.Button(contents_top, text="Paste",
                  command=self._dashboard_paste,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0
                  ).pack(side=tk.RIGHT, padx=(6, 0))
        tk.Button(contents_top, text="Move Selected",
                  command=lambda: self._dashboard_move_selected(copy_only=False),
                  bg=self.success_color, fg="white", font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0
                  ).pack(side=tk.RIGHT)

        tree_wrap = tk.Frame(contents_box, bg=self.card_bg)
        tree_wrap.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))
        tree_sb = tk.Scrollbar(tree_wrap)
        tree_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.dash_contents_tree = ttk.Treeview(
            tree_wrap, columns=("type", "size", "modified"),
            show="tree headings", yscrollcommand=tree_sb.set, selectmode="extended")
        self.dash_contents_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tree_sb.config(command=self.dash_contents_tree.yview)
        self.dash_contents_tree.heading("#0", text="Name")
        self.dash_contents_tree.heading("type", text="Type")
        self.dash_contents_tree.heading("size", text="Size")
        self.dash_contents_tree.heading("modified", text="Modified")
        self.dash_contents_tree.column("#0", width=260, anchor=tk.W)
        self.dash_contents_tree.column("type", width=90, anchor=tk.W)
        self.dash_contents_tree.column("size", width=90, anchor=tk.E)
        self.dash_contents_tree.column("modified", width=140, anchor=tk.W)
        self.dash_contents_tree.bind("<Double-Button-1>", self._dashboard_open_selected)
        self.dash_contents_tree.bind("<ButtonPress-1>", self._dashboard_start_drag)
        self.dash_contents_tree.bind("<B1-Motion>", self._dashboard_drag_motion)
        self.dash_contents_tree.bind("<ButtonRelease-1>", self._dashboard_end_drag)
        self.dash_contents_tree.bind("<Control-c>", lambda e: self._dashboard_copy_selected(False))
        self.dash_contents_tree.bind("<Control-x>", lambda e: self._dashboard_copy_selected(True))
        self.dash_contents_tree.bind("<Control-v>", lambda e: self._dashboard_paste())

        dtitle("Create Project Folder")
        cb = dcard()

        cf_hdr = tk.Frame(cb, bg=self.soft_bg)
        cf_hdr.pack(fill=tk.X)
        tk.Label(cf_hdr, text="NEW PROJECT STRUCTURE",
                 font=("Trebuchet MS", 7, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(anchor=tk.W, padx=12, pady=6)

        tk.Label(cb, text="PROJECT / FOLDER NAME:", font=("Trebuchet MS", 7, "bold"),
                 bg=self.card_bg, fg=self.text_light).pack(anchor=tk.W, padx=12, pady=(10, 2))
        self.custom_folder_entry = tk.Entry(cb, font=("Consolas", 11), relief=tk.FLAT,
                                            bg=self.soft_bg, fg=self.text_dark,
                                            insertbackground=self.text_dark,
                                            highlightthickness=1,
                                            highlightcolor=self.primary_color,
                                            highlightbackground=self.border_color)
        self.custom_folder_entry.pack(fill=tk.X, padx=12, pady=(0, 4), ipady=8)
        self.custom_folder_entry.bind("<Return>",     lambda e: self.create_custom_folder())
        self.custom_folder_entry.bind("<KeyRelease>", self._update_preview)
        self.preview_label = tk.Label(cb, text="", font=("Consolas", 8),
                                      bg=self.card_bg, fg=self.success_color)
        self.preview_label.pack(anchor=tk.W, padx=12, pady=(0, 4))

        self.auto_trade_var = tk.BooleanVar(value=True)
        tf = tk.Frame(cb, bg=self.card_bg)
        tf.pack(anchor=tk.W, padx=12, pady=(0, 4))
        tk.Checkbutton(tf, text="  Auto-create standard trade subfolders",
                       variable=self.auto_trade_var, font=("Trebuchet MS", 9, "bold"),
                       bg=self.card_bg, fg=self.text_dark,
                       selectcolor=self.soft_bg,
                       activebackground=self.card_bg, command=self._toggle_trade_display
                       ).pack(side=tk.LEFT)

        self.trade_display_frame = tk.Frame(cb, bg=self.card_bg)
        self.trade_display_frame.pack(anchor=tk.W, padx=12, pady=(2, 4), fill=tk.X)
        if not getattr(self, "default_trades", None):
            self.default_trades = list(self.custom_trade_map.keys())
        self._trade_selected: Dict[str, tk.BooleanVar] = {}
        self._build_trade_tags()

        add_trade_sep = tk.Frame(cb, bg=self.border_color, height=1)
        add_trade_sep.pack(fill=tk.X, padx=10, pady=(4, 6))

        add_trade_hdr = tk.Frame(cb, bg=self.card_bg)
        add_trade_hdr.pack(fill=tk.X, padx=10, pady=(0, 4))
        tk.Label(add_trade_hdr, text="➕  Add New Trade to Organizer",
                 font=("Trebuchet MS", 9, "bold"), bg=self.card_bg,
                 fg=self.primary_color).pack(side=tk.LEFT)

        add_trade_row = tk.Frame(cb, bg=self.card_bg)
        add_trade_row.pack(fill=tk.X, padx=10, pady=(0, 4))

        tk.Label(add_trade_row, text="Trade name:", font=("Consolas", 8),
                 bg=self.card_bg, fg=self.text_light).pack(side=tk.LEFT)
        self._new_trade_name_var = tk.StringVar()
        nte = tk.Entry(add_trade_row, textvariable=self._new_trade_name_var,
                       font=("Consolas", 9), relief=tk.FLAT,
                       bg=self.soft_bg, fg=self.text_dark,
                       insertbackground=self.text_dark, width=16)
        nte.pack(side=tk.LEFT, padx=(4, 8), ipady=4)
        Tooltip(nte, "Full trade name e.g. SKETCHUP")

        tk.Label(add_trade_row, text="Short code:", font=("Consolas", 8),
                 bg=self.card_bg, fg=self.text_light).pack(side=tk.LEFT)
        self._new_trade_code_var = tk.StringVar()
        tce = tk.Entry(add_trade_row, textvariable=self._new_trade_code_var,
                       font=("Consolas", 9), relief=tk.FLAT,
                       bg=self.soft_bg, fg=self.text_dark,
                       insertbackground=self.text_dark, width=8)
        tce.pack(side=tk.LEFT, padx=(4, 8), ipady=4)
        Tooltip(tce, "Short alias e.g. SKE")

        self._new_trade_colour_var = tk.StringVar(value="#6366f1")
        colour_swatches = [
            "#6366f1", "#0ea5e9", "#10b981", "#f59e0b",
            "#ef4444", "#8b5cf6", "#ec4899", "#14b8a6",
        ]
        swatch_row = tk.Frame(add_trade_row, bg=self.card_bg)
        swatch_row.pack(side=tk.LEFT, padx=(0, 8))
        for hex_col in colour_swatches:
            sw = tk.Canvas(swatch_row, width=16, height=16, bg=self.card_bg,
                           highlightthickness=0, cursor="hand2")
            sw.pack(side=tk.LEFT, padx=1)
            sw.create_rectangle(0, 0, 16, 16, fill=hex_col, outline="")
            sw.bind("<Button-1>", lambda e, c=hex_col, s=sw: (
                self._new_trade_colour_var.set(c),
                [x.config(highlightthickness=0) for x in swatch_row.winfo_children()],
                s.config(highlightthickness=2, highlightbackground="black")
            ))

        tk.Button(add_trade_row, text="Add Trade",
                  command=self._add_quick_trade,
                  bg=self.primary_color, fg="white",
                  font=("Trebuchet MS", 9, "bold"), relief=tk.FLAT,
                  cursor="hand2", padx=8, pady=4
                  ).pack(side=tk.LEFT)

        extra_sep = tk.Frame(cb, bg=self.border_color, height=1)
        extra_sep.pack(fill=tk.X, padx=10, pady=(6, 6))

        extra_hdr = tk.Frame(cb, bg=self.card_bg)
        extra_hdr.pack(fill=tk.X, padx=10, pady=(0, 4))
        tk.Label(extra_hdr, text="📂  Extra Subfolders (non-trade)",
                 font=("Trebuchet MS", 9, "bold"), bg=self.card_bg,
                 fg=self.text_dark).pack(side=tk.LEFT)

        self._extra_folders = getattr(self, "_extra_folders", [])  # preserve across rebuilds
        self._extra_tags_frame = tk.Frame(cb, bg=self.card_bg)
        self._extra_tags_frame.pack(fill=tk.X, padx=10, pady=(0, 4))
        self._refresh_extra_tags()

        extra_input_row = tk.Frame(cb, bg=self.card_bg)
        extra_input_row.pack(fill=tk.X, padx=10, pady=(0, 8))
        tk.Label(extra_input_row, text="Folder name:", font=("Consolas", 8),
                 bg=self.card_bg, fg=self.text_light).pack(side=tk.LEFT)
        self._extra_folder_var = tk.StringVar()
        ef_entry = tk.Entry(extra_input_row, textvariable=self._extra_folder_var,
                            font=("Consolas", 9), relief=tk.FLAT,
                            bg=self.soft_bg, fg=self.text_dark,
                            insertbackground=self.text_dark, width=20)
        ef_entry.pack(side=tk.LEFT, padx=(4, 6), ipady=4)
        ef_entry.bind("<Return>", lambda e: self._add_extra_folder())
        tk.Button(extra_input_row, text="+ Add Folder",
                  command=self._add_extra_folder,
                  bg=self.success_color, fg="white",
                  font=("Trebuchet MS", 9, "bold"), relief=tk.FLAT,
                  cursor="hand2", padx=8, pady=4
                  ).pack(side=tk.LEFT)

        btn_cf = tk.Button(cb, text="▶  CREATE PROJECT FOLDER",
                           command=self.create_custom_folder,
                           bg=self.primary_color, fg="white",
                           font=("Trebuchet MS", 10, "bold"),
                           relief=tk.FLAT, cursor="hand2", pady=11, bd=0)
        btn_cf.pack(fill=tk.X, padx=12, pady=(6, 12))

        # ── Organize tab ──────────────────────────────────────────────────────
        section_title(tab_organize, "Organize Options")
        type_box = card(tab_organize)
        tk.Label(type_box, text="SELECT MODE:", font=("Trebuchet MS", 7, "bold"),
                 bg=self.card_bg, fg=self.primary_color).pack(anchor=tk.W, padx=12, pady=(10, 2))
        for txt, val in [
            ("  Sort files by trade / type / pattern", "files"),
            ("  Group folders by code pattern  (e.g. QSP-20)", "folders"),
        ]:
            tk.Radiobutton(type_box, text=txt, variable=self.organize_type, value=val,
                           font=("Consolas", 9), bg=self.card_bg, fg=self.text_dark,
                           selectcolor=self.soft_bg, activebackground=self.card_bg,
                           activeforeground=self.primary_color
                           ).pack(anchor=tk.W, padx=12, pady=4)

        dry_row = tk.Frame(type_box, bg=self.card_bg)
        dry_row.pack(anchor=tk.W, padx=12, pady=(4, 8))
        tk.Checkbutton(dry_row, text="  Dry Run  (preview only — no files moved)",
                       variable=self.dry_run_var, font=("Consolas", 9),
                       bg=self.card_bg, fg=self.warning_color,
                       selectcolor=self.soft_bg,
                       activebackground=self.card_bg).pack(side=tk.LEFT)

        quick_row = tk.Frame(type_box, bg=self.card_bg)
        quick_row.pack(fill=tk.X, padx=12, pady=(0, 12))
        tk.Label(quick_row, text="QUICK:", font=("Trebuchet MS", 8, "bold"),
                 bg=self.card_bg, fg=self.text_light).pack(side=tk.LEFT, padx=(0, 6))
        self.quick_action_var = tk.StringVar(value="Quick Actions")
        self.quick_action_combo = ttk.Combobox(
            quick_row, textvariable=self.quick_action_var, state="readonly",
            values=["Quick Actions", "Browse Working Folder", "Refresh Folders",
                    "Refresh Files", "Organize Files", "Organize Folders",
                    "Run Advanced Reorganizer"])
        self.quick_action_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        tk.Button(quick_row, text="RUN", command=self._run_quick_action,
                  bg=self.primary_color, fg="white", font=("Trebuchet MS", 9, "bold"),
                  padx=12, pady=5, relief=tk.FLAT, cursor="hand2", bd=0).pack(side=tk.LEFT)

        btn_row = tk.Frame(tab_organize, bg=self.bg_color)
        btn_row.pack(fill=tk.X, padx=P, pady=(0, 4))
        btn_of = tk.Button(btn_row, text="▶  ORGANIZE FILES", command=self.organize_files,
                           bg=self.success_color, fg="white",
                           font=("Trebuchet MS", 10, "bold"),
                           pady=12, relief=tk.FLAT, cursor="hand2", bd=0)
        btn_of.pack(side=tk.LEFT, padx=(0, 6), fill=tk.BOTH, expand=True)
        Tooltip(btn_of, "Moves files into subfolders based on trade keywords, patterns, and file type.")
        btn_ofo = tk.Button(btn_row, text="▶  ORGANIZE FOLDERS", command=self.organize_folders,
                            bg=self.warning_color, fg="white",
                            font=("Trebuchet MS", 10, "bold"),
                            pady=12, relief=tk.FLAT, cursor="hand2", bd=0)
        btn_ofo.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        Tooltip(btn_ofo, "Groups folders that match patterns like 'QSP-20' into parent folders.")

        undo_row = tk.Frame(tab_organize, bg=self.bg_color)
        undo_row.pack(fill=tk.X, padx=P, pady=(0, 6))
        btn_undo = tk.Button(undo_row, text="↩  UNDO LAST OPERATION", command=self._undo_last,
                             bg=self.soft_bg, fg=self.text_dark,
                             font=("Trebuchet MS", 9, "bold"),
                             pady=8, relief=tk.FLAT, cursor="hand2", bd=0)
        btn_undo.pack(fill=tk.X)
        Tooltip(btn_undo, "Reverses the last file-organize operation.")

        section_title(tab_organize, "Destination Folders")
        lf = card(tab_organize)
        sb2 = tk.Scrollbar(lf)
        sb2.pack(side=tk.RIGHT, fill=tk.Y)
        self.folders_listbox = tk.Listbox(lf, yscrollcommand=sb2.set,
                                          font=("Consolas", 9), bg=self.card_bg,
                                          fg=self.text_dark, relief=tk.FLAT, bd=0, height=7,
                                          highlightthickness=1, highlightbackground=self.border_color,
                                          selectbackground=self.primary_color, selectforeground="white")
        self.folders_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=8, pady=8)
        sb2.config(command=self.folders_listbox.yview)
        tk.Button(tab_organize, text="Refresh Folder List", command=self.refresh_folders_list,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 9, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=8).pack(fill=tk.X, padx=P, pady=(0, 10))

        # ── Files tab ─────────────────────────────────────────────────────────
        section_title(tab_files, "Add File To Folder")
        fi = card(tab_files)
        tk.Label(fi, text="Select source folder then pick a file:",
                 font=("Consolas", 9), bg=self.card_bg, fg=self.text_light
                 ).pack(anchor=tk.W, padx=10, pady=(10, 4))

        src_row = tk.Frame(fi, bg=self.card_bg)
        src_row.pack(fill=tk.X, padx=10, pady=(0, 6))
        self.file_source_var = tk.StringVar(value="Using selected working folder")
        tk.Label(src_row, textvariable=self.file_source_var, font=("Consolas", 8, "italic"),
                 bg=self.card_bg, fg="#9ca3af", wraplength=420, justify=tk.LEFT
                 ).pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Button(src_row, text="Change Source", command=self.pick_file_source_folder,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  pady=4, relief=tk.FLAT, cursor="hand2").pack(side=tk.RIGHT)

        tk.Label(fi, text="Choose File:", font=("Trebuchet MS", 9, "bold"),
                 bg=self.card_bg, fg=self.text_dark).pack(anchor=tk.W, padx=10)
        combo_row = tk.Frame(fi, bg=self.card_bg)
        combo_row.pack(fill=tk.X, padx=10, pady=(2, 10))
        self.file_combo_var = tk.StringVar()
        self.file_combo = ttk.Combobox(combo_row, textvariable=self.file_combo_var,
                                       font=("Trebuchet MS", 10), state="readonly", width=50)
        self.file_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4)
        self.file_combo.bind("<<ComboboxSelected>>", self._update_file_preview)
        tk.Button(combo_row, text="↺", command=self.refresh_file_dropdown,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 10, "bold"),
                  pady=4, relief=tk.FLAT, cursor="hand2", width=3).pack(side=tk.LEFT, padx=(4, 0))

        self.file_preview_meta_var = tk.StringVar(value="Select a file to preview.")
        tk.Label(fi, textvariable=self.file_preview_meta_var, font=("Consolas", 8, "italic"),
                 bg=self.card_bg, fg=self.text_light, justify=tk.LEFT, wraplength=540
                 ).pack(anchor=tk.W, padx=10, pady=(0, 4))

        preview_box = tk.Frame(fi, bg=self.soft_bg, relief=tk.SOLID, bd=1,
                               highlightthickness=1, highlightbackground=self.border_color)
        preview_box.pack(fill=tk.X, padx=10, pady=(0, 10))
        prev_sb = tk.Scrollbar(preview_box)
        prev_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.file_preview_text = tk.Text(preview_box, height=7, wrap=tk.WORD,
                                         yscrollcommand=prev_sb.set, relief=tk.FLAT, bd=0,
                                         font=("Consolas", 9), bg=self.soft_bg, fg=self.text_dark)
        self.file_preview_text.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        prev_sb.config(command=self.file_preview_text.yview)
        self._set_file_preview_body("File preview will appear here.")

        btn_add = tk.Button(fi, text="Add File to Selected Folder", command=self.add_file_to_folder,
                            bg=self.success_color, fg="white", font=("Trebuchet MS", 10, "bold"),
                            pady=10, relief=tk.FLAT, cursor="hand2")
        btn_add.pack(fill=tk.X, padx=10, pady=(0, 10))

        upload_row = tk.Frame(fi, bg=self.card_bg)
        upload_row.pack(fill=tk.X, padx=10, pady=(0, 10))
        tk.Button(upload_row, text="UPLOAD", command=self.upload_here,
                  bg=self.primary_color, fg="white", font=("Trebuchet MS", 10, "bold"),
                  pady=8, relief=tk.FLAT, cursor="hand2", bd=0
                  ).pack(fill=tk.X)

        self.upload_drop_zone = tk.Label(
            fi,
            text="Drag and drop file/folder here",
            font=("Trebuchet MS", 9, "bold"),
            bg=self.soft_bg,
            fg=self.text_light,
            relief=tk.SOLID,
            bd=1,
            pady=10,
        )
        self.upload_drop_zone.pack(fill=tk.X, padx=10, pady=(0, 10))
        self._bind_upload_drop_zone()

        # â”€â”€ Manager tab â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
        section_title(tab_manager, "File Manager")
        mgr = card(tab_manager)
        mgr_hdr = tk.Frame(mgr, bg=self.soft_bg)
        mgr_hdr.pack(fill=tk.X)
        tk.Label(mgr_hdr, text="DRAG FILES/FOLDERS FROM LEFT TO RIGHT",
                 font=("Trebuchet MS", 7, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(anchor=tk.W, padx=12, pady=6)

        path_row = tk.Frame(mgr, bg=self.card_bg)
        path_row.pack(fill=tk.X, padx=10, pady=(10, 6))

        src_col = tk.Frame(path_row, bg=self.card_bg)
        src_col.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        tk.Label(src_col, text="SOURCE FOLDER:", font=("Trebuchet MS", 7, "bold"),
                 bg=self.card_bg, fg=self.text_light).pack(anchor=tk.W)
        tk.Label(src_col, textvariable=self.manager_source_var, font=("Consolas", 8),
                 bg=self.card_bg, fg=self.text_dark, wraplength=360, justify=tk.LEFT
                 ).pack(anchor=tk.W, pady=(2, 4))
        src_btn_row = tk.Frame(src_col, bg=self.card_bg)
        src_btn_row.pack(fill=tk.X)
        tk.Button(src_btn_row, text="Set Source", command=self._manager_set_source,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0).pack(side=tk.LEFT, padx=(0, 4))
        tk.Button(src_btn_row, text="Up", command=self._manager_go_up,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0).pack(side=tk.LEFT, padx=(0, 4))
        tk.Button(src_btn_row, text="New Tab", command=self._manager_add_tab,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0).pack(side=tk.LEFT, padx=(0, 4))
        tk.Button(src_btn_row, text="Close Tab", command=self._manager_close_tab,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0).pack(side=tk.LEFT, padx=(0, 4))
        tk.Button(src_btn_row, text="Refresh", command=self._manager_refresh_source_list,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0).pack(side=tk.LEFT)

        dest_col = tk.Frame(path_row, bg=self.card_bg)
        dest_col.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0))
        tk.Label(dest_col, text="DESTINATION ROOT:", font=("Trebuchet MS", 7, "bold"),
                 bg=self.card_bg, fg=self.text_light).pack(anchor=tk.W)
        tk.Label(dest_col, textvariable=self.manager_dest_var, font=("Consolas", 8),
                 bg=self.card_bg, fg=self.text_dark, wraplength=360, justify=tk.LEFT
                 ).pack(anchor=tk.W, pady=(2, 4))
        dest_btn_row = tk.Frame(dest_col, bg=self.card_bg)
        dest_btn_row.pack(fill=tk.X)
        tk.Button(dest_btn_row, text="Set Destination", command=self._manager_set_dest,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0).pack(side=tk.LEFT, padx=(0, 4))
        tk.Button(dest_btn_row, text="Refresh", command=self._manager_refresh_dest_list,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0).pack(side=tk.LEFT)

        lists_row = tk.Frame(mgr, bg=self.card_bg)
        lists_row.pack(fill=tk.BOTH, expand=True, padx=10, pady=(4, 8))
        lists_row.grid_columnconfigure(0, weight=1)
        lists_row.grid_columnconfigure(1, weight=1)

        src_wrap = tk.Frame(lists_row, bg=self.card_bg)
        src_wrap.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        tk.Label(src_wrap, text="SOURCE ITEMS", font=("Trebuchet MS", 8, "bold"),
                 bg=self.card_bg, fg=self.primary_color).pack(anchor=tk.W)
        src_list_wrap = tk.Frame(src_wrap, bg=self.card_bg)
        src_list_wrap.pack(fill=tk.BOTH, expand=True)
        self.manager_source_tabs = ttk.Notebook(src_list_wrap)
        self.manager_source_tabs.pack(fill=tk.BOTH, expand=True)
        self.manager_source_tabs.bind("<<NotebookTabChanged>>", self._manager_on_tab_changed)

        dest_wrap = tk.Frame(lists_row, bg=self.card_bg)
        dest_wrap.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        tk.Label(dest_wrap, text="DESTINATION FOLDERS", font=("Trebuchet MS", 8, "bold"),
                 bg=self.card_bg, fg=self.primary_color).pack(anchor=tk.W)
        dest_list_wrap = tk.Frame(dest_wrap, bg=self.card_bg)
        dest_list_wrap.pack(fill=tk.BOTH, expand=True)
        dest_sb = tk.Scrollbar(dest_list_wrap)
        dest_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.manager_dest_list = tk.Listbox(
            dest_list_wrap, yscrollcommand=dest_sb.set,
            font=("Consolas", 9), bg=self.soft_bg, fg=self.text_dark, relief=tk.FLAT, bd=0,
            highlightthickness=1, highlightbackground=self.border_color,
            selectbackground=self.primary_color, selectforeground="white")
        self.manager_dest_list.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        dest_sb.config(command=self.manager_dest_list.yview)
        self.manager_dest_list.bind("<Double-Button-1>", self._manager_set_dest_from_selection)

        tk.Label(dest_wrap, text="BROWSE OTHER FOLDERS", font=("Trebuchet MS", 7, "bold"),
                 bg=self.card_bg, fg=self.text_light).pack(anchor=tk.W, pady=(6, 0))
        dest_tree_wrap = tk.Frame(dest_wrap, bg=self.card_bg)
        dest_tree_wrap.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        dest_tree_sb = tk.Scrollbar(dest_tree_wrap)
        dest_tree_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.manager_dest_tree = ttk.Treeview(
            dest_tree_wrap, show="tree", selectmode="browse", yscrollcommand=dest_tree_sb.set, height=8)
        self.manager_dest_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        dest_tree_sb.config(command=self.manager_dest_tree.yview)
        self.manager_dest_tree.bind("<<TreeviewOpen>>", self._manager_tree_open_node)
        self.manager_dest_tree.bind("<<TreeviewSelect>>", self._manager_tree_select_node)

        controls_row = tk.Frame(mgr, bg=self.card_bg)
        controls_row.pack(fill=tk.X, padx=10, pady=(0, 10))
        tk.Checkbutton(controls_row, text="Copy on drag", variable=self.manager_copy_on_drag,
                       font=("Trebuchet MS", 8, "bold"), bg=self.card_bg, fg=self.text_dark,
                       selectcolor=self.soft_bg, activebackground=self.card_bg
                       ).pack(side=tk.LEFT)
        tk.Button(controls_row, text="Copy", command=lambda: self._manager_copy_selected(False),
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0
                  ).pack(side=tk.LEFT, padx=(8, 4))
        tk.Button(controls_row, text="Cut", command=lambda: self._manager_copy_selected(True),
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0
                  ).pack(side=tk.LEFT, padx=(0, 4))
        tk.Button(controls_row, text="Paste", command=self._manager_paste,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0
                  ).pack(side=tk.LEFT, padx=(0, 10))
        tk.Button(controls_row, text="Delete", command=self._manager_delete_selected,
                  bg="#dc2626", fg="white", font=("Trebuchet MS", 8, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=4, bd=0
                  ).pack(side=tk.LEFT, padx=(0, 10))
        tk.Button(controls_row, text="Move Selected", command=lambda: self._manager_move_selected(False),
                  bg=self.success_color, fg="white", font=("Trebuchet MS", 9, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=6, bd=0
                  ).pack(side=tk.RIGHT, padx=(6, 0))
        tk.Button(controls_row, text="Copy Selected", command=lambda: self._manager_move_selected(True),
                  bg=self.primary_color, fg="white", font=("Trebuchet MS", 9, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=6, bd=0
                  ).pack(side=tk.RIGHT)

        # Initialize manager paths on first build
        if not self.manager_source_var.get():
            self.manager_source_var.set(self.selected_path.get() or str(Path.home()))
        if not self.manager_dest_var.get():
            self.manager_dest_var.set(self.selected_path.get() or str(Path.home()))
        self._manager_add_tab(self.manager_source_var.get())
        self._manager_refresh_source_list()
        self._manager_refresh_dest_list()
        self._manager_refresh_dest_tree()

        # ── Advanced / Trades tab ─────────────────────────────────────────────
        section_title(tab_advanced, "Advanced Project Reorganizer")
        adv = card(tab_advanced, pady=(0, 10))
        adv_hdr = tk.Frame(adv, bg=self.soft_bg)
        adv_hdr.pack(fill=tk.X)
        tk.Label(adv_hdr, text="FULL PROJECT SORT", font=("Trebuchet MS", 8, "bold"),
                 bg=self.soft_bg, fg=self.primary_color).pack(anchor=tk.W, padx=12, pady=(8, 0))
        tk.Label(adv_hdr,
                 text="Sorts all files into DRAWINGS / TAKE OFF SHEETS / COST PLAN / ZIP.",
                 font=("Consolas", 8), bg=self.soft_bg, fg=self.text_light,
                 wraplength=560, justify=tk.LEFT).pack(anchor=tk.W, padx=12, pady=(2, 8))

        root_row = tk.Frame(adv, bg=self.card_bg)
        root_row.pack(fill=tk.X, padx=12, pady=(10, 4))
        tk.Label(root_row, text="PROJECT ROOT:", font=("Trebuchet MS", 7, "bold"),
                 bg=self.card_bg, fg=self.text_light).pack(anchor=tk.W)
        tk.Label(adv, textvariable=self.project_root_var,
                 font=("Consolas", 9), bg=self.card_bg, fg=self.primary_color,
                 wraplength=560, justify=tk.LEFT).pack(anchor=tk.W, padx=12, pady=(0, 8))

        adv_btn_row = tk.Frame(adv, bg=self.card_bg)
        adv_btn_row.pack(fill=tk.X, padx=12, pady=(0, 6))
        tk.Button(adv_btn_row, text="📂  SELECT ROOT", command=self.browse_project_root,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 9, "bold"),
                  pady=9, relief=tk.FLAT, cursor="hand2", bd=0
                  ).pack(side=tk.LEFT, padx=(0, 6), fill=tk.BOTH, expand=True)
        self.advanced_run_btn = tk.Button(
            adv_btn_row, text="▶  RUN REORGANIZER", command=self.run_advanced_reorganizer,
            bg=self.warning_color, fg="white", font=("Trebuchet MS", 9, "bold"),
            pady=9, relief=tk.FLAT, cursor="hand2", bd=0)
        self.advanced_run_btn.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        dry_adv_row = tk.Frame(adv, bg=self.card_bg)
        dry_adv_row.pack(fill=tk.X, padx=12, pady=(0, 6))
        tk.Button(dry_adv_row, text="⟳  DRY RUN  (preview only — no files moved)",
                  command=self._dry_run_advanced,
                  bg=self.soft_bg, fg=self.text_dark, font=("Trebuchet MS", 9, "bold"),
                  pady=7, relief=tk.FLAT, cursor="hand2", bd=0).pack(fill=tk.X)

        tk.Label(adv, textvariable=self.advanced_status_var, font=("Consolas", 8),
                 bg=self.card_bg, fg=self.text_light, wraplength=560, justify=tk.LEFT
                 ).pack(anchor=tk.W, padx=12, pady=(0, 12))

        section_title(tab_advanced, "Trade Configuration")
        trades_box = card(tab_advanced, pady=(0, 12))

        trade_mgmt_row = tk.Frame(trades_box, bg=self.card_bg)
        trade_mgmt_row.pack(fill=tk.X, padx=10, pady=(10, 6))
        btn_add_trade = tk.Button(trade_mgmt_row, text="＋  ADD TRADE", command=self._add_trade,
                                  bg=self.success_color, fg="white",
                                  font=("Trebuchet MS", 9, "bold"),
                                  relief=tk.FLAT, padx=12, pady=6, cursor="hand2", bd=0)
        btn_add_trade.pack(side=tk.LEFT, padx=(0, 6))
        btn_rem_trade = tk.Button(trade_mgmt_row, text="－  REMOVE TRADE",
                                  command=self._remove_trade,
                                  bg=self.accent2, fg="white",
                                  font=("Trebuchet MS", 9, "bold"),
                                  relief=tk.FLAT, padx=12, pady=6, cursor="hand2", bd=0)
        btn_rem_trade.pack(side=tk.LEFT)

        cards_wrap = tk.Frame(trades_box, bg=self.card_bg)
        cards_wrap.pack(fill=tk.BOTH, padx=8, pady=(0, 4))
        cards_sb = tk.Scrollbar(cards_wrap)
        cards_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.trade_cards_canvas = tk.Canvas(cards_wrap, bg=self.card_bg,
                                            highlightthickness=0, yscrollcommand=cards_sb.set, height=240)
        self.trade_cards_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        cards_sb.config(command=self.trade_cards_canvas.yview)
        self.trade_cards_frame = tk.Frame(self.trade_cards_canvas, bg=self.card_bg)
        self._trade_cards_window = self.trade_cards_canvas.create_window(
            (0, 0), window=self.trade_cards_frame, anchor="nw")
        self.trade_cards_frame.bind("<Configure>",
            lambda e: self.trade_cards_canvas.configure(
                scrollregion=self.trade_cards_canvas.bbox("all")))
        self.trade_cards_canvas.bind("<Configure>",
            lambda e: self.trade_cards_canvas.itemconfig(self._trade_cards_window, width=e.width))
        self._render_trade_cards()

        tk.Label(trades_box, text="Format: TRADE: ALIAS1, ALIAS2 …  (one per line)",
                 font=("Consolas", 9), bg=self.card_bg, fg=self.text_light
                 ).pack(anchor=tk.W, padx=10, pady=(8, 2))
        tt_wrap = tk.Frame(trades_box, bg=self.card_bg)
        tt_wrap.pack(fill=tk.X, padx=10, pady=(0, 6))
        tt_sb = tk.Scrollbar(tt_wrap)
        tt_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.trade_config_text = tk.Text(tt_wrap, height=8, wrap=tk.WORD,
                                         yscrollcommand=tt_sb.set, relief=tk.SOLID, bd=1,
                                         font=("Consolas", 9), bg=self.soft_bg, fg=self.text_dark)
        self.trade_config_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tt_sb.config(command=self.trade_config_text.yview)
        self.trade_config_text.insert("1.0", self._format_trade_map(self.custom_trade_map))

        trade_btn_row = tk.Frame(trades_box, bg=self.card_bg)
        trade_btn_row.pack(fill=tk.X, padx=10, pady=(0, 10))
        tk.Button(trade_btn_row, text="Apply", command=self._apply_trade_config,
                  bg=self.primary_color, fg="white", font=("Trebuchet MS", 9, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=6
                  ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        tk.Button(trade_btn_row, text="Save", command=self._apply_and_save_trade_config,
                  bg=self.success_color, fg="white", font=("Trebuchet MS", 9, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=6
                  ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        tk.Button(trade_btn_row, text="Reset", command=self._reset_trade_config,
                  bg=self.warning_color, fg="white", font=("Trebuchet MS", 9, "bold"),
                  relief=tk.FLAT, cursor="hand2", pady=6
                  ).pack(side=tk.LEFT, fill=tk.X, expand=True)

    # ── Dashboard helpers ─────────────────────────────────────────────────────

    def _build_folder_pie_placeholder(self) -> None:
        for w in self._folder_pie_frame.winfo_children():
            w.destroy()
        self._folder_pie          = None
        self._folder_legend_frame = None
        tk.Label(self._folder_pie_frame,
                 text="Select a folder to analyse",
                 font=("Consolas", 9, "italic"),
                 bg=self.card_bg, fg=self.text_light).pack(padx=10, pady=20)

    def _format_ext_label(self, ext: str) -> str:
        ext = (ext or "").lower().strip()
        mapping = {
            ".exe": "EXE",
            ".doc": "WORD", ".docx": "WORD",
            ".xls": "XLS", ".xlsx": "XLS", ".xlsm": "XLS",
            ".pdf": "PDF",
            ".dwg": "CAD", ".dxf": "CAD", ".rvt": "CAD", ".ifc": "CAD",
            ".jpg": "JPG", ".jpeg": "JPG",
            ".png": "PNG", ".gif": "GIF",
            ".zip": "ZIP", ".rar": "RAR", ".7z": "7Z",
            ".txt": "TXT", ".csv": "CSV",
            ".ppt": "PPT", ".pptx": "PPT",
        }
        if ext in mapping:
            return mapping[ext]
        if not ext or ext == "(none)":
            return "NO EXT"
        return ext.lstrip(".").upper()

    def refresh_dashboard(self) -> None:
        path = self.selected_path.get()
        if not path:
            return
        self._dashboard_refresh_contents_list()
        token = getattr(self, "_dashboard_scan_token", 0) + 1
        self._dashboard_scan_token = token
        if hasattr(self, "_subfolder_grid_inner") and self._subfolder_grid_inner.winfo_exists():
            for w in self._subfolder_grid_inner.winfo_children():
                w.destroy()
            self._subfolder_grid_inner.config(bg=self.bg_color)
            tk.Label(self._subfolder_grid_inner,
                     text="Loading folder contents...",
                     font=("Consolas", 9, "italic"),
                     bg=self.bg_color, fg=self.text_light).pack(padx=14, pady=10)
        self._set_status("Analysing folder…", "loading")
        Thread(target=self._analyse_and_update, args=(path, token), daemon=True).start()

    def _analyse_and_update(self, path_str: str, token: int) -> None:
        try:
            result = FolderAnalyzer.analyse_folder(Path(path_str))
            self.root.after(0, lambda: self._apply_dashboard_data(path_str, result, token))
        except Exception as e:
            self.root.after(0, lambda: self._handle_dashboard_error(path_str, token, str(e)))

    def _handle_dashboard_error(self, path_str: str, token: int, err: str) -> None:
        if token != getattr(self, "_dashboard_scan_token", 0):
            return
        if self._norm_fs_path(path_str) != self._norm_fs_path(self.selected_path.get()):
            return
        if hasattr(self, "_subfolder_grid_inner") and self._subfolder_grid_inner.winfo_exists():
            for w in self._subfolder_grid_inner.winfo_children():
                w.destroy()
            self._subfolder_grid_inner.config(bg=self.bg_color)
            tk.Label(self._subfolder_grid_inner,
                     text="Could not load folder contents.",
                     font=("Consolas", 9, "italic"),
                     bg=self.bg_color, fg=self.text_light).pack(padx=14, pady=10)
        self._set_status(f"Analysis error: {err}", "error")
        self._notify_path_unavailable(path_str, err, "Folder contents")

    def _apply_dashboard_data(self, path_str: str, result: Dict, token: int) -> None:
        if token != getattr(self, "_dashboard_scan_token", 0):
            return
        if self._norm_fs_path(path_str) != self._norm_fs_path(self.selected_path.get()):
            return

        # FIX: read theme colours at call time (not at widget-creation time)
        bg       = self.bg_color
        card_bg  = self.card_bg
        text_d   = self.text_dark
        text_l   = self.text_light

        total_f = result["total_files"]
        n_subs  = len(result["subfolders"])
        total_s = result["total_size"]
        n_types = len(set(g[0] for g in result["groups"]))

        if hasattr(self, "_dash_kpi_vars"):
            self._dash_kpi_vars["dash_kpi_files"].set(str(total_f))
            self._dash_kpi_vars["dash_kpi_folders"].set(str(n_subs))
            self._dash_kpi_vars["dash_kpi_size"].set(format_bytes(total_s))
            self._dash_kpi_vars["dash_kpi_types"].set(str(n_types))

        if hasattr(self, "_folder_pie_frame") and self._folder_pie_frame.winfo_exists():
            for w in self._folder_pie_frame.winfo_children():
                w.destroy()
            groups = result["groups"]
            if groups:
                pie_area = tk.Frame(self._folder_pie_frame, bg=card_bg)
                pie_area.pack(side=tk.LEFT, padx=(0, 12))
                centre_txt = f"{total_f}\nfiles"
                pie_data   = [(g[0], g[1], g[2]) for g in groups]
                self._folder_pie = PieChart(
                    pie_area, pie_data, size=150, donut=True,
                    bg=card_bg, title=centre_txt, animate=True)
                self._folder_pie.pack()

                leg_area = tk.Frame(self._folder_pie_frame, bg=card_bg)
                leg_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, pady=4)
                tot = total_f or 1
                for label, count, colour in groups:
                    pct = count / tot * 100
                    row = tk.Frame(leg_area, bg=card_bg)
                    row.pack(fill=tk.X, pady=2)
                    sw = tk.Canvas(row, width=14, height=14, bg=card_bg, highlightthickness=0)
                    sw.pack(side=tk.LEFT, padx=(0, 5))
                    sw.create_rectangle(0, 0, 14, 14, fill=colour, outline="")
                    tk.Label(row, text=label, font=("Consolas", 8),
                             bg=card_bg, fg=text_d, anchor=tk.W
                             ).pack(side=tk.LEFT, fill=tk.X, expand=True)
                    tk.Label(row, text=f"{count}  ({pct:.1f}%)",
                             font=("Trebuchet MS", 8, "bold"),
                             bg=card_bg, fg=text_l, anchor=tk.E
                             ).pack(side=tk.RIGHT)
            else:
                tk.Label(self._folder_pie_frame, text="No files found.",
                         font=("Consolas", 9, "italic"),
                         bg=card_bg, fg=text_l).pack(pady=20)

        if hasattr(self, "_subfolder_grid_inner") and self._subfolder_grid_inner.winfo_exists():
            for w in self._subfolder_grid_inner.winfo_children():
                w.destroy()
            # FIX: update the grid_inner bg to the current theme bg
            self._subfolder_grid_inner.config(bg=bg)
            subs = result["subfolders"]
            if not subs:
                tk.Label(self._subfolder_grid_inner,
                         text="No subfolders found.",
                         font=("Consolas", 9, "italic"),
                         bg=bg, fg=text_l).pack(padx=14, pady=10)
            else:
                COLS = 3
                for c in range(COLS):
                    self._subfolder_grid_inner.grid_columnconfigure(c, weight=1)
                for idx, (name, count, size, sub_groups) in enumerate(subs):
                    self._build_subfolder_card(
                        self._subfolder_grid_inner,
                        idx // COLS, idx % COLS,
                        name, count, size, sub_groups)

        self._set_status(
            f"Analysis complete — {total_f} files, {n_subs} subfolders, {format_bytes(total_s)}.",
            "done")

    def _build_subfolder_card(self, parent, row: int, col: int,
                               name: str, count: int, size: int,
                               groups: List[Tuple]) -> None:
        """Clickable folder card — FIX: all closures capture colours as locals."""
        folder_path = Path(self.selected_path.get()) / name
        try:
            sub_count = sum(1 for e in folder_path.iterdir()
                            if e.is_dir(follow_symlinks=False))
        except OSError:
            sub_count = 0

        bar_colour = groups[0][2] if groups else ("#2c5f9e" if sub_count > 0 else self.primary_color)

        # FIX: capture theme colours as defaults so closures don't read stale self.* values
        _normal_bg  = self.card_bg
        _hover_bg   = self.soft_bg
        _border_col = self.border_color
        _text_dark  = self.text_dark
        _text_light = self.text_light
        _bg         = self.bg_color

        card = tk.Frame(parent, bg=_normal_bg, relief=tk.SOLID, bd=1,
                        highlightthickness=2, highlightbackground=_border_col,
                        cursor="hand2")
        card.grid(row=row, column=col, sticky="nsew", padx=5, pady=5)

        def _open(_event=None):
            FolderDetailDialog(
                self.root, folder_path,
                self.bg_color, self.card_bg, self.soft_bg,
                self.primary_color, self.text_dark, self.text_light,
                self.border_color, self.success_color)

        def _set_bg_safe(widget, colour):
            try:
                widget.config(bg=colour)
            except tk.TclError:
                pass
            for child in widget.winfo_children():
                _set_bg_safe(child, colour)

        def _on_enter(_e, _card=card, _hbg=_hover_bg, _bc=bar_colour):
            _set_bg_safe(_card, _hbg)
            try:
                _card.config(highlightbackground=_bc)
            except tk.TclError:
                pass

        def _on_leave(_e, _card=card, _nbg=_normal_bg, _bc=_border_col):
            _set_bg_safe(_card, _nbg)
            try:
                _card.config(highlightbackground=_bc)
            except tk.TclError:
                pass

        card.bind("<Enter>",   _on_enter)
        card.bind("<Leave>",   _on_leave)
        card.bind("<Button-1>", _open)

        def _bind_all(widget):
            widget.bind("<Button-1>", _open)
            widget.bind("<Enter>",    _on_enter)
            widget.bind("<Leave>",    _on_leave)
            for child in widget.winfo_children():
                _bind_all(child)

        # top accent bar
        accent = tk.Frame(card, bg=bar_colour, height=5)
        accent.pack(fill=tk.X)
        accent.bind("<Button-1>", _open)

        # header row
        hdr = tk.Frame(card, bg=_normal_bg)
        hdr.pack(fill=tk.X, padx=8, pady=(7, 0))

        ico_lbl = tk.Label(hdr, text="📁", font=("Trebuchet MS", 13),
                           bg=_normal_bg, fg=bar_colour)
        ico_lbl.pack(side=tk.LEFT)

        short    = name if len(name) <= 20 else name[:18] + "…"
        name_lbl = tk.Label(hdr, text=short, font=("Trebuchet MS", 9, "bold"),
                             bg=_normal_bg, fg=_text_dark, anchor=tk.W)
        name_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))
        Tooltip(name_lbl, f"{name}\n\nClick to browse contents")

        tk.Label(hdr, text="›", font=("Trebuchet MS", 14, "bold"),
                 bg=_normal_bg, fg=bar_colour).pack(side=tk.RIGHT)

        # meta row
        meta = tk.Frame(card, bg=_normal_bg)
        meta.pack(fill=tk.X, padx=8, pady=(2, 6))
        parts = []
        if count > 0:
            parts.append(f"{count} file{'s' if count != 1 else ''}")
        if sub_count > 0:
            parts.append(f"{sub_count} subfolder{'s' if sub_count != 1 else ''}")
        if not parts:
            parts = ["Empty"]
        summary_text = "  •  ".join(parts)
        tk.Label(meta, text=summary_text,
                 font=("Consolas", 8), bg=_normal_bg, fg=_text_light).pack(side=tk.LEFT)
        if size > 0:
            tk.Label(meta, text=f"  •  {format_bytes(size)}",
                     font=("Consolas", 8), bg=_normal_bg, fg=_text_light).pack(side=tk.LEFT)

        # body: pie or subfolder state
        body = tk.Frame(card, bg=_normal_bg)
        body.pack(fill=tk.BOTH, padx=8, pady=(0, 10))

        if count > 0 and groups:
            pie_data = [(g[0], g[1], g[2]) for g in groups]
            pie_w = PieChart(body, pie_data, size=100, donut=True,
                             bg=_normal_bg, title=f"{count}\nfiles",
                             animate=True)
            pie_w.pack(side=tk.LEFT)

            leg = tk.Frame(body, bg=_normal_bg)
            leg.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0))
            tot = count or 1
            for label, n, colour in sorted(groups, key=lambda x: -x[1]):
                pct = n / tot * 100
                r   = tk.Frame(leg, bg=_normal_bg)
                r.pack(fill=tk.X, pady=1)
                sw  = tk.Canvas(r, width=10, height=10, bg=_normal_bg,
                                highlightthickness=0)
                sw.pack(side=tk.LEFT, padx=(0, 3))
                sw.create_rectangle(0, 0, 10, 10, fill=colour, outline="")
                tk.Label(r, text=f"{label[:12]}",
                         font=("Consolas", 7), bg=_normal_bg,
                         fg=_text_dark, anchor=tk.W
                         ).pack(side=tk.LEFT, fill=tk.X, expand=True)
                tk.Label(r, text=f"{pct:.0f}%",
                         font=("Trebuchet MS", 7, "bold"),
                         bg=_normal_bg, fg=colour, anchor=tk.E
                         ).pack(side=tk.RIGHT)
        elif sub_count > 0:
            sf_frame = tk.Frame(body, bg=_normal_bg)
            sf_frame.pack(fill=tk.BOTH, expand=True, pady=4)
            tk.Label(sf_frame, text="📂", font=("Trebuchet MS", 18),
                     bg=_normal_bg, fg=bar_colour).pack()
            tk.Label(sf_frame,
                     text=f"{sub_count} subfolder{'s' if sub_count != 1 else ''} inside",
                     font=("Trebuchet MS", 8, "bold"),
                     bg=_normal_bg, fg=_text_dark).pack()
            try:
                sf_names = sorted(
                    e.name for e in folder_path.iterdir()
                    if e.is_dir(follow_symlinks=False))[:3]
                preview = ",  ".join(sf_names)
                if sub_count > 3:
                    preview += f"  … +{sub_count - 3} more"
                tk.Label(sf_frame, text=preview,
                         font=("Consolas", 7, "italic"),
                         bg=_normal_bg, fg=_text_light,
                         wraplength=160, justify=tk.CENTER).pack(pady=(2, 0))
            except OSError:
                pass
            tk.Label(sf_frame, text="Click to open →",
                     font=("Trebuchet MS", 7, "bold"),
                     bg=_normal_bg, fg=bar_colour).pack(pady=(4, 0))
        else:
            empty_f = tk.Frame(body, bg=_normal_bg)
            empty_f.pack(fill=tk.BOTH, expand=True, pady=12)
            tk.Label(empty_f, text="📂", font=("Consolas", 22),
                     bg=_normal_bg, fg="#d1d5db").pack()
            tk.Label(empty_f, text="Empty folder",
                     font=("Consolas", 8, "italic"),
                     bg=_normal_bg, fg=_text_light).pack()
            tk.Label(empty_f, text="Click to open",
                     font=("Consolas", 7), bg=_normal_bg,
                     fg=bar_colour).pack()

        _bind_all(card)

    # ── Trade tag helpers ─────────────────────────────────────────────────────

    def _build_trade_tags(self) -> None:
        """FIX: closures use default-arg trick to avoid sharing `colour` across iterations."""
        if not hasattr(self, "trade_display_frame"):
            return
        for w in self.trade_display_frame.winfo_children():
            w.destroy()

        tag_colors = [
            "#e74c3c", "#4b5563", "#e67e22", "#8f6f15", "#2980b9", "#8e44ad",
            "#1a7a4d", "#d45087", "#0055aa", "#b85000",
        ]

        if not hasattr(self, "_trade_selected"):
            self._trade_selected = {}

        old_keys = set(self._trade_selected.keys())
        new_keys = set(self.default_trades)
        for k in old_keys - new_keys:
            del self._trade_selected[k]

        row = self.trade_display_frame
        for i, t in enumerate(self.default_trades):
            # FIX: resolve colour per-iteration into a local variable
            colour = self.trade_color_map.get(t, tag_colors[i % len(tag_colors)])
            if t not in self._trade_selected:
                self._trade_selected[t] = tk.BooleanVar(value=True)
            var = self._trade_selected[t]

            tag_frame = tk.Frame(row, bg=colour if var.get() else "#c0c0c0",
                                 cursor="hand2")
            tag_frame.pack(side=tk.LEFT, padx=(0, 5), pady=3)

            check_lbl = tk.Label(tag_frame,
                                 text=f"  ✓ {t}  " if var.get() else f"  ✗ {t}  ",
                                 font=("Trebuchet MS", 8, "bold"),
                                 bg=colour if var.get() else "#c0c0c0",
                                 fg="white", relief=tk.FLAT)
            check_lbl.pack(ipady=4)

            # FIX: use default args to freeze current values of v, tf, lbl, c, t
            def _toggle(v=var, tf=tag_frame, lbl=check_lbl, c=colour, trade=t):
                v.set(not v.get())
                on = v.get()
                bg_ = c if on else "#c0c0c0"
                tf.config(bg=bg_)
                lbl.config(bg=bg_, text=f"  ✓ {trade}  " if on else f"  ✗ {trade}  ")

            tag_frame.bind("<Button-1>", lambda e, fn=_toggle: fn())
            check_lbl.bind("<Button-1>", lambda e, fn=_toggle: fn())

    def _toggle_trade_display(self) -> None:
        if self.auto_trade_var.get():
            self.trade_display_frame.pack(anchor=tk.W, padx=10, pady=(2, 4), fill=tk.X)
        else:
            self.trade_display_frame.pack_forget()

    # ── Quick-add trade ───────────────────────────────────────────────────────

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
        self.default_trades = list(self.custom_trade_map.keys())
        self.trade_color_map[name] = colour
        self._save_trade_config()
        self._build_trade_tags()

        if hasattr(self, "trade_config_text"):
            self.trade_config_text.delete("1.0", tk.END)
            self.trade_config_text.insert("1.0", self._format_trade_map(self.custom_trade_map))

        self._new_trade_name_var.set("")
        self._new_trade_code_var.set("")
        self._set_status(f"Trade '{name}' (alias: {code}) added & saved.", "done")
        messagebox.showinfo("Trade Added",
                            f"✅  '{name}' added to the organizer.\n\n"
                            f"Short code: {code}\n"
                            f"Files containing '{code}' or '{name}' will be sorted into this trade's folder.",
                            parent=self.root)

    # ── Extra subfolders ──────────────────────────────────────────────────────

    def _add_extra_folder(self) -> None:
        name = self._extra_folder_var.get().strip().upper()
        if not name:
            return
        if any(ch in name for ch in r'\/:*?"<>|'):
            messagebox.showwarning("Invalid Name", r'Cannot contain: \ / : * ? " < > |', parent=self.root)
            return
        if name in self._extra_folders:
            messagebox.showinfo("Duplicate", f"'{name}' is already in the list.", parent=self.root)
            return
        self._extra_folders.append(name)
        self._extra_folder_var.set("")
        self._refresh_extra_tags()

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
            tag = tk.Frame(self._extra_tags_frame, bg=self.success_color, cursor="hand2")
            tag.pack(side=tk.LEFT, padx=(0, 5), pady=2)
            tk.Label(tag, text=f"  📂 {fname}  ",
                     font=("Trebuchet MS", 8, "bold"), bg=self.success_color,
                     fg="white").pack(side=tk.LEFT, ipady=4)
            rm = tk.Label(tag, text=" ✕ ",
                          font=("Trebuchet MS", 8, "bold"),
                          bg="#c0392b", fg="white", cursor="hand2")
            rm.pack(side=tk.LEFT, ipady=4)
            rm.bind("<Button-1>", lambda e, n=fname: self._remove_extra_folder(n))

    def _remove_extra_folder(self, name: str) -> None:
        if name in self._extra_folders:
            self._extra_folders.remove(name)
            self._refresh_extra_tags()

    def _update_preview(self, _event=None) -> None:
        name = self.custom_folder_entry.get().strip()
        base = self.selected_path.get()
        if name and base:
            self.preview_label.config(text=f"Will create: {Path(base) / name}")
        else:
            self.preview_label.config(text="")

    def _update_storage_meter(self, path: Optional[str] = None) -> None:
        target = path or self.selected_path.get()
        if not target:
            self.storage_total_var.set("Total: -")
            self.storage_used_var.set("Used: -")
            self.storage_free_var.set("Free: -")
            if self.storage_canvas and self.storage_arc:
                try:
                    self.storage_canvas.itemconfig(self.storage_arc, extent=0)
                    if self.storage_percent_text:
                        self.storage_canvas.itemconfig(self.storage_percent_text, text="0%")
                except Exception:
                    pass
            return
        try:
            usage   = shutil.disk_usage(target)
            pct     = (usage.used / usage.total * 100) if usage.total else 0
            arc_col = ("#dc2626" if pct >= 90 else "#d97706" if pct >= 75
                       else self.primary_color)
            self.storage_total_var.set(f"Total: {format_bytes(usage.total)}")
            self.storage_used_var.set(f"Used:  {format_bytes(usage.used)}")
            self.storage_free_var.set(f"Free:  {format_bytes(usage.free)}")
            if self.storage_canvas and self.storage_arc:
                try:
                    self.storage_canvas.itemconfig(self.storage_arc,
                                                   extent=-360 * pct / 100, outline=arc_col)
                    if self.storage_percent_text:
                        self.storage_canvas.itemconfig(self.storage_percent_text,
                                                       text=f"{pct:.1f}%")
                except Exception:
                    pass
        except Exception:
            self.storage_total_var.set("Total: unavailable")
            self.storage_used_var.set("Used: unavailable")
            self.storage_free_var.set("Free: unavailable")

    # ── Quick Actions ─────────────────────────────────────────────────────────

    def _run_quick_action(self, _event=None) -> None:
        action_map = {
            "Browse Working Folder":    self.browse_folder,
            "Refresh Folders":          self.refresh_folders_list,
            "Refresh Files":            self.refresh_file_dropdown,
            "Organize Files":           self.organize_files,
            "Organize Folders":         self.organize_folders,
            "Run Advanced Reorganizer": self.run_advanced_reorganizer,
        }
        fn = action_map.get(self.quick_action_var.get())
        if fn:
            fn()
        self.quick_action_var.set("Quick Actions")

    # ── Organize actions ──────────────────────────────────────────────────────

    def organize_files(self) -> None:
        path = self.selected_path.get()
        if not path:
            messagebox.showwarning("Select Folder", "Please choose a working folder first.")
            return
        dry = self.dry_run_var.get()
        self._set_status("Organizing files…", "loading")
        self._set_sidebar_status("Loading: Organizing files…", "loading")
        Thread(target=self._do_organize_files, args=(path, dry), daemon=True).start()

    def _do_organize_files(self, path: str, dry: bool) -> None:
        try:
            r = FileOrganizer(path, self.custom_trade_map).organize(dry_run=dry)
            self.root.after(0, lambda: self._finish_file_organize(r, dry))
        except Exception as e:
            self.root.after(0, lambda: self._finish_error("Organize Files", str(e)))

    def organize_folders(self) -> None:
        path = self.selected_path.get()
        if not path:
            messagebox.showwarning("Select Folder", "Please choose a working folder first.")
            return
        dry = self.dry_run_var.get()
        self._set_status("Organizing folders…", "loading")
        Thread(target=self._do_organize_folders, args=(path, dry), daemon=True).start()

    def _do_organize_folders(self, path: str, dry: bool) -> None:
        try:
            r = FileOrganizer(path, self.custom_trade_map).organize_folders(dry_run=dry)
            self.root.after(0, lambda: self._finish_folder_organize(r, dry))
        except Exception as e:
            self.root.after(0, lambda: self._finish_error("Organize Folders", str(e)))

    def _finish_file_organize(self, r: Dict[str, int], dry: bool) -> None:
        mode = "DRY RUN — " if dry else ""
        msg  = f"{mode}Files organized.\n\nMoved: {r['moved']}  Skipped: {r['skipped']}  Errors: {r['errors']}"
        self._set_status(f"{mode}Files organized — moved {r['moved']}.", "done")
        self._set_sidebar_status(f"Done: {r['moved']} files {'would be ' if dry else ''}moved.", "done")
        messagebox.showinfo("Done", msg)
        self.refresh_folders_list()
        self.root.after(200, self.refresh_dashboard)

    def _finish_folder_organize(self, r: Dict[str, int], dry: bool) -> None:
        mode = "DRY RUN — " if dry else ""
        msg  = f"{mode}Folders organized.\n\nMoved: {r['moved']}  Skipped: {r['skipped']}  Errors: {r['errors']}"
        self._set_status(f"{mode}Folders organized — moved {r['moved']}.", "done")
        messagebox.showinfo("Done", msg)
        self.refresh_folders_list()

    def _finish_error(self, title: str, err: str) -> None:
        self._set_status(f"Error: {err}", "error")
        self._set_sidebar_status(f"Error: {err}", "error")
        messagebox.showerror(title, err)

    # ── Undo ──────────────────────────────────────────────────────────────────

    def _undo_last(self) -> None:
        if not self._undo_records:
            messagebox.showinfo("Undo", "Nothing to undo.")
            return
        errors = 0
        restored = 0
        for dest, src in self._undo_records:
            if dest.exists():
                try:
                    src.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(dest), str(src))
                    restored += 1
                except Exception as e:
                    logger.error(f"Undo failed {dest}: {e}")
                    errors += 1
        self._undo_records.clear()
        self.refresh_folders_list()
        messagebox.showinfo("Undo Complete", f"Restored: {restored}\nErrors: {errors}")
        self._set_status(f"Undo complete — restored {restored} files.", "done")

    # ── Advanced ──────────────────────────────────────────────────────────────

    def browse_project_root(self) -> None:
        dlg = FolderPickerDialog(self.root, "Select Project Root Folder",
                                 self.selected_path.get() or None,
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
                                 })
        self.root.wait_window(dlg)
        if dlg.result:
            self.project_root_var.set(dlg.result)
            self.advanced_status_var.set("Project root selected. Ready to run.")
            self._set_status(f"Project root: {dlg.result}", "info")

    def run_advanced_reorganizer(self) -> None:
        root = self.project_root_var.get().strip()
        if not root or root == "No project root selected":
            messagebox.showwarning("Select Project Root", "Please select a project root first.")
            return
        if not messagebox.askyesno("Run Advanced Reorganizer",
                                   "This will reorganize files inside all project folders.\n\nContinue?"):
            return
        self.advanced_run_btn.config(state=tk.DISABLED)
        self.advanced_status_var.set("Running…")
        self._set_status("Running Advanced Reorganizer…", "loading")
        Thread(target=self._do_advanced, args=(root, False), daemon=True).start()

    def _dry_run_advanced(self) -> None:
        root = self.project_root_var.get().strip()
        if not root or root == "No project root selected":
            messagebox.showwarning("Select Project Root", "Please select a project root first.")
            return
        self._set_status("Running dry-run Advanced Reorganizer…", "loading")
        Thread(target=self._do_advanced, args=(root, True), daemon=True).start()

    def _do_advanced(self, project_root: str, dry: bool) -> None:
        try:
            result = self._run_script_organizer(project_root, dry)
            self.root.after(0, lambda: self._finish_advanced(result, dry))
        except Exception as e:
            self.root.after(0, lambda: self._finish_advanced_error(str(e)))

    def _run_script_organizer(self, project_root: str, dry: bool) -> Dict[str, int]:
        """
        Prefer the standalone organizer backend in ui.py (user-provided script).
        Fallback to in-file AdvancedProjectReorganizer if import/run fails.
        """
        try:
            import ui as organizer_ui
            custom_trades: Dict[str, List[str]] = {}
            for canonical, aliases in self.custom_trade_map.items():
                key = canonical.strip().upper()
                vals = [a.strip().upper() for a in aliases if a.strip()]
                if key and key not in vals:
                    vals.insert(0, key)
                if key:
                    custom_trades[key] = vals
            if custom_trades:
                organizer_ui.TRADES = custom_trades
                organizer_ui.TRADE_ALIAS_MAP = {
                    alias.upper(): canonical
                    for canonical, aliases in custom_trades.items()
                    for alias in aliases
                }
            result = {"projects": 0, "moved": 0, "errors": 0}
            summary_rx = re.compile(r"'\s*([^']+)\s*':\s*(\d+)\s*moved,\s*(\d+)\s*skipped", re.IGNORECASE)

            def _collector(msg: str, _tag: str = "") -> None:
                m = summary_rx.search(msg)
                if m:
                    result["projects"] += 1
                    result["moved"] += int(m.group(2))
                    result["errors"] += int(m.group(3))

            organizer_ui.run_organiser(project_root, _collector, dry_run=dry, undo_mgr=None)

            if result["projects"] == 0:
                parent = Path(project_root)
                output_upper = {x.upper() for x in organizer_ui.OUTPUT_FOLDERS}
                trade_upper = {x.upper() for x in organizer_ui.TRADES.keys()}
                has_output = any((parent / x).is_dir() for x in organizer_ui.OUTPUT_FOLDERS)
                if has_output:
                    result["projects"] = 1
                else:
                    projects = [
                        p for p in parent.iterdir()
                        if p.is_dir()
                        and p.name.upper() not in output_upper
                        and p.name.upper() not in trade_upper
                    ]
                    result["projects"] = len(projects)
            return result
        except Exception:
            return AdvancedProjectReorganizer(project_root, trades=self.custom_trade_map).run(dry_run=dry)

    def _finish_advanced(self, result: Dict[str, int], dry: bool) -> None:
        self.advanced_run_btn.config(state=tk.NORMAL)
        mode = "DRY RUN — " if dry else ""
        txt  = (f"{mode}Projects: {result['projects']}, "
                f"Files {'to move' if dry else 'moved'}: {result['moved']}, "
                f"Errors: {result['errors']}")
        self.advanced_status_var.set(txt)
        self._set_status(txt, "done")
        self._set_sidebar_status(f"Done: {result['moved']} files in {result['projects']} projects.", "done")
        messagebox.showinfo("Advanced Reorganization",
                            f"{'(DRY RUN) ' if dry else ''}"
                            f"Projects: {result['projects']}\n"
                            f"Files {'would be moved' if dry else 'moved'}: {result['moved']}\n"
                            f"Errors: {result['errors']}")
        self.refresh_folders_list()

    def _finish_advanced_error(self, err: str) -> None:
        self.advanced_run_btn.config(state=tk.NORMAL)
        self.advanced_status_var.set(f"Error: {err}")
        self._finish_error("Advanced Reorganizer", err)

    # ── Browse / folder helpers ───────────────────────────────────────────────

    def browse_folder(self) -> None:
        dlg = FolderPickerDialog(self.root, "Select Working Folder",
                                 self.selected_path.get() or None,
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
                                 })
        self.root.wait_window(dlg)
        if dlg.result:
            self._set_working_folder(dlg.result)

    def pick_file_source_folder(self) -> None:
        dlg = FolderPickerDialog(self.root, "Select File Source Folder",
                                 self.selected_path.get() or None,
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
                                 })
        self.root.wait_window(dlg)
        if dlg.result:
            self._file_source_path = dlg.result
            self.file_source_var.set(dlg.result)
            self.refresh_file_dropdown()

    def refresh_folders_list(self) -> None:
        self.folders_listbox.delete(0, tk.END)
        path = self.selected_path.get()
        if not path:
            return
        self.folders_listbox.insert(tk.END, "Loading folders...")
        token = getattr(self, "_folders_scan_token", 0) + 1
        self._folders_scan_token = token
        Thread(target=self._scan_folders_list_async, args=(path, token), daemon=True).start()

    def _norm_fs_path(self, path: str) -> str:
        try:
            return os.path.normcase(os.path.normpath(str(Path(path))))
        except Exception:
            return os.path.normcase(os.path.normpath(str(path)))

    def _is_network_path(self, path: str) -> bool:
        p = str(path).strip()
        if p.startswith("\\\\"):
            return True
        drive = os.path.splitdrive(p)[0]
        if not drive:
            return False
        root = f"{drive}\\"
        try:
            # 4 == DRIVE_REMOTE
            return ctypes.windll.kernel32.GetDriveTypeW(root) == 4
        except Exception:
            return False

    def _notify_path_unavailable(self, path: str, err: str, context: str) -> None:
        norm = self._norm_fs_path(path)
        now = time.monotonic()
        cache = getattr(self, "_path_warn_cache", {})
        last = cache.get(norm, 0.0)
        # Throttle duplicate warnings for the same path.
        if now - last < 15:
            return
        cache[norm] = now
        self._path_warn_cache = cache

        if self._is_network_path(path):
            msg = (f"{context} could not be loaded.\n\n"
                   f"The network server/drive may be offline or disconnected:\n{path}\n\n"
                   f"Details: {err}")
            messagebox.showwarning("Network Drive Unavailable", msg, parent=self.root)
        else:
            msg = (f"{context} could not be loaded:\n{path}\n\n"
                   f"Details: {err}")
            messagebox.showwarning("Path Unavailable", msg, parent=self.root)

    def _scan_folders_list_async(self, path: str, token: int) -> None:
        max_folders = 5000
        folders: List[str] = []
        truncated = False
        try:
            base = Path(path)
            if not base.exists() or not base.is_dir():
                self.root.after(0, lambda: self._apply_folders_list_async(path, token, [], False, "Invalid folder."))
                return

            for root, dirs, _files in os.walk(base):
                root_p = Path(root)
                dirs.sort(key=lambda x: x.lower())
                for d in dirs:
                    full = str(root_p / d)
                    rel = os.path.relpath(full, str(base))
                    if rel in (".", ""):
                        continue
                    folders.append(rel.replace("\\", "/"))
                    if len(folders) >= max_folders:
                        truncated = True
                        break
                if truncated:
                    break

            folders.sort(key=lambda x: x.lower())
            self.root.after(0, lambda: self._apply_folders_list_async(path, token, folders, truncated, None))
        except Exception as e:
            self.root.after(0, lambda: self._apply_folders_list_async(path, token, [], False, str(e)))

    def _apply_folders_list_async(self, path: str, token: int,
                                  folders: List[str], truncated: bool,
                                  error: Optional[str]) -> None:
        if token != getattr(self, "_folders_scan_token", 0):
            return
        if self._norm_fs_path(path) != self._norm_fs_path(self.selected_path.get()):
            return

        self.folders_listbox.delete(0, tk.END)
        if error:
            logger.error(f"Error refreshing folders: {error}")
            self.folders_listbox.insert(tk.END, "Could not load folders")
            self._set_status(f"Folder list error: {error}", "error")
            self._notify_path_unavailable(path, error, "Folder list")
            return

        if not folders:
            self.folders_listbox.insert(tk.END, "No folders found")
            return

        for f in folders:
            self.folders_listbox.insert(tk.END, f)
        if truncated:
            self.folders_listbox.insert(tk.END, "... (showing first 5000 folders)")

    def add_file_to_folder(self) -> None:
        file_name = self.file_combo_var.get()
        if not file_name or file_name == "No files found in this folder":
            messagebox.showwarning("Select a File", "Please choose a file from the list.")
            return
        sel = self.folders_listbox.curselection()
        if not sel:
            messagebox.showwarning("Select Destination", "Please choose a destination folder.")
            return
        # FIX: strip badge using the unique separator \x00
        raw_folder  = self.folders_listbox.get(sel[0])
        folder_name = raw_folder.split("\x00")[0].strip()
        if folder_name in {"Loading folders...", "No folders found", "Could not load folders"} or folder_name.startswith("..."):
            messagebox.showwarning("Select Destination", "Please choose a valid destination folder.")
            return
        base_path   = self.selected_path.get()
        if not base_path:
            messagebox.showwarning("Select Folder", "Please choose a working folder first.")
            return
        source_dir = self._file_source_path or base_path
        try:
            src  = Path(source_dir) / file_name
            dest_dir = Path(base_path) / Path(folder_name)
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / src.name
            if dest.exists():
                i = 1
                while dest.exists():
                    dest = dest.with_name(f"{src.stem}_{i}{src.suffix}")
                    i += 1
                messagebox.showinfo("Renamed", f"File already exists — saving as: {dest.name}")
            shutil.copy2(str(src), str(dest))
            messagebox.showinfo("Success", f"{file_name} added to {folder_name}.")
            self.refresh_file_dropdown()
            self._update_storage_meter(base_path)
            self._set_status(f"Copied {file_name} → {folder_name}.", "done")
        except Exception as e:
            messagebox.showerror("Error", f"Could not add file: {e}")

    def _get_selected_destination_dir(self) -> Optional[Path]:
        sel = self.folders_listbox.curselection()
        if not sel:
            messagebox.showwarning("Select Destination", "Please choose a destination folder.")
            return None

        raw_folder = self.folders_listbox.get(sel[0])
        folder_name = raw_folder.split("\x00")[0].strip()
        if folder_name in {"Loading folders...", "No folders found", "Could not load folders"} or folder_name.startswith("..."):
            messagebox.showwarning("Select Destination", "Please choose a valid destination folder.")
            return None

        base_path = self.selected_path.get()
        if not base_path:
            messagebox.showwarning("Select Folder", "Please choose a working folder first.")
            return None

        dest_dir = Path(base_path) / Path(folder_name)
        dest_dir.mkdir(parents=True, exist_ok=True)
        return dest_dir

    def _unique_destination_path(self, target: Path) -> Path:
        if not target.exists():
            return target
        i = 1
        while True:
            candidate = target.with_name(f"{target.stem}_{i}{target.suffix}")
            if not candidate.exists():
                return candidate
            i += 1

    def _copy_items_to_destination(self, sources: List[Path], dest_dir: Path, mode: str = "upload") -> None:
        copied_files = 0
        copied_folders = 0
        for src in sources:
            try:
                if not src.exists():
                    continue
                if src.is_dir():
                    dest = self._unique_destination_path(dest_dir / src.name)
                    shutil.copytree(str(src), str(dest))
                    copied_folders += 1
                elif src.is_file():
                    dest = self._unique_destination_path(dest_dir / src.name)
                    shutil.copy2(str(src), str(dest))
                    copied_files += 1
            except Exception:
                continue

        self.refresh_file_dropdown()
        self.refresh_folders_list()
        self._update_storage_meter(self.selected_path.get() or None)
        self._dashboard_refresh_contents_list()
        self._set_status(
            f"{mode.title()} complete: {copied_files} file(s), {copied_folders} folder(s) to {dest_dir.name}.",
            "done",
        )
        messagebox.showinfo(
            "Upload Complete",
            f"Added {copied_files} file(s) and {copied_folders} folder(s) to:\n{dest_dir}",
        )

    def upload_here(self) -> None:
        dest_dir = self._get_selected_destination_dir()
        if not dest_dir:
            return

        start_dir = self._file_source_path or self.selected_path.get() or str(Path.home())
        choice = messagebox.askyesnocancel(
            "Upload",
            "Upload files or a folder?\n\nYes = Files\nNo = Folder\nCancel = Close",
            parent=self.root,
        )
        if choice is None:
            return

        if choice:
            picked = filedialog.askopenfilenames(
                parent=self.root,
                title="Select File(s) to Upload",
                initialdir=start_dir,
            )
            if not picked:
                return
            sources = [Path(p) for p in picked]
        else:
            picked_folder = filedialog.askdirectory(
                parent=self.root,
                title="Select Folder to Upload",
                initialdir=start_dir,
            )
            if not picked_folder:
                return
            sources = [Path(picked_folder)]

        self._copy_items_to_destination(sources, dest_dir, mode="upload")

    def _bind_upload_drop_zone(self) -> None:
        if not hasattr(self, "upload_drop_zone"):
            return

        if not (self._dnd_enabled and DND_FILES):
            self.upload_drop_zone.config(text="Drag-and-drop unavailable. Use UPLOAD button.")
            return

        try:
            self.upload_drop_zone.drop_target_register(DND_FILES)
            self.upload_drop_zone.dnd_bind("<<Drop>>", self._on_upload_drop)
            self.upload_drop_zone.config(text="Drag and drop file/folder here")
        except Exception:
            self.upload_drop_zone.config(text="Drag-and-drop unavailable. Use UPLOAD button.")

    def _parse_dnd_paths(self, data: str) -> List[Path]:
        if not data:
            return []
        try:
            parts = self.root.tk.splitlist(data)
        except Exception:
            parts = re.findall(r"\{[^}]+\}|\S+", data)
        out: List[Path] = []
        for p in parts:
            t = str(p).strip()
            if t.startswith("{") and t.endswith("}"):
                t = t[1:-1]
            if t:
                out.append(Path(t))
        return out

    def _on_upload_drop(self, event) -> str:
        dest_dir = self._get_selected_destination_dir()
        if not dest_dir:
            return "break"
        sources = self._parse_dnd_paths(getattr(event, "data", ""))
        if not sources:
            messagebox.showwarning("Drop Error", "Could not read dropped item(s).")
            return "break"
        self._copy_items_to_destination(sources, dest_dir, mode="drop")
        return "break"

    # â”€â”€ Dashboard Contents â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

    def _dashboard_refresh_contents_list(self) -> None:
        if not hasattr(self, "dash_contents_tree"):
            return
        path = self.selected_path.get()
        self.dash_contents_tree.delete(*self.dash_contents_tree.get_children())
        self._dash_item_map = {}
        if not path:
            return
        self.dash_contents_tree.insert("", tk.END, text="Loading...", values=("", "", ""))
        token = getattr(self, "_dash_contents_scan_token", 0) + 1
        self._dash_contents_scan_token = token
        Thread(target=self._dashboard_scan_contents_async, args=(path, token), daemon=True).start()

    def _dashboard_scan_contents_async(self, path: str, token: int) -> None:
        items: List[Tuple[str, bool, Optional[int], float, Path]] = []
        try:
            base = Path(path)
            if not base.exists() or not base.is_dir():
                self.root.after(0, lambda: self._dashboard_apply_contents_list(path, token, [], "Invalid folder."))
                return
            with os.scandir(base) as it:
                for entry in it:
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                        stat = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    size = None if is_dir else stat.st_size
                    items.append((entry.name, is_dir, size, stat.st_mtime, Path(entry.path)))
            items.sort(key=lambda x: (not x[1], x[0].lower()))
            self.root.after(0, lambda: self._dashboard_apply_contents_list(path, token, items, None))
        except Exception as e:
            self.root.after(0, lambda: self._dashboard_apply_contents_list(path, token, [], str(e)))

    def _dashboard_apply_contents_list(self, path: str, token: int,
                                       items: List[Tuple[str, bool, Optional[int], float, Path]],
                                       error: Optional[str]) -> None:
        if token != getattr(self, "_dash_contents_scan_token", 0):
            return
        if self._norm_fs_path(path) != self._norm_fs_path(self.selected_path.get()):
            return
        if not hasattr(self, "dash_contents_tree"):
            return
        self.dash_contents_tree.delete(*self.dash_contents_tree.get_children())
        self._dash_item_map = {}
        if error:
            self.dash_contents_tree.insert("", tk.END, text="Could not load items", values=("", "", ""))
            logger.error(f"Dashboard contents error: {error}")
            return
        if not items:
            self.dash_contents_tree.insert("", tk.END, text="No items found", values=("", "", ""))
            return
        for name, is_dir, size, mtime, p in items:
            type_label = "Folder" if is_dir else "File"
            size_label = "" if size is None else format_bytes(int(size))
            mod_label = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
            iid = self.dash_contents_tree.insert("", tk.END, text=name,
                                                 values=(type_label, size_label, mod_label))
            self._dash_item_map[iid] = (p, is_dir)

    def _dashboard_open_selected(self, _event=None) -> None:
        if not hasattr(self, "dash_contents_tree"):
            return
        sel = self.dash_contents_tree.selection()
        if not sel:
            return
        path, is_dir = self._dash_item_map.get(sel[0], (None, False))
        if not path:
            return
        if is_dir:
            self._set_working_folder(str(path))
        else:
            self._open_path(path)

    def _dashboard_start_drag(self, event) -> None:
        if not hasattr(self, "dash_contents_tree"):
            return
        tree = self.dash_contents_tree
        row = tree.identify_row(event.y)
        if not row:
            return
        if row not in tree.selection():
            tree.selection_set(row)
        self._dash_drag_paths = []
        self._dash_dragging = False
        self._dash_drag_start = (event.x_root, event.y_root)

    def _dashboard_drag_motion(self, event) -> None:
        if not hasattr(self, "dash_contents_tree"):
            return
        if not self._dash_drag_start:
            return
        dx = abs(event.x_root - self._dash_drag_start[0])
        dy = abs(event.y_root - self._dash_drag_start[1])
        if not self._dash_dragging and (dx < 4 and dy < 4):
            return
        if not self._dash_dragging:
            self._dash_dragging = True
            tree = self.dash_contents_tree
            self._dash_drag_paths = []
            for iid in tree.selection():
                if iid in self._dash_item_map:
                    self._dash_drag_paths.append(self._dash_item_map[iid][0])
        if not self._dash_drag_paths:
            return
        if self._dash_drag_ghost is None:
            self._dash_drag_ghost = tk.Toplevel(self.root)
            self._dash_drag_ghost.overrideredirect(True)
            self._dash_drag_ghost.attributes("-topmost", True)
            label = f"Dragging {len(self._dash_drag_paths)} item(s)"
            tk.Label(self._dash_drag_ghost, text=label, bg=self.warning_color,
                     fg="white", font=("Consolas", 8, "bold"),
                     padx=6, pady=2).pack()
        x = event.x_root + 12
        y = event.y_root + 12
        self._dash_drag_ghost.geometry(f"+{x}+{y}")

    def _dashboard_end_drag(self, event) -> None:
        if self._dash_drag_ghost is not None:
            self._dash_drag_ghost.destroy()
            self._dash_drag_ghost = None
        if not self._dash_dragging:
            self._dash_drag_paths = []
            self._dash_drag_start = None
            return
        if not self._dash_drag_paths:
            self._dash_drag_start = None
            return
        dest = self._dashboard_dest_from_event(event)
        if dest:
            mode = "copy" if self.dashboard_copy_on_drag.get() else "move"
            self._manager_transfer(self._dash_drag_paths, dest, mode=mode)
        self._dash_drag_paths = []
        self._dash_drag_start = None
        self._dash_dragging = False

    def _dashboard_dest_from_event(self, event) -> Optional[Path]:
        target = self.root.winfo_containing(event.x_root, event.y_root)
        if target and hasattr(self, "dash_contents_tree") and self._is_descendant(target, self.dash_contents_tree):
            tree = self.dash_contents_tree
            y = event.y_root - tree.winfo_rooty()
            row = tree.identify_row(y)
            if row and row in self._dash_item_map:
                path, is_dir = self._dash_item_map[row]
                if is_dir:
                    return path
            cur = self.selected_path.get()
            return Path(cur) if cur else None
        if target and hasattr(self, "main_sidebar_tree") and self._is_descendant(target, self.main_sidebar_tree):
            tree = self.main_sidebar_tree
            y = event.y_root - tree.winfo_rooty()
            row = tree.identify_row(y)
            if row and row in self.sidebar_node_paths:
                return self.sidebar_node_paths[row]
            sel = tree.focus()
            if sel and sel in self.sidebar_node_paths:
                return self.sidebar_node_paths[sel]
        return None

    def _dashboard_move_selected(self, copy_only: bool) -> None:
        if not hasattr(self, "dash_contents_tree"):
            return
        sel = list(self.dash_contents_tree.selection())
        if not sel:
            messagebox.showwarning("Select Items", "Please select file(s) or folder(s) to move.")
            return
        sources = []
        for iid in sel:
            if iid in self._dash_item_map:
                sources.append(self._dash_item_map[iid][0])
        if not sources:
            return
        dest = self._dashboard_choose_destination()
        if not dest:
            return
        self._manager_transfer(sources, dest, mode="copy" if copy_only else "move")

    def _dashboard_choose_destination(self) -> Optional[Path]:
        dlg = FolderPickerDialog(self.root, "Select Destination Folder",
                                 self.selected_path.get() or None,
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
                                 })
        self.root.wait_window(dlg)
        return Path(dlg.result) if dlg.result else None

    def _dashboard_copy_selected(self, cut: bool) -> None:
        if not hasattr(self, "dash_contents_tree"):
            return
        sel = list(self.dash_contents_tree.selection())
        if not sel:
            return
        paths = []
        for iid in sel:
            if iid in self._dash_item_map:
                paths.append(self._dash_item_map[iid][0])
        if not paths:
            return
        self._dash_clipboard_paths = paths
        self._dash_clipboard_mode = "move" if cut else "copy"
        action = "Cut" if cut else "Copied"
        self._set_status(f"{action} {len(paths)} item(s) to clipboard.", "info")

    def _dashboard_paste(self) -> None:
        if not self._dash_clipboard_paths:
            messagebox.showinfo("Paste", "Clipboard is empty.")
            return
        dest = self._dashboard_selected_dest_folder()
        if not dest:
            return
        self._manager_transfer(self._dash_clipboard_paths, dest, mode=self._dash_clipboard_mode)
        if self._dash_clipboard_mode == "move":
            self._dash_clipboard_paths = []

    def _dashboard_selected_dest_folder(self) -> Optional[Path]:
        if hasattr(self, "dash_contents_tree"):
            sel = self.dash_contents_tree.selection()
            if sel:
                item = sel[0]
                if item in self._dash_item_map:
                    path, is_dir = self._dash_item_map[item]
                    if is_dir:
                        return path
        cur = self.selected_path.get()
        return Path(cur) if cur else None

    # â”€â”€ File Manager â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

    def _manager_set_source(self) -> None:
        dlg = FolderPickerDialog(self.root, "Select Source Folder",
                                 self.manager_source_var.get() or None,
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
                                 })
        self.root.wait_window(dlg)
        if dlg.result:
            tab = self._manager_get_active_tab()
            if tab and tab.get("path_var"):
                tab["path_var"].set(dlg.result)
                self.manager_source_var.set(dlg.result)
                self._manager_update_tab_label(tab)
                self._manager_refresh_source_list(tab)

    def _manager_set_dest(self) -> None:
        dlg = FolderPickerDialog(self.root, "Select Destination Root",
                                 self.manager_dest_var.get() or None,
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
                                 })
        self.root.wait_window(dlg)
        if dlg.result:
            self.manager_dest_var.set(dlg.result)
            self._manager_refresh_dest_list()

    def _manager_tab_label(self, path: str) -> str:
        if not path:
            return "Tab"
        p = Path(path)
        label = p.name or str(p)
        label = label.replace("\\", "/")
        if len(label) > 18:
            label = label[:15] + "..."
        return label

    def _manager_get_active_tab(self) -> Optional[Dict[str, object]]:
        if not hasattr(self, "manager_source_tabs"):
            return None
        try:
            idx = self.manager_source_tabs.index("current")
        except Exception:
            return None
        if idx < 0 or idx >= len(self._manager_tabs):
            return None
        return self._manager_tabs[idx]

    def _manager_get_tab_by_listbox(self, lb: Optional[tk.Listbox]) -> Optional[Dict[str, object]]:
        if lb is None:
            return None
        return self._manager_tab_by_listbox.get(lb)

    def _manager_update_tab_label(self, tab: Dict[str, object]) -> None:
        if not hasattr(self, "manager_source_tabs"):
            return
        frame = tab.get("frame")
        path_var = tab.get("path_var")
        if not frame or not path_var:
            return
        label = self._manager_tab_label(str(path_var.get()))
        try:
            self.manager_source_tabs.tab(frame, text=f"  {label}  ")
        except Exception:
            pass

    def _manager_add_tab(self, path: Optional[str] = None) -> None:
        if not hasattr(self, "manager_source_tabs"):
            return
        if not path:
            dlg = FolderPickerDialog(self.root, "Select Source Folder",
                                     self.manager_source_var.get() or None,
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
                                     })
            self.root.wait_window(dlg)
            if not dlg.result:
                return
            path = dlg.result
        frame = tk.Frame(self.manager_source_tabs, bg=self.card_bg)
        list_wrap = tk.Frame(frame, bg=self.card_bg)
        list_wrap.pack(fill=tk.BOTH, expand=True)
        sb = tk.Scrollbar(list_wrap)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        lb = tk.Listbox(
            list_wrap, yscrollcommand=sb.set, selectmode=tk.EXTENDED,
            font=("Consolas", 9), bg=self.soft_bg, fg=self.text_dark, relief=tk.FLAT, bd=0,
            highlightthickness=1, highlightbackground=self.border_color,
            selectbackground=self.primary_color, selectforeground="white")
        lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.config(command=lb.yview)
        lb.bind("<Double-Button-1>", self._manager_open_selected)
        lb.bind("<ButtonPress-1>", self._manager_start_drag)
        lb.bind("<B1-Motion>", self._manager_drag_motion)
        lb.bind("<ButtonRelease-1>", self._manager_end_drag)
        lb.bind("<Control-c>", lambda e, _lb=lb: self._manager_copy_selected(False, _lb))
        lb.bind("<Control-x>", lambda e, _lb=lb: self._manager_copy_selected(True, _lb))
        lb.bind("<Control-v>", lambda e: self._manager_paste())
        lb.bind("<Delete>", lambda e, _lb=lb: self._manager_delete_selected(_lb))

        tab = {
            "frame": frame,
            "listbox": lb,
            "path_var": tk.StringVar(value=str(path)),
            "items": [],
        }
        self._manager_tabs.append(tab)
        self._manager_tab_by_listbox[lb] = tab
        self.manager_source_tabs.add(frame, text=f"  {self._manager_tab_label(str(path))}  ")
        self.manager_source_tabs.select(frame)
        self.manager_source_var.set(str(path))
        self._manager_update_tab_label(tab)
        self._manager_refresh_source_list(tab)

    def _manager_close_tab(self) -> None:
        if not hasattr(self, "manager_source_tabs"):
            return
        if len(self._manager_tabs) <= 1:
            return
        try:
            idx = self.manager_source_tabs.index("current")
        except Exception:
            return
        if idx < 0 or idx >= len(self._manager_tabs):
            return
        tab = self._manager_tabs.pop(idx)
        frame = tab.get("frame")
        lb = tab.get("listbox")
        if lb in self._manager_tab_by_listbox:
            del self._manager_tab_by_listbox[lb]
        try:
            if frame is not None:
                self.manager_source_tabs.forget(frame)
                frame.destroy()
        except Exception:
            pass
        self._manager_on_tab_changed()

    def _manager_on_tab_changed(self, _event=None) -> None:
        tab = self._manager_get_active_tab()
        if not tab:
            return
        path_var = tab.get("path_var")
        if path_var:
            self.manager_source_var.set(str(path_var.get()))
        self._manager_source_items = list(tab.get("items", []))
        self.manager_source_list = tab.get("listbox")
        self._manager_refresh_source_list(tab)

    def _manager_go_up(self) -> None:
        tab = self._manager_get_active_tab()
        if not tab or not tab.get("path_var"):
            return
        cur = str(tab["path_var"].get())
        if not cur:
            return
        p = Path(cur)
        parent = p.parent if p.parent != p else p
        if parent.exists():
            tab["path_var"].set(str(parent))
            self.manager_source_var.set(str(parent))
            self._manager_update_tab_label(tab)
            self._manager_refresh_source_list(tab)

    def _manager_refresh_source_list(self, tab: Optional[Dict[str, object]] = None) -> None:
        tab = tab or self._manager_get_active_tab()
        if not tab:
            return
        lb = tab.get("listbox")
        path_var = tab.get("path_var")
        if lb is None or path_var is None:
            return
        path = str(path_var.get()).strip()
        lb.delete(0, tk.END)
        items: List[Tuple[str, Path, bool]] = []
        if not path:
            tab["items"] = items
            return
        try:
            base = Path(path)
            if not base.exists() or not base.is_dir():
                lb.insert(tk.END, "Invalid source folder")
                tab["items"] = items
                return
            entries = []
            with os.scandir(base) as it:
                for entry in it:
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        continue
                    entries.append((entry.name, is_dir, Path(entry.path)))
            entries.sort(key=lambda x: (not x[1], x[0].lower()))
            for name, is_dir, p in entries:
                label = f"[DIR] {name}" if is_dir else f"      {name}"
                lb.insert(tk.END, label)
                items.append((label, p, is_dir))
            tab["items"] = items
            if tab == self._manager_get_active_tab():
                self.manager_source_var.set(path)
                self._manager_source_items = items
                self.manager_source_list = lb
                self._manager_update_tab_label(tab)
        except Exception as e:
            lb.insert(tk.END, "Could not load items")
            logger.error(f"Manager source list error: {e}")

    def _manager_refresh_dest_list(self) -> None:
        if not hasattr(self, "manager_dest_list"):
            return
        self.manager_dest_list.delete(0, tk.END)
        path = self.manager_dest_var.get().strip()
        if not path:
            return
        self.manager_dest_list.insert(tk.END, "Loading folders...")
        token = getattr(self, "_manager_dest_scan_token", 0) + 1
        self._manager_dest_scan_token = token
        Thread(target=self._manager_scan_dest_async, args=(path, token), daemon=True).start()

    def _manager_scan_dest_async(self, path: str, token: int) -> None:
        max_folders = 5000
        folders: List[str] = []
        truncated = False
        try:
            base = Path(path)
            if not base.exists() or not base.is_dir():
                self.root.after(0, lambda: self._manager_apply_dest_list(path, token, [], False, "Invalid folder."))
                return
            for root, dirs, _files in os.walk(base):
                root_p = Path(root)
                dirs.sort(key=lambda x: x.lower())
                for d in dirs:
                    full = str(root_p / d)
                    rel = os.path.relpath(full, str(base))
                    if rel in (".", ""):
                        continue
                    folders.append(rel.replace("\\", "/"))
                    if len(folders) >= max_folders:
                        truncated = True
                        break
                if truncated:
                    break
            folders.sort(key=lambda x: x.lower())
            self.root.after(0, lambda: self._manager_apply_dest_list(path, token, folders, truncated, None))
        except Exception as e:
            self.root.after(0, lambda: self._manager_apply_dest_list(path, token, [], False, str(e)))

    def _manager_apply_dest_list(self, path: str, token: int,
                                 folders: List[str], truncated: bool,
                                 error: Optional[str]) -> None:
        if token != getattr(self, "_manager_dest_scan_token", 0):
            return
        if self._norm_fs_path(path) != self._norm_fs_path(self.manager_dest_var.get()):
            return
        self.manager_dest_list.delete(0, tk.END)
        self._manager_dest_items = []
        if error:
            self.manager_dest_list.insert(tk.END, "Could not load folders")
            logger.error(f"Manager dest list error: {error}")
            return
        base = Path(path)
        self.manager_dest_list.insert(tk.END, "[ROOT]")
        self._manager_dest_items.append(("[ROOT]", base))
        for f in folders:
            self.manager_dest_list.insert(tk.END, f)
            self._manager_dest_items.append((f, base / Path(f)))
        if truncated:
            self.manager_dest_list.insert(tk.END, "... (showing first 5000 folders)")

    def _manager_open_selected(self, event=None) -> None:
        lb = getattr(event, "widget", None) if event is not None else None
        tab = self._manager_get_tab_by_listbox(lb) or self._manager_get_active_tab()
        if not tab:
            return
        lb = tab.get("listbox")
        items = tab.get("items", [])
        if lb is None:
            return
        sel = lb.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx >= len(items):
            return
        _label, path, is_dir = items[idx]
        if is_dir and path.exists():
            tab["path_var"].set(str(path))
            self.manager_source_var.set(str(path))
            self._manager_update_tab_label(tab)
            self._manager_refresh_source_list(tab)

    def _manager_set_dest_from_selection(self, _event=None) -> None:
        if not hasattr(self, "manager_dest_list"):
            return
        sel = self.manager_dest_list.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx >= len(self._manager_dest_items):
            return
        _label, path = self._manager_dest_items[idx]
        if path.exists():
            self.manager_dest_var.set(str(path))
            self._manager_refresh_dest_list()

    def _manager_start_drag(self, event) -> None:
        lb = getattr(event, "widget", None)
        tab = self._manager_get_tab_by_listbox(lb) or self._manager_get_active_tab()
        if not tab:
            return
        lb = tab.get("listbox")
        items = tab.get("items", [])
        if lb is None:
            return
        index = lb.nearest(event.y)
        if index < 0 or index >= lb.size():
            return
        if index not in lb.curselection():
            lb.selection_clear(0, tk.END)
            lb.selection_set(index)
        sel = list(lb.curselection())
        self._manager_drag_paths = []
        for i in sel:
            if i < len(items):
                self._manager_drag_paths.append(items[i][1])

    def _manager_drag_motion(self, event) -> None:
        if not self._manager_drag_paths:
            return
        if self._manager_drag_ghost is None:
            self._manager_drag_ghost = tk.Toplevel(self.root)
            self._manager_drag_ghost.overrideredirect(True)
            self._manager_drag_ghost.attributes("-topmost", True)
            label = f"Dragging {len(self._manager_drag_paths)} item(s)"
            tk.Label(self._manager_drag_ghost, text=label, bg=self.warning_color,
                     fg="white", font=("Consolas", 8, "bold"),
                     padx=6, pady=2).pack()
        x = event.x_root + 12
        y = event.y_root + 12
        self._manager_drag_ghost.geometry(f"+{x}+{y}")

    def _manager_end_drag(self, event) -> None:
        if self._manager_drag_ghost is not None:
            self._manager_drag_ghost.destroy()
            self._manager_drag_ghost = None
        if not self._manager_drag_paths:
            return
        target = self.root.winfo_containing(event.x_root, event.y_root)
        dest_dir = None
        if target and self._is_descendant(target, getattr(self, "manager_dest_tree", None)):
            dest_dir = self._manager_dest_from_tree_event(event)
        elif target and self._is_descendant(target, getattr(self, "manager_dest_list", None)):
            dest_dir = self._manager_dest_from_event(event)
        if dest_dir:
            mode = "copy" if self.manager_copy_on_drag.get() else "move"
            self._manager_transfer(self._manager_drag_paths, dest_dir, mode=mode)
        self._manager_drag_paths = []

    def _manager_dest_from_event(self, event) -> Optional[Path]:
        if not hasattr(self, "manager_dest_list"):
            return None
        lb = self.manager_dest_list
        y = event.y_root - lb.winfo_rooty()
        if y < 0:
            y = 0
        index = lb.nearest(y)
        if index < 0 or index >= len(self._manager_dest_items):
            dest_root = self.manager_dest_var.get().strip()
            return Path(dest_root) if dest_root else None
        return self._manager_dest_items[index][1]

    def _manager_dest_from_tree_event(self, event) -> Optional[Path]:
        if not hasattr(self, "manager_dest_tree"):
            return None
        tree = self.manager_dest_tree
        try:
            y = event.y_root - tree.winfo_rooty()
            item = tree.identify_row(y)
        except Exception:
            item = ""
        if item:
            return self._manager_dest_tree_paths.get(item)
        sel = tree.selection()
        if sel:
            return self._manager_dest_tree_paths.get(sel[0])
        return None

    def _manager_refresh_dest_tree(self) -> None:
        if not hasattr(self, "manager_dest_tree"):
            return
        self.manager_dest_tree.delete(*self.manager_dest_tree.get_children())
        self._manager_dest_tree_paths = {}
        roots = []
        if os.name == "nt":
            roots = get_available_drives()
        else:
            roots = ["/"]
        for root in roots:
            node = self.manager_dest_tree.insert("", tk.END, text=root)
            self._manager_dest_tree_paths[node] = Path(root)
            if self._manager_tree_has_subdirs(Path(root)):
                self.manager_dest_tree.insert(node, tk.END, text="...")

    def _manager_tree_has_subdirs(self, path: Path) -> bool:
        try:
            with os.scandir(path) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            return True
                    except OSError:
                        continue
        except Exception:
            pass
        return False

    def _manager_tree_open_node(self, _event=None) -> None:
        if not hasattr(self, "manager_dest_tree"):
            return
        selected = self.manager_dest_tree.focus()
        if not selected:
            return
        base_path = self._manager_dest_tree_paths.get(selected)
        if not base_path:
            return
        children = self.manager_dest_tree.get_children(selected)
        if len(children) == 1 and self.manager_dest_tree.item(children[0], "text") == "...":
            self.manager_dest_tree.delete(children[0])
            try:
                subdirs = sorted([p for p in base_path.iterdir() if p.is_dir()],
                                 key=lambda p: p.name.lower())
            except Exception:
                subdirs = []
            for sub in subdirs[:200]:
                child = self.manager_dest_tree.insert(selected, tk.END, text=sub.name)
                self._manager_dest_tree_paths[child] = sub
                if self._manager_tree_has_subdirs(sub):
                    self.manager_dest_tree.insert(child, tk.END, text="...")

    def _manager_tree_select_node(self, _event=None) -> None:
        if not hasattr(self, "manager_dest_tree"):
            return
        selected = self.manager_dest_tree.focus()
        if not selected:
            return
        path = self._manager_dest_tree_paths.get(selected)
        if path and path.exists() and path.is_dir():
            self.manager_dest_var.set(str(path))
            self._manager_refresh_dest_list()

    def _manager_copy_selected(self, cut: bool, lb: Optional[tk.Listbox] = None) -> None:
        tab = self._manager_get_tab_by_listbox(lb) or self._manager_get_active_tab()
        if not tab:
            return
        lb = lb or tab.get("listbox")
        items = tab.get("items", [])
        if lb is None:
            return
        sel = list(lb.curselection())
        if not sel:
            messagebox.showwarning("Select Items", "Please select file(s) or folder(s) to copy.")
            return
        paths = []
        for i in sel:
            if i < len(items):
                paths.append(items[i][1])
        self._manager_clipboard_paths = paths
        self._manager_clipboard_mode = "move" if cut else "copy"
        action = "Cut" if cut else "Copied"
        self._set_status(f"{action} {len(paths)} item(s) to clipboard.", "info")

    def _manager_paste(self) -> None:
        if not self._manager_clipboard_paths:
            messagebox.showinfo("Paste", "Clipboard is empty.")
            return
        dest = self._manager_get_selected_dest()
        if not dest:
            return
        self._manager_transfer(self._manager_clipboard_paths, dest, mode=self._manager_clipboard_mode)
        if self._manager_clipboard_mode == "move":
            self._manager_clipboard_paths = []

    def _manager_move_selected(self, copy_only: bool) -> None:
        tab = self._manager_get_active_tab()
        if not tab:
            return
        lb = tab.get("listbox")
        items = tab.get("items", [])
        if lb is None:
            return
        sel = list(lb.curselection())
        if not sel:
            messagebox.showwarning("Select Items", "Please select file(s) or folder(s) to move.")
            return
        sources = []
        for i in sel:
            if i < len(items):
                sources.append(items[i][1])
        dest = self._manager_get_selected_dest()
        if not dest:
            return
        self._manager_transfer(sources, dest, mode="copy" if copy_only else "move")

    def _manager_delete_selected(self, lb: Optional[tk.Listbox] = None) -> None:
        tab = self._manager_get_tab_by_listbox(lb) or self._manager_get_active_tab()
        if not tab:
            return
        lb = lb or tab.get("listbox")
        items = tab.get("items", [])
        if lb is None:
            return
        sel = list(lb.curselection())
        if not sel:
            messagebox.showwarning("Select Items", "Please select file(s) or folder(s) to delete.")
            return
        paths: List[Path] = []
        for i in sel:
            if i < len(items):
                paths.append(items[i][1])
        if not paths:
            return
        if not messagebox.askyesno(
            "Confirm Delete",
            f"Permanently delete {len(paths)} item(s)?\n\nThis cannot be undone.",
        ):
            return
        deleted = 0
        errors = 0
        for p in paths:
            try:
                if not p.exists():
                    continue
                if p.is_dir():
                    shutil.rmtree(str(p))
                else:
                    p.unlink()
                deleted += 1
            except Exception as e:
                logger.error(f"Manager delete error: {e}")
                errors += 1
        self._manager_refresh_source_list()
        self._manager_refresh_dest_list()
        self.refresh_folders_list()
        self.refresh_file_dropdown()
        self._update_storage_meter(self.selected_path.get() or None)
        self._dashboard_refresh_contents_list()
        self._set_status(
            f"Deleted {deleted} item(s)." if errors == 0 else f"Deleted {deleted} item(s) with {errors} error(s).",
            "done" if errors == 0 else "error",
        )

    def _manager_get_selected_dest(self) -> Optional[Path]:
        if hasattr(self, "manager_dest_tree"):
            sel_tree = self.manager_dest_tree.selection()
            if sel_tree:
                path = self._manager_dest_tree_paths.get(sel_tree[0])
                if path:
                    return path
        if hasattr(self, "manager_dest_list"):
            sel = self.manager_dest_list.curselection()
            if sel and sel[0] < len(self._manager_dest_items):
                return self._manager_dest_items[sel[0]][1]
        dest_root = self.manager_dest_var.get().strip()
        return Path(dest_root) if dest_root else None

    def _manager_transfer(self, sources: List[Path], dest_dir: Path, mode: str = "move") -> None:
        if not sources:
            return
        if not dest_dir:
            messagebox.showwarning("Destination", "Please select a destination folder.")
            return
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            messagebox.showerror("Destination Error", f"Could not access destination:\n{e}")
            return

        moved = 0
        skipped = 0
        errors = 0
        for src in sources:
            try:
                if not src.exists():
                    skipped += 1
                    continue
                if self._norm_fs_path(str(dest_dir)) == self._norm_fs_path(str(src.parent)) and mode == "move":
                    skipped += 1
                    continue
                if src.is_dir() and self._is_subpath(dest_dir, src):
                    skipped += 1
                    continue
                target = self._unique_destination_path(dest_dir / src.name)
                if mode == "copy":
                    if src.is_dir():
                        shutil.copytree(str(src), str(target))
                    else:
                        shutil.copy2(str(src), str(target))
                else:
                    shutil.move(str(src), str(target))
                    self._undo_records.append((target, src))
                moved += 1
            except Exception as e:
                logger.error(f"Manager transfer error: {e}")
                errors += 1

        self._manager_refresh_source_list()
        self._manager_refresh_dest_list()
        self.refresh_folders_list()
        self.refresh_file_dropdown()
        self._update_storage_meter(self.selected_path.get() or None)
        self._dashboard_refresh_contents_list()
        action = "Copied" if mode == "copy" else "Moved"
        self._set_status(f"{action} {moved} item(s) to {dest_dir}.", "done" if errors == 0 else "error")
        messagebox.showinfo(
            "Transfer Complete",
            f"{action}: {moved}\nSkipped: {skipped}\nErrors: {errors}\n\nDestination:\n{dest_dir}",
        )

    def _is_subpath(self, child: Path, parent: Path) -> bool:
        try:
            child_n = self._norm_fs_path(str(child))
            parent_n = self._norm_fs_path(str(parent))
            return os.path.commonpath([child_n, parent_n]) == parent_n
        except Exception:
            return False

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

        use_trades = getattr(self, "auto_trade_var", None) and self.auto_trade_var.get()
        if use_trades and hasattr(self, "_trade_selected") and self._trade_selected:
            trades = [t for t, v in self._trade_selected.items() if v.get()]
        elif use_trades:
            trades = list(self.custom_trade_map.keys()) or [
                "ARCHITECTURAL", "STRUCTURAL", "MECHANICAL",
                "ELECTRICAL", "PLUMBING", "FIRE PROTECTION"]
        else:
            trades = []

        extra_folders: List[str] = list(getattr(self, "_extra_folders", []))

        try:
            new_path.mkdir(parents=True)
            today        = datetime.now().strftime("%y%m%d")
            takeoff_name = AdvancedProjectReorganizer.TAKEOFF_FOLDER_NAME

            structure: Dict[str, Dict] = {}
            if trades:
                structure["DRAWINGS"]   = {t: [today] for t in trades}
                structure[takeoff_name] = {t: [today] for t in trades}
            structure["COST PLAN"] = {"DRAFTS": [], "SUBMITTED": []}

            for head, sub_dict in structure.items():
                head_p = new_path / head
                head_p.mkdir(exist_ok=True)
                for sub, items in sub_dict.items():
                    sub_p = head_p / sub
                    sub_p.mkdir(exist_ok=True)
                    for item in items:
                        (sub_p / item).mkdir(exist_ok=True)

            for ef in extra_folders:
                (new_path / ef).mkdir(exist_ok=True)

            self.custom_folder_entry.delete(0, tk.END)
            self.preview_label.config(text="")
            self.refresh_folders_list()
            self.root.after(200, self.refresh_dashboard)
            self._set_status(f"Project folder '{folder_name}' created.", "done")

            trade_list = "\n".join(f"    • {t}" for t in trades) if trades else "    (none — auto-create disabled)"
            extra_list = "\n".join(f"    • {f}" for f in extra_folders) if extra_folders else "    (none)"
            messagebox.showinfo("Folder Created",
                f"✅  '{folder_name}' created.\n\n"
                f"Trades included:\n{trade_list}\n\n"
                f"Extra subfolders:\n{extra_list}")
        except PermissionError:
            messagebox.showerror("Permission Denied", "No permission to create folder here.")
        except Exception as e:
            messagebox.showerror("Error", str(e))

    # ── File preview ──────────────────────────────────────────────────────────

    def refresh_file_dropdown(self) -> None:
        source = self._file_source_path or self.selected_path.get()
        if not source:
            self.file_combo["values"] = []
            self.file_combo_var.set("")
            self.file_preview_meta_var.set("No source folder selected.")
            self._set_file_preview_body("")
            return
        try:
            files = sorted(item.name for item in Path(source).iterdir() if item.is_file())
            self.file_combo["values"] = files or ["No files found"]
            self.file_combo_var.set(files[0] if files else "No files found")
            self.file_source_var.set(source)
            self._update_file_preview()
        except Exception as e:
            logger.error(f"Error listing files: {e}")
            self.file_preview_meta_var.set("Could not list files.")
            self._set_file_preview_body("")

    def _set_file_preview_body(self, text: str) -> None:
        self.file_preview_text.config(state=tk.NORMAL)
        self.file_preview_text.delete("1.0", tk.END)
        self.file_preview_text.insert("1.0", text or "No preview available.")
        self.file_preview_text.config(state=tk.DISABLED)

    def _update_file_preview(self, _event=None) -> None:
        file_name = self.file_combo_var.get().strip()
        source    = self._file_source_path or self.selected_path.get()
        if not source or not file_name or file_name in ("No files found", "No files found in this folder"):
            self.file_preview_meta_var.set("Select a file to preview.")
            self._set_file_preview_body("")
            return
        fp = Path(source) / file_name
        if not fp.exists() or not fp.is_file():
            self.file_preview_meta_var.set("File not available.")
            self._set_file_preview_body("")
            return
        try:
            stat = fp.stat()
            ext  = fp.suffix.lower() or "(none)"
            mod  = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %I:%M %p")
            self.file_preview_meta_var.set(
                f"Type: {ext}   Size: {format_bytes(stat.st_size)}   Modified: {mod}")
            text_exts = {".txt", ".log", ".csv", ".json", ".xml", ".html", ".css",
                         ".js", ".py", ".md", ".ini", ".yaml", ".yml"}
            if ext in text_exts and stat.st_size <= 2 * 1024 * 1024:
                with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                    snippet = fh.read(1800).strip()
                self._set_file_preview_body(snippet or "(empty)")
            elif ext in (".pdf", ".docx", ".xlsx", ".xlsm", ".xltx", ".xltm"):
                self._preview_request_id += 1
                req = self._preview_request_id
                self._set_file_preview_body(f"Loading {ext.upper()} preview…")
                Thread(target=self._load_preview_async,
                       args=(fp, ext, req), daemon=True).start()
            else:
                self._set_file_preview_body("No preview for this file type.")
        except Exception as e:
            self.file_preview_meta_var.set("Could not load preview.")
            self._set_file_preview_body(str(e))

    def _load_preview_async(self, fp: Path, ext: str, req: int) -> None:
        try:
            if ext == ".pdf":
                body = self._preview_pdf(fp)
            elif ext == ".docx":
                body = self._preview_docx(fp)
            elif ext in {".xlsx", ".xlsm", ".xltx", ".xltm"}:
                body = self._preview_xlsx(fp)
            else:
                body = "Preview not available."
        except Exception as e:
            body = f"Preview error: {e}"
        self.root.after(0, lambda: self._finish_preview_async(req, body))

    def _finish_preview_async(self, req: int, body: str) -> None:
        if req == self._preview_request_id:
            self._set_file_preview_body(body)

    def _preview_pdf(self, fp: Path) -> str:
        try:
            from PyPDF2 import PdfReader
            reader = PdfReader(fp)
            chunks = []
            for page in reader.pages[:2]:
                txt = (page.extract_text() or "").strip()
                if txt:
                    chunks.append(txt)
            return ("\n\n--- Page Break ---\n\n".join(chunks)[:2800]
                    if chunks else "No readable text found.")
        except ImportError:
            return "PDF preview requires PyPDF2."
        except Exception as e:
            return f"Could not read PDF: {e}"

    def _preview_docx(self, fp: Path) -> str:
        try:
            from docx import Document
            doc   = Document(fp)
            lines = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
            return "\n".join(lines[:30])[:2800] if lines else "No text found."
        except ImportError:
            return "DOCX preview requires python-docx."
        except Exception as e:
            return f"Could not read DOCX: {e}"

    def _preview_xlsx(self, fp: Path) -> str:
        try:
            from openpyxl import load_workbook
            wb   = load_workbook(filename=fp, read_only=True, data_only=True)
            ws   = wb[wb.sheetnames[0]]
            rows = [f"Sheet: {ws.title}"]
            for row in ws.iter_rows(max_row=20, max_col=8, values_only=True):
                vals = [str(v) if v is not None else "" for v in row]
                if any(vals):
                    rows.append(" | ".join(vals))
            wb.close()
            return "\n".join(rows)[:2800] if len(rows) > 1 else "No data found."
        except ImportError:
            return "XLSX preview requires openpyxl."
        except Exception as e:
            return f"Could not read XLSX: {e}"


# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    if TkinterDnD:
        try:
            root = TkinterDnD.Tk()
        except Exception:
            root = tk.Tk()
    else:
        root = tk.Tk()
    app  = FileOrganizerGUI(root)
    root.mainloop()

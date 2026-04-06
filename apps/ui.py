import os
import shutil
import re
import threading
import json
import sys
import ctypes
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from datetime import datetime
from typing import Optional

try:
    import pandas as pd
    PANDAS_OK = True
except ImportError:
    PANDAS_OK = False

try:
    from docx import Document
    DOCX_OK = True
except ImportError:
    DOCX_OK = False

try:
    from PyPDF2 import PdfReader
    PDF_OK = True
except ImportError:
    PDF_OK = False

try:
    from PIL import Image
    import pytesseract
    OCR_OK = True
except ImportError:
    OCR_OK = False


def _resolve_app_icon() -> Optional[Path]:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    ico_path = base / "ico" / "FILER.ico"
    return ico_path if ico_path.exists() else None


def _apply_window_icon(window: tk.Misc) -> None:
    ico_path = _resolve_app_icon()
    if not ico_path:
        return
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NQSTVFILER.UI")
        except Exception:
            pass
    try:
        window.iconbitmap(default=str(ico_path))
    except Exception:
        pass

    if os.name == "nt":
        try:
            user32 = ctypes.windll.user32
            hwnd = window.winfo_id()
            WM_SETICON = 0x0080
            ICON_SMALL = 0
            ICON_BIG = 1
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010

            hicon_small = user32.LoadImageW(
                0, str(ico_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE
            )
            hicon_big = user32.LoadImageW(
                0, str(ico_path), IMAGE_ICON, 32, 32, LR_LOADFROMFILE
            )
            if hicon_small:
                user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_small)
                setattr(window, "_hicon_small", hicon_small)
            if hicon_big:
                user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_big)
                setattr(window, "_hicon_big", hicon_big)
        except Exception:
            pass

# ══════════════════════════════════════════════════════════════════
#  TARGET STRUCTURE
# ══════════════════════════════════════════════════════════════════

TAKEOFF_FOLDER_NAME = "TAKE OFF SHEETS, EXCEL + PLANSWIFT - BLUE BEAM"
OTHER_FOLDER_NAME   = "0. OTHER FILES"

# ── Expanded trade aliases ─────────────────────────────────────────
TRADES = {
    "ARCHITECTURAL":   [
        "ARCHITECTURAL", "ARCHITECTURE", "ARCH", "AR", "A", "ARCHITECTURAL WORKS",
        "ARCHITECTURAL DRAWINGS", "FACADE", "CLADDING", "FINISHES",
        "INTERIOR", "INTERIOR DESIGN", "ID", "FITOUT", "FIT OUT",
        "FIT-OUT", "DOORS", "WINDOWS", "CURTAIN WALL", "ROOFING",
        "WATERPROOFING", "TILES", "TILING", "CEILING", "PARTITION",
        "GLASS", "GLAZING"
    ],
    "STRUCTURAL":      [
        "STRUCTURAL", "STRUCTURE", "STRUC", "STR", "STRUCTURAL WORKS", "STRUCTURAL DRAWINGS", "CIVIL", "CIVIL WORKS", "CIVILS", "FOUNDATION", "FOUNDATIONS", "CONCRETE", "REINFORCED CONCRETE", "RC", "STEEL", "STEELWORK", "STEEL STRUCTURE", "PILING", "EARTHWORKS", "EXCAVATION", "DRAINAGE", "RETAINING WALL", "SUBSTRUCTURE", "SUPERSTRUCTURE", "SLAB", "COLUMN", "BEAM", "BRICKWORK", "MASONRY", "C&S", "CIVIL & STRUCTURAL", "S", "SS", "CW", "R", "REINFORCEMENT"
    ],
    "MECHANICAL":      [
        "MECHANICAL", "MECHANICAL WORKS", "MECH", "HVAC", "HEATING VENTILATION", "AIR CONDITIONING", "AIRCON", "AIR-CONDITIONING", "VENTILATION", "DUCTWORK", "CHILLER", "AHU", "FCU", "VAV", "COOLING", "REFRIGERATION", "BMS", "BUILDING MANAGEMENT", "M&E", "M & E", "MECHANICAL & ELECTRICAL", "MECHANICAL AND ELECTRICAL", "ME", "M"
    ],
    "ELECTRICAL":      [
        "ELECTRICAL", "ELECTRICAL WORKS", "ELEC", "ELECT", "POWER", "LIGHTING", "LV", "LOW VOLTAGE", "HV", "HIGH VOLTAGE", "MV", "MEDIUM VOLTAGE", "SWITCHGEAR", "TRANSFORMER", "DISTRIBUTION BOARD", "DB", "CABLE", "CABLING", "TRUNKING", "ELV", "EXTRA LOW VOLTAGE", "IT", "DATA", "COMMUNICATION", "SECURITY", "CCTV", "ACCESS CONTROL", "PA SYSTEM", "FIRE ALARM", "EARTHING", "LIGHTNING PROTECTION", "EE", "ELECTRONICS"
    ],
    "PLUMBING":        [
        "PLUMBING", "PLUMBING WORKS", "PLUM", "PLMBG", "SANITARY", "SANITARY WORKS", "DRAINAGE", "SEWERAGE", "WATER SUPPLY", "COLD WATER", "HOT WATER", "WATER TANK", "PUMP", "PUMPING", "PIPES", "PIPING", "PIPEWORK", "FOUL WATER", "WASTE WATER", "STORM WATER", "STORMWATER", "GAS", "GAS WORKS", "MEDICAL GAS", "COMPRESSED AIR", "D", "W", "P"
    ],
    "FIRE PROTECTION": [
        "FIRE PROTECTION", "FIRE PROT", "FIRE", "FP",
        "SPRINKLER", "SPRINKLERS", "FIRE SPRINKLER", "FIRE SPRINKLERS",
        "FIRE SUPPRESSION", "FIRE FIGHTING", "FIREFIGHTING",
        "FIRE HYDRANT", "HOSE REEL", "DELUGE", "FM200",
        "FIRE SUPPRESSION SYSTEM", "FSS", "WET RISER", "DRY RISER"
    ],
}

# Build alias map — longest alias first to prevent partial matches
TRADE_ALIAS_MAP: dict = {}
for _c, _al in TRADES.items():
    for _a in _al:
        TRADE_ALIAS_MAP[_a.upper()] = _c

OUTPUT_FOLDERS     = {"DRAWINGS", TAKEOFF_FOLDER_NAME, "COST PLAN", "ZIP", OTHER_FOLDER_NAME}
TAKEOFF_KEYWORDS   = ["TAKEOFF", "PLANSWIFT", "BLUEBEAM", "TAKE OFF", "MTO",
                      "TAKE-OFF", "BILL OF MATERIAL", "MATERIAL LIST", "QUANTITY"]
TAKEOFF_EXTENSIONS = {".xlsx", ".xls", ".psw", ".pln"}

DRAWING_EXTENSIONS = {".pdf", ".dwg", ".dxf", ".rvt", ".rfa", ".nwd",
                      ".ifc", ".skp", ".3dm", ".jpg", ".jpeg", ".png",
                      ".tif", ".tiff", ".bmp"}

COST_KEYWORDS = [
    "COST PLAN", "COST ESTIMATE", "BILL OF QUANTITIES", "BOQ", "BQ",
    "BUDGET ESTIMATE", "PRICING", "RATES", "UNIT RATE", "RATE SCHEDULE",
    "QUOTATION", "TENDER", "VALUATION", "BREAKDOWN OF COST",
    "SUMMARY OF COST", "COST SUMMARY", "ESTIMATE", "BUDGET",
    "PRICE LIST", "SCHEDULE OF RATES", "CONTRACT SUM", "FINAL ACCOUNT",
    "VARIATION", "INTERIM PAYMENT", "PAYMENT CERTIFICATE",
]

COST_FILENAME_KEYWORDS = [
    "COST PLAN", "BOQ", "BQ", "BUDGET", "ESTIMATE", "QUOTATION",
    "TENDER", "VALUATION", "PRICING", "RATE SCHEDULE", "CONTRACT SUM",
    "FINAL ACCOUNT", "VARIATION ORDER", "VO",
]

SUBMITTED_KEYWORDS = ["SUBMITTED", "SUBMISSION", "ISSUED", "FINAL", "APPROVED"]
MAX_FILE_SIZE_MB   = 50

DRAWING_CONTENT_KEYWORDS = [
    "DRAWING NO", "DWG NO", "SHEET NO", "REVISION", "SCALE",
    "DRAWN BY", "CHECKED BY", "APPROVED BY", "PROJECT NO",
    "DRAWING TITLE", "FLOOR PLAN", "ELEVATION", "SECTION",
    "DETAIL", "SITE PLAN", "AS BUILT", "GENERAL ARRANGEMENT",
    "NORTH ARROW", "LEGEND", "NOTES", "KEYNOTES",
]

# ── Undo log path ──────────────────────────────────────────────────
UNDO_LOG_PATH = Path.home() / ".project_organizer_undo.json"


# ══════════════════════════════════════════════════════════════════
#  UNDO MANAGER
# ══════════════════════════════════════════════════════════════════

class UndoManager:
    """Tracks file moves so they can be reversed."""

    def __init__(self):
        self.sessions: list = []           # list of session dicts
        self._current: dict | None = None  # active session

    def start_session(self, label: str):
        self._current = {"label": label,
                         "ts": datetime.now().isoformat(timespec="seconds"),
                         "moves": []}       # [{src, dst}]
        self.sessions.append(self._current)
        self._persist()

    def record(self, src: str, dst: str):
        if self._current is not None:
            self._current["moves"].append({"src": str(src), "dst": str(dst)})

    def end_session(self):
        self._persist()
        self._current = None

    def _persist(self):
        try:
            data = [{"label": s["label"], "ts": s["ts"],
                     "moves": s["moves"]} for s in self.sessions[-20:]]
            UNDO_LOG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def load(self):
        try:
            if UNDO_LOG_PATH.exists():
                data = json.loads(UNDO_LOG_PATH.read_text(encoding="utf-8"))
                self.sessions = data
        except Exception:
            self.sessions = []

    def undo_session(self, session_index: int, log_fn) -> tuple[int, int]:
        """Reverse all moves in a session. Returns (restored, failed)."""
        if session_index < 0 or session_index >= len(self.sessions):
            log_fn("  ✘  Invalid session index.", "err")
            return 0, 0

        session = self.sessions[session_index]
        moves   = session.get("moves", [])
        restored = failed = 0

        # Reverse order so nested folders work correctly
        for move in reversed(moves):
            src = Path(move["src"])
            dst = Path(move["dst"])
            if not dst.exists():
                log_fn(f"  ⚠  Already gone: {dst.name}", "warn")
                failed += 1
                continue
            try:
                src.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(dst), str(src))
                log_fn(f"  ↩  Restored: {dst.name} → {src.parent}", "ok")
                restored += 1
            except Exception as e:
                log_fn(f"  ✘  Could not restore '{dst.name}': {e}", "err")
                failed += 1

        # Remove session after undo
        self.sessions.pop(session_index)
        self._persist()
        return restored, failed


_undo_mgr = UndoManager()


# ══════════════════════════════════════════════════════════════════
#  Detection helpers
# ══════════════════════════════════════════════════════════════════

def is_date_folder(name: str) -> bool:
    return bool(
        re.search(r"\d{1,4}[-_/\.]\d{1,2}[-_/\.]\d{1,4}", name)
        or re.fullmatch(r"\d{4,8}", name)
        or re.search(r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)",
                     name, re.IGNORECASE)
    )


def detect_trade(text: str):
    """
    Detect trade from text.  Returns canonical trade name or None.
    Strategy:
      1. Try exact whole-word match for each alias (longest first)
      2. Try fuzzy prefix match for partial words (e.g. "ELEC" inside "ELECTRICAL")
    """
    up = text.upper()

    # ── Pass 1: whole-word matches, longest alias first ────────────
    for alias in sorted(TRADE_ALIAS_MAP, key=len, reverse=True):
        if re.search(rf"(?<![A-Z]){re.escape(alias)}(?![A-Z])", up):
            return TRADE_ALIAS_MAP[alias]

    # ── Pass 2: substring match for short codes (3–4 chars) ───────
    SHORT_CODES = {
        "ARCH": "ARCHITECTURAL",
        "STRUC": "STRUCTURAL",
        "STR": "STRUCTURAL",
        "MECH": "MECHANICAL",
        "HVAC": "MECHANICAL",
        "ELEC": "ELECTRICAL",
        "ELECT": "ELECTRICAL",
        "PLUM": "PLUMBING",
        "PLMBG": "PLUMBING",
        "FP": "FIRE PROTECTION",
        "M&E": "MECHANICAL",
        "C&S": "STRUCTURAL",
    }
    for code, trade in sorted(SHORT_CODES.items(), key=lambda x: -len(x[0])):
        if code in up:
            return trade

    return None


def is_takeoff_file(name_upper: str, suffix: str) -> bool:
    return (
        any(k in name_upper for k in TAKEOFF_KEYWORDS)
        or suffix in TAKEOFF_EXTENSIONS
    )


def is_takeoff_content(text_upper: str) -> bool:
    return any(k in text_upper for k in TAKEOFF_KEYWORDS)


def is_cost_file_by_name(name_upper: str) -> bool:
    return any(k in name_upper for k in COST_FILENAME_KEYWORDS)


def is_cost_content(text_upper: str) -> bool:
    return any(k in text_upper for k in COST_KEYWORDS)


def is_drawing_content(text_upper: str) -> bool:
    return any(k in text_upper for k in DRAWING_CONTENT_KEYWORDS)


def cost_sub(name: str) -> str:
    return "SUBMITTED" if any(k in name.upper() for k in SUBMITTED_KEYWORDS) else "DRAFTS"


# ══════════════════════════════════════════════════════════════════
#  Core classifier
# ══════════════════════════════════════════════════════════════════

def classify_file(file_path: Path, hint_trade: str = None):
    """
    Returns (trade, category).
    category ∈ {"DRAWINGS", TAKEOFF_FOLDER_NAME, "COST PLAN", "ZIP"}

    Trade detection priority (highest → lowest):
      A. Trade keyword found in FILENAME          ← always wins
      B. Trade keyword found in FILE CONTENT      ← wins over hint
      C. hint_trade (parent folder's trade)       ← fallback only
      D. "ARCHITECTURAL"                          ← last resort
    """
    name        = file_path.name
    name_upper  = name.upper()
    suffix      = file_path.suffix.lower()

    # ── 1. ZIP ────────────────────────────────────────────────────
    if suffix == ".zip":
        trade = detect_trade(name_upper) or hint_trade
        if not trade:
            return None, "OTHER"
        return trade, "ZIP"

    # ── 2. Cost by filename (strong signal) ───────────────────────
    if is_cost_file_by_name(name_upper):
        trade = detect_trade(name_upper) or hint_trade
        if not trade:
            return None, "OTHER"
        return trade, "COST PLAN"

    # ── 3. Explicit takeoff keyword in filename ───────────────────
    if any(k in name_upper for k in TAKEOFF_KEYWORDS):
        trade = detect_trade(name_upper) or hint_trade
        if not trade:
            return None, "OTHER"
        return trade, TAKEOFF_FOLDER_NAME

    # ── 4. Drawing extension + trade detectable from name ─────────
    if suffix in DRAWING_EXTENSIONS:
        trade_from_name = detect_trade(name_upper) or hint_trade
        if trade_from_name:
            return trade_from_name, "DRAWINGS"

    # ── 5. Spreadsheet extensions (no takeoff keyword in name) ────
    if suffix in TAKEOFF_EXTENSIONS:
        trade_from_name = detect_trade(name_upper) or hint_trade
        if trade_from_name:
            return trade_from_name, TAKEOFF_FOLDER_NAME

    # ── 6. Content scan ───────────────────────────────────────────
    try:
        if file_path.stat().st_size <= MAX_FILE_SIZE_MB * 1024 * 1024:

            # ── PDF ───────────────────────────────────────────────
            if suffix == ".pdf" and PDF_OK:
                reader   = PdfReader(str(file_path))
                combined = ""
                for i, page in enumerate(reader.pages):
                    if i >= 3:
                        break
                    combined += (page.extract_text() or "").upper() + " "

                if combined.strip():
                    if is_cost_content(combined):
                        t = detect_trade(combined) or hint_trade
                        if not t:
                            return None, "OTHER"
                        return t, "COST PLAN"
                    if is_takeoff_content(combined):
                        t = detect_trade(combined) or hint_trade
                        if not t:
                            return None, "OTHER"
                        return t, TAKEOFF_FOLDER_NAME
                    if is_drawing_content(combined):
                        t = detect_trade(combined) or hint_trade
                        if not t:
                            return None, "OTHER"
                        return t, "DRAWINGS"
                    t = detect_trade(combined)
                    if t:
                        return t, "DRAWINGS"
                if OCR_OK:
                    combined = _ocr_pdf_first_page(file_path)
                    if combined:
                        if is_cost_content(combined):
                            t = detect_trade(combined) or hint_trade
                            if not t:
                                return None, "OTHER"
                            return t, "COST PLAN"
                        if is_takeoff_content(combined):
                            t = detect_trade(combined) or hint_trade
                            if not t:
                                return None, "OTHER"
                            return t, TAKEOFF_FOLDER_NAME
                        t = detect_trade(combined) or hint_trade
                        if not t:
                            return None, "OTHER"
                        return t, "DRAWINGS"

            # ── DOCX ──────────────────────────────────────────────
            elif suffix == ".docx" and DOCX_OK:
                doc  = Document(str(file_path))
                text = " ".join(p.text for p in doc.paragraphs[:30]).upper()
                if is_cost_content(text):
                    t = detect_trade(text) or hint_trade
                    if not t:
                        return None, "OTHER"
                    return t, "COST PLAN"
                if is_takeoff_content(text):
                    t = detect_trade(text) or hint_trade
                    if not t:
                        return None, "OTHER"
                    return t, TAKEOFF_FOLDER_NAME
                t = detect_trade(text) or hint_trade
                if t:
                    return t, "DRAWINGS"

            # ── Excel / PlanSwift ─────────────────────────────────
            elif suffix in TAKEOFF_EXTENSIONS and PANDAS_OK:
                df   = pd.read_excel(str(file_path), nrows=50)
                text = df.to_string().upper()
                if is_cost_content(text):
                    t = detect_trade(text) or hint_trade
                    if not t:
                        return None, "OTHER"
                    return t, "COST PLAN"
                t = detect_trade(text) or hint_trade
                if not t:
                    return None, "OTHER"
                return t, TAKEOFF_FOLDER_NAME

            # ── Image files — OCR ─────────────────────────────────
            elif suffix in {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"} and OCR_OK:
                text = _ocr_image(file_path)
                if text:
                    if is_cost_content(text):
                        t = detect_trade(text) or hint_trade
                        if not t:
                            return None, "OTHER"
                        return t, "COST PLAN"
                    if is_drawing_content(text):
                        t = detect_trade(text) or hint_trade
                        if not t:
                            return None, "OTHER"
                        return t, "DRAWINGS"
                    if is_takeoff_content(text):
                        t = detect_trade(text) or hint_trade
                        if not t:
                            return None, "OTHER"
                        return t, TAKEOFF_FOLDER_NAME
                    t = detect_trade(text) or hint_trade
                    if t:
                        return t, "DRAWINGS"

    except Exception:
        pass

    # ── 7. Fallback ───────────────────────────────────────────────
    trade = detect_trade(name_upper) or hint_trade
    if not trade:
        return None, "OTHER"
    if suffix in DRAWING_EXTENSIONS:
        return trade, "DRAWINGS"
    return trade, TAKEOFF_FOLDER_NAME


# ══════════════════════════════════════════════════════════════════
#  OCR helpers
# ══════════════════════════════════════════════════════════════════

def _ocr_image(file_path: Path) -> str:
    try:
        img  = Image.open(str(file_path))
        text = pytesseract.image_to_string(img, timeout=15)
        return text.upper()
    except Exception:
        return ""


def _ocr_pdf_first_page(file_path: Path) -> str:
    try:
        from pdf2image import convert_from_path
        pages = convert_from_path(str(file_path), first_page=1, last_page=1, dpi=200)
        if pages:
            text = pytesseract.image_to_string(pages[0], timeout=15)
            return text.upper()
    except Exception:
        pass
    return ""


# ══════════════════════════════════════════════════════════════════
#  Move helpers
# ══════════════════════════════════════════════════════════════════

def safe_move_file(src: Path, dest: Path, dry_run: bool, undo_mgr: UndoManager = None):
    counter = 1; original = dest
    while dest.exists():
        dest = original.with_name(f"{original.stem}_{counter}{original.suffix}")
        counter += 1
    if dry_run:
        return True, str(dest)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
        if undo_mgr:
            undo_mgr.record(str(src), str(dest))
        return True, str(dest)
    except Exception as e:
        return False, str(e)


def move_folder(src: Path, dest: Path, dry_run: bool, log, undo_mgr: UndoManager = None):
    if dry_run:
        log(f"  [DRY] folder '{src.name}/' → .../{dest.parent.name}/{dest.name}/", "muted")
        return 1
    if not dest.exists():
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
            log(f"  ✔  [FOLDER]  {src.name}/ → {dest.parent.name}/{dest.name}/", "ok")
            return 1
        except Exception as e:
            log(f"  ✘  Folder '{src.name}': {e}", "err")
            return 0
    else:
        moved = 0
        for f in sorted(src.rglob("*")):
            if f.is_file():
                rel  = f.relative_to(src)
                ok, _ = safe_move_file(f, dest / rel, False, undo_mgr)
                if ok:
                    moved += 1
        remove_if_empty(src, log)
        return moved


def remove_if_empty(folder: Path, log):
    remaining = [f for f in folder.rglob("*") if f.is_file()]
    if not remaining:
        try:
            shutil.rmtree(str(folder))
        except Exception as e:
            log(f"  ⚠  Could not remove '{folder.name}': {e}", "warn")
    else:
        log(f"  ⚠  Kept '{folder.name}' — {len(remaining)} file(s) unmoved", "warn")


# ══════════════════════════════════════════════════════════════════
#  Destination builder
# ══════════════════════════════════════════════════════════════════

def build_dest(file_path: Path, trade: str, category: str,
               drawings: Path, takeoff: Path,
               costplan: Path, zipdir: Path,
               other: Path) -> Path:
    name = file_path.name
    if category == "OTHER":
        return other / name
    if category == "ZIP":
        return zipdir / name
    if category == "COST PLAN":
        sub    = cost_sub(name)
        parent = file_path.parent.name
        if is_date_folder(parent):
            return costplan / "SUBMITTED" / parent / name
        return costplan / sub / name
    base = drawings if category == "DRAWINGS" else takeoff
    return base / trade / name


# ══════════════════════════════════════════════════════════════════
#  Process trade folder
# ══════════════════════════════════════════════════════════════════

def process_trade_folder(folder: Path, trade: str,
                          drawings: Path, takeoff: Path,
                          costplan: Path, zipdir: Path, other: Path,
                          log, dry_run: bool, undo_mgr: UndoManager = None):
    moved = skipped = 0
    try:
        items = sorted(folder.iterdir(), key=lambda x: (x.is_file(), x.name))
    except Exception as e:
        log(f"  ✘  Cannot read '{folder.name}': {e}", "err")
        return 0, 0

    for item in items:
        if item.is_dir():
            nested_trade = TRADE_ALIAS_MAP.get(item.name.upper())
            if nested_trade:
                # Avoid creating nested trade folders like TRADE_A/TRADE_B.
                # Re-process this folder as its own canonical trade.
                log(f"  ↳  Nested trade folder '{item.name}/' detected under '{trade}/'; flattening to '{nested_trade}/'.", "info")
                n_m, n_s = process_trade_folder(
                    item, nested_trade, drawings, takeoff, costplan, zipdir, other, log, dry_run, undo_mgr
                )
                moved += n_m
                skipped += n_s
                if not dry_run:
                    remove_if_empty(item, log)
                continue
            if is_date_folder(item.name):
                n = move_folder(item, drawings / trade / item.name, dry_run, log, undo_mgr)
            else:
                n = move_folder(item, takeoff / trade / item.name, dry_run, log, undo_mgr)
            moved += n
        elif item.is_file():
            t, cat = classify_file(item, hint_trade=trade)
            dest   = build_dest(item, t, cat, drawings, takeoff, costplan, zipdir, other)
            ok, info = safe_move_file(item, dest, dry_run, undo_mgr)
            if ok:
                if not dry_run:
                    log(f"  ✔  [{folder.name} → {cat}/{t}]  {item.name}", "ok")
                else:
                    log(f"  [DRY] '{item.name}' → {cat}/{t}", "muted")
                moved += 1
            else:
                log(f"  ✘  '{item.name}': {info}", "err")
                skipped += 1

    return moved, skipped


# ══════════════════════════════════════════════════════════════════
#  Process unknown folder
# ══════════════════════════════════════════════════════════════════

def process_unknown_folder(folder: Path,
                            drawings: Path, takeoff: Path,
                            costplan: Path, zipdir: Path, other: Path,
                            log, dry_run: bool, undo_mgr: UndoManager = None):
    moved = skipped = 0
    hint  = detect_trade(folder.name)
    for root, _dirs, files in os.walk(folder):
        for fname in files:
            fpath = Path(root) / fname
            t, cat = classify_file(fpath, hint_trade=hint)
            dest   = build_dest(fpath, t, cat, drawings, takeoff, costplan, zipdir, other)
            ok, info = safe_move_file(fpath, dest, dry_run, undo_mgr)
            if ok:
                if not dry_run:
                    log(f"  ✔  [{folder.name} → {cat}/{t}]  {fname}", "ok")
                else:
                    log(f"  [DRY] '{fname}' → {cat}/{t}", "muted")
                moved += 1
            else:
                log(f"  ✘  '{fname}': {info}", "err")
                skipped += 1
    if not dry_run:
        remove_if_empty(folder, log)
    return moved, skipped


# ══════════════════════════════════════════════════════════════════
#  Organise one project
# ══════════════════════════════════════════════════════════════════

def organise_project(project_path: Path, log, dry_run: bool = False,
                     undo_mgr: UndoManager = None):
    drawings = project_path / "DRAWINGS"
    takeoff  = project_path / TAKEOFF_FOLDER_NAME
    costplan = project_path / "COST PLAN"
    zipdir   = project_path / "ZIP"
    other    = project_path / OTHER_FOLDER_NAME

    if not dry_run:
        for base in [drawings, takeoff]:
            base.mkdir(exist_ok=True)
            for trade in TRADES:
                (base / trade).mkdir(parents=True, exist_ok=True)
        costplan.mkdir(exist_ok=True)
        (costplan / "DRAFTS").mkdir(parents=True, exist_ok=True)
        (costplan / "SUBMITTED").mkdir(parents=True, exist_ok=True)
        zipdir.mkdir(exist_ok=True)
        other.mkdir(exist_ok=True)

    total_m = total_s = 0

    try:
        items = sorted(project_path.iterdir(),
                       key=lambda x: (x.is_file(), x.name))
    except Exception as e:
        log(f"  ✘  Cannot read '{project_path.name}': {e}", "err")
        return

    for item in items:
        if item.name in OUTPUT_FOLDERS:
            continue

        if item.is_file():
            t, cat = classify_file(item)
            dest   = build_dest(item, t, cat, drawings, takeoff, costplan, zipdir, other)
            ok, info = safe_move_file(item, dest, dry_run, undo_mgr)
            if ok:
                if not dry_run:
                    log(f"  ✔  [ROOT → {cat}/{t}]  {item.name}", "ok")
                else:
                    log(f"  [DRY] '{item.name}' → {cat}/{t}", "muted")
                total_m += 1
            else:
                log(f"  ✘  '{item.name}': {info}", "err")
                total_s += 1
            continue

        if not item.is_dir():
            continue

        canonical = TRADE_ALIAS_MAP.get(item.name.upper())
        if canonical:
            log(f"  ↳  '{item.name}' → trade folder ({canonical})", "info")
            m, s = process_trade_folder(
                item, canonical, drawings, takeoff, costplan, zipdir, other, log, dry_run, undo_mgr)
            total_m += m; total_s += s
            if not dry_run:
                remove_if_empty(item, log)
        else:
            log(f"  ↳  '{item.name}' → unknown, dissolving…", "info")
            m, s = process_unknown_folder(
                item, drawings, takeoff, costplan, zipdir, other, log, dry_run, undo_mgr)
            total_m += m; total_s += s

    log("  ↳  Merging alias subfolders inside output folders…", "info")
    merge_alias_subfolders(drawings, log, dry_run, undo_mgr)
    merge_alias_subfolders(takeoff,  log, dry_run, undo_mgr)
    flatten_nested_trade_folders(drawings, log, dry_run, undo_mgr)
    flatten_nested_trade_folders(takeoff,  log, dry_run, undo_mgr)

    log("  ↳  Cleaning up loose files in output folders…", "info")
    cleanup_loose_in_output(drawings, drawings, takeoff, costplan, zipdir, other, log, dry_run, undo_mgr)
    cleanup_loose_in_output(takeoff,  drawings, takeoff, costplan, zipdir, other, log, dry_run, undo_mgr)
    cleanup_loose_in_output(costplan, drawings, takeoff, costplan, zipdir, other, log, dry_run, undo_mgr)

    log(f"  ✅  '{project_path.name}': {total_m} moved, {total_s} skipped", "done")


# ══════════════════════════════════════════════════════════════════
#  Post-process helpers
# ══════════════════════════════════════════════════════════════════

def merge_alias_subfolders(base: Path, log, dry_run: bool,
                           undo_mgr: UndoManager = None):
    if not base.exists():
        return
    for item in sorted(base.iterdir()):
        if not item.is_dir():
            continue
        canonical = TRADE_ALIAS_MAP.get(item.name.upper())
        if not canonical:
            continue
        if item.name.upper() == canonical.upper():
            continue
        dest_dir = base / canonical
        log(f"  ↳  Merging '{item.name}/' → '{canonical}/' inside {base.name}/", "info")
        if dry_run:
            log(f"  [DRY] merge '{base.name}/{item.name}' → '{base.name}/{canonical}'", "muted")
            continue
        dest_dir.mkdir(parents=True, exist_ok=True)
        for f in sorted(item.rglob("*")):
            if f.is_file():
                rel  = f.relative_to(item)
                dest = dest_dir / rel
                ok, info = safe_move_file(f, dest, dry_run=False, undo_mgr=undo_mgr)
                if ok:
                    log(f"  ✔  [MERGE {item.name}→{canonical}]  {f.name}", "ok")
                else:
                    log(f"  ✘  '{f.name}': {info}", "err")
        remove_if_empty(item, log)


def flatten_nested_trade_folders(base: Path, log, dry_run: bool,
                                 undo_mgr: UndoManager = None):
    if not base.exists():
        return
    for parent in sorted(base.iterdir()):
        if not parent.is_dir():
            continue
        if not TRADE_ALIAS_MAP.get(parent.name.upper()):
            continue
        for child in sorted(parent.iterdir()):
            if not child.is_dir():
                continue
            child_trade = TRADE_ALIAS_MAP.get(child.name.upper())
            if not child_trade:
                continue
            dest_dir = base / child_trade
            log(f"  â†³  Flatten nested trade '{base.name}/{parent.name}/{child.name}' â†’ '{base.name}/{child_trade}'", "info")
            if dry_run:
                log(f"  [DRY] flatten '{base.name}/{parent.name}/{child.name}' â†’ '{base.name}/{child_trade}'", "muted")
                continue
            dest_dir.mkdir(parents=True, exist_ok=True)
            for f in sorted(child.rglob("*")):
                if not f.is_file():
                    continue
                rel = f.relative_to(child)
                ok, info = safe_move_file(f, dest_dir / rel, dry_run=False, undo_mgr=undo_mgr)
                if not ok:
                    log(f"  âœ˜  '{f.name}': {info}", "err")
            remove_if_empty(child, log)


def cleanup_loose_in_output(base: Path,
                              drawings: Path, takeoff: Path,
                             costplan: Path, zipdir: Path, other: Path,
                             log, dry_run: bool,
                             undo_mgr: UndoManager = None):
    if not base.exists():
        return
    for item in sorted(base.iterdir()):
        if not item.is_file():
            continue
        t, cat = classify_file(item)
        dest   = build_dest(item, t, cat, drawings, takeoff, costplan, zipdir, other)
        ok, info = safe_move_file(item, dest, dry_run, undo_mgr)
        if ok:
            if not dry_run:
                log(f"  ✔  [LOOSE in {base.name} → {cat}/{t}]  {item.name}", "ok")
            else:
                log(f"  [DRY] loose '{item.name}' in {base.name}/ → {cat}/{t}", "muted")
        else:
            log(f"  ✘  '{item.name}': {info}", "err")


def run_organiser(parent_dir: str, log, dry_run: bool = False,
                  undo_mgr: UndoManager = None):
    parent   = Path(parent_dir)
    projects = [p for p in sorted(parent.iterdir())
                if p.is_dir() and p.name not in OUTPUT_FOLDERS]
    if not projects:
        log("  ⚠  No project sub-folders found.", "warn")
        return
    log(f"  Found {len(projects)} project(s).\n", "info")
    for proj in projects:
        log(f"\n{'─'*50}", "muted")
        log(f"  PROJECT: {proj.name}", "heading")
        log(f"{'─'*50}", "muted")
        organise_project(proj, log, dry_run=dry_run, undo_mgr=undo_mgr)
    log(f"\n{'═'*50}", "info")
    log("  ✅  All projects complete.", "info")
    log(f"{'═'*50}", "info")


# ══════════════════════════════════════════════════════════════════
#  GUI
# ══════════════════════════════════════════════════════════════════

class UndoDialog(tk.Toplevel):
    """Dialog to pick and undo a previous session."""

    def __init__(self, parent, undo_mgr: UndoManager, log_fn):
        super().__init__(parent)
        _apply_window_icon(self)
        self.title("Undo — Restore Files")
        self.configure(bg="#0d1117")
        self.resizable(False, False)
        self.grab_set()

        self._mgr  = undo_mgr
        self._log  = log_fn
        BG, PANEL, BORD = "#0d1117", "#161b27", "#21283a"
        GRN, RED  = "#00e5a0", "#f45c5c"
        TEXT, MUTED = "#cdd6e8", "#4a5a72"
        LF = ("Courier New", 9, "bold")
        MF = ("Courier New", 9)

        tk.Label(self, text="SELECT SESSION TO UNDO", font=LF,
                 fg=MUTED, bg=BG).pack(padx=16, pady=(14, 6), anchor="w")
        tk.Label(self, text="Files will be moved back to their original locations.",
                 font=("Courier New", 8), fg=MUTED, bg=BG).pack(padx=16, anchor="w")

        fr = tk.Frame(self, bg=PANEL, highlightbackground=BORD, highlightthickness=1)
        fr.pack(fill="both", expand=True, padx=14, pady=(8, 4))
        sb = tk.Scrollbar(fr, bg=PANEL, troughcolor=PANEL, activebackground=GRN)
        self._lb = tk.Listbox(fr, bg=PANEL, fg=TEXT, font=MF,
                              selectbackground="#2f80ed", selectforeground="#fff",
                              activestyle="none", relief="flat", bd=0,
                              height=min(max(len(undo_mgr.sessions), 3), 10),
                              yscrollcommand=sb.set, highlightthickness=0, width=60)
        sb.config(command=self._lb.yview)
        self._lb.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        sb.pack(side="right", fill="y")

        for i, s in enumerate(reversed(undo_mgr.sessions)):
            n = len(s.get("moves", []))
            label = f"  [{s['ts']}]  {s['label']}  ({n} file{'s' if n!=1 else ''})"
            self._lb.insert("end", label)

        br = tk.Frame(self, bg=BG)
        br.pack(fill="x", padx=14, pady=(4, 12))
        tk.Button(br, text="↩  UNDO SELECTED", command=self._do_undo,
                  bg=RED, fg="#fff", font=LF, relief="flat", bd=0,
                  cursor="hand2", padx=10, pady=7,
                  activebackground="#c03030").pack(side="left")
        tk.Button(br, text="CANCEL", command=self.destroy,
                  bg=BORD, fg=TEXT, font=LF, relief="flat", bd=0,
                  cursor="hand2", padx=10, pady=7).pack(side="left", padx=(8, 0))

        detail_lbl = tk.Label(self, text="", font=("Courier New", 8), fg=MUTED, bg=BG)
        detail_lbl.pack(padx=14, pady=(0, 6), anchor="w")
        self._lb.bind("<<ListboxSelect>>", lambda e: self._on_select(detail_lbl))

        self.geometry(f"560x{80 + min(max(len(undo_mgr.sessions), 3), 10)*18 + 110}")
        self.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{x}+{y}")

    def _on_select(self, lbl):
        sel = self._lb.curselection()
        if not sel:
            return
        # reversed index → real index
        real_idx = len(self._mgr.sessions) - 1 - sel[0]
        session  = self._mgr.sessions[real_idx]
        n = len(session.get("moves", []))
        lbl.config(text=f"  {n} file(s) will be restored to their original locations.")

    def _do_undo(self):
        sel = self._lb.curselection()
        if not sel:
            messagebox.showwarning("No Selection", "Please select a session to undo.",
                                   parent=self)
            return
        real_idx = len(self._mgr.sessions) - 1 - sel[0]
        session  = self._mgr.sessions[real_idx]
        n = len(session.get("moves", []))
        if not messagebox.askyesno(
            "Confirm Undo",
            f"Restore {n} file(s) from session:\n\n"
            f"  {session['ts']}  —  {session['label']}\n\n"
            "Files will be moved back to their original paths.\nContinue?",
            parent=self
        ):
            return
        self._log(f"\n  ↩  Undoing session: {session['label']} ({n} files)…", "info")
        restored, failed = self._mgr.undo_session(real_idx, self._log)
        self._log(f"  ↩  Undo complete: {restored} restored, {failed} failed.", "done")
        self.destroy()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        _apply_window_icon(self)
        self.title("Project File Organizer  v2")
        self.configure(bg="#0d1117")
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        w, h = min(960, sw - 40), min(720, sh - 60)
        self.geometry(f"{w}x{h}")
        self.minsize(700, 500)
        self.resizable(True, True)
        self.paths:   list = []
        self.running: bool = False
        self._undo   = _undo_mgr
        self._undo.load()
        self._build()

    # ── Build UI ──────────────────────────────────────────────────
    def _build(self):
        BG    = "#0d1117"
        PANEL = "#161b27"
        BORD  = "#21283a"
        GRN   = "#00e5a0"
        BLUE  = "#2f80ed"
        TEXT  = "#cdd6e8"
        MUTED = "#4a5a72"
        RED   = "#f45c5c"
        WARN  = "#f0a030"
        MF    = ("Courier New", 9)
        LF    = ("Courier New", 9, "bold")
        self._C = dict(BG=BG, PANEL=PANEL, BORD=BORD, GRN=GRN,
                       BLUE=BLUE, TEXT=TEXT, MUTED=MUTED, RED=RED)

        # ── Top bar ───────────────────────────────────────────────
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=12, pady=(10, 0))
        tk.Label(top, text="◈ PROJECT FILE ORGANIZER  v2",
                 font=("Courier New", 14, "bold"), fg=GRN, bg=BG).pack(side="left")
        self._status = tk.Label(top, text="● IDLE", font=LF, fg=MUTED, bg=BG)
        self._status.pack(side="right")
        tk.Frame(self, bg=BORD, height=1).pack(fill="x", padx=8, pady=(6, 0))

        pane = tk.PanedWindow(self, orient="horizontal", bg=BG,
                              sashwidth=4, sashrelief="flat", sashpad=2)
        pane.pack(fill="both", expand=True, padx=8, pady=8)

        # ── Left panel ────────────────────────────────────────────
        left = tk.Frame(pane, bg=BG)
        pane.add(left, minsize=300, width=360)

        tk.Label(left, text="PARENT DIRECTORIES", font=LF, fg=MUTED, bg=BG
                 ).pack(anchor="w", pady=(4, 3))
        tk.Label(left,
                 text="Select folder containing your projects (e.g. JOHN/)",
                 font=("Courier New", 7), fg=MUTED, bg=BG).pack(anchor="w")

        lf = tk.Frame(left, bg=PANEL, highlightbackground=BORD, highlightthickness=1)
        lf.pack(fill="x", pady=(4, 0))
        sb = tk.Scrollbar(lf, bg=PANEL, troughcolor=PANEL, activebackground=GRN)
        self._lb = tk.Listbox(lf, bg=PANEL, fg=TEXT, font=("Courier New", 8),
                              selectbackground=BLUE, selectforeground="#fff",
                              activestyle="none", relief="flat", bd=0, height=5,
                              yscrollcommand=sb.set, highlightthickness=0)
        sb.config(command=self._lb.yview)
        self._lb.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        sb.pack(side="right", fill="y")

        br = tk.Frame(left, bg=BG)
        br.pack(fill="x", pady=(5, 0))
        self._btn(br, "+ ADD",    self._add,    BLUE, 10)
        self._btn(br, "− REMOVE", self._remove, BORD,  9)
        self._btn(br, "✕ CLEAR",  self._clear,  BORD,  8)

        tk.Frame(left, bg=BORD, height=1).pack(fill="x", pady=(10, 0))

        # ── Options ───────────────────────────────────────────────
        tk.Label(left, text="OPTIONS", font=LF, fg=MUTED, bg=BG
                 ).pack(anchor="w", pady=(8, 4))

        self._dry  = tk.BooleanVar(value=False)
        self._verb = tk.BooleanVar(value=True)

        st = ttk.Style(); st.theme_use("default")
        st.configure("X.TCheckbutton", background=BG, foreground=TEXT,
                     font=("Courier New", 9))
        st.map("X.TCheckbutton", background=[("active", BG)],
               foreground=[("active", GRN)])

        ttk.Checkbutton(left, text="Verbose (log every file)",
                        variable=self._verb, style="X.TCheckbutton").pack(anchor="w", pady=2)
        ttk.Checkbutton(left, text="Dry run (preview — no files moved)",
                        variable=self._dry,  style="X.TCheckbutton").pack(anchor="w", pady=2)

        tk.Frame(left, bg=BORD, height=1).pack(fill="x", pady=(10, 0))

        # ── Output structure reference ────────────────────────────
        tk.Label(left, text="OUTPUT STRUCTURE", font=LF, fg=MUTED, bg=BG
                 ).pack(anchor="w", pady=(8, 3))
        ref_text = (
            "DRAWINGS/  (PDFs, DWGs, images)\n"
            "  ARCHITECTURAL/ STRUCTURAL/ MECHANICAL/\n"
            "  ELECTRICAL/ PLUMBING/ FIRE PROTECTION/\n"
            "\n"
            "TAKE OFF SHEETS.../  (Excel/PSW)\n"
            "  (same 6 trade sub-folders)\n"
            "\n"
            "COST PLAN/\n"
            "  DRAFTS/ SUBMITTED/ ← date folders\n"
            "\n"
            "ZIP/"
        )
        rf = tk.Frame(left, bg=PANEL, highlightbackground=BORD, highlightthickness=1)
        rf.pack(fill="x", pady=(2, 0))
        tk.Label(rf, text=ref_text, font=("Courier New", 8), fg=MUTED,
                 bg=PANEL, justify="left", anchor="w").pack(fill="x", padx=8, pady=6)

        tk.Frame(left, bg=BG).pack(fill="both", expand=True)

        tk.Frame(left, bg=BORD, height=1).pack(fill="x", pady=(8, 0))

        # ── Action buttons ────────────────────────────────────────
        ro = tk.Frame(left, bg=BG)
        ro.pack(fill="x", pady=(8, 4))
        self._run_btn = tk.Button(
            ro, text="▶  RUN ORGANIZER", command=self._run,
            bg=GRN, fg="#0d1117", font=("Courier New", 11, "bold"),
            relief="flat", bd=0, activebackground="#00c480",
            activeforeground="#0d1117", cursor="hand2", pady=9)
        self._run_btn.pack(fill="x")
        self._stop_btn = tk.Button(
            ro, text="■  STOP", command=self._stop,
            bg=RED, fg="#fff", font=("Courier New", 11, "bold"),
            relief="flat", bd=0, activebackground="#c03030",
            activeforeground="#fff", cursor="hand2", pady=9)

        # ── Undo button ───────────────────────────────────────────
        self._undo_btn = tk.Button(
            left, text="↩  UNDO LAST RUN", command=self._open_undo,
            bg=BORD, fg=TEXT, font=("Courier New", 10, "bold"),
            relief="flat", bd=0, activebackground="#2a3550",
            activeforeground=GRN, cursor="hand2", pady=7)
        self._undo_btn.pack(fill="x", pady=(4, 0))

        # ── Right panel — log ─────────────────────────────────────
        right = tk.Frame(pane, bg=BG)
        pane.add(right, minsize=300)

        log_top = tk.Frame(right, bg=BG)
        log_top.pack(fill="x", pady=(4, 4))
        tk.Label(log_top, text="OUTPUT LOG", font=LF, fg=MUTED, bg=BG).pack(side="left")
        tk.Button(log_top, text="CLEAR", command=self._clear_log,
                  bg=BG, fg=MUTED, font=MF, relief="flat", bd=0,
                  cursor="hand2", activebackground=BG,
                  activeforeground=TEXT).pack(side="right")

        lfr = tk.Frame(right, bg=PANEL, highlightbackground=BORD, highlightthickness=1)
        lfr.pack(fill="both", expand=True)

        ls = tk.Scrollbar(lfr, bg=PANEL, troughcolor=PANEL, activebackground=GRN)
        self._lt = tk.Text(
            lfr, bg=PANEL, fg=TEXT, font=MF,
            insertbackground=GRN, relief="flat", wrap="word", bd=0,
            yscrollcommand=ls.set, state="disabled",
            padx=8, pady=6, highlightthickness=0)
        ls.config(command=self._lt.yview)
        self._lt.pack(side="left", fill="both", expand=True)
        ls.pack(side="right", fill="y")

        for tag, fg_, bold_ in [
            ("ok",      GRN,   False),
            ("err",     RED,   False),
            ("warn",    WARN,  False),
            ("info",    BLUE,  False),
            ("muted",   MUTED, False),
            ("done",    GRN,   True),
            ("heading", "#ffffff", True),
        ]:
            font = ("Courier New", 9, "bold") if bold_ else MF
            self._lt.tag_config(tag, foreground=fg_, font=font)

        # ── Startup messages ──────────────────────────────────────
        self._log("  Ready. Add a parent directory and click RUN.\n"
                  "  Use Dry Run first to preview before moving files.\n", "muted")

        libs = []
        if PANDAS_OK:  libs.append(("pandas ✔", "ok"))
        else:          libs.append(("pandas ✘  (pip install pandas)", "warn"))
        if DOCX_OK:    libs.append(("python-docx ✔", "ok"))
        else:          libs.append(("python-docx ✘  (pip install python-docx)", "warn"))
        if PDF_OK:     libs.append(("PyPDF2 ✔", "ok"))
        else:          libs.append(("PyPDF2 ✘  (pip install PyPDF2)", "warn"))
        if OCR_OK:     libs.append(("OCR (tesseract) ✔  ← image text scan enabled", "ok"))
        else:          libs.append(("OCR ✘  ← pip install pytesseract pillow  +  Tesseract app", "warn"))
        for text, tag in libs:
            self._log(f"  {text}", tag)

        n_undo = len(self._undo.sessions)
        if n_undo:
            self._log(f"\n  ↩  {n_undo} undo session(s) available.", "info")

    # ── Helpers ───────────────────────────────────────────────────
    def _btn(self, parent, text, cmd, color, w=12):
        C = self._C
        b = tk.Button(parent, text=text, command=cmd, bg=color,
                      fg="#fff" if color != C["GRN"] else "#0d1117",
                      font=("Courier New", 9, "bold"), relief="flat", bd=0,
                      activebackground=C["MUTED"], activeforeground="#fff",
                      cursor="hand2", padx=6, pady=4, width=w)
        b.pack(side="left", padx=(0, 5))
        return b

    def _add(self):
        f = filedialog.askdirectory(
            title="Select parent folder (e.g. JOHN)",
            parent=self,
        )
        if f and f not in self.paths:
            self.paths.append(f)
            self._lb.insert("end", f" {f}")

    def _remove(self):
        sel = self._lb.curselection()
        if sel:
            self._lb.delete(sel[0]); self.paths.pop(sel[0])

    def _clear(self):
        self._lb.delete(0, "end"); self.paths.clear()

    def _log(self, msg: str, tag: str = ""):
        def _w():
            self._lt.config(state="normal")
            self._lt.insert("end", msg + "\n", tag if tag else ())
            self._lt.see("end")
            self._lt.config(state="disabled")
        self.after(0, _w)

    def _smart_log(self, msg: str, tag: str = ""):
        if not self._verb.get() and tag == "ok":
            return
        self._log(msg, tag)

    def _clear_log(self):
        self._lt.config(state="normal")
        self._lt.delete("1.0", "end")
        self._lt.config(state="disabled")

    def _set_state(self, running: bool):
        C = self._C
        self.running = running
        if running:
            self._run_btn.pack_forget()
            self._stop_btn.pack(fill="x")
            self._status.config(text="● RUNNING", fg=C["GRN"])
        else:
            self._stop_btn.pack_forget()
            self._run_btn.pack(fill="x")
            self._status.config(text="● IDLE", fg=C["MUTED"])

    def _stop(self):
        self.running = False
        self._log("  ⚠  Stop requested.", "warn")

    def _open_undo(self):
        if not self._undo.sessions:
            messagebox.showinfo("No Undo History",
                                "No previous sessions found to undo.")
            return
        UndoDialog(self, self._undo, self._log)

    def _run(self):
        if not self.paths:
            messagebox.showwarning("No Directories",
                                   "Add at least one parent directory first.")
            return
        dry = self._dry.get()
        if dry:
            messagebox.showinfo("Dry Run",
                                "Dry run ON — files logged but NOT moved.")
        self._set_state(True)
        label = f"{len(self.paths)} director{'y' if len(self.paths)==1 else 'ies'}"
        self._log(
            f"\n  [{'DRY RUN' if dry else 'LIVE'}] "
            f"Processing {label}…\n", "info")

        if not dry:
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._undo.start_session(f"{ts} — {label}")

        def worker():
            for path in self.paths:
                if not self.running: break
                self._log(f"  ══ Parent: {path}", "heading")
                if not os.path.isdir(path):
                    self._log(f"  ✘  Not found: {path}", "err")
                    continue
                run_organiser(path, self._smart_log, dry_run=dry,
                              undo_mgr=None if dry else self._undo)
            if not dry:
                self._undo.end_session()
            self.after(0, lambda: self._set_state(False))
            n = len(self._undo.sessions)
            self._log(f"  Session complete.  ({n} undo session(s) saved)", "info")

        threading.Thread(target=worker, daemon=True).start()


if __name__ == "__main__":
    app = App()
    app.mainloop()

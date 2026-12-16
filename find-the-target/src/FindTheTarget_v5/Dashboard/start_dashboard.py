#!/usr/bin/env python3
"""
start_dashboard.py -- Find the Target v5 station dashboard
==========================================================

WHAT THIS PROGRAM DOES
  It is the bridge between your station's radio board (plugged into this
  laptop's USB port) and the dashboard page in your web browser.

    radio board --USB--> this program --web page--> your browser
    radio board <--USB-- this program <--buttons--- your browser

  1. Finds the StationRadio_v5 board on a USB port by itself.
  2. Reads the lines the board prints. Each one is JSON with a "type"
     (telemetry, chat, mark, ...), and is passed to the browser.
  3. When you press Send or drop a mark, it writes a plain command such
     as "chat 0 12 hello" back to the board.
  4. Keeps YOUR station's map marks in data/marks.json and re-sends them
     every 30 seconds, so a station that joins late still gets them.
  5. Saves every chat line to data/chat-log/<date>.txt on this laptop.
  6. Finds your vehicle's camera on the WiFi network by itself.
  7. Puts a program (StationRadio_v5, VehicleSensors_v5, VehicleCamera_v5)
     onto a board plugged into USB, from the files in firmware/, so
     nobody needs the Arduino IDE (Setup -> Install a program on a board).

HOW TO RUN
  Easiest: double-click "Start Dashboard.bat" (Windows) or
  "Start Dashboard.command" (Mac) in this folder.
  Or from a terminal in this folder (on a Mac, python3):
      python start_dashboard.py              (real radio board)
      python start_dashboard.py --simulate 4 (no hardware: 4 fake stations)
  Then open http://localhost:8000 (the launchers do that for you).

REQUIREMENTS
  Python 3.8 or newer, pyserial and esptool (the launchers install both
  once, which needs internet that one time). --simulate works without
  either. Without esptool the installer uses the copy that comes with the
  Arduino IDE's esp32 package, if this laptop has one.

Students may read this code: it is commented to be read.
"""

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import importlib.util
import ipaddress
import json
import math
import os
import queue
import random
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path

try:
    import serial
    import serial.tools.list_ports
except ImportError:          # fine for --simulate; checked again in main()
    serial = None

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"                  # this laptop's own files (not on GitHub)
SETTINGS_FILE = DATA / "settings.json"
MARKS_FILE = DATA / "marks.json"
CHAT_LOG_DIR = DATA / "chat-log"
FIRMWARE_DIR = HERE / "firmware"      # made by tools/build_firmware.py
FLASH_BAUD = 460800                   # fast, and still fine on cheap USB chips
FLASH_TIME_LIMIT_S = 240              # give up on an install that hangs

MAX_STATIONS = 9
CHAT_MAX_BYTES = 120                  # what one radio message can carry
MAX_OWN_MARKS = 40                    # what one mark list can carry
MARK_LABEL_MAX = 24
MARK_REFRESH_S = 30                   # re-send our marks this often
MARK_FORGET_S = 120                   # forget another station's mark if not refreshed
VEHICLE_LOST_S = 5                    # no reading for this long = "not heard"

# Settings a grown-up can change on the Setup page. Saved per laptop.
# The map needs no setting up: it works from GPS positions alone.
DEFAULT_SETTINGS = {
    "camera_url": "",          # blank = find the camera by itself
    "target_lat": None,        # the target (gold crosshair), as a GPS position
    "target_lon": None,
    "show_other_vehicles": True,
    "hidden_vehicles": [],     # stations whose vehicle this laptop leaves off the map
}
M_PER_DEG = 111320             # metres per degree of latitude
FT = 0.3048                    # metres per foot


def now_s():
    return time.time()


# =====================================================================
# Small helpers that are easy to test on their own
# =====================================================================
def clean_text(text, max_bytes):
    """Make text safe to send over the radio: one line, no control
    characters, and at most max_bytes bytes of UTF-8 (never cutting a
    letter or emoji in half)."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(text))
    text = " ".join(text.split())                       # collapse spaces
    data = text.encode("utf-8")[:max_bytes]
    return data.decode("utf-8", errors="ignore").strip()


def parse_board_line(line):
    """A line from a board: JSON object -> dict, "# note" -> ("note", text),
    anything else -> None."""
    line = line.strip()
    if not line:
        return None
    if line.startswith("{"):
        try:
            obj = json.loads(line)
            return obj if isinstance(obj, dict) and "type" in obj else None
        except json.JSONDecodeError:
            return None
    if line.startswith("#"):
        return {"type": "note", "text": line.lstrip("# ").rstrip()}
    return None


def read_table_file(name, data):
    """Rows (lists of strings) from a .csv or .xlsx file. Excel files are
    zip files full of XML; we read the first sheet ourselves so the
    dashboard needs nothing downloaded from the internet."""
    if name.lower().endswith(".csv"):
        text = data.decode("utf-8-sig", errors="replace")
        return [[c.strip() for c in ln.split(",")] for ln in text.splitlines() if ln.strip()]
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(BytesIO(data)) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
        sheets = sorted(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))
        root = ET.fromstring(z.read(sheets[0]))
    rows = []
    for row in root.iter(f"{{{ns['m']}}}row"):
        cells = {}
        for c in row.findall("m:c", ns):
            ref = c.get("r", "A1")
            col = 0
            for ch in ref:
                if ch.isalpha():
                    col = col * 26 + (ord(ch.upper()) - 64)
            v = c.find("m:v", ns)
            if c.get("t") == "s" and v is not None:
                val = shared[int(v.text)]
            elif c.get("t") == "inlineStr":
                val = "".join(t.text or "" for t in c.iter(f"{{{ns['m']}}}t"))
            else:
                val = v.text if v is not None else ""
            cells[col - 1] = val or ""
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
    return rows


# =====================================================================
# Shared state: everything the browser can see
# =====================================================================
class Hub:
    """One object that the radio thread writes to and the web server
    reads from. The lock keeps the two from tripping over each other."""

    def __init__(self, simulate=False):
        self.lock = threading.RLock()
        self.simulate = simulate
        self.station = 0                 # our station number (from the radio)
        self.radio = {"connected": False, "port": "", "fw": "", "needs_station": False}
        self.vehicles = {}               # node -> latest telemetry dict
        self.chats = []                  # newest last, at most 200
        self.my_marks = {}               # id -> {kind, lat, lon, label}
        self.next_mark_id = 1
        self.other_marks = {}            # "from-id" -> {from, id, kind, lat, lon, label, seen}
        self.roster = []
        self.notes = []                  # recent "# ..." lines from the board
        self.boards = {}                 # port -> hello dict, for the Setup page
        self.port_problems = []          # [{port, problem: busy|silent}]
        self.camera = {"url": "", "found_by": "", "searching": False, "ip": ""}
        self.listeners = []              # one queue per open browser tab
        self.next_ref = 1
        self.pending_refs = {}           # ref -> chat dict (to show "delivered")
        self.settings = load_settings()
        self.load_marks()

    # ---------------- browser events ----------------
    def publish(self, event, data):
        """Send one named event to every open dashboard tab."""
        with self.lock:
            for q in list(self.listeners):
                try:
                    q.put_nowait((event, data))
                except queue.Full:
                    pass                  # a stuck tab must not block the radio

    def snapshot(self):
        with self.lock:
            return {
                "station": self.station,
                "radio": dict(self.radio),
                "vehicles": {str(k): self._with_age(v) for k, v in self.vehicles.items()},
                "chats": self.chats[-200:],
                "my_marks": [dict(id=i, **m) for i, m in sorted(self.my_marks.items())],
                "other_marks": list(self.other_marks.values()),
                "roster": self.roster,
                "notes": self.notes[-50:],
                "boards": [dict(port=p, **h) for p, h in self.boards.items()],
                "port_problems": list(self.port_problems),
                "camera": dict(self.camera),
                "settings": dict(self.settings),
                "simulate": self.simulate,
                "limits": {"chat_bytes": CHAT_MAX_BYTES, "marks": MAX_OWN_MARKS,
                           "label": MARK_LABEL_MAX, "stations": MAX_STATIONS},
            }

    @staticmethod
    def _with_age(v):
        out = dict(v)
        out["age_s"] = round(now_s() - v.get("_at", 0), 1)
        out.pop("_at", None)
        return out

    def note(self, text):
        with self.lock:
            self.notes.append(f"{time.strftime('%H:%M:%S')} {text}")
            self.notes = self.notes[-200:]
        self.publish("note", {"text": text})

    # ---------------- marks: saved on this laptop ----------------
    def load_marks(self):
        try:
            data = json.loads(MARKS_FILE.read_text(encoding="utf-8"))
            self.my_marks = {int(k): v for k, v in data.get("marks", {}).items()}
            self.next_mark_id = int(data.get("next_id", 1))
        except (OSError, ValueError):
            self.my_marks, self.next_mark_id = {}, 1

    def save_marks(self):
        DATA.mkdir(exist_ok=True)
        MARKS_FILE.write_text(json.dumps(
            {"next_id": self.next_mark_id, "marks": self.my_marks}, indent=2), encoding="utf-8")


def near_zero(lat, lon):
    """A GPS spot at or near 0,0 is what a GPS says before it knows better."""
    return abs(lat) < 0.5 and abs(lon) < 0.5


def valid_lat_lon(lat, lon):
    return (isinstance(lat, (int, float)) and isinstance(lon, (int, float))
            and not isinstance(lat, bool) and not isinstance(lon, bool)
            and math.isfinite(lat) and math.isfinite(lon)
            and -90 <= lat <= 90 and -180 <= lon <= 180 and not near_zero(lat, lon))


def old_field_to_gps(lat0, lon0, bearing_deg, x_m, y_m):
    """The v5 field map's arithmetic, kept only to move an old target over:
    x metres along the field from its (0,0) corner, y metres across it."""
    b = math.radians(bearing_deg)
    dn = x_m * math.cos(b) + y_m * math.sin(b)
    de = x_m * math.sin(b) - y_m * math.cos(b)
    return lat0 + dn / M_PER_DEG, lon0 + de / (M_PER_DEG * math.cos(math.radians(lat0)))


def migrate_settings(raw):
    """Older settings.json files kept the target as feet from a calibrated
    field corner. Turn that into a GPS position, once. Returns the target
    (lat, lon), or None if there is nothing to move over."""
    try:
        if raw.get("target_lat") is not None or raw.get("dest_x_ft") is None or raw.get("dest_y_ft") is None:
            return None
        lat0, lon0 = float(raw.get("field_origin_lat") or 0), float(raw.get("field_origin_lon") or 0)
        if near_zero(lat0, lon0):
            return None               # the field was never set up: nothing to go on
        lat, lon = old_field_to_gps(lat0, lon0, float(raw.get("field_bearing_deg") or 0),
                                    float(raw["dest_x_ft"]) * FT, float(raw["dest_y_ft"]) * FT)
        return round(lat, 7), round(lon, 7)
    except (TypeError, ValueError):
        return None


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return s
    if not isinstance(raw, dict):
        return s
    s.update({k: v for k, v in raw.items() if k in DEFAULT_SETTINGS})
    hidden, error = settings_update({"hidden_vehicles": s["hidden_vehicles"]})
    s["hidden_vehicles"] = [] if error else hidden["hidden_vehicles"]   # a file edited by hand
    moved = migrate_settings(raw)
    if moved:
        s["target_lat"], s["target_lon"] = moved
        # Keep the old keys (unused), but empty the old target so this
        # happens only once, even if the target is cleared later.
        raw.update(target_lat=moved[0], target_lon=moved[1], dest_x_ft=None, dest_y_ft=None)
        try:
            SETTINGS_FILE.write_text(json.dumps(raw, indent=2), encoding="utf-8")
        except OSError:
            pass
    return s


def settings_update(body):
    """What the Setup page sent, checked. Returns (changes, error)."""
    changes = {k: body[k] for k in DEFAULT_SETTINGS if k in body}
    if "target_lat" in changes or "target_lon" in changes:
        lat, lon = changes.get("target_lat"), changes.get("target_lon")
        if lat is None and lon is None:
            changes.update(target_lat=None, target_lon=None)
        elif not valid_lat_lon(lat, lon):
            return {}, ("That is not a GPS position. Latitude is a number between -90 and 90, "
                        "longitude between -180 and 180, for example 32.7157 and -117.1611.")
    if "hidden_vehicles" in changes:
        hidden = changes["hidden_vehicles"]
        if not isinstance(hidden, list) or not all(
                isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= MAX_STATIONS for n in hidden):
            return {}, f"Hidden vehicles must be a list of station numbers from 1 to {MAX_STATIONS}."
        changes["hidden_vehicles"] = sorted(set(hidden))
    return changes, ""


def save_settings(s):
    """Save the settings, keeping any old keys already in the file (unused)."""
    DATA.mkdir(exist_ok=True)
    try:
        old = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        old = old if isinstance(old, dict) else {}
    except (OSError, ValueError):
        old = {}
    old.update(s)
    SETTINGS_FILE.write_text(json.dumps(old, indent=2), encoding="utf-8")


def log_chat(line):
    """Append one line to today's chat log on this laptop."""
    try:
        CHAT_LOG_DIR.mkdir(parents=True, exist_ok=True)
        f = CHAT_LOG_DIR / f"{dt.date.today().isoformat()}.txt"
        with f.open("a", encoding="utf-8") as out:
            out.write(f"{time.strftime('%H:%M:%S')}  {line}\n")
    except OSError:
        pass


def who(n):
    return "everyone" if n == 0 else f"Station {n}"


# =====================================================================
# The station logic: what to do with each line from the radio
# =====================================================================
class Station:
    def __init__(self, hub):
        self.hub = hub
        self.link = None                  # object with .send(line); set by the radio side
        self.last_refresh = 0.0
        self.last_sync_reply = 0.0

    def send(self, line):
        if self.link is None:
            return False
        return self.link.send(line)

    # ---------------- board -> dashboard ----------------
    def handle(self, msg):
        h = self.hub
        t = msg.get("type")
        if t == "note":
            h.note(msg["text"])
        elif t == "hello":
            with h.lock:
                h.station = int(msg.get("station") or 0)
                h.radio.update(connected=True, fw=msg.get("fw", ""),
                               needs_station=(h.station == 0))
            h.publish("status", self.status())
            if h.station:
                # We may have restarted while the radio kept running: ask
                # everyone for their marks, and send ours.
                self.send("sync")
                self.refresh_marks(force=True)
        elif t == "telemetry":
            msg["_at"] = now_s()
            with h.lock:
                h.vehicles[int(msg.get("node", 0))] = msg
            h.publish("telemetry", Hub._with_age(msg))
        elif t == "chat":
            frm, to = int(msg.get("from", 0)), int(msg.get("to", 0))
            chat = {"id": msg.get("id"), "from": frm, "to": to,
                    "text": clean_text(msg.get("text", ""), 400), "time": time.strftime("%H:%M")}
            with h.lock:
                if any(c.get("id") == chat["id"] for c in h.chats[-50:]):
                    return                # already shown
                h.chats.append(chat)
                h.chats = h.chats[-200:]
            log_chat(f"{who(frm)} -> {who(to)}: {chat['text']}")
            h.publish("chat", chat)
        elif t == "mark":
            frm, mid = int(msg.get("from", 0)), int(msg.get("id", 0))
            key = f"{frm}-{mid}"
            with h.lock:
                if msg.get("action") == "remove":
                    h.other_marks.pop(key, None)
                else:
                    h.other_marks[key] = {
                        "key": key, "from": frm, "id": mid, "kind": int(msg.get("kind", 3)),
                        "lat": float(msg.get("lat", 0)), "lon": float(msg.get("lon", 0)),
                        "label": clean_text(msg.get("label", ""), 60), "seen": now_s()}
            h.publish("marks", self.marks_payload())
        elif t == "marklist":
            frm, ids = int(msg.get("from", 0)), {int(i) for i in msg.get("ids", [])}
            with h.lock:
                for key in [k for k, m in h.other_marks.items() if m["from"] == frm]:
                    if h.other_marks[key]["id"] not in ids:
                        del h.other_marks[key]   # its removal message was lost
                    else:
                        h.other_marks[key]["seen"] = now_s()
            h.publish("marks", self.marks_payload())
        elif t == "sync":
            if now_s() - self.last_sync_reply > 5:      # many stations may ask at once
                self.last_sync_reply = now_s()
                self.refresh_marks(force=True)
        elif t == "sent":
            ref, state = int(msg.get("ref", -1)), msg.get("state", "")
            with h.lock:
                chat = h.pending_refs.get(ref)
                if chat:
                    chat["state"] = state
                    if state in ("confirmed", "failed", "sent", "busy"):
                        h.pending_refs.pop(ref, None)
            if chat:
                h.publish("chat_state", {"ref": ref, "state": state})
        elif t == "roster":
            with h.lock:
                h.roster = msg.get("nodes", [])
        elif t == "error":
            h.note("Radio says: " + str(msg.get("text", "")))

    def status(self):
        h = self.hub
        with h.lock:
            own = h.vehicles.get(10 + h.station) if h.station else None
            return {"station": h.station, "radio": dict(h.radio),
                    "vehicle_age": round(now_s() - own["_at"], 1) if own else None,
                    "camera": dict(h.camera)}

    def marks_payload(self):
        h = self.hub
        with h.lock:
            for key in [k for k, m in h.other_marks.items() if now_s() - m["seen"] > MARK_FORGET_S]:
                del h.other_marks[key]
            return {"mine": [dict(id=i, **m) for i, m in sorted(h.my_marks.items())],
                    "others": list(h.other_marks.values())}

    # ---------------- dashboard -> board ----------------
    def send_chat(self, to, text):
        h = self.hub
        text = clean_text(text, CHAT_MAX_BYTES)
        if not text:
            return {"ok": False, "error": "Type a message first."}
        if not h.station:
            return {"ok": False, "error": "This station has no number yet."}
        if to < 0 or to > MAX_STATIONS or to == h.station:
            return {"ok": False, "error": "Pick who to send it to."}
        with h.lock:
            ref = h.next_ref
            h.next_ref += 1
            chat = {"id": f"me-{ref}", "ref": ref, "from": h.station, "to": to, "text": text,
                    "time": time.strftime("%H:%M"), "state": "sending", "mine": True}
            h.chats.append(chat)
            h.pending_refs[ref] = chat
        if not self.send(f"chat {to} {ref} {text}"):
            chat["state"] = "failed"
            return {"ok": False, "error": "The radio is not connected."}
        log_chat(f"{who(h.station)} (this laptop) -> {who(to)}: {text}")
        h.publish("chat", chat)
        return {"ok": True, "chat": chat}

    def add_mark(self, kind, lat, lon, label):
        h = self.hub
        if not h.station:
            return {"ok": False, "error": "This station has no number yet."}
        if kind not in (1, 2, 3, 4):
            return {"ok": False, "error": "Unknown kind of mark."}
        if not valid_lat_lon(lat, lon):
            return {"ok": False, "error": "That spot is not on the map."}
        with h.lock:
            if len(h.my_marks) >= MAX_OWN_MARKS:
                return {"ok": False, "error": f"Your station already has {MAX_OWN_MARKS} marks. Remove one first."}
            mid = h.next_mark_id
            h.next_mark_id = mid + 1 if mid < 65535 else 1
            # "made" lets the map tell today's marks from ones kept from another day.
            h.my_marks[mid] = {"kind": kind, "lat": lat, "lon": lon,
                               "label": clean_text(label, MARK_LABEL_MAX), "made": round(now_s())}
            h.save_marks()
        self._send_mark(mid)
        self.send_marklist()
        h.publish("marks", self.marks_payload())
        return {"ok": True, "id": mid}

    def remove_mark(self, mid):
        h = self.hub
        with h.lock:
            if mid not in h.my_marks:
                return {"ok": False, "error": "You can only remove your own station's marks."}
            del h.my_marks[mid]
            h.save_marks()
        self.send(f"mark remove {mid}")
        self.send_marklist()
        h.publish("marks", self.marks_payload())
        return {"ok": True}

    def _send_mark(self, mid):
        m = self.hub.my_marks.get(mid)
        if m:
            self.send(f"mark add {mid} {m['kind']} {m['lat']:.7f} {m['lon']:.7f} {m['label']}")

    def send_marklist(self):
        ids = ",".join(str(i) for i in sorted(self.hub.my_marks))
        self.send(f"marklist {ids}")

    def refresh_marks(self, force=False):
        """Re-send every one of our marks, then the list of their ids."""
        if not self.hub.station or (not force and now_s() - self.last_refresh < MARK_REFRESH_S):
            return
        self.last_refresh = now_s()
        for mid in sorted(self.hub.my_marks):
            self._send_mark(mid)
            time.sleep(0.05)              # spread them out a little on the radio
        self.send_marklist()


# =====================================================================
# The real radio: USB serial ports
# =====================================================================
class SerialLink:
    """One open USB port. Reads lines in its own thread."""

    def __init__(self, port, on_line, on_close):
        self.port = port
        self.opened_at = time.time()
        self.identified = False           # set once the board says which board it is
        # On most ESP32 boards the USB chip's DTR and RTS wires are joined to
        # the RESET and BOOT pins. Python switches both on when it opens a
        # port, which can leave a board stuck in "waiting for a new program"
        # mode and silent. Keep both off, like the Arduino Serial Monitor.
        self.ser = serial.Serial()
        self.ser.port, self.ser.baudrate, self.ser.timeout = port, 115200, 0.5
        self.ser.dtr = False
        self.ser.rts = False
        self.ser.open()
        self.on_line, self.on_close = on_line, on_close
        self.wlock = threading.Lock()
        self.closed = False
        threading.Thread(target=self._run, daemon=True).start()

    def send(self, line):
        try:
            with self.wlock:
                self.ser.write((line.replace("\n", " ") + "\n").encode("utf-8"))
            return True
        except (serial.SerialException, OSError):
            return False

    def close(self):
        """Let go of the USB port (for the installer). The reading thread
        notices, stops, and calls on_close."""
        self.closed = True
        try:
            self.ser.close()
        except Exception:
            pass

    def _run(self):
        buf = b""
        next_ask, asks = time.time() + 1.0, 0
        try:
            while not self.closed:
                # Ask "who are you?" until the board answers (it may still be
                # starting up, e.g. a camera joining WiFi takes a few seconds).
                if not self.identified and asks < 20 and time.time() >= next_ask:
                    self.send("info")
                    asks += 1
                    next_ask = time.time() + 3
                chunk = self.ser.read(512)
                if not chunk:
                    continue
                buf += chunk
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    self.on_line(self, raw.decode("utf-8", errors="replace"))
        except (serial.SerialException, OSError):
            pass
        finally:
            try:
                self.ser.close()
            except Exception:
                pass
            self.on_close(self)


class PortWatcher:
    """Opens every USB serial port, waits for each board to say which
    board it is, and connects the station radio to the station logic.
    Other boards (a camera or vehicle plugged in for setup) are listed
    on the Setup page instead.

    While the installer is putting a program on a board, that board's
    port is "paused": the watcher lets go of it and does not open it
    again until the installer is finished (two programs cannot use one
    USB port at the same time)."""

    def __init__(self, hub, station, fixed_port=None, list_ports=None, open_link=None):
        self.hub, self.station, self.fixed = hub, station, fixed_port
        self.list_ports = list_ports or self._usb_ports      # -> [{"port", "desc"}]
        self.open_link = open_link or SerialLink              # (port, on_line, on_close)
        self.links = {}                   # port -> SerialLink
        self.kind = {}                    # port -> board name from its hello
        self.busy = set()                 # ports another program is using
        self.hello = {}                   # port -> the whole hello message
        self.paused = set()               # ports the installer is using
        self.open_lock = threading.Lock()

    def _usb_ports(self):
        if self.fixed:
            return [{"port": self.fixed, "desc": ""}]
        return [{"port": p.device, "desc": p.description or ""}
                for p in serial.tools.list_ports.comports() if p.vid is not None]

    def scan_once(self):
        """Open every USB port that is not open yet (and not paused)."""
        ports = [p["port"] for p in self.list_ports()]
        self.busy &= set(ports)           # forget ports that were unplugged
        for port in ports:
            with self.open_lock:
                if port in self.links or port in self.paused:
                    continue
                try:
                    self.links[port] = self.open_link(port, self.on_line, self.on_close)
                    self.busy.discard(port)
                except (OSError, ValueError):   # pyserial's SerialException is an OSError
                    self.busy.add(port)  # busy (Serial Monitor open?) - try again in 3 s

    def run(self):
        while True:
            try:
                self.scan_once()
                self.report_problems()
            except Exception as e:        # never let the watcher die
                self.hub.note(f"USB check failed: {e}")
            time.sleep(3)

    def report_problems(self):
        """Tell the Set up a board section about USB ports that are busy or
        silent, in words a first-time user can act on."""
        problems = [{"port": p, "problem": "busy"} for p in sorted(self.busy)]
        problems += [{"port": p, "problem": "silent"} for p, link in list(self.links.items())
                     if not getattr(link, "identified", True)
                     and time.time() - getattr(link, "opened_at", time.time()) > 8]
        with self.hub.lock:
            changed = problems != self.hub.port_problems
            self.hub.port_problems = problems
        if changed:
            self.hub.publish("ports", problems)

    def port_list(self):
        """Every USB serial port, and what the board on it said it is."""
        out = []
        for p in self.list_ports():
            h = self.hello.get(p["port"], {})
            out.append({"port": p["port"], "desc": p.get("desc", ""),
                        "board": h.get("board", ""), "station": h.get("station", 0),
                        "fw": h.get("fw", ""), "busy": p["port"] in self.paused})
        return out

    # ---------------- hand-off to the installer ----------------
    def release(self, port, timeout=5.0, settle=0.4):
        """Close our connection to `port` and keep it closed until resume()."""
        with self.open_lock:
            self.paused.add(port)
            link = self.links.get(port)
            self.hello.pop(port, None)
        if link:
            link.close()
            end = time.time() + timeout
            while self.links.get(port) is link and time.time() < end:
                time.sleep(0.05)          # wait for the reading thread to stop
            if self.links.get(port) is link:
                self.on_close(link)
            time.sleep(settle)            # Windows needs a moment to free the port

    def resume(self, port):
        with self.open_lock:
            self.paused.discard(port)
        try:
            self.scan_once()              # open it again straight away
        except Exception:
            pass                          # the watcher's loop tries again soon

    def wait_for_hello(self, port, timeout=15.0):
        end = time.time() + timeout
        while time.time() < end:
            if port in self.hello:
                return dict(self.hello[port])
            time.sleep(0.25)
        return None

    def on_line(self, link, line):
        msg = parse_board_line(line)
        if msg is None:
            return
        if msg["type"] == "hello":
            link.identified = True
            self.kind[link.port] = msg.get("board", "")
            self.hello[link.port] = msg
            with self.hub.lock:
                if msg.get("board") == "station-radio":
                    self.hub.boards.pop(link.port, None)
                else:
                    self.hub.boards[link.port] = msg
            self.hub.publish("boards", self.hub.snapshot()["boards"])
        board = self.kind.get(link.port)
        if board == "station-radio":
            if self.station.link is not link:
                self.station.link = link
                with self.hub.lock:
                    self.hub.radio.update(connected=True, port=link.port)
                self.hub.note(f"Station radio found on {link.port}")
            self.station.handle(msg)
        elif board and msg["type"] in ("saved", "error", "note"):
            self.hub.publish("board_reply", {"port": link.port, **msg})

    def on_close(self, link):
        with self.open_lock:
            if self.links.get(link.port) is not link:
                return                    # an older link; a new one may be open already
            self.links.pop(link.port, None)
            self.kind.pop(link.port, None)
            self.hello.pop(link.port, None)
        with self.hub.lock:
            self.hub.boards.pop(link.port, None)
        if self.station.link is link:
            self.station.link = None
            with self.hub.lock:
                self.hub.radio.update(connected=False, port="")
            self.hub.note("The station radio was unplugged.")
            self.hub.publish("status", self.station.status())
        self.hub.publish("boards", self.hub.snapshot()["boards"])

    def board_send(self, port, lines):
        link = self.links.get(port)
        if not link:
            return False
        for ln in lines:
            link.send(ln)
            time.sleep(0.15)
        return True


# =====================================================================
# Installing a program on a board (no Arduino IDE needed)
# =====================================================================
# tools/build_firmware.py builds the three sketches and leaves, for each
# one, the four pieces the Arduino IDE writes to a board, plus
# firmware/manifest.json saying where on the board each piece goes.
# esptool (Espressif's own uploader, the one the IDE uses too) copies
# them onto the board. The pieces skip the part of the board's memory
# where it keeps its station number and WiFi list, so those survive.

def load_firmware(folder=None):
    """(manifest, problem). problem is a plain sentence, or "" if every
    file is there and unchanged."""
    folder = Path(folder or FIRMWARE_DIR)
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, ("The program files are missing from the firmware folder. "
                      "Get a fresh copy of the FindTheTarget_v5 folder.")
    for prog in manifest.get("programs", []):
        for f in prog.get("files", []):
            p = folder / f["path"]
            try:
                data = p.read_bytes()
            except OSError:
                return manifest, f"A program file is missing ({f['path']}). Get a fresh copy of the folder."
            if len(data) != f["size"] or hashlib.sha256(data).hexdigest() != f["sha256"]:
                return manifest, f"A program file is damaged ({f['path']}). Get a fresh copy of the folder."
    return manifest, ""


def arduino15_folder():
    if sys.platform.startswith("win"):
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Arduino15"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Arduino15"
    return Path.home() / ".arduino15"


def find_esptool(arduino15=None, have_module=None):
    """The command that runs esptool, as a list, or None.
    1st choice: the esptool Python package (the Start Dashboard launchers install it).
    2nd choice: the esptool program inside the Arduino IDE's esp32 package."""
    if have_module is None:
        have_module = importlib.util.find_spec("esptool") is not None
    if have_module:
        return [sys.executable, "-m", "esptool"]
    tools = Path(arduino15 or arduino15_folder()) / "packages" / "esp32" / "tools" / "esptool_py"
    found = []
    for d in tools.glob("*"):
        for name in ("esptool.exe", "esptool"):
            if (d / name).is_file():
                version = tuple(int(x) for x in re.findall(r"\d+", d.name))
                found.append((version, str(d / name)))
                break
    return [max(found)[1]] if found else None


def esptool_command(esptool, port, program, folder=None, baud=FLASH_BAUD):
    """The whole esptool command line for putting `program` (one entry of
    the manifest) on the board at `port`. These spellings work with
    esptool 4 and 5."""
    folder = Path(folder or FIRMWARE_DIR)
    cmd = list(esptool) + [
        "--chip", program.get("chip", "esp32"), "--port", port, "--baud", str(baud),
        "--before", "default_reset", "--after", "hard_reset",
        "write_flash", "-z", "--flash_mode", "keep", "--flash_freq", "keep", "--flash_size", "keep"]
    for f in sorted(program["files"], key=lambda f: int(f["offset"], 16)):
        cmd += [f["offset"], str(folder / f["path"])]
    return cmd


class FlashProgress:
    """Turns esptool's output into a stage and a percent for the page.
    The percent is worked out from the "Writing at 0x..." address, which
    esptool 4 and 5 both print, over all four pieces together."""

    def __init__(self, files):
        self.files = sorted(((int(f["offset"], 16), int(f["size"])) for f in files))
        self.total = sum(size for _, size in self.files) or 1
        self.verified = 0                 # pieces esptool has finished and checked
        self.percent = 0

    def _done_before(self, n):
        return sum(size for _, size in self.files[:n])

    def feed(self, line):
        """One line of esptool output -> {"stage", "percent"} or None."""
        low = line.lower()
        if "connecting" in low:
            return {"stage": "connecting", "percent": self.percent}
        m = re.search(r"writing at 0x([0-9a-f]+)", low)
        if m:
            addr = int(m.group(1), 16)
            for i, (off, size) in enumerate(self.files):
                if off <= addr <= off + size:
                    done = self._done_before(i) + (addr - off)
                    self.percent = max(self.percent, min(99, int(100 * done / self.total)))
                    break
            return {"stage": "writing", "percent": self.percent}
        if "hash of data verified" in low:
            self.verified += 1
            self.percent = max(self.percent, min(99, int(100 * self._done_before(self.verified) / self.total)))
            return {"stage": "writing", "percent": self.percent}
        if "hard resetting" in low:
            self.percent = 100
            return {"stage": "restarting", "percent": 100}
        return None


STAGE_WORDS = {
    "releasing": "Getting ready…",
    "connecting": "Talking to the board…",
    "writing": "Copying the program onto the board…",
    "restarting": "Restarting the board…",
    "waiting": "Installed! Waiting for the board to start up…",
}


def explain_flash_error(log):
    """esptool's messages -> one sentence a grown-up without tech
    experience can act on."""
    low = log.lower()
    if "install took too long" in low:
        return "The install took too long and was stopped. Unplug the board, plug it back in, and try again."
    if re.search(r"this chip is [^\n]* not esp32\b", low) or "wrong --chip" in low or "wrong chip" in low:
        return ("This board is a different kind of ESP32. These programs need a plain ESP32 "
                "(like the sensor board's ESP32 or the Freenove WROVER camera).")
    # esptool 5 says "the port is busy or doesn't exist" either way, so go
    # by the error Windows (or Linux) gave underneath.
    if "permissionerror" in low or "access is denied" in low or "resource busy" in low:
        return ("Another program is using this USB port. Close the Arduino IDE (or its Serial "
                "Monitor) and any other dashboard window, then try again.")
    if "could not open" in low or "port doesn't exist" in low or "filenotfounderror" in low:
        return "The board was unplugged, or its USB port went away. Plug it back in and try again."
    if any(s in low for s in ("failed to connect", "no serial data received", "wrong boot mode",
                              "timed out waiting for packet", "download mode")):
        return ("The board did not answer. Hold down the BOOT button on the board, press Install "
                "again, and let go when the bar starts moving. If that does not help, try another "
                "USB cable (some cables only charge).")
    if "exceeds" in low or "does not fit" in low or "doesn't fit" in low or "too big" in low:
        return "This board has less memory than the program needs."
    if any(s in low for s in ("serialexception", "stopped responding", "lost connection",
                              "returned no data", "writefile failed", "clearcommerror")):
        return ("The USB connection dropped while copying. Try another USB cable or another USB "
                "port on the laptop, then try again.")
    return ("Something went wrong while installing. Unplug the board, plug it back in, and try "
            "again. Nothing is broken: a board can always be installed again.")


class Flasher:
    """Runs one install at a time and tells the page how it is going
    (event "flash"). Steps: let go of the port, run esptool, open the
    port again, wait for the board's hello."""

    def __init__(self, hub, watcher, folder=None, esptool=None, popen=subprocess.Popen):
        self.hub, self.watcher = hub, watcher
        self.folder = Path(folder or FIRMWARE_DIR)
        self._esptool = esptool           # None = look for it when needed
        self.popen = popen
        self.lock = threading.Lock()
        self.state = {"busy": False, "port": "", "program": "", "title": "", "stage": "",
                      "percent": 0, "text": "", "ok": None, "error": "", "log": "", "hello": None}

    def esptool(self):
        return self._esptool or find_esptool()

    def info(self):
        manifest, problem = load_firmware(self.folder)
        if not problem and not self.esptool():
            problem = ("The installer tool (esptool) is missing. Connect this laptop to the "
                       "internet once and double-click Start Dashboard again.")
        with self.lock:
            state = dict(self.state)
        return {"problem": problem, "state": state,
                "built": (manifest or {}).get("built", ""),
                "programs": [{"id": p["id"], "title": p["title"], "fw": p.get("fw", "")}
                             for p in (manifest or {}).get("programs", [])]}

    def _update(self, **kw):
        with self.lock:
            self.state.update(kw)
            if "stage" in kw and "text" not in kw:
                self.state["text"] = STAGE_WORDS.get(kw["stage"], "")
            state = dict(self.state)
        self.hub.publish("flash", state)

    def start(self, port, program_id):
        manifest, problem = load_firmware(self.folder)
        if problem:
            return {"ok": False, "error": problem}
        prog = next((p for p in manifest.get("programs", []) if p["id"] == program_id), None)
        if prog is None:
            return {"ok": False, "error": "That program is not in the firmware folder."}
        tool = self.esptool()
        if not tool:
            return {"ok": False, "error": self.info()["problem"]}
        if port not in [p["port"] for p in self.watcher.port_list()]:
            return {"ok": False, "error": "That board is not plugged in any more. Plug it in and look again."}
        with self.lock:
            if self.state["busy"]:
                return {"ok": False, "error": "Another board is being installed. Wait until it is finished."}
            self.state.update(busy=True, port=port, program=prog["id"], title=prog["title"],
                              stage="releasing", text=STAGE_WORDS["releasing"], percent=0,
                              ok=None, error="", log="", hello=None)
        cmd = esptool_command(tool, port, prog, self.folder)
        threading.Thread(target=self._run, args=(port, prog, cmd), daemon=True).start()
        return {"ok": True}

    def _run(self, port, prog, cmd):
        self.hub.note(f"Installing {prog['title']} on {port}…")
        self._update(stage="releasing")
        log, rc = [], -1
        self.watcher.release(port)
        try:
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
                       NO_COLOR="1", TERM="dumb", COLUMNS="200")
            proc = self.popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            timer = threading.Timer(FLASH_TIME_LIMIT_S,
                                    lambda: (log.append("(the install took too long)"), proc.kill()))
            timer.start()
            progress = FlashProgress(prog["files"])
            last = None
            try:
                for raw in iter(proc.stdout.readline, b""):
                    for piece in re.split(r"[\r\n]+", raw.decode("utf-8", errors="replace")):
                        if not piece.strip() or piece.startswith("WARNING: Deprecated"):
                            continue      # esptool 5 nagging about esptool 4 spellings
                        log.append(piece.rstrip())
                        ev = progress.feed(piece)
                        if ev and ev != last:
                            last = ev
                            self._update(**ev)
                rc = proc.wait()
            finally:
                timer.cancel()
        except OSError as e:
            log.append(f"Could not start esptool: {e}")
        finally:
            self.watcher.resume(port)
        text_log = "\n".join(log[-60:])
        if rc != 0:
            error = explain_flash_error(text_log)
            self.hub.note(f"Install on {port} did not work: {error}")
            self._update(busy=False, ok=False, stage="failed", text="It did not work.",
                         error=error, log=text_log)
            return
        self._update(stage="waiting", percent=100, log=text_log)
        hello = self.watcher.wait_for_hello(port)
        self.hub.note(f"Installed {prog['title']} on {port}.")
        self._update(busy=False, ok=True, stage="done", hello=hello,
                     text=f"✔ {prog['title']} is installed." if hello else
                          f"✔ {prog['title']} is installed, but the board has not started talking yet. "
                          "Unplug it and plug it back in.")


# =====================================================================
# Pretend radio for --simulate (no hardware needed)
# =====================================================================
class SimRadio:
    """Prints the same lines a real StationRadio_v5 would, for our own
    station plus some made-up ones driving around a pretend field. It
    sends GPS positions, like real vehicles, so it needs no field set up."""

    CENTER = (32.7157, -117.1611)     # the middle of the pretend field (no setup needed)
    FRIENDLY = ["Found something by the goal!", "Heading to the center circle",
                "Watch out for the cone", "Need help over here", "On my way",
                "Yes!", "Great job everyone", "Meet at the corner flag"]

    def __init__(self, hub, station, count, my_station=1):
        self.hub, self.station, self.count = hub, station, max(1, min(count, MAX_STATIONS))
        self.me = my_station
        self.seq = 0
        self.sim_marks = {}               # (station, id) -> mark
        station.link = self

    def emit(self, obj):
        self.station.handle(obj)

    def send(self, line):
        """A command from the dashboard, answered the way the board would."""
        words = line.split(" ", 3)
        cmd = words[0]
        if cmd == "chat" and len(words) >= 4:
            to, ref = int(words[1]), int(words[2])
            if to == 0:
                self.emit({"type": "sent", "ref": ref, "state": "sent"})
            else:
                self.emit({"type": "sent", "ref": ref, "state": "sending"})
                ok = to <= self.count
                threading.Timer(0.6, self.emit, [{"type": "sent", "ref": ref,
                                                  "state": "confirmed" if ok else "failed"}]).start()
        elif cmd == "station" and len(words) > 1:
            self.me = int(words[1])
            self.hello()
        elif cmd == "info":
            self.hello()
        elif cmd == "sync":
            threading.Timer(0.3, self.send_sim_marks).start()
        return True

    def hello(self):
        self.emit({"type": "hello", "board": "station-radio", "fw": "5.0-sim",
                   "station": self.me, "node": self.me, "net": 50, "ch": 1})

    def to_gps(self, x, y):
        """x metres east and y metres north of the pretend field's middle."""
        lat0, lon0 = self.CENTER
        return lat0 + y / M_PER_DEG, lon0 + x / (M_PER_DEG * math.cos(math.radians(lat0)))

    def spot(self, s, t):
        """Where pretend vehicle s is at time t, in metres east and north."""
        if s == self.count and self.count >= 3:
            # The explorer drives far out east and back every two minutes,
            # so the Whole field view has to grow to keep up with it.
            out = 70 * (0.5 - 0.5 * math.cos(2 * math.pi * t / 120))
            return 15 + out, -12 + 4 * math.sin(t / 7)
        a = t / (8 + 2 * s) + s           # everyone else drives a loop
        r = 8 + 3 * s
        return 4 * s - 8 + r * math.cos(a), 3 - 2 * s + r * math.sin(a)

    def broken_gps(self, s, t):
        """Station 2's GPS goes wrong for one minute in every four."""
        return s == 2 and self.count >= 3 and 150 <= t % 240 < 210

    def telemetry(self, s, t):
        """One telemetry line for pretend vehicle s at time t, as GPS."""
        x, y = self.spot(s, t)
        x2, y2 = self.spot(s, t + 0.5)
        heading = math.degrees(math.atan2(x2 - x, y2 - y)) % 360   # 0 = north, 90 = east
        speed_mph = math.hypot(x2 - x, y2 - y) / 0.5 / 0.44704
        lat, lon = self.to_gps(x, y)
        second = int(t)
        # Now and then a GPS gets it wrong; the map must not believe it.
        if s == 2 and second % 40 == 20:
            lat, lon = 0.0, 0.0                      # a GPS that has just woken up
        elif s == 3 and second % 50 == 25:
            lat += 2000 / M_PER_DEG                  # a sudden 2 km jump
        if self.broken_gps(s, t):
            # A GPS gone wrong for a whole minute: it keeps saying the same
            # spot 600 m away, so the map ends up believing it. This is what
            # the "Hide vehicle" button under the map is for.
            lat, lon = self.to_gps(40, 600)
        return {"type": "telemetry", "station": s, "node": 10 + s, "seq": self.seq,
                "uptime_ms": int(t * 1000), "sonar_ok": 1, "bmp_ok": 1, "gps_fix": 1,
                "mag_ok": 1, "distance_in": round(30 + 25 * math.sin(t / 3 + s), 1),
                "temp_f": 72.4, "pressure_atm": 1.0021, "bmp_alt_ft": 45.0, "sats": 9,
                "lat": round(lat, 7), "lon": round(lon, 7), "speed_mph": round(speed_mph, 1),
                "gps_alt_ft": 44.0, "course_deg": round(heading, 1),
                "heading_deg": round(heading, 1), "rssi": -55 - 3 * s, "relayed": False}

    def send_sim_marks(self):
        for (st, mid), m in self.sim_marks.items():
            self.emit({"type": "mark", "from": st, "action": "add", "id": mid, **m})
        for st in {k[0] for k in self.sim_marks}:
            self.emit({"type": "marklist", "from": st,
                       "ids": [k[1] for k in self.sim_marks if k[0] == st]})

    def run(self):
        self.hello()
        lat, lon = self.to_gps(25, -8)
        self.sim_marks[(2 if self.count >= 2 else self.me, 1)] = {
            "kind": 2, "lat": lat, "lon": lon, "label": "Puddle"}
        t0 = time.time()
        next_chat = t0 + 8
        while True:
            t = time.time() - t0
            self.seq += 1
            for s in range(1, self.count + 1):
                self.emit(self.telemetry(s, t))
            if self.count > 1 and time.time() > next_chat:
                next_chat = time.time() + random.uniform(15, 30)
                frm = random.choice([s for s in range(1, self.count + 1) if s != self.me])
                self.emit({"type": "chat", "id": f"{frm}-{self.seq}", "from": frm,
                           "to": random.choice([0, 0, self.me]),
                           "text": random.choice(self.FRIENDLY)})
            if self.seq % 30 == 1:
                self.send_sim_marks()
            if self.seq % 5 == 0:
                self.emit({"type": "roster", "nodes": [
                    {"id": n, "role": "base" if n < 10 else "vehicle", "rssi": -60, "age_s": 1}
                    for s in range(1, self.count + 1) for n in (s, 10 + s) if n != self.me]})
            time.sleep(1)


# =====================================================================
# Finding the camera on the WiFi network
# =====================================================================
def local_ipv4_addresses():
    found = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    try:                                  # the address used to reach the router
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # no packet is actually sent
        found.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return [ip for ip in found if ipaddress.ip_address(ip).is_private
            and not ip.startswith(("127.", "169.254."))]


# Talk to cameras directly, never through a proxy: a school or VPN proxy
# cannot reach a camera on the field router and would hide it.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def ask_whoami(host, timeout=0.6):
    try:
        with _DIRECT.open(f"http://{host}/whoami", timeout=timeout) as r:
            info = json.loads(r.read(200).decode("utf-8", errors="replace"))
            return info if info.get("board") == "camera" else None
    except Exception:
        return None


def find_camera(station, ask=None, my_addresses=None):
    """Look for the camera for this station. Returns (ip or None, report).

    Asks every address on this laptop's network(s) "/whoami" (about 2
    seconds). The report says which networks were searched and every
    camera that answered, whatever its station number, so the dashboard
    can explain a miss ("found a camera, but it is set to station 2")
    instead of just saying "not found"."""
    ask = ask or ask_whoami
    report = {"networks": [], "asked": 0, "cameras": [], "time": time.strftime("%H:%M:%S")}
    hosts = []
    for ip in (my_addresses if my_addresses is not None else local_ipv4_addresses()):
        net = ipaddress.ip_network(f"{ip}/24", strict=False)
        report["networks"].append(str(net))
        hosts += [str(h) for h in net.hosts() if str(h) != ip]
    try:                                  # the camera's own name, if this laptop can resolve it
        named = socket.gethostbyname(f"ftt-camera-{station}.local")
        if named not in hosts:
            hosts.insert(0, named)
    except OSError:
        pass
    report["asked"] = len(hosts)
    found = None
    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as pool:
        for host, info in zip(hosts, pool.map(ask, hosts)):
            if not info:
                continue
            st = int(info.get("station", 0) or 0)
            report["cameras"].append({"ip": host, "station": st,
                                      "camera_ok": bool(info.get("camera_ok", True))})
            if st == station and found is None:
                found = host
    return found, report


def camera_url(text):
    """What a grown-up typed in Setup -> a stream address. Accepts just
    "192.168.8.20", "192.168.8.20:81" or the full http://.../stream."""
    text = text.strip()
    if not text or text.startswith(("http://", "https://")):
        return text
    host = text.split("/")[0]
    if ":" not in host:
        host += ":81"
    return f"http://{host}/stream"


def laptop_wifi_name():
    """The WiFi network this laptop is on, or "" if unknown (Windows only)."""
    try:
        import subprocess
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True,
                             text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        for line in out.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "SSID":
                return value.strip()
    except Exception:
        pass
    return ""


def plugged_in_camera(hub):
    """A camera for this station that is plugged into USB right now, if any:
    its hello line tells us its WiFi name and address directly."""
    with hub.lock:
        for b in hub.boards.values():
            if b.get("board") == "camera" and int(b.get("station") or 0) == hub.station:
                return b
    return None


def camera_worker(hub):
    while True:
        try:
            cam_board = plugged_in_camera(hub)
            with hub.lock:
                hub.camera.update(laptop_wifi=laptop_wifi_name(),
                                  camera_wifi=(cam_board or {}).get("ssid", "") or hub.camera.get("camera_wifi", ""))
            manual = camera_url(hub.settings.get("camera_url", ""))
            if manual:
                with hub.lock:
                    hub.camera.update(url=manual, found_by="typed in Setup", searching=False)
            elif hub.station:
                ip = hub.camera.get("ip")
                if not ip and cam_board and cam_board.get("ip"):
                    ip = cam_board["ip"]          # it told us over USB
                info = ask_whoami(ip, 1.5) if ip else None
                if info and int(info.get("station", 0) or 0) == hub.station:
                    with hub.lock:                # still there: is its picture part working?
                        hub.camera.update(camera_ok=bool(info.get("camera_ok", True)))
                else:
                    with hub.lock:
                        hub.camera.update(searching=True)
                    hub.publish("camera", dict(hub.camera))
                    ip, report = find_camera(hub.station)
                    mine = next((c for c in report["cameras"] if c["ip"] == ip), None)
                    ok = bool(mine["camera_ok"]) if mine else True
                    with hub.lock:
                        hub.camera.update(searching=False, ip=ip or "", report=report, camera_ok=ok,
                                          url=f"http://{ip}:81/stream" if ip and ok else "",
                                          found_by="found on the WiFi" if ip else "")
                    if ip:
                        hub.note(f"Found the camera for station {hub.station} at {ip}")
                    else:
                        others = ", ".join(f"{c['ip']} (station {c['station']})" for c in report["cameras"])
                        hub.note(f"Camera search: asked {report['asked']} addresses on "
                                 f"{', '.join(report['networks']) or 'no network'}; "
                                 + (f"cameras that answered: {others}" if others else "no camera answered"))
            hub.publish("camera", dict(hub.camera))
        except Exception as e:
            hub.note(f"Camera search problem: {e}")
        time.sleep(15)


# =====================================================================
# Web server
# =====================================================================
def make_handler(hub, station, watcher, flasher=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):     # keep the console quiet
            pass

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            n = int(self.headers.get("Content-Length", 0) or 0)
            return self.rfile.read(min(n, 2_000_000)) if n else b""

        def _json(self):
            try:
                v = json.loads(self._body() or b"{}")
                return v if isinstance(v, dict) else {}
            except ValueError:
                return {}

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                self._send(200, (HERE / "dashboard.html").read_bytes(), "text/html; charset=utf-8")
            elif path == "/mapview.js":
                self._send(200, (HERE / "mapview.js").read_bytes(), "text/javascript; charset=utf-8")
            elif path == "/state":
                self._send(200, hub.snapshot())
            elif path == "/events":
                self.stream_events()
            elif path == "/ports":
                # For "Install a program on a board": every USB port, and the
                # programs in the firmware folder.
                if watcher is None or flasher is None:
                    self._send(200, {"available": False, "ports": [],
                                     "problem": "Installing programs needs real boards, so it is "
                                                "switched off in practice mode."})
                else:
                    self._send(200, {"available": True, "ports": watcher.port_list(), **flasher.info()})
            else:
                self._send(404, {"error": "unknown page"})

        def do_POST(self):
            path = self.path.split("?")[0]
            if path == "/chat":
                b = self._json()
                try:
                    to = int(b.get("to", 0))
                except (TypeError, ValueError):
                    to = -1
                self._send(200, station.send_chat(to, b.get("text", "")))
            elif path == "/mark":
                b = self._json()
                try:
                    if b.get("action") == "remove":
                        self._send(200, station.remove_mark(int(b["id"])))
                    else:
                        self._send(200, station.add_mark(int(b["kind"]), float(b["lat"]),
                                                         float(b["lon"]), b.get("label", "")))
                except (KeyError, TypeError, ValueError):
                    self._send(400, {"ok": False, "error": "bad mark"})
            elif path == "/settings":
                b = self._json()
                changes, error = settings_update(b)
                if error:
                    self._send(200, {"ok": False, "error": error})
                    return
                with hub.lock:
                    hub.settings.update(changes)
                    if "camera_url" in b:
                        hub.camera.update(ip="", url="")
                    save_settings(hub.settings)
                hub.publish("settings", dict(hub.settings))
                self._send(200, {"ok": True, "settings": hub.settings})
            elif path == "/station":
                n = int(self._json().get("station", 0) or 0)
                ok = 1 <= n <= MAX_STATIONS and station.send(f"station {n}")
                self._send(200, {"ok": bool(ok)})
            elif path == "/identify":
                self._send(200, {"ok": station.send("identify")})
            elif path == "/board":
                b = self._json()
                lines = [clean_text(x, 180) for x in b.get("lines", [])][:6]
                ok = watcher.board_send(b.get("port", ""), lines) if watcher else False
                self._send(200, {"ok": ok})
            elif path == "/install":
                b = self._json()
                if flasher is None:
                    self._send(200, {"ok": False, "error": "Installing is switched off in practice mode."})
                else:
                    self._send(200, flasher.start(str(b.get("port", "")), str(b.get("program", ""))))
            elif path == "/table":
                name = self.headers.get("X-Filename", "file.csv")
                try:
                    self._send(200, {"ok": True, "rows": read_table_file(name, self._body())})
                except Exception as e:
                    self._send(200, {"ok": False, "error": f"Could not read that file ({e})"})
            else:
                self._send(404, {"error": "unknown page"})

        def stream_events(self):
            """Server-Sent Events: each line is 'event: <type>' + 'data: <json>'."""
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            q = queue.Queue(maxsize=500)
            with hub.lock:
                hub.listeners.append(q)
            try:
                while True:
                    try:
                        event, data = q.get(timeout=2)
                        self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode("utf-8"))
                    except queue.Empty:
                        # Every 2 s: the station's status (also notices closed tabs).
                        self.wfile.write(f"event: status\ndata: {json.dumps(station.status())}\n\n".encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                with hub.lock:
                    if q in hub.listeners:
                        hub.listeners.remove(q)
    return Handler


def housekeeping(station):
    while True:
        try:
            station.refresh_marks()
        except Exception as e:
            station.hub.note(f"Mark refresh problem: {e}")
        time.sleep(1)


def main():
    ap = argparse.ArgumentParser(description="Find the Target v5 station dashboard")
    ap.add_argument("--simulate", type=int, metavar="N", default=0,
                    help="no hardware: pretend there are N stations")
    ap.add_argument("--as-station", type=int, default=1,
                    help="with --simulate: which station this laptop pretends to be")
    ap.add_argument("--port", help="use this USB port instead of searching (e.g. COM5)")
    ap.add_argument("--http", type=int, default=8000, help="web page port (default 8000)")
    ap.add_argument("--open", action="store_true", help="open the dashboard in the web browser")
    args = ap.parse_args()

    if args.simulate:
        # Practice mode keeps its own files, so it never mixes pretend
        # marks and chats into this station's real ones.
        global DATA, SETTINGS_FILE, MARKS_FILE, CHAT_LOG_DIR
        DATA = HERE / "data-practice"
        SETTINGS_FILE, MARKS_FILE, CHAT_LOG_DIR = DATA / "settings.json", DATA / "marks.json", DATA / "chat-log"
    hub = Hub(simulate=args.simulate > 0)
    station = Station(hub)
    watcher = flasher = None
    if args.simulate:
        sim = SimRadio(hub, station, args.simulate, args.as_station)
        threading.Thread(target=sim.run, daemon=True).start()
    else:
        if serial is None:
            raise SystemExit("pyserial is not installed. Run:  python -m pip install pyserial\n"
                             "(or double-click Start Dashboard, which does it for you)")
        watcher = PortWatcher(hub, station, args.port)
        flasher = Flasher(hub, watcher)
        threading.Thread(target=watcher.run, daemon=True).start()
        threading.Thread(target=camera_worker, args=(hub,), daemon=True).start()
    threading.Thread(target=housekeeping, args=(station,), daemon=True).start()

    # 127.0.0.1 = only this laptop can open the page. That also means
    # Windows does not pop up a firewall question.
    server = ThreadingHTTPServer(("127.0.0.1", args.http), make_handler(hub, station, watcher, flasher))
    server.daemon_threads = True
    print("==============================================")
    print(" Find the Target v5 - station dashboard")
    if args.simulate:
        print(f" SIMULATION: {args.simulate} pretend station(s), no hardware")
    print(f" Open:  http://localhost:{args.http}")
    print(" Leave this window open. Close it to stop.")
    print("==============================================")
    if args.open:
        import webbrowser
        threading.Timer(1.0, webbrowser.open, [f"http://localhost:{args.http}"]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()

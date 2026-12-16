"""
Tests for start_dashboard.py. No hardware needed.

Run from this folder:
    python -m unittest test_dashboard -v
"""
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.request
import zipfile
from pathlib import Path

import start_dashboard as sd


class FakeLink:
    """Stands in for the radio board: remembers what was sent to it."""
    def __init__(self):
        self.lines = []

    def send(self, line):
        self.lines.append(line)
        return True


def make_station(station_number=3):
    tmp = Path(tempfile.mkdtemp())
    sd.DATA, sd.MARKS_FILE = tmp, tmp / "marks.json"
    sd.SETTINGS_FILE, sd.CHAT_LOG_DIR = tmp / "settings.json", tmp / "chat-log"
    hub = sd.Hub()
    st = sd.Station(hub)
    st.link = FakeLink()
    st.handle({"type": "hello", "board": "station-radio", "station": station_number})
    st.link.lines.clear()
    return hub, st


class TextCleaning(unittest.TestCase):
    def test_newlines_become_spaces(self):
        self.assertEqual(sd.clean_text("hi\nthere\r\n", 120), "hi there")

    def test_long_text_is_cut_to_120_bytes(self):
        self.assertEqual(len(sd.clean_text("x" * 300, 120).encode()), 120)

    def test_emoji_is_never_cut_in_half(self):
        out = sd.clean_text("a" * 118 + "🎯", 120)   # the emoji is 4 bytes and does not fit
        self.assertEqual(out, "a" * 118)
        out.encode("utf-8")                          # would raise if broken


class BoardLines(unittest.TestCase):
    def test_json_line(self):
        self.assertEqual(sd.parse_board_line('{"type":"chat","from":2}')["from"], 2)

    def test_human_note(self):
        self.assertEqual(sd.parse_board_line("# Radio up"), {"type": "note", "text": "Radio up"})

    def test_garbage_is_ignored(self):
        self.assertIsNone(sd.parse_board_line("{not json"))
        self.assertIsNone(sd.parse_board_line('{"no":"type"}'))


class ChatAndMarks(unittest.TestCase):
    def test_hello_asks_everyone_for_marks(self):
        hub, st = make_station()
        st.handle({"type": "hello", "board": "station-radio", "station": 3})
        self.assertIn("sync", st.link.lines)
        self.assertEqual(hub.station, 3)

    def test_chat_to_one_station_becomes_a_command(self):
        hub, st = make_station()
        r = st.send_chat(2, "come\nhere")
        self.assertTrue(r["ok"])
        self.assertEqual(st.link.lines[-1], f"chat 2 {r['chat']['ref']} come here")

    def test_cannot_chat_to_yourself(self):
        hub, st = make_station()
        self.assertFalse(st.send_chat(3, "hi")["ok"])

    def test_delivery_report_updates_the_chat(self):
        hub, st = make_station()
        r = st.send_chat(2, "hi")
        st.handle({"type": "sent", "ref": r["chat"]["ref"], "state": "confirmed"})
        self.assertEqual(hub.chats[-1]["state"], "confirmed")

    def test_incoming_chat_is_kept_once_and_logged(self):
        hub, st = make_station()
        msg = {"type": "chat", "id": "2-9", "from": 2, "to": 0, "text": "found it"}
        st.handle(msg)
        st.handle(msg)
        self.assertEqual(sum(1 for c in hub.chats if c["id"] == "2-9"), 1)
        log = next(sd.CHAT_LOG_DIR.glob("*.txt")).read_text(encoding="utf-8")
        self.assertIn("Station 2 -> everyone: found it", log)

    def test_own_marks_are_saved_and_sent(self):
        hub, st = make_station()
        r = st.add_mark(2, 32.7, -117.1, "Big rock")
        self.assertTrue(r["ok"])
        self.assertTrue(st.link.lines[0].startswith(f"mark add {r['id']} 2 32.7000000 -117.1000000 Big rock"))
        self.assertEqual(st.link.lines[1], f"marklist {r['id']}")
        saved = json.loads(sd.MARKS_FILE.read_text())
        self.assertIn(str(r["id"]), saved["marks"])

    def test_mark_limit(self):
        hub, st = make_station()
        for _ in range(sd.MAX_OWN_MARKS):
            self.assertTrue(st.add_mark(3, 1.0, 1.0, "")["ok"])
        self.assertFalse(st.add_mark(3, 1.0, 1.0, "")["ok"])

    def test_cannot_remove_another_stations_mark(self):
        hub, st = make_station()
        st.handle({"type": "mark", "from": 5, "action": "add", "id": 1, "kind": 1, "lat": 1, "lon": 1, "label": ""})
        self.assertFalse(st.remove_mark(1)["ok"])

    def test_mark_list_drops_marks_whose_removal_was_lost(self):
        hub, st = make_station()
        for mid in (1, 2):
            st.handle({"type": "mark", "from": 5, "action": "add", "id": mid, "kind": 1,
                       "lat": 1, "lon": 1, "label": ""})
        st.handle({"type": "marklist", "from": 5, "ids": [2]})
        self.assertEqual([m["id"] for m in hub.other_marks.values()], [2])

    def test_sync_request_resends_our_marks(self):
        hub, st = make_station()
        st.add_mark(1, 1.0, 2.0, "x")
        st.link.lines.clear()
        st.last_sync_reply = 0
        st.handle({"type": "sync", "from": 4})
        self.assertTrue(any(l.startswith("mark add") for l in st.link.lines))
        self.assertTrue(st.link.lines[-1].startswith("marklist"))


class Spreadsheets(unittest.TestCase):
    def test_csv(self):
        rows = sd.read_table_file("r.csv", b"name,x_ft,y_ft\nA,10,20\n")
        self.assertEqual(rows, [["name", "x_ft", "y_ft"], ["A", "10", "20"]])

    def test_xlsx_examples_from_v4_still_read(self):
        # The v4 templates live in legacy/ after the move; read whichever exists.
        here = Path(__file__).resolve().parent
        candidates = list(here.parent.parent.glob("**/waypoints_example_xy.xlsx"))
        if not candidates:
            self.skipTest("example spreadsheet not found")
        rows = sd.read_table_file("w.xlsx", candidates[0].read_bytes())
        self.assertEqual([c.lower() for c in rows[0][:3]], ["name", "x_ft", "y_ft"])
        self.assertGreater(len(rows), 1)


# =====================================================================
# Installing a program on a board
# =====================================================================
def make_firmware(folder):
    """A small pretend firmware folder, laid out like the real one."""
    folder = Path(folder)
    files = []
    for off, name, size in (("0x1000", "bootloader.bin", 100), ("0x8000", "partitions.bin", 50),
                            ("0xe000", "boot_app0.bin", 20), ("0x10000", "app.bin", 1000)):
        p = folder / "vehicle-sensors" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        data = bytes([len(name)]) * size
        p.write_bytes(data)
        files.append({"offset": off, "path": f"vehicle-sensors/{name}", "size": size,
                      "sha256": hashlib.sha256(data).hexdigest()})
    manifest = {"format": 1, "built": "today", "programs": [
        {"id": "vehicle-sensors", "title": "Vehicle Sensors", "fw": "5.0", "chip": "esp32", "files": files}]}
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return manifest


class InstallerCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.prog = make_firmware(self.tmp)["programs"][0]

    def test_every_piece_goes_to_its_address_in_order(self):
        cmd = sd.esptool_command(["esptool"], "COM7", self.prog, self.tmp)
        tail = cmd[cmd.index("--flash_size") + 2:]
        self.assertEqual(tail[0::2], ["0x1000", "0x8000", "0xe000", "0x10000"])
        self.assertEqual(Path(tail[7]), self.tmp / "vehicle-sensors" / "app.bin")

    def test_port_chip_and_speed(self):
        cmd = sd.esptool_command(["py", "-m", "esptool"], "COM7", self.prog, self.tmp, baud=115200)
        self.assertEqual(cmd[:3], ["py", "-m", "esptool"])
        joined = " ".join(cmd)
        self.assertIn("--chip esp32 --port COM7 --baud 115200", joined)
        # Underscore spellings: esptool 4 needs them and esptool 5 still takes them.
        self.assertIn("--before default_reset --after hard_reset write_flash -z", joined)
        self.assertIn("--flash_mode keep --flash_freq keep --flash_size keep", joined)

    def test_saved_settings_area_is_never_written(self):
        # The board keeps its station number and WiFi at 0x9000-0xDFFF (NVS).
        cmd = sd.esptool_command(["esptool"], "COM7", self.prog, self.tmp)
        sizes = {f["offset"]: f["size"] for f in self.prog["files"]}
        for off in cmd[cmd.index("--flash_size") + 2::2]:
            start, end = int(off, 16), int(off, 16) + sizes[off]
            self.assertFalse(start < 0xE000 and end > 0x9000, off)

    def test_esptool_python_package_comes_first(self):
        self.assertEqual(sd.find_esptool(self.tmp, have_module=True)[1:], ["-m", "esptool"])

    def test_esptool_falls_back_to_the_newest_arduino_copy(self):
        tools = self.tmp / "packages" / "esp32" / "tools" / "esptool_py"
        for v in ("4.5.1", "4.10.0", "4.9.0"):
            (tools / v).mkdir(parents=True)
            (tools / v / "esptool.exe").write_bytes(b"")
        self.assertEqual(Path(sd.find_esptool(self.tmp, have_module=False)[0]).parent.name, "4.10.0")

    def test_no_esptool_anywhere(self):
        self.assertIsNone(sd.find_esptool(self.tmp, have_module=False))

    def test_firmware_check_finds_a_damaged_file(self):
        self.assertEqual(sd.load_firmware(self.tmp)[1], "")
        (self.tmp / "vehicle-sensors" / "app.bin").write_bytes(b"oops")
        self.assertIn("damaged", sd.load_firmware(self.tmp)[1])

    def test_firmware_check_finds_a_missing_folder(self):
        self.assertIn("missing", sd.load_firmware(self.tmp / "nothing")[1])


class InstallerProgress(unittest.TestCase):
    FILES = [{"offset": "0x1000", "size": 1000}, {"offset": "0x10000", "size": 9000}]

    def test_esptool_5_lines(self):
        p = sd.FlashProgress(self.FILES)
        self.assertEqual(p.feed("Connecting....")["stage"], "connecting")
        self.assertEqual(p.feed("Writing at 0x000011f4 [=====      ]  50.0% 500/1000 bytes [00:00]")["percent"], 5)
        self.assertEqual(p.feed("Hash of data verified.")["percent"], 10)
        self.assertEqual(p.feed("Writing at 0x00011194 [===   ]  50.0% 4500/9000 bytes")["percent"], 55)
        self.assertEqual(p.feed("Hard resetting via RTS pin...")["percent"], 100)

    def test_esptool_4_lines(self):
        p = sd.FlashProgress(self.FILES)
        self.assertEqual(p.feed("Writing at 0x00011388... (55 %)")["percent"], 60)

    def test_percent_never_goes_backwards(self):
        p = sd.FlashProgress(self.FILES)
        p.feed("Writing at 0x00011388... (55 %)")
        self.assertEqual(p.feed("Writing at 0x00001000... (0 %)")["percent"], 60)

    def test_other_lines_are_ignored(self):
        self.assertIsNone(sd.FlashProgress(self.FILES).feed("Chip is ESP32-D0WD-V3"))


class InstallerErrors(unittest.TestCase):
    def test_port_used_by_another_program(self):
        msg = sd.explain_flash_error("could not open port 'COM5': PermissionError(13, 'Access is denied.')")
        self.assertIn("Serial Monitor", msg)

    def test_unplugged(self):
        msg = sd.explain_flash_error("could not open port 'COM5': FileNotFoundError(2, 'The system cannot find')")
        self.assertIn("unplugged", msg)

    def test_esptool_5_busy_or_missing_wording_is_read_correctly(self):
        # esptool 5.6 prints this for a port that is not there (seen on Windows 11).
        missing = ("ERROR: A fatal error occurred: Could not open COM99, the port is busy or doesn't exist.\n"
                   "(could not open port 'COM99': FileNotFoundError(2, 'The system cannot find the file specified.'))")
        self.assertIn("unplugged", sd.explain_flash_error(missing))
        busy = missing.replace("FileNotFoundError(2, 'The system cannot find the file specified.')",
                               "PermissionError(13, 'Access is denied.', None, 5)")
        self.assertIn("Serial Monitor", sd.explain_flash_error(busy))

    def test_board_does_not_answer(self):
        msg = sd.explain_flash_error("A fatal error occurred: Failed to connect to ESP32: No serial data received.")
        self.assertIn("BOOT", msg)

    def test_wrong_kind_of_board(self):
        self.assertIn("different kind", sd.explain_flash_error("This chip is ESP32-S3, not ESP32. Wrong chip argument?"))

    def test_anything_else_says_nothing_is_broken(self):
        self.assertIn("Nothing is broken", sd.explain_flash_error("something odd"))


class FakeSerialLink:
    """Stands in for SerialLink: closing it calls on_close from another
    thread, like the real reading thread does."""
    def __init__(self, port, on_line, on_close):
        self.port, self.on_line, self.on_close, self.closed = port, on_line, on_close, False

    def close(self):
        self.closed = True
        threading.Thread(target=self.on_close, args=(self,)).start()

    def send(self, line):
        return True


def make_watcher(ports=("COM5",)):
    hub = sd.Hub()
    w = sd.PortWatcher(hub, sd.Station(hub), list_ports=lambda: [{"port": p, "desc": "USB"} for p in ports],
                       open_link=FakeSerialLink)
    return w


class PortHandOff(unittest.TestCase):
    def test_release_closes_the_port_and_keeps_it_closed(self):
        w = make_watcher()
        w.scan_once()
        link = w.links["COM5"]
        w.release("COM5", settle=0)
        self.assertTrue(link.closed)
        self.assertNotIn("COM5", w.links)
        w.scan_once()                                  # the watcher's loop must not grab it back
        self.assertNotIn("COM5", w.links)
        self.assertTrue(w.port_list()[0]["busy"])

    def test_resume_opens_it_again(self):
        w = make_watcher()
        w.scan_once()
        old = w.links["COM5"]
        w.release("COM5", settle=0)
        w.resume("COM5")
        self.assertIn("COM5", w.links)
        self.assertIsNot(w.links["COM5"], old)
        self.assertFalse(w.port_list()[0]["busy"])

    def test_a_late_close_of_the_old_link_leaves_the_new_one(self):
        w = make_watcher()
        w.scan_once()
        old = w.links["COM5"]
        w.release("COM5", settle=0)
        w.resume("COM5")
        w.on_close(old)
        self.assertIn("COM5", w.links)

    def test_other_ports_stay_open(self):
        w = make_watcher(("COM5", "COM6"))
        w.scan_once()
        keep = w.links["COM6"]
        w.release("COM5", settle=0)
        self.assertIs(w.links["COM6"], keep)

    def test_hello_after_install_is_seen(self):
        w = make_watcher()
        w.scan_once()
        w.on_line(w.links["COM5"], '{"type":"hello","board":"camera","station":0}')
        w.release("COM5", settle=0)
        self.assertNotIn("COM5", w.hello)              # the old hello is from the old program
        w.resume("COM5")
        threading.Timer(0.3, w.on_line, [w.links["COM5"], '{"type":"hello","board":"vehicle-sensors","station":4}']).start()
        self.assertEqual(w.wait_for_hello("COM5", timeout=3)["board"], "vehicle-sensors")
        self.assertEqual(w.port_list()[0]["station"], 4)


class FakeProcess:
    def __init__(self, output, rc):
        self.stdout = io.BytesIO(output.encode("utf-8"))
        self.rc = rc

    def wait(self, timeout=None):
        return self.rc

    def kill(self):
        pass


class FakeWatcher:
    def __init__(self, events, hello=None):
        self.events, self._hello = events, hello

    def port_list(self):
        return [{"port": "COM5"}]

    def release(self, port):
        self.events.append(("release", port))

    def resume(self, port):
        self.events.append(("resume", port))

    def wait_for_hello(self, port, timeout=15):
        return self._hello


GOOD_RUN = ("esptool v5.6.0\nConnecting....\nConnected to ESP32 on COM5:\n"
            "Writing at 0x00001064 [=>   ]  10.0% 10/100 bytes\nHash of data verified.\n"
            "Writing at 0x00010200 [==>  ]  50.0% 500/1000 bytes\r"
            "Writing at 0x000103e8 [=====] 100.0% 1000/1000 bytes\nHash of data verified.\n"
            "Hard resetting via RTS pin...\n")


class FlasherRuns(unittest.TestCase):
    def run_install(self, output, rc, hello=None, popen=None):
        tmp = Path(tempfile.mkdtemp())
        make_firmware(tmp)
        events, published = [], []
        hub = sd.Hub()
        hub.publish = lambda ev, data: published.append((ev, data))

        def fake_popen(cmd, **kw):
            events.append(("esptool", cmd[cmd.index("--port") + 1]))
            if popen:
                return popen(cmd, **kw)
            return FakeProcess(output, rc)

        f = sd.Flasher(hub, FakeWatcher(events, hello), folder=tmp, esptool=["esptool"], popen=fake_popen)
        self.assertTrue(f.start("COM5", "vehicle-sensors")["ok"])
        end = time.time() + 5
        while f.state["busy"] and time.time() < end:
            time.sleep(0.02)
        return f, events, [d for e, d in published if e == "flash"]

    def test_port_is_handed_over_and_back(self):
        f, events, _ = self.run_install(GOOD_RUN, 0)
        self.assertEqual(events, [("release", "COM5"), ("esptool", "COM5"), ("resume", "COM5")])

    def test_success_shows_progress_then_asks_for_the_station(self):
        hello = {"type": "hello", "board": "vehicle-sensors", "station": 0}
        f, _, flashes = self.run_install(GOOD_RUN, 0, hello)
        stages = [s["stage"] for s in flashes]
        self.assertEqual(stages[0], "releasing")
        self.assertIn("connecting", stages)
        self.assertIn("writing", stages)
        self.assertEqual(stages[-1], "done")
        percents = [s["percent"] for s in flashes]
        self.assertEqual(percents, sorted(percents))
        self.assertTrue(f.state["ok"])
        self.assertEqual(f.state["hello"]["board"], "vehicle-sensors")   # the page asks for the number next

    def test_failure_is_explained_and_the_port_is_given_back(self):
        f, events, _ = self.run_install("Connecting......\nA fatal error occurred: Failed to connect to ESP32\n", 2)
        self.assertFalse(f.state["ok"])
        self.assertIn("BOOT", f.state["error"])
        self.assertIn("Failed to connect", f.state["log"])
        self.assertEqual(events[-1], ("resume", "COM5"))

    def test_esptool_that_cannot_start_still_gives_the_port_back(self):
        def broken(cmd, **kw):
            raise OSError("no such program")
        f, events, _ = self.run_install("", 0, popen=broken)
        self.assertFalse(f.state["ok"])
        self.assertEqual(events[-1], ("resume", "COM5"))

    def test_one_install_at_a_time(self):
        tmp = Path(tempfile.mkdtemp())
        make_firmware(tmp)
        f = sd.Flasher(sd.Hub(), FakeWatcher([]), folder=tmp, esptool=["esptool"])
        f.state["busy"] = True
        self.assertFalse(f.start("COM5", "vehicle-sensors")["ok"])

    def test_unplugged_board_and_unknown_program_are_refused(self):
        tmp = Path(tempfile.mkdtemp())
        make_firmware(tmp)
        f = sd.Flasher(sd.Hub(), FakeWatcher([]), folder=tmp, esptool=["esptool"])
        self.assertIn("not plugged in", f.start("COM9", "vehicle-sensors")["error"])
        self.assertFalse(f.start("COM5", "toaster")["ok"])

    def test_missing_esptool_is_explained(self):
        tmp = Path(tempfile.mkdtemp())
        make_firmware(tmp)
        f = sd.Flasher(sd.Hub(), FakeWatcher([]), folder=tmp)
        f.esptool = lambda: None
        self.assertIn("esptool", f.info()["problem"])
        self.assertFalse(f.start("COM5", "vehicle-sensors")["ok"])


def partition_table(data):
    """ESP32 partition table -> {name: (type, subtype, offset, size)}."""
    out = {}
    for i in range(0, len(data) - 31, 32):
        e = data[i:i + 32]
        if e[:2] != b"\xaa\x50":
            break
        name = e[12:28].split(b"\0")[0].decode()
        out[name] = (e[2], e[3], int.from_bytes(e[4:8], "little"), int.from_bytes(e[8:12], "little"))
    return out


class ShippedFirmware(unittest.TestCase):
    """The real files in firmware/, made by tools/build_firmware.py."""

    @classmethod
    def setUpClass(cls):
        cls.manifest, cls.problem = sd.load_firmware()

    def test_all_three_programs_are_there_and_intact(self):
        self.assertEqual(self.problem, "")
        self.assertEqual([p["id"] for p in self.manifest["programs"]],
                         ["station-radio", "vehicle-sensors", "camera"])

    def test_built_from_the_sketches_as_they_are_now(self):
        spec = importlib.util.spec_from_file_location("build_firmware", sd.HERE / "tools" / "build_firmware.py")
        bf = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bf)
        for p in self.manifest["programs"]:
            self.assertEqual(p["source_sha256"], bf.source_fingerprint(sd.HERE.parent / p["sketch"]),
                             f"{p['sketch']} changed since the firmware was built. "
                             "Run: python tools/build_firmware.py")

    def test_camera_has_the_huge_app_layout(self):
        def table(pid):
            prog = next(p for p in self.manifest["programs"] if p["id"] == pid)
            f = next(f for f in prog["files"] if f["path"].endswith("partitions.bin"))
            return partition_table((sd.FIRMWARE_DIR / f["path"]).read_bytes())
        self.assertEqual(table("camera")["app0"][3], 0x300000)     # 3 MB
        self.assertLess(table("vehicle-sensors")["app0"][3], 0x300000)

    def test_settings_area_is_where_the_installer_leaves_it_alone(self):
        for p in self.manifest["programs"]:
            f = next(f for f in p["files"] if f["path"].endswith("partitions.bin"))
            nvs = partition_table((sd.FIRMWARE_DIR / f["path"]).read_bytes())["nvs"]
            self.assertEqual((nvs[2], nvs[3]), (0x9000, 0x5000), p["id"])
            for piece in p["files"]:
                start = int(piece["offset"], 16)
                self.assertFalse(start < 0xE000 and start + piece["size"] > 0x9000, piece["path"])

    def test_no_login_names_in_the_programs(self):
        # The compiler writes file paths into programs. This repository is
        # public, so no home-folder paths (which contain a login name).
        for p in self.manifest["programs"]:
            for f in p["files"]:
                data = (sd.FIRMWARE_DIR / f["path"]).read_bytes().lower()
                for bad in (b":\\users\\", b":/users/", b"/home/", b"/users/"):
                    self.assertNotIn(bad, data, f"{f['path']} contains a home-folder path")

    def test_real_esptool_accepts_the_command(self):
        tool = sd.find_esptool()
        if not tool:
            self.skipTest("esptool is not installed")
        cmd = sd.esptool_command(tool, "COM_DOES_NOT_EXIST", self.manifest["programs"][0])
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=120,
                             env=dict(os.environ, PYTHONIOENCODING="utf-8", NO_COLOR="1"))
        text = (out.stdout + out.stderr).lower()
        self.assertNotEqual(out.returncode, 0)
        self.assertNotIn("usage:", text)               # every argument was understood...
        self.assertIn("port", text)                    # ...and it stopped at opening the port


class PracticeModeServer(unittest.TestCase):
    """Start the real web server in practice mode and use it like a browser."""

    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        sd.DATA, sd.MARKS_FILE = tmp, tmp / "marks.json"
        sd.SETTINGS_FILE, sd.CHAT_LOG_DIR = tmp / "settings.json", tmp / "chat-log"
        hub = sd.Hub(simulate=True)
        st = sd.Station(hub)
        sim = sd.SimRadio(hub, st, 3, 1)
        threading.Thread(target=sim.run, daemon=True).start()
        cls.server = sd.ThreadingHTTPServer(("127.0.0.1", 0), sd.make_handler(hub, st, None))
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        time.sleep(2.5)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=5) as r:
            return r.read()

    def post(self, path, body):
        req = urllib.request.Request(self.base + path, json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())

    def test_page_and_state(self):
        self.assertIn(b"Find the Target", self.get("/"))
        state = json.loads(self.get("/state"))
        self.assertEqual(state["station"], 1)
        self.assertIn("11", state["vehicles"])           # our own vehicle is driving

    def test_chat_round_trip(self):
        r = self.post("/chat", {"to": 2, "text": "hello"})
        self.assertTrue(r["ok"])
        time.sleep(1.0)
        chats = json.loads(self.get("/state"))["chats"]
        mine = [c for c in chats if c.get("ref") == r["chat"]["ref"]]
        self.assertEqual(mine[0]["state"], "confirmed")

    def test_installer_is_off_in_practice_mode(self):
        ports = json.loads(self.get("/ports"))
        self.assertFalse(ports["available"])
        self.assertIn("practice mode", ports["problem"])
        self.assertFalse(self.post("/install", {"port": "COM5", "program": "camera"})["ok"])

    def test_page_works_offline(self):
        page = self.get("/").decode("utf-8")
        self.assertNotIn("https://", page.split("<script>")[0].replace("https://www.python.org", ""))
        self.assertNotIn("https://", self.get("/mapview.js").decode("utf-8"))

    def test_map_script_is_served(self):
        self.assertIn(b"root.MapView = {", self.get("/mapview.js"))

    def test_pretend_vehicles_are_on_the_map_without_a_field(self):
        state = json.loads(self.get("/state"))
        v = state["vehicles"]["11"]
        self.assertGreater(abs(v["lat"]), 1)
        self.assertNotIn("field_origin_lat", state["settings"])

    def test_target_is_saved_as_lat_lon(self):
        r = self.post("/settings", {"target_lat": 32.7158, "target_lon": -117.1612})
        self.assertTrue(r["ok"])
        self.assertEqual(r["settings"]["target_lat"], 32.7158)
        self.assertFalse(self.post("/settings", {"target_lat": 0, "target_lon": 0})["ok"])
        self.post("/settings", {"target_lat": None, "target_lon": None})

    def test_a_vehicle_can_be_hidden_and_shown_again(self):
        r = self.post("/settings", {"hidden_vehicles": [3, 2, 3]})
        self.assertTrue(r["ok"])
        self.assertEqual(r["settings"]["hidden_vehicles"], [2, 3])
        self.assertFalse(self.post("/settings", {"hidden_vehicles": [12]})["ok"])
        self.assertEqual(self.post("/settings", {"hidden_vehicles": []})["settings"]["hidden_vehicles"], [])


class CameraSearch(unittest.TestCase):
    """The camera search must explain a miss, not just say "not found"."""

    def fake_net(self, cameras):
        # cameras: {"192.168.8.20": {"station": 1, ...}}
        def ask(host, timeout=0.6):
            info = cameras.get(host)
            return dict(board="camera", **info) if info else None
        return ask

    def test_finds_this_stations_camera(self):
        ip, report = sd.find_camera(1, self.fake_net({"192.168.8.20": {"station": 1}}), ["192.168.8.5"])
        self.assertEqual(ip, "192.168.8.20")
        self.assertEqual(report["networks"], ["192.168.8.0/24"])
        self.assertEqual(report["asked"], 253)            # every address except the laptop's own

    def test_reports_a_camera_with_another_station_number(self):
        ip, report = sd.find_camera(1, self.fake_net({"192.168.8.30": {"station": 2}}), ["192.168.8.5"])
        self.assertIsNone(ip)
        self.assertEqual(report["cameras"], [{"ip": "192.168.8.30", "station": 2, "camera_ok": True}])

    def test_reports_a_camera_whose_picture_part_failed(self):
        ip, report = sd.find_camera(1, self.fake_net({"192.168.8.20": {"station": 1, "camera_ok": False}}),
                                    ["192.168.8.5"])
        self.assertEqual(ip, "192.168.8.20")
        self.assertFalse(report["cameras"][0]["camera_ok"])

    def test_no_network_is_reported_as_such(self):
        ip, report = sd.find_camera(1, self.fake_net({}), [])
        self.assertIsNone(ip)
        self.assertEqual(report["networks"], [])

    def test_typed_camera_address(self):
        self.assertEqual(sd.camera_url("192.168.8.20"), "http://192.168.8.20:81/stream")
        self.assertEqual(sd.camera_url(" 192.168.8.20:81 "), "http://192.168.8.20:81/stream")
        self.assertEqual(sd.camera_url("http://cam/stream"), "http://cam/stream")
        self.assertEqual(sd.camera_url(""), "")


# =====================================================================
# The map: no field to set up, only GPS positions
# =====================================================================
class TargetSettings(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        sd.DATA, sd.SETTINGS_FILE = tmp, tmp / "settings.json"

    def write(self, data):
        sd.SETTINGS_FILE.write_text(json.dumps(data), encoding="utf-8")

    def test_old_target_in_feet_becomes_lat_lon_once(self):
        # Field running due north from its corner: x (along) is north, y (up) is west.
        self.write({"field_origin_lat": 32.7, "field_origin_lon": -117.1, "field_bearing_deg": 0,
                    "field_length_m": 100, "field_width_m": 64, "dest_x_ft": 100, "dest_y_ft": 50})
        s = sd.load_settings()
        self.assertAlmostEqual(s["target_lat"], 32.7 + 100 * sd.FT / 111320, places=7)
        self.assertAlmostEqual(s["target_lon"],
                               -117.1 - 50 * sd.FT / (111320 * sd.math.cos(sd.math.radians(32.7))), places=7)
        saved = json.loads(sd.SETTINGS_FILE.read_text())
        self.assertIsNone(saved["dest_x_ft"])            # done once, not again
        self.assertEqual(saved["field_origin_lat"], 32.7)   # old keys may stay
        self.assertEqual(saved["target_lat"], s["target_lat"])

    def test_a_cleared_target_stays_cleared(self):
        self.write({"field_origin_lat": 32.7, "field_origin_lon": -117.1, "field_bearing_deg": 90,
                    "dest_x_ft": 10, "dest_y_ft": 10})
        sd.load_settings()
        s = sd.load_settings()
        s.update(target_lat=None, target_lon=None)
        sd.save_settings(s)
        self.assertIsNone(sd.load_settings()["target_lat"])

    def test_bearing_is_used(self):
        # Field running due east: 100 ft along is 100 ft east, 0 ft up.
        self.write({"field_origin_lat": 32.7, "field_origin_lon": -117.1, "field_bearing_deg": 90,
                    "dest_x_ft": 100, "dest_y_ft": 0})
        s = sd.load_settings()
        self.assertAlmostEqual(s["target_lat"], 32.7, places=7)
        self.assertGreater(s["target_lon"], -117.1)

    def test_no_field_means_no_target(self):
        self.write({"field_origin_lat": 0.0, "field_origin_lon": 0.0, "dest_x_ft": 10, "dest_y_ft": 10})
        self.assertIsNone(sd.load_settings()["target_lat"])

    def test_target_already_in_lat_lon_is_left_alone(self):
        self.write({"target_lat": 33.0, "target_lon": -117.0, "field_origin_lat": 32.7,
                    "field_origin_lon": -117.1, "dest_x_ft": 10, "dest_y_ft": 10})
        self.assertEqual(sd.load_settings()["target_lat"], 33.0)

    def test_no_settings_file(self):
        s = sd.load_settings()
        self.assertIsNone(s["target_lat"])
        self.assertNotIn("field_origin_lat", s)

    def test_setup_page_target_is_checked(self):
        self.assertEqual(sd.settings_update({"target_lat": 32.7, "target_lon": -117.1})[1], "")
        self.assertEqual(sd.settings_update({"target_lat": None, "target_lon": None})[0],
                         {"target_lat": None, "target_lon": None})
        for bad in ({"target_lat": 0, "target_lon": 0}, {"target_lat": 95, "target_lon": 1},
                    {"target_lat": 32.7}, {"target_lat": "x", "target_lon": 1}):
            changes, error = sd.settings_update(bad)
            self.assertEqual(changes, {})
            self.assertIn("not a GPS position", error)

    def test_hidden_vehicles_are_station_numbers(self):
        self.assertEqual(sd.load_settings()["hidden_vehicles"], [])
        self.assertEqual(sd.settings_update({"hidden_vehicles": [4, 2, 4]}), ({"hidden_vehicles": [2, 4]}, ""))
        for bad in ([0], [10], ["3"], [True], 3, None, [2.5]):
            changes, error = sd.settings_update({"hidden_vehicles": bad})
            self.assertEqual(changes, {})
            self.assertIn("station numbers", error)

    def test_hidden_vehicles_are_kept_between_runs(self):
        s = sd.load_settings()
        s["hidden_vehicles"] = [5]
        sd.save_settings(s)
        self.assertEqual(sd.load_settings()["hidden_vehicles"], [5])

    def test_a_broken_hidden_list_in_the_file_is_ignored(self):
        self.write({"hidden_vehicles": "3"})
        self.assertEqual(sd.load_settings()["hidden_vehicles"], [])

    def test_old_field_keys_cannot_be_set_any_more(self):
        self.assertEqual(sd.settings_update({"field_origin_lat": 1, "show_other_vehicles": False})[0],
                         {"show_other_vehicles": False})


class MarksForTheMap(unittest.TestCase):
    def test_own_marks_remember_when_they_were_made(self):
        hub, st = make_station()
        r = st.add_mark(1, 32.7, -117.1, "")
        self.assertAlmostEqual(hub.my_marks[r["id"]]["made"], time.time(), delta=5)

    def test_mark_at_zero_zero_is_refused(self):
        hub, st = make_station()
        self.assertFalse(st.add_mark(1, 0.0, 0.0, "")["ok"])


class PracticeModeWithoutAField(unittest.TestCase):
    def test_pretend_vehicles_send_gps_with_no_field_set_up(self):
        hub, st = make_station(1)
        sim = sd.SimRadio(hub, st, 4, 1)
        self.assertNotIn("field_origin_lat", hub.settings)
        lat0, lon0 = sim.CENTER
        for s in range(1, 5):
            for t in (0, 33, 61):
                v = sim.telemetry(s, t)
                if (s, t % 40) == (2, 20) or (s, t % 50) == (3, 25):
                    continue
                # every pretend vehicle stays within about 100 m of the middle
                self.assertLess(abs(v["lat"] - lat0) * 111320, 100)
                self.assertLess(abs(v["lon"] - lon0) * 111320 * 0.85, 100)
                self.assertTrue(0 <= v["heading_deg"] < 360)

    def test_the_explorer_drives_far_out(self):
        hub, st = make_station(1)
        sim = sd.SimRadio(hub, st, 4, 1)
        near, far = sim.spot(4, 0), sim.spot(4, 60)
        self.assertGreater(far[0] - near[0], 60)

    def test_bad_gps_readings_are_included_for_the_map_to_reject(self):
        hub, st = make_station(1)
        sim = sd.SimRadio(hub, st, 4, 1)
        self.assertEqual((sim.telemetry(2, 20)["lat"], sim.telemetry(2, 20)["lon"]), (0.0, 0.0))
        self.assertGreater(abs(sim.telemetry(3, 25)["lat"] - sim.CENTER[0]) * 111320, 1500)

    def test_one_gps_goes_wrong_for_a_minute_so_it_can_be_hidden(self):
        hub, st = make_station(1)
        sim = sd.SimRadio(hub, st, 4, 1)
        a, b = sim.telemetry(2, 160), sim.telemetry(2, 200)
        self.assertGreater((a["lat"] - sim.CENTER[0]) * 111320, 500)   # far away...
        self.assertEqual((a["lat"], a["lon"]), (b["lat"], b["lon"]))   # ...and staying there
        self.assertLess(abs(sim.telemetry(2, 215)["lat"] - sim.CENTER[0]) * 111320, 100)  # then back
        self.assertFalse(sd.SimRadio(hub, st, 2, 1).broken_gps(2, 160))  # not with only 2 stations


def find_browser():
    """Chrome or Edge, to run mapview.js in. Every Windows laptop has Edge."""
    names = [r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"]
    roots = [os.environ.get(k, "") for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    for name in names:
        for root in roots:
            if root and Path(root, name).exists():
                yield str(Path(root, name))


def run_js(expressions):
    """Run mapview.js in a headless browser and evaluate each expression.
    Returns the results, or None if no browser could do it."""
    js = (Path(__file__).resolve().parent / "mapview.js").read_text(encoding="utf-8")
    body = ",\n".join(f"{json.dumps(k)}: (() => {{ {v} }})()" for k, v in expressions.items())
    page = ("<!doctype html><html><body><script>" + js + "</script><script>\n"
            "const MV = window.MapView;\nlet out;\n"
            "try { out = {\n" + body + "\n}; } catch (e) { out = {error: String(e && e.stack || e)}; }\n"
            "document.body.textContent = 'RESULT' + JSON.stringify(out) + 'END';\n"
            "</script></body></html>")
    tmp = Path(tempfile.mkdtemp())
    (tmp / "t.html").write_text(page, encoding="utf-8")
    for exe in find_browser():
        try:
            r = subprocess.run([exe, "--headless", "--disable-gpu", "--no-first-run",
                                "--no-default-browser-check", f"--user-data-dir={tmp / 'profile'}",
                                "--dump-dom", (tmp / "t.html").as_uri()],
                               capture_output=True, text=True, encoding="utf-8", timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if "RESULT" in r.stdout:
            text = r.stdout.split("RESULT", 1)[1].split("END", 1)[0]
            return json.loads(text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))
    return None


# Positions in the tests are in metres east (x) and north (y). The map is 4:3.
MAP_JS_CASES = {
    # --- fitting the Whole field view ---
    "fit_small": "return MV.fitBox([{x:0,y:0},{x:2,y:1}], 4/3);",
    "fit_one": "return MV.fitBox([{x:5,y:5}], 4/3);",
    "fit_big": "return MV.fitBox([{x:0,y:0},{x:100,y:20}], 4/3);",
    "fit_big_edge": "const b = MV.fitBox([{x:0,y:0},{x:100,y:20}], 4/3);"
                    "return MV.nearEdge(b, [{x:0,y:0},{x:100,y:20}]);",
    "fit_none": "return MV.fitBox([], 4/3);",
    # --- only grows, and only near the edge ---
    "inside": "const b = MV.fitBox([{x:0,y:0}], 4/3);"
              "return MV.updateFieldBox(b, [{x:0,y:0},{x:b.w*0.39,y:0}], 4/3);",
    "near_edge": "const b = MV.fitBox([{x:0,y:0}], 4/3);"
                 "const r = MV.updateFieldBox(b, [{x:0,y:0},{x:b.w*0.41,y:0}], 4/3);"
                 "return {old:b, r, edge:MV.nearEdge(r.box, [{x:0,y:0},{x:b.w*0.41,y:0}])};",
    "far_away": "const b = MV.fitBox([{x:0,y:0}], 4/3); const p = [{x:0,y:0},{x:300,y:-50}];"
                "const r = MV.updateFieldBox(b, p, 4/3);"
                "return {old:b, r, edge:MV.nearEdge(r.box, p)};",
    "never_shrinks": "let b = MV.fitBox([{x:0,y:0}], 4/3);"
                     "b = MV.updateFieldBox(b, [{x:0,y:0},{x:200,y:0}], 4/3).box;"
                     "const after = MV.updateFieldBox(b, [{x:0,y:0}], 4/3);"
                     "return {grown:b, after};",
    "contains_old": "const b = MV.fitBox([{x:0,y:0}], 4/3);"
                    "const n = MV.updateFieldBox(b, [{x:0,y:0},{x:-80,y:0}], 4/3).box;"
                    "return {b, n};",
    "first_fit": "return MV.updateFieldBox(null, [{x:1,y:1}], 4/3);",
    # --- which GPS readings to believe ---
    "gps_good": "return MV.checkFix({gps_fix:1,sats:9,lat:32.7,lon:-117.1,_at:100}, null, 101);",
    "gps_nofix": "return MV.checkFix({gps_fix:0,sats:9,lat:32.7,lon:-117.1,_at:100}, null, 101);",
    "gps_sats": "return MV.checkFix({gps_fix:1,sats:3,lat:32.7,lon:-117.1,_at:100}, null, 101);",
    "gps_zero": "return MV.checkFix({gps_fix:1,sats:9,lat:0,lon:0,_at:100}, null, 101);",
    "gps_near_zero": "return MV.checkFix({gps_fix:1,sats:9,lat:0.0001,lon:-0.0002,_at:100}, null, 101);",
    "gps_stale": "return MV.checkFix({gps_fix:1,sats:9,lat:32.7,lon:-117.1,_at:100}, null, 111);",
    "gps_jump": "let t = MV.checkFix({gps_fix:1,sats:9,lat:32.7,lon:-117.1,_at:100}, null, 100).track;"
                "const r = MV.checkFix({gps_fix:1,sats:9,lat:32.72,lon:-117.1,_at:101}, t, 101);"
                "return {ok:r.ok, why:r.why, kept:r.track.lat};",
    "gps_small_move": "let t = MV.checkFix({gps_fix:1,sats:9,lat:32.7,lon:-117.1,_at:100}, null, 100).track;"
                      "return MV.checkFix({gps_fix:1,sats:9,lat:32.7+5/111320,lon:-117.1,_at:101}, t, 101).ok;",
    "gps_jump_confirmed": "let t = MV.checkFix({gps_fix:1,sats:9,lat:32.7,lon:-117.1,_at:100}, null, 100).track;"
                          "const oks = [];"
                          "for (let i = 1; i <= 3; i++) { const r = MV.checkFix({gps_fix:1,sats:9,"
                          "lat:32.72,lon:-117.1,_at:100+i}, t, 100+i); t = r.track; oks.push(r.ok); }"
                          "return oks;",
    "gps_glitch_then_back": "let t = MV.checkFix({gps_fix:1,sats:9,lat:32.7,lon:-117.1,_at:100}, null, 100).track;"
                            "t = MV.checkFix({gps_fix:1,sats:9,lat:32.72,lon:-117.1,_at:101}, t, 101).track;"
                            "const r = MV.checkFix({gps_fix:1,sats:9,lat:32.7,lon:-117.1,_at:102}, t, 102);"
                            "return {ok:r.ok, pending:r.track.pending.length};",
    # --- what counts for the Whole field view ---
    "points": "const P = MV.projection(32.7, -117.1), d = 1/111320;"
              "return MV.fieldPoints(P, {nowS: 1e6, anchor: {lat:32.7, lon:-117.1},"
              " target: {lat:32.7+10*d, lon:-117.1},"
              " vehicles: [{lat:32.7, lon:-117.1}],"
              " marks: [{lat:32.7+20*d, lon:-117.1, mine:false},"
              "         {lat:32.7+30*d, lon:-117.1, mine:true, made:1e6-60},"
              "         {lat:32.7+40*d, lon:-117.1, mine:true, made:1e6-86400},"
              "         {lat:32.7+50*d, lon:-117.1, mine:true},"
              "         {lat:32.7+5000*d, lon:-117.1, mine:false},"
              "         {lat:0, lon:0, mine:false}],"
              " route: [{lat:32.7+60*d, lon:-117.1}], trail: [{lat:32.7+70*d, lon:-117.1}]})"
              ".map(p => Math.round(p.y));",
    "no_target": "return MV.fieldPoints(MV.projection(32.7,-117.1), {nowS:0, target:null}).length;",
    # --- metres are the same length east-west and north-south ---
    "square": "const P = MV.projection(60, 10); const a = P.toXY(60 + 100/111320, 10);"
              "const b = P.toXY(60, 10 + 100/(111320*Math.cos(60*Math.PI/180)));"
              "const back = P.toLatLon(30, -40);"
              "return {north:a.y, east:b.x, back, d:MV.distanceM({lat:60,lon:10},{lat:back.lat,lon:back.lon})};",
    # --- Follow me holds still until the vehicle really moves ---
    "follow_still": "return MV.followCenter({x:0,y:0}, {x:1,y:0.5});",
    "follow_moves": "return MV.followCenter({x:0,y:0}, {x:2,y:0});",
    "follow_first": "return MV.followCenter(null, {x:3,y:4});",
    "smooth": "let s = null; for (const x of [0, 0, 0, 10]) s = MV.smooth(s, {x, y:0}); return s.x;",
    "step": "return [MV.niceStep(30), MV.niceStep(40), MV.niceStep(160), MV.niceStep(1000)];",
    "tween": "return [MV.tween({cx:0,cy:0,w:30,h:20},{cx:10,cy:0,w:60,h:40},0),"
             " MV.tween({cx:0,cy:0,w:30,h:20},{cx:10,cy:0,w:60,h:40},1)];",
    # --- hiding a vehicle ---
    "on_map": "const s = {show_other_vehicles:true, hidden_vehicles:[3]};"
              "return [MV.vehicleOnMap(2, 1, s), MV.vehicleOnMap(3, 1, s), MV.vehicleOnMap(3, 3, s),"
              " MV.vehicleOnMap(2, 1, {show_other_vehicles:false}), MV.vehicleOnMap(1, 1, {show_other_vehicles:false}),"
              " MV.vehicleOnMap(2, 1, {show_other_vehicles:true})];",
    # --- routes ---
    "route_ok": "return MV.parseRoute([['name','lat','lon'],['A','32.7','-117.1'],['B','x','1'],['','','']]);",
    "route_feet": "return MV.parseRoute([['name','x_ft','y_ft'],['A','10','20']]);",
    "route_nothing": "return MV.parseRoute([['a','b'],['1','2']]);",
}


class MapView(unittest.TestCase):
    """mapview.js, run in a headless browser (skipped if there is none)."""

    @classmethod
    def setUpClass(cls):
        cls.r = run_js(MAP_JS_CASES)
        if cls.r is None:
            raise unittest.SkipTest("no Chrome or Edge to run mapview.js in")
        if "error" in cls.r:
            raise AssertionError(cls.r["error"])

    def box_ok(self, b, w, h, places=6):
        self.assertAlmostEqual(b["w"] / b["h"], 4 / 3, places=places)
        self.assertGreaterEqual(b["w"], w - 1e-9)
        self.assertGreaterEqual(b["h"], h - 1e-9)

    def test_minimum_size_is_30_by_30(self):
        for k in ("fit_small", "fit_one"):
            b = self.r[k]
            self.assertAlmostEqual(b["h"], 30)
            self.assertAlmostEqual(b["w"], 40)       # 30 m tall at 4:3
        self.assertEqual((self.r["fit_one"]["cx"], self.r["fit_one"]["cy"]), (5, 5))
        self.assertIsNone(self.r["fit_none"])

    def test_fit_shows_everything_with_room_to_spare(self):
        b = self.r["fit_big"]
        self.assertAlmostEqual(b["cx"], 50)
        self.assertGreater(b["w"], 110)              # 100 m of items plus a margin
        self.assertFalse(self.r["fit_big_edge"])     # so it does not grow straight away

    def test_does_not_grow_while_items_are_inside(self):
        self.assertFalse(self.r["inside"]["changed"])

    def test_grows_by_a_quarter_when_an_item_nears_the_edge(self):
        old, r = self.r["near_edge"]["old"], self.r["near_edge"]["r"]
        self.assertTrue(r["changed"])
        self.assertGreaterEqual(r["box"]["w"], old["w"] * 1.25 - 1e-9)
        self.assertGreaterEqual(r["box"]["h"], old["h"] * 1.25 - 1e-9)
        self.assertFalse(self.r["near_edge"]["edge"])

    def test_grows_enough_for_a_vehicle_far_off_the_edge(self):
        far = self.r["far_away"]
        self.assertFalse(far["edge"])                # it is now well inside
        self.box_ok(far["r"]["box"], 300, 50)

    def test_never_shrinks(self):
        g, a = self.r["never_shrinks"]["grown"], self.r["never_shrinks"]["after"]
        self.assertFalse(a["changed"])
        self.assertEqual(a["box"]["w"], g["w"])

    def test_grown_view_still_covers_the_old_one(self):
        b, n = self.r["contains_old"]["b"], self.r["contains_old"]["n"]
        self.assertLessEqual(n["cx"] - n["w"] / 2, b["cx"] - b["w"] / 2)
        self.assertGreaterEqual(n["cx"] + n["w"] / 2, b["cx"] + b["w"] / 2)
        self.assertLessEqual(n["cy"] - n["h"] / 2, b["cy"] - b["h"] / 2)
        self.assertGreaterEqual(n["cy"] + n["h"] / 2, b["cy"] + b["h"] / 2)

    def test_first_items_get_a_fitted_view(self):
        self.assertTrue(self.r["first_fit"]["changed"])
        self.box_ok(self.r["first_fit"]["box"], 30, 30)

    def test_bad_gps_readings_are_ignored(self):
        self.assertTrue(self.r["gps_good"]["ok"])
        for k, why in (("gps_nofix", "no fix"), ("gps_sats", "too few satellites"), ("gps_zero", "at 0,0"),
                       ("gps_near_zero", "at 0,0"), ("gps_stale", "not heard lately")):
            self.assertFalse(self.r[k]["ok"], k)
            self.assertEqual(self.r[k]["why"], why)

    def test_a_sudden_long_jump_is_ignored(self):
        j = self.r["gps_jump"]
        self.assertFalse(j["ok"])
        self.assertEqual(j["why"], "jumped too far")
        self.assertEqual(j["kept"], 32.7)            # stays at the last good spot
        self.assertTrue(self.r["gps_small_move"])

    def test_a_real_move_is_believed_after_three_readings(self):
        self.assertEqual(self.r["gps_jump_confirmed"], [False, False, True])
        self.assertEqual(self.r["gps_glitch_then_back"], {"ok": True, "pending": 0})

    def test_what_counts_for_the_whole_field(self):
        # target 10 m, vehicle 0, other station's mark 20, today's own mark 30,
        # route 60, trail 70. Not: yesterday's mark (40), an undated old mark (50),
        # a mark 5 km away, or 0,0.
        self.assertEqual(self.r["points"], [10, 0, 20, 30, 60, 70])
        self.assertEqual(self.r["no_target"], 0)

    def test_a_metre_is_a_metre_both_ways(self):
        sq = self.r["square"]
        self.assertAlmostEqual(sq["north"], 100, places=6)
        self.assertAlmostEqual(sq["east"], 100, places=6)
        self.assertAlmostEqual(sq["d"], 50, places=3)   # 30 m east, 40 m south

    def test_follow_me_holds_still_for_small_moves(self):
        self.assertEqual(self.r["follow_still"], {"x": 0, "y": 0})
        self.assertEqual(self.r["follow_moves"], {"x": 2, "y": 0})
        self.assertEqual(self.r["follow_first"], {"x": 3, "y": 4})
        self.assertLess(self.r["smooth"], 5)         # one jump does not drag the view all the way

    def test_scale_bar_steps_are_round_numbers(self):
        self.assertEqual(self.r["step"], [10, 10, 50, 200])

    def test_slide_starts_and_ends_in_the_right_place(self):
        a, b = self.r["tween"]
        self.assertEqual(a, {"cx": 0, "cy": 0, "w": 30, "h": 20})
        self.assertEqual(b, {"cx": 10, "cy": 0, "w": 60, "h": 40})

    def test_route_in_lat_lon(self):
        r = self.r["route_ok"]
        self.assertEqual(r["points"], [{"name": "A", "lat": 32.7, "lon": -117.1}])
        self.assertEqual(r["skipped"], 1)

    def test_a_hidden_vehicle_is_left_off_the_map(self):
        # shown; hidden; our own vehicle can never be hidden; others switched off;
        # our own still shows; no hidden list at all (an old settings file)
        self.assertEqual(self.r["on_map"], [True, False, True, False, True, True])

    def test_route_in_feet_is_refused_in_plain_words(self):
        self.assertIn("name, lat, lon", self.r["route_feet"]["error"])
        self.assertIn("feet", self.r["route_feet"]["error"])
        self.assertIn("name, lat, lon", self.r["route_nothing"]["error"])


class MapOnThePage(unittest.TestCase):
    page = (Path(__file__).resolve().parent / "dashboard.html").read_text(encoding="utf-8")

    def test_no_field_to_set_up(self):
        self.assertNotIn("Ask a grown-up to set up the field", self.page)
        self.assertNotIn("Field (the map)", self.page)
        self.assertNotIn("field_origin", self.page)
        self.assertNotIn("dest_x_ft", self.page)

    def test_two_views_and_their_buttons(self):
        for id_ in ("btnFollow", "btnWhole", "btnZoomIn", "btnZoomOut", "btnResetView",
                    "mapNorth", "mapScale", "mapMsg"):
            self.assertIn(f'id="{id_}"', self.page)
        self.assertIn('let mapMode = "follow"', self.page)   # Follow me is the default
        self.assertIn("Waiting for GPS", self.page)

    def test_target_can_be_set_three_ways(self):
        for id_ in ("btnTargetHere", "btnTargetTap", "cfgTLat", "cfgTLon"):
            self.assertIn(f'id="{id_}"', self.page)

    def test_other_vehicles_can_be_hidden(self):
        self.assertIn('id="vehRow"', self.page)
        self.assertIn("Hide vehicle", self.page)
        self.assertIn("Show vehicle", self.page)
        self.assertIn("MV.vehicleOnMap(st, station, cfg)", self.page)
        self.assertIn("fieldBox = null", self.page.split("function applySettings")[1].split("\n}")[0])

    def test_typing_in_setup_is_not_wiped(self):
        # The board list is rebuilt only when a board changed, and puts back what was typed.
        boards = self.page.split("function drawBoards")[1].split("\n}\n")[0]
        self.assertIn("if (key === boardsKey) return;", boards)
        self.assertIn("e.value = t.value", boards)
        # Saving one setting refills only its own boxes, never the one with the cursor.
        self.assertIn("fillSetup(Object.keys(obj))", self.page)
        self.assertIn("document.activeElement !== $(id)", self.page)

    def test_route_example_in_feet_is_gone(self):
        here = Path(__file__).resolve().parent / "route-examples"
        self.assertFalse((here / "waypoints_example_xy.xlsx").exists())
        rows = sd.read_table_file("w.xlsx", (here / "waypoints_example.xlsx").read_bytes())
        self.assertEqual([c.lower() for c in rows[0][:3]], ["name", "lat", "lon"])


class MacLaunchers(unittest.TestCase):
    """The .command files, which a Mac runs with bash."""

    def test_unix_line_endings(self):
        # With Windows line endings a Mac says "bad interpreter" and stops.
        names = sorted(p.name for p in sd.HERE.glob("*.command"))
        self.assertEqual(names, ["Practice Mode (no hardware).command", "Start Dashboard.command"])
        for name in names:
            data = (sd.HERE / name).read_bytes()
            self.assertTrue(data.startswith(b"#!/bin/bash\n"), name)
            self.assertNotIn(b"\r", data, name)

    def test_every_windows_launcher_has_a_mac_one(self):
        self.assertEqual({p.stem for p in sd.HERE.glob("*.bat")},
                         {p.stem for p in sd.HERE.glob("*.command")})


class PositionOnThePage(unittest.TestCase):
    def test_dashboard_shows_latitude_and_longitude(self):
        page = (Path(__file__).resolve().parent / "dashboard.html").read_text(encoding="utf-8")
        self.assertIn('id="nPos"', page)
        self.assertIn("v.lat.toFixed(6)", page)


if __name__ == "__main__":
    unittest.main()

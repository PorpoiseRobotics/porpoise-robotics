# Find the Target v5 — several stations, one field

*A Porpoise Robotics STEM project.*

Up to nine **stations** play on the same field. A station is one laptop and one vehicle. Each
laptop shows its vehicle's live video, a map with every vehicle on it, and the sensor numbers.
Stations can **chat** with each other and **drop marks on the map** (target, danger, waypoint,
meet here) that every other station sees.

> **Try it first with no hardware at all:** open the `Dashboard` folder and double-click
> **`Practice Mode (no hardware)`** (the `.bat` file on Windows, the `.command` file on a Mac;
> it needs [Python](#2a-each-stations-laptop)). Four pretend stations drive around a pretend field.
> One drives far out and back, so the Whole field view grows; for one minute in every four,
> station 2's GPS goes wrong and puts it 600 m away, so you can try 🙈 Hide vehicle.

---

## Contents

1. [What you need](#1-what-you-need)
2. [One-time setup (a grown-up, about an hour)](#2-one-time-setup)
3. [Game day: switching everything on](#3-game-day)
4. [Using the dashboard](#4-using-the-dashboard)
5. [When something does not work](#5-when-something-does-not-work)
6. [How it works (for the curious)](#6-how-it-works)
7. [Field test checklist](#7-field-test-checklist)

---

## 1. What you need

**For each station**

| Thing | Notes |
|---|---|
| A laptop (Windows or Mac) | Runs the dashboard. Needs Python 3 (free). The Mac launchers are new and have not been tried on a real Mac yet: see the [checklist](#7-field-test-checklist). |
| 1 ESP32 board with a USB cable | The **station radio**. Stays plugged into the laptop. Write the station number on it. |
| The vehicle, with: | |
| &nbsp;&nbsp;Drive board (ESP32) | Runs Op Program 13 (or 14, if it has a gripper) from [`ground-vehicle/`](../../../ground-vehicle/README.md). Nothing changes there. |
| &nbsp;&nbsp;Sensor board (ESP32 on the [Find the Target sensor PCB](../../hardware/README.md)) | FK-A1 GPS + compass, HC-SR04 range finder, BMP280, 16-LED NeoPixel ring |
| &nbsp;&nbsp;Freenove ESP32-WROVER camera | Video over WiFi |

**Once, for the whole field**

- A small WiFi router (it does **not** need internet). The cameras and the laptops join it.
- The team's WiFi list: **WiFi networks.txt** in the team's private OneDrive folder.

**How many stations?** Nine at most. See [what breaks above that](#limits).

---

## 2. One-time setup

Do this once. After that, game day is just switching things on.

### 2a. Each station's laptop

There are two launchers in the `Dashboard` folder that do the same thing. Wherever this guide
says **Start Dashboard**, double-click the one for your laptop:

| Laptop | Start the dashboard | Practice with no hardware |
|---|---|---|
| Windows | `Start Dashboard.bat` | `Practice Mode (no hardware).bat` |
| Mac | `Start Dashboard.command` | `Practice Mode (no hardware).command` |

1. Install **Python 3** from python.org. On Windows, tick **"Add python.exe to PATH"** on the
   first installer screen.
2. Copy this whole `FindTheTarget_v5` folder onto the laptop (or clone the repository).
3. With **internet** available, double-click **Start Dashboard** once. It
   installs `pyserial` (so Python can talk to the boards) and `esptool` (so it can put
   programs on them), then opens the dashboard. After that, it works with no internet at all.

**The first time on a Mac**, two things may get in the way:

- *"Apple could not verify…"* (or *"unidentified developer"*): macOS is careful with files
  that were downloaded. Close the message, open **System Settings → Privacy & Security**,
  scroll down, and press **Open Anyway**. Do this once for each launcher.
- *"…you do not have appropriate access privileges"*: the file lost its "may be run" mark,
  which happens when the folder was copied from a Windows laptop or a USB stick. Open the
  **Terminal** app, type `chmod +x` and a space, drag the two `.command` files into the
  window, and press Return.

On a Mac the two add-ons go in a folder of their own, `.find-the-target-python` in your home
folder. It is safe to delete; the next start makes it again (which needs the internet).

<details>
<summary>Linux</summary>

There is no launcher and nobody has tried it, but the dashboard is ordinary Python. In the
`Dashboard` folder:

```bash
python3 -m venv ~/.find-the-target-python
~/.find-the-target-python/bin/python -m pip install pyserial esptool
~/.find-the-target-python/bin/python start_dashboard.py --open
```

Add `--simulate 4` to the last line for practice mode. Your user may need permission to use
USB ports, usually by joining the `dialout` group.

</details>

### 2b. Put the programs on the boards

Every board needs one of three programs. The dashboard has all three ready to go, so you do
**not** need the Arduino IDE.

1. Start the dashboard (double-click **Start Dashboard**).
2. Plug the board into the laptop's USB.
3. Press **🔧 Set up a board** at the top, then **Install a program on a board**.
   Each USB port is listed with what it is running now (a brand-new board shows
   "a program the dashboard does not know"). Nothing listed? Press
   **🔄 Look for boards again**, or try another cable: some cables only charge.
4. Press the program this board should run:

   | Board | Press |
   |---|---|
   | The ESP32 that stays plugged into the laptop | **Install Station Radio** |
   | The ESP32 on the vehicle's sensor PCB | **Install Vehicle Sensors** |
   | The Freenove ESP32-WROVER camera | **Install Camera** |

5. Say **OK** to the question, and leave the board plugged in. A bar shows how far it is
   (about a minute). When it says **✔ installed**, press the board's **station number**.
   For a camera, then give it the WiFi (step 2d).

Installing again later (for a newer program) keeps the board's saved station number and
WiFi. If an install goes wrong, nothing is broken: the dashboard says what to try in one
sentence, usually one of these:

- *"Another program is using this USB port"* → close the Arduino IDE / Serial Monitor.
- *"The board did not answer"* → hold the board's **BOOT** button, press Install again, and
  let go when the bar starts moving.

<details>
<summary>Using the Arduino IDE instead (only needed if you change the programs)</summary>

1. Install the **Arduino IDE** (arduino.cc).
2. **Tools → Board → Boards Manager**: install **esp32 by Espressif Systems**, version **3.3.12**.
3. **Tools → Manage Libraries**: install **Adafruit BMP280**, **Adafruit NeoPixel**,
   **TinyGPSPlus**. (PorpoiseNet does not need installing: a copy sits in each sketch folder.)
4. Upload. Every station uploads **exactly the same files**; nothing needs editing.

| Board | Open this sketch | Tools → Board | Also set |
|---|---|---|---|
| Station radio | `StationRadio_v5/StationRadio_v5.ino` | ESP32 Dev Module | — |
| Vehicle sensor board | `VehicleSensors_v5/VehicleSensors_v5.ino` | ESP32 Dev Module | — |
| Vehicle camera | `VehicleCamera_v5/VehicleCamera_v5.ino` | ESP32 Wrover Module | Partition Scheme: **Huge APP (3MB No OTA/1MB SPIFFS)** |

**After changing a program, rebuild the dashboard's copies** so the Install buttons put the
new version on boards: in the `Dashboard` folder run `python tools/build_firmware.py`
(`python3` on a Mac; about
3 minutes per program; it uses the Arduino IDE's own arduino-cli and libraries), then commit
the `Dashboard/firmware/` folder. `test_dashboard.py` fails if a sketch changed and the
firmware was not rebuilt.

</details>

### 2c. Give every board its station number

Each board saves its number in its own memory, so you do this once per board.

- **Station radio:** start the dashboard (step 2a) with the radio plugged in. It asks
  "Which station is this?" — press the number.
- **Vehicle sensor board:** plug it into the laptop, start the dashboard, press **🔧 Set up a board** at the top, choose the number, press **Save to this board**.
  (Or, in the Arduino Serial Monitor at 115200 baud, type `station 3` and press Enter.)
- **Camera:** next step.

Check: when the sensor board powers up, its LED ring lights *N* LEDs in the station's color
(1 red, 2 blue, 3 green, 4 yellow, 5 purple, 6 orange, 7 cyan, 8 pink, 9 white). Blinking
orange means it has no number yet.

### 2d. Tell each camera its station number and the WiFi

Pick the easiest way. The password is in **WiFi networks.txt** in the private OneDrive folder.

- **Phone or laptop:** power the camera. It makes its own WiFi network called
  **`FTT-Camera-Setup`**. Join it; a setup page opens (if not, go to `http://192.168.4.1`).
  Choose the station number, pick the router's network, type the password, press **Save**.
- **Dashboard:** plug the camera into the laptop's USB, press **🔧 Set up a board** at the top of
  the dashboard, fill in station number, WiFi name and password, press **Save to this board**.
  The password goes straight to the camera; the laptop does not keep it.
- **Serial Monitor:** type `station 3`, then `wifiname <network name>`, then
  `wifipass <password>`, then `wifisave`.

A camera remembers up to three networks and joins whichever it can see. If it cannot join any
of them for 30 seconds, it opens `FTT-Camera-3-Setup` again for three minutes so you can fix it.

### 2e. The field router

- Give it a name and password and write them in **WiFi networks.txt** (OneDrive).
- In its settings, set the **2.4 GHz channel to 6 or 11** (not "Auto"). The radio network uses
  channel 1; keeping them apart helps both.
- If it is dual-band, put the laptops on its 5 GHz network: the cameras can only use 2.4 GHz,
  and that leaves 2.4 GHz to them.

The map needs **no setting up**. It works from the vehicles' GPS positions alone, and every
laptop works out its own view. (A mark dropped on one laptop lands in the same real place on
every other laptop, because marks travel as GPS positions.)

---

## 3. Game day

Switch on in this order. Each step has a check.

1. **Router** on. Wait a minute.
2. **Cameras** on. *Check:* nothing to see yet; that is fine.
3. **Station radio** plugged into each laptop.
4. Double-click **Start Dashboard** (in the `Dashboard` folder) on each laptop. Leave the text
   window it opens (the black window, or Terminal on a Mac) open. *Check:* the badge at the top shows your station number and color, **Radio ✔**.
5. **Vehicles** on (sensor board and drive board). *Check:* **Vehicle ✔** within a few seconds.
   LED 0 on the ring glows steadily in your station color.
6. Take the vehicles **outside**. *Check:* **GPS ✔** after about 30 seconds, and the map
   changes from "Waiting for GPS" to your vehicle in the middle (**🧭 Follow me**). Press
   **🗺️ Whole field** to see every vehicle at once.
7. *Optional:* put the **target** somewhere. Drive (or carry) a vehicle to the spot, then
   ⚙ Setup → Target spot → **📍 Put the target where my vehicle is**. Or press **👆 Tap the map**
   and tap the spot, or type its latitude and longitude.
8. *Check:* **Camera ✔** and video. The dashboard finds the camera on the router by itself
   (it can take 15–30 seconds).

Press **🔦 Find my vehicle** to make your vehicle flash its color — handy when six vehicles
look the same.

---

## 4. Using the dashboard

- **Camera** (left): live video from your vehicle.
- **Numbers** (under the video): *Distance ahead* (green = clear, yellow = close, red = very
  close), *Facing* (N, NE, E…), *Speed*, *GPS satellites*, *Radio signal* bars, and how far it
  is *to the target* left/right and up/down on the map, once a grown-up has set a target in
  Setup.
- **Map** (right): north is always at the top. Your vehicle is the big arrow in your color,
  pointing the way it faces. Other stations' vehicles are smaller (untick the box under the map
  to hide them). The scale bar (for example "10 m") and the grid lines show distances. There are
  two views; the blue button is the one you are in:
  - **🧭 Follow me** (it starts in this one): your vehicle stays in the middle, with rings every
    few metres around it. **➕** and **➖** zoom in and out. The map only moves once your
    vehicle has moved a metre or two, so it stays still while the vehicle is parked.
  - **🗺️ Whole field**: everything at once (the target, every vehicle, the marks, a route and
    your recent trail). It does not shrink by itself: when something gets close to the edge, the map
    zooms out a step. **↺ Reset view** fits it to what is there now.
  - Before your vehicle has GPS the map says **Waiting for GPS**, and shows the whole field if
    there is anything else to show.
  - A vehicle whose GPS is not sure yet (no fix, too few satellites, a sudden jump far away, or
    a position of 0,0) stays where it last was. A vehicle not heard for 10 seconds leaves the map.
  - Under the map is a list of the other vehicles, with how far each one is from yours. If a
    vehicle's GPS goes wrong and puts it far away (⚠️, more than 300 m), press **🙈 Hide vehicle
    3** (for example): it leaves this laptop's map, and the Whole field view shrinks back to
    fit what is left. **👁 Show vehicle 3** puts it back. Only this laptop changes, and it
    remembers until someone presses Show again.
  - To **drop a mark**: press 🎯 Target, ⚠️ Danger, 📍 Waypoint or 🤝 Meet here, type a name if
    you like, then tap the map. The map holds still until you tap ("✋ The map is holding
    still"). Every station sees the mark, with your station number next to it.
  - To **remove** one of your marks: tap it. You can only remove your own station's marks.
- **Chat** (bottom): choose **📢 Everyone** or a station number, then press a quick button
  ("🎯 I found it!", "🆘 Need help!"…) or type and press **Send**. A message to one station
  shows **✔ delivered** once that station's radio confirms it. A faded number means that
  station has not been heard yet.
  - Your vehicle's lights flash white three times when a message or mark arrives.
  - Messages can be 120 letters long (emoji count as more than one).
  - **Anyone nearby can read these messages.** Use station numbers, never names.
  - Every message is saved on the laptop in `Dashboard/data/chat-log/<date>.txt`.
- **⚙ Setup** (for grown-ups): station number, camera address, target spot, a route from a
  spreadsheet, and boards plugged in. A route is an `.xlsx` or `.csv` file with the columns
  **name, lat, lon** (`Dashboard/route-examples/waypoints_example.xlsx` is a template). Routes
  in feet (`x_ft, y_ft`) no longer work, because the map has no field corner to measure from.

---

## 5. When something does not work

The dashboard shows the most important problem in a yellow or red box at the top. Here is what
each one means.

| You see | Try this |
|---|---|
| **Radio ✖** "The station radio is not connected" | Plug the radio board into the laptop. Close the Arduino Serial Monitor (only one program can use the USB port). Try another USB cable: some only charge. |
| "Which station is this?" keeps coming back | The radio is not saving its number. Install Station Radio on it again (step 2b). |
| **Vehicle ✖** | Vehicle switched on? Its LED ring should light up. Blinking orange = no station number (step 2c). LED 0 blinking = it cannot hear the station radio: move closer. Wrong color = it has another station's number. |
| **GPS …** for more than 2 minutes | GPS only works outside with open sky. The FK-A1's blue light starts flashing when it has a fix. |
| Vehicle not on the map, but GPS ✔ | Wait a few seconds: after a sudden jump the map waits for three readings that agree. Is it more than 1 km from everything else? Then it does not stretch the Whole field view; use 🧭 Follow me. Does the list under the map say "hidden"? Press 👁 Show vehicle. |
| The Whole field view is huge, with everything squashed in one corner | One vehicle's GPS has probably gone wrong (the list under the map shows it far away, with ⚠️). Press 🙈 Hide vehicle for that station. |
| The map does not move | A mark tool is picked, so the map is holding still: tap the map, or press the mark button again to put it down. |
| **Camera ✖** | Is the camera powered and set up with this station's number (step 2d)? Is the laptop on the **same WiFi** as the camera? The dashboard names both networks when it knows them; join the camera's one from the WiFi symbol (bottom right of the screen on Windows, top right on a Mac). On a Mac the dashboard cannot read the laptop's own network name, so check it there yourself. Open ⚙ Setup → Camera → **Search again**. If the router blocks it, type the camera's address (shown in its Serial Monitor) into Setup. |
| Chat says **✖ not delivered** | The other station's radio did not answer. Is that station's dashboard running and its radio plugged in? |
| Marks from another station never appear | Both stations' dashboards must be running. Marks are re-sent every 30 seconds. |
| **Start Dashboard** says Python is not installed | Step 2a. On Windows, tick "Add python.exe to PATH" in the installer. |
| A Mac will not open `Start Dashboard.command` | Step 2a, "The first time on a Mac". |
| On a Mac, Camera ✔ but no video | If macOS asked whether the browser may find devices on your local network, the answer must be **Allow**. Change it in System Settings → Privacy & Security → Local Network, then reload the page. |
| Camera not found, though the laptop and camera are on the same WiFi | Open ⚙ Setup → Camera. It says which network the dashboard searched and which cameras answered. A camera with another station number shows up there; change its number with 🔧 Set up a board. If no camera answers at all, the router may keep WiFi devices apart ("AP isolation" or "client isolation"; turn it off in the router's settings), or a VPN on the laptop may be blocking it. You can also type the camera's address (shown in its Serial Monitor, e.g. `192.168.8.20`) into ⚙ Setup → Camera. |
| The camera's setup network (`FTT-Camera-…-Setup`) never appears | That is normal once the camera has WiFi it can join: it only makes the setup network when it has no WiFi saved, or cannot join any for 30 seconds. To change its WiFi, use 🔧 Set up a board (top of the dashboard), or type `setup` in the Serial Monitor. |
| A board is in a strange state | Unplug it and plug it back in. Every board is safe to restart at any time. |
| Install says **"The installer tool (esptool) is missing"** | Connect the laptop to the internet and start the dashboard with **Start Dashboard**, which installs it. |
| Install says **"The board did not answer"** | Hold the board's **BOOT** button, press Install again, let go when the bar moves. Still no? Another USB cable. |
| A board is not in the Install list | Some USB cables only charge: try another. A CH340 camera board on an old laptop may need its driver (search "CH340 driver"). |

The sensor board also prints a self-test when it starts (Serial Monitor, 115200 baud): one PASS
or FAIL line per sensor with a wiring hint, the same as v4.

---

## 6. How it works

### Station numbers and node numbers

| Board | Node number on the radio network |
|---|---|
| Station radio | S (1–9) |
| Vehicle sensor board | 10 + S (11–19) |
| Camera | not on the radio network (WiFi only) |

All boards use network ID **50** and radio channel **1** (`FTT_NET_ID`, `FTT_CHANNEL` at the
top of the radio and sensor sketches). Two games side by side would use different network IDs.

### What goes over the radio

v5 uses [PorpoiseNet](../../../shared/PorpoiseNet/README.md). Every message has a 20-byte header
(who sent it, who it is for, a sequence number, how many hops it may still take). Four message
types were added for v5; nothing older was renumbered or changed.

| Type | Payload | Bytes | Sent | Confirmed? |
|---|---|---|---|---|
| `PN_TELEMETRY_FULL` (11) | health bits, satellites, battery, range, temperature, pressure, BMP altitude, latitude, longitude, speed, GPS altitude, course, compass heading | 52 | by each vehicle, every second, to everyone | no (the next one is a second away) |
| `PN_CHAT` (9) | the typed text, UTF-8, up to 120 bytes plus an end marker; only the typed bytes are sent | ≤ 121 | when someone presses Send | only when sent to **one** station, by that station |
| `PN_MARK` (10) | add/remove, kind, mark id, latitude, longitude, 24-letter label | 45 | when a mark is dropped or removed, and every 30 s | no, but re-sent every 30 s |
| `PN_MARK_LIST` (12) | how many, then up to 40 mark ids | ≤ 82 | every 30 s | no |

Plus two commands: **SYNC** ("I just started, send me your marks") and **NOTIFY** (the station
radio tells its own vehicle to flash).

A mark belongs to the station that made it and is named by *(station, mark id)*. The mark list
is how a station that missed a "remove" still drops the mark: if it is not in the owner's
list, it is gone.

### What goes over the USB cable

Board → laptop: one JSON object per line, always with a `"type"`:

```json
{"type":"hello","board":"station-radio","fw":"5.0","station":3,"node":3,"net":50,"ch":1,"mac":"..."}
{"type":"telemetry","station":2,"node":12,"seq":88,"sonar_ok":1,"distance_in":41.5,"heading_deg":271.0,"course_deg":265.2,"lat":32.7158,"lon":-117.1610,"rssi":-61,"relayed":false, ...}
{"type":"chat","id":"2-91","from":2,"to":0,"text":"Found it by the goal!"}
{"type":"mark","from":2,"action":"add","id":4,"kind":2,"lat":32.7159,"lon":-117.1612,"label":"Puddle"}
{"type":"marklist","from":2,"ids":[1,4]}
{"type":"sent","ref":12,"state":"confirmed"}
```

Lines starting with `# ` are for people (they appear in ⚙ Setup → Messages from the radio board).

Laptop → board: plain words, the same ones you can type into the Serial Monitor yourself:

```
chat 0 12 hello everyone        (0 = everyone; 12 = a number the dashboard uses to match the reply)
chat 2 13 can you help?         (to station 2 only; the radio answers "sent ... confirmed" or "failed")
mark add 4 2 32.7159 -117.1612 Puddle     (kinds: 1 target, 2 danger, 3 waypoint, 4 meet here)
mark remove 4
marklist 1,4
sync    identify    roster    info    station 3    help
```

### Who keeps what

- **The map** has no fixed field. Everything on it is a GPS position, turned into metres east
  and north (with a metre the same length both ways), and each laptop picks its own view. The
  Whole field view starts at least 30 × 30 m and only grows, by at least a quarter, when
  something comes within 10% of its edge. Bad GPS readings, vehicles not heard for 10 seconds,
  your own marks from another day, and anything over 1 km away never make it grow. Nor do
  vehicles hidden with 🙈 Hide vehicle; their station numbers are saved in
  `data/settings.json` (`hidden_vehicles`), so only that laptop's map changes.
- **The target** is saved as a latitude and longitude in `data/settings.json`. An older
  settings file that kept it as feet from a calibrated field corner is converted once, the
  first time the dashboard starts. The old field settings may stay in the file; nothing uses them.
- **The dashboard program** (`start_dashboard.py`) keeps your station's marks in
  `data/marks.json`, re-sends them every 30 seconds, and saves the chat log. If the laptop
  restarts, your marks come back. A station that joins late gets everyone's marks within
  30 seconds, or straight away, because its radio asks (SYNC) when it starts.
- **The boards** keep only their station number (and the camera its WiFi list). They hold no
  game state, so restarting any board is always safe.
- Chat history is not shared: a laptop that starts late sees only messages from then on.

### Limits

- **9 stations** is the most the numbering allows (radio S, vehicle 10+S).
- **The radio** holds 20 peers; 9 stations use 17 per board. Above that, boards fall back to
  broadcasting, which still works but uses more airtime.
- **Airtime:** each vehicle reading is repeated by one or two other boards, not all of them
  (PorpoiseNet's relay suppression). Nine stations use roughly 3–5 % of the channel.
- **The router** is usually the real limit: every camera sends a video stream through it. The
  cameras start at 320×240 to keep six or more streams smooth. Raise the resolution on the
  camera's own page (`http://<camera address>/`) only if the router keeps up.
- One chat message is at most 120 bytes; one station can have 40 marks.

### Files

| Path | What |
|---|---|
| `StationRadio_v5/` | The laptop's radio board. |
| `VehicleSensors_v5/` | The vehicle's sensor board (ported from `ESPNow_Sender_v4`). |
| `VehicleCamera_v5/` | The camera. `app_httpd.cpp` is Espressif's stock file plus the `/whoami` page. |
| `*/PorpoiseNet.h` | Copies of `shared/PorpoiseNet/src/PorpoiseNet.h`. After changing that file, copy it here too; `shared/PorpoiseNet/test/run_tests.sh` checks that they match. |
| `Dashboard/Start Dashboard.bat`, `.command` | Double-click to start, on Windows and on a Mac. They install the add-ons the first time. |
| `Dashboard/Practice Mode (no hardware).bat`, `.command` | The same with four pretend stations. |
| `Dashboard/start_dashboard.py` | The dashboard program. `--simulate N` = practice mode. |
| `Dashboard/dashboard.html` | The page. Nothing in it comes from the internet. |
| `Dashboard/mapview.js` | The map arithmetic: turning GPS positions into metres, which readings to believe, and how the Whole field view fits and grows. |
| `Dashboard/test_dashboard.py` | `python -m unittest test_dashboard -v` (`python3` on a Mac) |
| `Dashboard/data/` | This laptop's settings, marks and chat logs. Not on GitHub. |
| `Dashboard/firmware/` | The three programs, ready-built, for **Install a program on a board**. `manifest.json` lists each piece, its address on the board and its checksum. |
| `Dashboard/tools/build_firmware.py` | Rebuilds `firmware/` from the three sketches (needs the Arduino IDE). Run it after changing a sketch. |

---

## 7. Field test checklist

The programs compile and the network and dashboard logic are tested on a computer, but **v5 has
not been run on real boards yet**. Before the first class, go through this with two stations:

- [ ] On a Mac: both `.command` launchers open the dashboard; Radio ✔; the camera is found and its
      video plays; **Install a program on a board** works.
- [ ] Each sensor board shows its station number and color at power-up; the self-test passes.
- [ ] Dashboard asks for the station number once, and not again after a restart.
- [ ] Vehicle ✔ on both laptops; each laptop's numbers match its own vehicle.
- [ ] Outside: GPS ✔, both vehicles on both maps, in the right place (Follow me and Whole field).
- [ ] Parked vehicle: the Follow me map stays still. Driving away: Whole field zooms out a step.
- [ ] 🙈 Hide vehicle under the map takes that vehicle off this laptop's map only; 👁 Show puts it back.
- [ ] With a camera plugged in, type a WiFi name in 🔧 Set up a board and wait 30 seconds: the text stays.
- [ ] ⚙ Setup → Put the target where my vehicle is: the gold crosshair appears under the vehicle.
- [ ] Both cameras found by themselves (Camera ✔) and video plays on the right laptop.
- [ ] Camera setup page works from a phone; a camera with the router off opens it again.
- [ ] Chat to everyone arrives on the other laptop; chat to one station shows ✔ delivered.
- [ ] Chat to a station whose radio is unplugged shows ✖ not delivered after about 2 seconds.
- [ ] The vehicle flashes white when a chat arrives; 🔦 Find my vehicle flashes its color.
- [ ] A mark appears on the other laptop; removing it removes it there too.
- [ ] Restart one dashboard: its marks come back on both laptops within 30 seconds.
- [ ] Walk a vehicle to the far end of the field: does it stay connected (LED 0 steady)?
- [ ] With all stations running, the video stays smooth on every laptop.
- [ ] The heading on the dashboard matches a phone compass (else set `HEADING_OFFSET_DEG`).
- [ ] **Install a program on a board** works for each of the three boards: the bar moves, it
      says ✔ installed, the board restarts with the new program and the station-number step
      appears. Installing again keeps the station number (and the camera's WiFi).
- [ ] Installing on the station radio while the dashboard uses it: the radio comes back by
      itself afterwards (Radio ✔).

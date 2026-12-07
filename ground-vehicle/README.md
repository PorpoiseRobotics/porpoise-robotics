# Ground Vehicle

> An unmanned ground vehicle platform — a robot that drives on land.

**Status: code has landed, documentation has not.** The Pathfinder operating programs now live in
[`src/`](src/). Everything marked TBD below is still waiting on the team.

> **Naming warning.** The vehicle in this folder is the Pathfinder *rover*. Porpoise Robotics also
> publicly lists a "Pathfinder ROV", which is a submersible. Same name, different vehicle — check
> which one somebody means before acting on it.

---

## What this project is

An unmanned ground vehicle (UGV) — a rover. It is one of three vehicle platforms in this
repository, alongside the [submersible](../submersible-vehicle/README.md) and the
[security camera system](../homeland-security-camera/README.md).

Porpoise Robotics teaches STEM and AI through unmanned vehicles, and this is the land-based one.
A ground platform is often the easiest place for students to start: you can watch it, you can
reach it when it gets stuck, and a mistake means a bumped wall rather than a flooded electronics
bay.

The specifics are **TBD**. The team should agree on and record here:

- **Purpose** — teaching platform, competition entry, research testbed, or several of those. TBD.
- **Audience** — which students, at what level, in which course. TBD.
- **Autonomy target** — remote-controlled, assisted, or fully autonomous. TBD.
- **Environment** — indoor floors, outdoor pavement, or rough terrain. This drives nearly every
  hardware decision. TBD.

---

## Where code goes

```
ground-vehicle/
├── README.md      this file
├── src/           source code — the Pathfinder operating programs
│   ├── pathfinder_ps3/               beginner program, PS3 controller
│   ├── pathfinder_nintendoswitch/    beginner program, Switch controller
│   ├── pathfinder_find_controller/   setup tool: reads a controller's Bluetooth address
│   ├── Pathfinder_Op_Program12/      advanced program, split into tabs (the advanced course teaches this one)
│   ├── Pathfinder_Op_Program13/      Op 12 plus police lights and a hard-coded controller, in one file
│   ├── Pathfinder_Op_Program14/      Op 13 with one gripper servo instead of four servos
│   ├── lessons/                      small follow-along sketches for the courses
│   ├── projects/                     worked "take it further" projects, for instructors
│   └── legacy/                       superseded programs, kept for reference
├── docs/          design notes, architecture, decisions
│   └── courses/                      the lesson slides
└── hardware/      chassis, motors, wiring diagrams, bill of materials
```

`hardware/` is still empty. It holds a `.gitkeep` file so git preserves the empty folder —
[here is why that is needed](../docs/05-gitkeep-and-empty-folders.md). Delete the `.gitkeep`
once it has real files in it.

### Which program to open

| If you are | Use |
|---|---|
| New to robotics, driving with a PS3 controller | `pathfinder_ps3` |
| New to robotics, driving with a Nintendo Switch controller | `pathfinder_nintendoswitch` |
| Setting up a Switch controller for a vehicle | `pathfinder_find_controller`, once |
| Experienced, and want current sensing, a self-test, and four servos | `Pathfinder_Op_Program12` |
| As above, plus police lights, with the controller's address written into the program instead of a pairing mode, all in one file | `Pathfinder_Op_Program13` |
| As above, on a vehicle with a gripper (one servo that grabs and carries objects) | `Pathfinder_Op_Program14` |

The two beginner programs are deliberately near-identical, so a student who has read one can read
the other. Everything in [`src/legacy/`](src/legacy/) has been replaced — see the README there
before building any of it.

### Op Program 14: driving a gripper

Op 14 is Op 13 with one change: instead of four servos it drives one, a gripper, plugged into
Op 13's servo 1 output (GPIO 25). Op 13's other three servo pins (GPIO 26, 27 and 14) are unused.
It is set up for a Hiwonder BigClaw gripper with its LDX-335 servo, and has been tested on a vehicle.
Driving, the lights, the police lights, the buttons, the console and the current sensor all work
exactly as in Op 13. It needs the same board package, library and `MY_CONTROLLER` setup as Op 13.

| Control | What the gripper does |
|---|---|
| Right stick **down** | Opens. A small push opens slowly, a full push quickly. |
| Right stick **up** | Closes, the same way. |
| Right stick let go | Stays exactly where it is, holding whatever it has. |
| Right shoulder button (R1 / RB / R) | Glides fully open, to drop an object. Moving the stick stops it. |

It is built for picking things up and carrying them:

- **Fine control.** Speed follows the square of how far the stick is pushed, so small pushes are
  very gentle.
- **Holds still.** Inside the stick's deadzone it does not move, and the servo is only sent a new
  position when the position really changes.
- **Never strains its end stops.** It cannot be moved past the open and closed limits you set.
- **Gentle grip.** It moves more slowly than the servo can, and when you let go after closing it
  eases back open by a few degrees, so the servo is not left pushing against the object at full
  strength. Close until the jaws touch, then let go.
- The Serial Monitor prints where it stopped, e.g. `Gripper: 35% open (1215 us)`.
- If the controller disconnects, the gripper holds on, so it does not drop what it is carrying.

**The limits.** `GRIPPER_OPEN_US` and `GRIPPER_CLOSED_US` are set for the BigClaw with its LDX-335
servo: fully open at 500 us, jaws closed at 1600 us. The LDX-335 takes pulses from 500 to 2500 us
(0 to 180 degrees), which is the range `SERVO_MIN_US` and `SERVO_MAX_US` allow. For a different
gripper or servo, or if yours does not open or close all the way, measure your own limits with the
gripper empty and the vehicle on a stand. (Many hobby servos only take 1000 to 2000 us; with one of
those, set `SERVO_MIN_US` and `SERVO_MAX_US` to 1000 and 2000 first.)

1. Upload Op 14 and open the Serial Monitor at 115200 baud.
2. Type `gripper 1500` to move it to the middle, then step toward one end 20 or 50 at a time
   (`gripper 1400`, `gripper 1300`...). Stop when the jaws are fully open, or as soon as the servo
   buzzes or hits a stop, and back off by about 30. That is the open limit.
3. Do the same toward the other end for the closed limit: the jaws just meeting, with no buzz.
4. Put the two numbers in `GRIPPER_OPEN_US` and `GRIPPER_CLOSED_US` in the SETTINGS section and
   upload again. If the stick opens and closes the wrong way round, swap them.

`gripper` on its own shows the limits and where the gripper is now. Top speed, the speed curve and
the gentle-grip ease-off are constants beside the limits in SETTINGS, each with a comment saying
what it does. The gripper's deadzone is `rs_y_dz`, set with the `dynamics` command as in Op 13.

Each program's own header comment lists the board package and libraries it needs. The board
packages are **mutually exclusive** in the Arduino IDE, so check before switching between
programs.

## Teaching with these

Three courses of five three-hour lessons, one per operating program, plus
**Pathfinder Explorers**: a draft course of twelve one-hour lessons for ages 9
to 13.

| | Slides | Follow-along sketches |
|---|---|---|
| Beginner, PS3 | [`docs/courses/beginner-ps3/`](docs/courses/beginner-ps3/) | [`src/lessons/beginner_ps3/`](src/lessons/beginner_ps3/) |
| Beginner, Switch | [`docs/courses/beginner-switch/`](docs/courses/beginner-switch/) | [`src/lessons/beginner_switch/`](src/lessons/beginner_switch/) |
| Advanced | [`docs/courses/advanced/`](docs/courses/advanced/) | [`src/lessons/advanced/`](src/lessons/advanced/) |
| Explorers, ages 9 to 13 (draft) | [`docs/courses/explorers/`](docs/courses/explorers/) | [`src/lessons/explorers/`](src/lessons/explorers/) |

Beginner Lesson 5 ends by suggesting five projects students can build on top of
the program. Worked versions of all five are in
[`src/projects/`](src/projects/) — **for instructors, not to hand out**. They
exist so that whoever is teaching has already seen where a student is about to
get stuck.

The slides are editable PowerPoint files. The sketches are small programs students upload during
the lesson — one idea each, heavily commented, each ending with things to change and see what
happens. Every sketch uses the same Arduino IDE settings as the full program for its track.

Start at [`docs/courses/README.md`](docs/courses/README.md).

## Hardware

**TBD.** No chassis, motors, motor controllers, batteries, compute board, or sensors have been
selected.

When decisions are made, record in `hardware/`: the bill of materials with part numbers and
suppliers, wiring diagrams, power budget, and mechanical drawings. Include *why* a part was
chosen — the next person will need the reasoning as much as the part number.

## Software

**TBD.** Porpoise Robotics publicly describes using Python, ROS2, OpenCV, and TensorFlow across
its platforms. Whether this project uses ROS2 or something simpler is an open decision — ROS2 is
powerful and industry-standard but adds real learning overhead for beginners.

Document the choice and the reasoning in `docs/` once made.

## Getting started

Pick a program from [Which program to open](#which-program-to-open) above. The header comment
at the top of each program lists the board package and libraries to install in the Arduino IDE,
and anything to set before uploading, such as the controller's address. For a first-time setup,
the first lesson of each beginner course walks through installing everything.

## Safety

Fill in before anyone drives this. A ground vehicle with motors can pinch fingers, run over
cables, and hurt someone if it is heavy or fast enough. At minimum, decide and document:

- How to cut power immediately (physical emergency stop, not a software one)
- What happens on loss of radio or network link — it should stop, not keep going
- Battery handling rules, especially for lithium chemistries: charging, storage, damage response
- Who may operate it, and under what supervision

## Open questions

- Purpose and audience (see above)
- Indoor or outdoor — determines the whole hardware direction
- ROS2 or a simpler custom stack
- Level of autonomy for the first version
- Whether this shares code with the submersible platform, and where that shared code lives

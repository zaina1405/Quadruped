# Leg control

Drives one 3 DOF leg from a web page: Raspberry Pi 5, PCA9685 board, three Studica 75002 servos.
The page shows the leg in 3D. Move a joint, drag the foot or start a move, and the real leg follows.

It needs only the Python that ships with Raspberry Pi OS. It installs nothing, starts nothing at boot and
stays in this folder, so other projects on the Pi are left alone.

## Run it

```
git clone -b leg-control-app https://github.com/zaina1405/Quadruped.git
cd Quadruped/leg-control
sudo raspi-config nonint do_i2c 0      # once, switches I2C on
python3 run.py
```

Open the address it prints on any device on the same wifi. `python3 run.py --sim` runs the whole thing with
pretend servos, on the Pi or on a laptop. `--port 9000` changes the port (8088 by default).
Anyone on your wifi can open the page, so don't run it on a shared network.

If another program on the Pi also uses this servo board, stop it first. Two programs would fight over the servos.

## Wiring

| PCA9685 | Goes to |
|---|---|
| VCC | Pi pin 1 (3.3 V, logic only) |
| SDA | Pi pin 3 |
| SCL | Pi pin 5 |
| GND | Pi pin 6 |
| V+ screw terminal | Servo supply +, 6 V. Never the Pi's 5 V |
| GND screw terminal | Servo supply − |
| Channels 0, 1, 2 | Abduction, hip, knee (changeable in Setup). Check which way round the signal pin goes |

## Before the first power-up

- A hobby servo reports nothing back, and it jumps to its first pulse at full speed. Software can't soften that
  first jump, so Setup has you take each horn off, centre the servo, then refit the horn.
- Release stops the pulses. Some digital servos keep holding anyway, so keep the supply's switch within reach.
  That is the real emergency stop.
- The knee linkage only uses about 80° of its servo's 300° travel. Without limits, that servo can push the shank
  into the thigh.
- The pushrod isn't in the CAD. Its 65 mm length was measured, but the sideways distance between its two balls is still
  an estimate. Measure that and enter it in Setup, under Knee.

Setup saves to `calibration.json`, which stays on the Pi and out of git. Redo a servo's setup whenever its horn
comes off.

## What protects the leg

- No servo gets a pulse until you ask. Moves need all three servos calibrated.
- Every pulse is clamped to the ends you marked, and speed is limited. Setup refuses ends where parts touch in the CAD.
- Each move is checked against your limits first, then shrunk or slowed to fit, or switched off with the reason.
- If no page has been in touch for 3 seconds the move stops. After a minute the servos release.
- If the board stops answering or resets, the app stops and says so.

## Changing things

| File | What's in it |
|---|---|
| `geometry.json` | Link lengths, hip offset, linkage points and joint ranges measured in Fusion |
| `servo.json` | Servo travel, speeds, I2C address |
| `legctl/moves.py` | The moves. Each is one short function |
| `web/leg.glb` | The leg you see, built from `../cad/leg` by `tools/make_leg_glb.py`. The pushrod is drawn, since it isn't in the CAD |

Run the tests with `python3 -m unittest discover tests`.

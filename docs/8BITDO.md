# 8BitDo Ultimate 2 Wireless on Linux

The **8BitDo Ultimate 2 Wireless Controller** (the Windows/Android model with
L4/R4, two back paddles PR/PL, light rings around the sticks and a gyro) keeps
its whole configuration in one record on the pad: three custom profiles plus
the built-in one. Deadband reads and writes that record over a vendor HID
collection, through the 2.4 GHz receiver in XInput mode.

The wire format was worked out by the
[8bitdo-ultimate2-linux](https://github.com/MiguelSanzBr/8bitdo-ultimate2-linux)
project by Miguel Sanz (MIT); see [CREDITS](CREDITS.md). Deadband's
`vendors/eightbitdo/ultimate2/` is a fresh implementation of that format, in
the same style as the GameSir modules (an allowlist of commands, identify
before writing, every write read back). It was checked on a real pad
(firmware 1.02) behind its receiver (firmware 1.01).

## Identities

| USB id | What | Config channel |
|---|---|---|
| `2dc8:310b` | the receiver with the pad on, XInput mode (`xpad`) | iface 2, vendor page `0xFF7A`, report `0x81` out / `0x02` in, 64 bytes |
| `2dc8:6013` | the receiver with no XInput pad on it (pad asleep or off); the charging dock shows the same id | page `0xFFA0`; answers the device-info query but not the record reads, so Deadband leaves it alone |
| `2dc8:6012` | the pad in DInput mode | none (Steam Input sees the paddles and the gyro there) |
| `057e:2009` | Switch mode (power on holding Y) | none |

The receiver switches between `310b` and `6013` as the pad wakes up and goes
to sleep, so a pad that is off simply drops out of the device picker until it
comes back. The pad on a USB cable is expected to be `310b` too; that has not
been tried here.

## Transport details

- **xpad must be polling.** The firmware only answers the vendor channel while
  the host drains the XInput reports, and xpad polls only while the joystick
  node is open. The joystick node of the same USB device is therefore held open
  around every exchange.
- **Framing** (little endian):

  ```
  request: 81 04 | u16 cmd | u16 sub | u16 len | u16 crc | u32 total | u32 offset | data
  answer : 02 04 | u16 4   | u16 cmd | u16 len | u16 crc | u32 total | u32 offset | data
  ```

  `crc` is CRC-16/MODBUS of `data`. At most 45 data bytes go in one report.
- **Identify before anything else.** The device-info query answers with the
  receiver's id (`0x6013`) or the pad's (`0x6012`). Behind the receiver, the pad
  status query must answer too (battery at byte 18, pad firmware at 19-20).
  Nothing is written until both have answered.

## Commands (the only ones sent)

| cmd | sub | What |
|---|---|---|
| fixed `81 04 00 01` | | device info: receiver or pad id, firmware |
| fixed `81 04 21 01 00 00 06` | | pad status through the receiver: battery, pad firmware |
| `2` read | | read `len` bytes of the record at `offset` |
| `1` write | | write `len` bytes of the record at `offset` (to RAM) |
| `6` commit | `0x123` | store the record in flash |
| `7` reports | `0` / `1` | pause / resume the input reports around a write |
| `0x40` set theme | theme | 2 dynamic, 3 wheel, 4 custom, 5 off |
| `0x41` get theme | | the active light theme |

Firmware update, pairing and macro-flash commands are deliberately absent;
anything outside the table raises before it reaches the wire.

## The configuration record (1592 bytes)

`s` is the profile slot (0-2). Slot 3 means "the built-in profile", which
cannot be edited.

| Offset | What |
|---|---|
| `4s` | slot flag: `0x20200911` in use, `0x20190000` disabled |
| `16` | gamepad mode (3 = XInput) |
| `18` | active slot (0-2, or 3 for the built-in profile) |
| `20 + 32s` | profile name, UTF-16BE, 16 characters |
| `116 + 12s` | grip rumble, two floats (0-1) |
| `152 + 8s` | stick ranges: inner deadzone and outer range, per stick |
| `176 + 8s` | trigger travel: start and end, per trigger |
| `200 + 8s` | feature bits: invert axes, swap sticks / triggers / left stick and d-pad, trigger rumble (unknown bits are kept) |
| `224 + 92s` | button map: 22 × u32, in the order A B X Y LB RB LT RT L3 R3 Select Start Star Home Up Down Left Right PR PL L4 R4 |
| `1148 + 8s` | trigger rumble range, per trigger |
| `1172 + 12s` | gyro: output (off, right stick, left stick), activation (hold or toggle), its button, sensitivity 1-10, deadzone compensation 0-100 |
| `1208 + 12s` | light, dynamic theme: colour and background |
| `1244 + 16s` | light, wheel theme: colour, background, speed |
| `1292 + 100s` | light, custom theme: 24 colours |

Button outputs are single bits (`A` = `0x2000`, `B` = `0x1000`, `Home` =
`0x20000`, …), so a button can press several at once by OR-ing them: PR set to
`A+B` presses both. Stick directions and turbo have codes of their own.

Writes change only the bytes that differ: Deadband reads the record, edits one
slot, writes the changed span, reads it back and only then commits. A
mismatch means no commit.

## Behaviour worth knowing

- **New colours show only when a theme is applied.** The pad stores the colours
  it is sent but keeps showing the old ones until a light theme is set. Deadband
  applies the current theme again after saving the active profile's lights,
  after a profile switch and after a restore. On the pad the wheel took its new
  colours as soon as the theme was sent again.
- **PR, PL, L4 and R4 have no input of their own in XInput.** They only do
  something when mapped to another output in the active profile. In DInput,
  Steam Input sees them as paddles.
- **No keyboard output.** Unlike the GameSir pads, the button map has no
  keyboard keys, so there is no "signal key" for host-side shortcuts. Mapping a
  paddle to `Home+A` does open Steam's quick access menu, but Steam also takes
  the `A` (both arrive in the same report), so the app does not offer it.
- **Several pads.** Each receiver is listed separately, in USB port order
  ("Ultimate 2 #1", "#2"), and the picker shows the one chosen.
- **Backups.** The first time a pad shows up, its whole record is saved under
  `~/.local/share/deadband/ultimate2/`. The Device tab makes more backups and
  restores any of them.

## Verified on a real pad

Ultimate 2 Wireless, firmware 1.02, receiver 1.01, XInput:

- every section written through the app (profile create / activate / rename,
  button map with combinations, sticks, triggers, feature bits, rumble,
  trigger rumble, gyro, all three light themes) and read back equal;
- after a power cycle the profile was still active, with PR sending A and PL
  sending B+X at the same time (seen on the evdev node);
- the pad was then restored to its original record, byte for byte.

# PET Pull Filament Maker: STM8 Heater Controller

Firmware for an STM8S103F3P6 controller with a TM1637 display, a 12 V heater switched through an XY-MOS module, and a stepper motor driver. The firmware provides manual heater power and STEP pulse rate control; it does not measure temperature.

## Hardware and controls

- MCU: STM8S103F3P6, 16 MHz internal clock
- Display: TM1637 on PC6 (CLK) and PC7 (DIO)
- Buttons: PC3 (decrease), PC4 (increase), PC5 (switch heater/motor mode)
- Heater control: PD4 / TIM2_CH1, nominal 1 kHz PWM, 0–100% in 5% increments
- Stepper control: PD2 STEP, PD3 DIR (fixed low); selectable rate up to 10,000 STEP/s
- Startup state: heater 0%, motor stopped, heater mode selected

## Wiring and pinout

![Wiring and pinout diagram](docs/wiring-pinout.svg)

| STM8 pin | Connects to | Function |
|---|---|---|
| PC6 | TM1637 CLK | Display clock |
| PC7 | TM1637 DIO | Display data |
| PC3 | Momentary button to GND | Decrease selected setting |
| PC4 | Momentary button to GND | Increase selected setting |
| PC5 | Momentary button to GND | Switch heater/motor mode |
| PD2 | Driver STEP/PUL | Step pulses |
| PD3 | Driver DIR | Direction, held low by firmware |
| PD4 | XY-MOS TRIG/PWM | Active-high heater PWM, nominal 1 kHz |
| GND | Display and module signal grounds | Common logic reference |
| USB 5 V | TM1637 VCC | Display power |

Power the heater and motor driver from their appropriately rated external supply. For the XY-MOS module, follow its printed terminal labels: the described module has VIN+/VIN− for supply and OUT+/OUT− for the heater. Put a fuse in the 12 V positive feed. Verify the exact module's terminal arrangement and logic input requirements before wiring; do not infer terminals from their physical position. The MCU GPIO is 3.3 V. Disconnect USB and all external power before changing wiring.

The heater has no temperature feedback or independent over-temperature protection. Add a suitable independent thermostat or thermal fuse. Check the voltage and current limits of the exact driver and MOSFET modules before connecting them. Keep the heater on its separate fused 12 V supply; never apply 12 V to the MCU pins.

## Repository layout

```text
firmware/       MCU application and control headers
tests/          Controller test program run in uCsim
tools/          Build, verification, diagnostics, and ST-LINK utilities
docs/           Wiring and pinout diagram
README.md       Project overview and instructions
```

Build products, simulator output, device readbacks, and programming backups are generated locally and ignored by Git.

## Build

Requirements: Windows, PowerShell, SDCC with STM8 support installed at `C:\Program Files\SDCC\bin`, and (for simulation) SDCC's `ucsim_stm8.exe`.

```powershell
.\tools\build.ps1
```

This creates `heater.ihx`, `heater.bin`, and `control_test.ihx` in the project root. The build does not access or program the connected MCU.

## Verification

```powershell
python .\tools\verify.py
python .\tools\motor_verify.py
```

Both scripts use uCsim and do not access USB or write to hardware. The simulator path is currently configured for the standard SDCC Windows installation. Verification creates local reports and simulator command/log files.

Simulation does not replace measurements on physical hardware. In particular, the exact STEP timing and heater power stage should be checked with suitable instruments and load protection before normal use.

## Programming and diagnostics

`tools/flash_heater.py` contains a guarded ST-LINK/V2 WinUSB programming path. It is tied to a specific previously verified Flash image and option-byte state, so it will refuse a different target image. It saves a local readback backup before programming and verifies Flash afterward. This operation is hardware-facing and is not part of build or simulator verification.

`tools/check_heater.py` reads runtime diagnostics without resetting the application. `tools/preflash_verify.py` is a project-specific historical check and depends on a local backup directory that is not included in this repository.

Before any physical programming operation, disconnect the heater's 12 V supply and follow the wiring and power precautions documented by the boards' manufacturers. The heater must not be connected during initial firmware checks.

## License

No license has been specified yet. All rights remain with the author unless a license is added.

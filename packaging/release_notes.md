MSparser: analysis of time-resolved m/z spectra (intensity extraction and signal stability).

## Download
| System | File | How to install |
| --- | --- | --- |
| Windows 10/11 | `MSparser-Setup-windows-x64-<version>.exe` | run it; no administrator rights needed; start MSparser from the Start menu |
| Windows, without installing | `MSparser-windows-x64-<version>.zip` | extract, start `MSparser.exe` |
| macOS | `MSparser-macos-<arch>-<version>.dmg` (arm64 = Apple silicon, x64 = Intel), if present | open, drag MSparser to Applications |
| Linux | `MSparser-linux-x64-<version>.zip` | extract, start `MSparser/MSparser` |

The program opens in its own window; closing the window stops it. See the [README](https://github.com/QDher/MSparser#readme).

## Notes
- The installer and the application are not digitally signed. Windows: "More info" > "Run anyway". macOS: see the README, section macOS.
- Converting `.raw` files needs ThermoRawFileParser (Thermo) or msconvert (Waters), installed separately.

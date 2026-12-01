# KiCad Industrial Libraries  
Schematic symbol libraries for industrial panel design.  

This is a collection of libraries intended for designing Industrial Control Panels.  

It is neither comprehensive nor complete, as libraries and symbols are added as they necessary or useful.  

Efforts are made to maintain consistency among symbols so they appear cohesive on a schematic. The drawing rules are in [docs/symbol-guidelines.md](docs/symbol-guidelines.md): the house curl and pin grid, how to scale a published drawing onto that grid, and the side-by-side check against the source and against `Contactor_3P_AC` before a push.  

## Atomic vs Non-Atomic Libraries
Definition: Atomic Library - A library in which each symbol represents a unique component. For example, a symbol for a Turck PLC (TBEN-L4-PLC). This contrasts with generic symbols, such as a capacitor, resistor, or terminal block, can represent variety of real components.  

In this repository, both atomic and non-atomic libraries are included. For instance, _Cables_Connectors.lib_ is a non-atomic library, smaller in size and suitable for representing cables and connectors from any supplier. In contrast, _Cables_Connectors-AutomationDirect.lib_ and _Cables_Connectors-McMaster.lib_ are atomic libraries, larger in size and represent part numbers from those suppliers. Atomic libraries have their datasheet and Mfg fields pre-filled, whereas-atomic libraries do not.

## Libraries

Each file in `symbol/` is one KiCad symbol library. The name of the file is the library name. `Motor-StepperOnline` holds StepperOnline motors, starting with the integrated servo `Integrated Servo Motor - iSV`. `Power-IEC` holds the generic power-distribution symbols: circuit breakers, IEC fuses (`Fuse_1P`, `Fuse_2P`, `Fuse_3P`), IEC transformers, autotransformers, current transformers, and the control transformer, plus the line filter, power cable, power entry, plugs, supply, and switches. `Power-Murrelektronik` holds Murrelektronik parts, starting with the MST 630 VA control transformer `MST0630-208-550-2x115_86149` (AutomationDirect 86149). `*-IEC` libraries hold generics only; a part with a manufacturer goes in a `<Category>-<Manufacturer>` library. A project table can point at these files with `${KIPRJMOD}` paths.

`Passive-IEC` holds a generic IEC potentiometer (`Potentiometer`). `Passive-AutomationDirect` holds AutomationDirect panel potentiometers, starting with `ECX2300-10K`, which extends `Potentiometer`. Fuse holders and blocks live in the manufacturer library for the brand on the part: `Power-AutomationDirect` for the Edison EHCC holders (with the WEG manual motor protectors), `Power-Littelfuse` for LFPSC, and `Power-Eaton` for the Eaton Bussmann CHCC holders and the Bussmann Class T block. `sym-lib-table` lists every library in `symbol/`, alphabetically, with `${KICAD_INDUSTRIAL_LIBS}` paths. Set `KICAD_INDUSTRIAL_LIBS` to the repository root and add that table in KiCad (Preferences, Manage Symbol Libraries, and the project `sym-lib-table`).

## Fuse fields

The symbol drawn is the fuse: the rectangle and center line, reference prefix `F`. A multi-pole holder is one symbol with one unit per pole (`Pole 1`, `Pole 2`, `Pole 3`). KiCad counts a multi-unit symbol once, so the native `MFG` and `MPN` are the holder, one per symbol. `Footprint` is the holder footprint. It stays empty until a footprint for that holder exists. The cartridges are a later BOM-script line, from these fields:

| Field | Meaning |
| --- | --- |
| `Class` | Cartridge class, such as `CC` or `T` |
| `Rating_A` | Cartridge current in amperes |
| `Voltage_V` | Cartridge voltage |
| `Speed` | `TD` time-delay, `FA` fast-acting, or the datasheet wording when it is more specific |
| `Fuse_Mfr` | Cartridge manufacturer |
| `Fuse_MPN` | Cartridge order number |
| `Fuse_Datasheet` | Cartridge PDF |
| `Fuse_Qty` | Cartridges per unit. Default `1`. Total cartridges are `Fuse_Qty` times the number of units |
| `Holder_Mfr` | Holder or block manufacturer |
| `Holder_MPN` | Holder or block order number |
| `Holder_Poles` | Poles on that holder, equal to the unit count |

Class CC holder symbols leave the cartridge fields empty. Example cartridges for those fields are Littelfuse `KLDR005.TXP` and `KLDR002.TXP`, and Eaton `LP-CC-8`.

`T60030-3SR` is the 3-pole Class T block used with the GS23-41P0 VFD line fuses. Its holder fields and native `MPN` are `T60030-3SR`. The cartridge fields are filled with the Edison `TJS15-1` example: Class `T`, 15 A, 600 V, extremely fast-acting.

## Symbol lint

`tools/kicad_sym_lint.py` checks symbol libraries for field placement, pin grid, pin length, pin type, visible pin numbers, winding-curl radius, keywords, descriptions, a named parent that exists in the same library, manufacturer parts in a `*-IEC` library, datasheet links that are not a document, windings spaced wider than one grid step (two grid steps on a symbol with only two winding sections), and terminal-strip pins that leave their declared row (`ki_terminal_rows`). A winding curl is a chained run of semicircles. The default radius is 0.635 mm, and 0.508 mm is approved for the tight cable-pigtail curl. Severity is set in `tools/kicad-sym-lint.yaml`. The picture check in the guidelines is separate. The linter cannot tell whether a drawing matches its source.

Violations that already existed are listed in `tools/kicad-sym-lint-baseline.txt` and do not fail the check. Delete a line when that symbol is fixed. Symbols that still need a redraw are listed in `tools/kicad-sym-lint-ignore.txt`, one symbol and one rule per line, each citing the issue that tracks the fix. Delete that line when the symbol is fixed. The IEC transformer symbols in `symbol/Power-IEC.kicad_sym` and the whole of `symbol/Power-Murrelektronik.kicad_sym` are not grandfathered and cannot be ignored. Install the same check as a commit hook with `pre-commit install`. CI runs `pre-commit run --all-files`.  

# KiCad Industrial Libraries  
Schematic symbol libraries for industrial panel design.  

This is a collection of libraries intended for designing Industrial Control Panels.  

It is neither comprehensive nor complete, as libraries and symbols are added as they necessary or useful.  

Efforts are made to maintain consistency among symbols so they appear cohesive on a schematic. The drawing rules are in [docs/symbol-guidelines.md](docs/symbol-guidelines.md): the house curl and pin grid, how to scale a published drawing onto that grid, and the side-by-side check against the source and against `Contactor_3P_AC` before a push.  

## Atomic vs Non-Atomic Libraries
Definition: Atomic Library - A library in which each symbol represents a unique component. For example, a symbol for a Turck PLC (TBEN-L4-PLC). This contrasts with generic symbols, such as a capacitor, resistor, or terminal block, can represent variety of real components.  

In this repository, both atomic and non-atomic libraries are included. For instance, _Cables_Connectors.lib_ is a non-atomic library, smaller in size and suitable for representing cables and connectors from any supplier. In contrast, _Cables_Connectors-AutomationDirect.lib_ and _Cables_Connectors-McMaster.lib_ are atomic libraries, larger in size and represent part numbers from those suppliers. Atomic libraries have their datasheet and Mfg fields pre-filled, whereas-atomic libraries do not.

## Libraries

Each file in `symbol/` is one KiCad symbol library. The name of the file is the library name. `Motor-StepperOnline` holds StepperOnline motors, starting with the integrated servo `Integrated Servo Motor - iSV`. `Power-IEC` holds the generic power-distribution symbols: circuit breakers, IEC fuses (`Fuse_1P`, `Fuse_2P`, `Fuse_3P`), IEC transformers, autotransformers, current transformers, and the control transformer, plus the line filter, power cable, power entry, plugs, supply, and switches. `Power-Murrelektronik` holds Murrelektronik parts, starting with the MST 630 VA control transformer `MST0630-208-550-2x115_86149` (AutomationDirect 86149). `Power-Symbols` holds global power ports for panel nets (`L1`, `+24V`, `PE`, `L1_Safe`, …) and `PWR_FLAG`. A `_Safe` suffix marks the same net name after a safety contactor or STO output. `*-IEC` libraries hold generics only; a part with a manufacturer goes in a `<Category>-<Manufacturer>` library.

`Passive-IEC` holds a generic IEC potentiometer (`Potentiometer`). `Passive-AutomationDirect` holds AutomationDirect panel potentiometers, starting with `ECX2300-10K`, which extends `Potentiometer`. Fuse holders and blocks live in the manufacturer library for the brand on the part: `Power-AutomationDirect` for the Edison EHCC holders (with the WEG manual motor protectors), `Power-Littelfuse` for LFPSC, and `Power-Eaton` for the Eaton Bussmann CHCC holders and the Bussmann Class T block.

### Adding the libraries to a project

Add KIL to the **project** symbol library table, never the Global table.

- In a project that vendors this repo as a submodule, each row is `${KIPRJMOD}/<relative>/symbol/<Name>.kicad_sym`. `tools/sync_project_lib_table.py` writes those rows. A Global table entry with a machine-local path or a stale `${KICAD_INDUSTRIAL_LIBS}` is how a sheet silently loads an old copy of a library.
- The `sym-lib-table` in this repository lists every file in `symbol/`, alphabetically, with `${KICAD_INDUSTRIAL_LIBS}` URIs. That table is for working on KIL itself: set `KICAD_INDUSTRIAL_LIBS` to this repository root and load it as the **project** table of a scratch KiCad project, or browse the files from Preferences → Manage Symbol Libraries → Project Specific Libraries. Do not paste those URIs into KiCad's Global library table.

### Power symbols and ERC

`Power-Symbols` is the library for named power nets on a panel sheet. Each port is a KiCad `(power global)` symbol (KLC S7.1): one visible `power_in` pin, hidden reference `#PWR`, Value equal to the net name. Ports are **text only** (no bar, sine, or earth mark). A ground-style graphic on `0V` reads as earth to electricians; Ben's call is the net name alone. Prefer these over global labels so the net has no label direction or page-ref chrome.

A `power_in` pin is not a source. ERC still wants a driver:

- A device that actually produces the rail (a 24 V PSU output, `Source_1P`, a transformer secondary) uses `power_out` on that pin.
- A net that enters the panel from outside (incoming `L1` / `L2` / `L3`, `AC/L`, `AC/N`, and the `_Safe` rails fed from a safety output) gets **exactly one** `PWR_FLAG` at that feed's entry point. `PWR_FLAG` is a flag with a `power_out` pin; it is not a global net and it is excluded from BOM and board.
- Do not scatter `PWR_FLAG` around the sheet to silence ERC. Extra flags hide a missing driver; they do not make the net safer.

## Using KIL as a submodule

A project can keep this repo as a submodule and list each file in its own `sym-lib-table`. That table is not updated when a library is added, renamed, or deleted. `tools/sync_project_lib_table.py` rewrites it. Run the script by hand after updating the submodule. It is not a git hook.

With no arguments the script asks git for the superproject that contains this checkout (`git rev-parse --show-superproject-working-tree`, from the script's own directory) and updates every `sym-lib-table` under that root except tables inside the submodule. The working directory does not matter. From the consumer repo:

```
python schematic/lib/KiCadIndustrialLibs/tools/sync_project_lib_table.py
```

Pass one or more KiCad project directories, or the `sym-lib-table` files themselves, to update only those. A directory that already contains `sym-lib-table` is one project. A directory that does not is searched underneath.

```
python schematic/lib/KiCadIndustrialLibs/tools/sync_project_lib_table.py schematic/loader
```

```
python schematic/lib/KiCadIndustrialLibs/tools/sync_project_lib_table.py schematic/loader/sym-lib-table
```

Each KIL row is written as `${KIPRJMOD}/<relative>/symbol/<Name>.kicad_sym` with forward slashes, never an absolute path. A row is a KIL row when its URI points into this checkout's `symbol/` directory or its name is a library there. Missing libraries are added. A KIL row whose file is gone is removed. A wrong path is rewritten. Project-local libraries and other submodules stay as they are, including options and description. A KIL row keeps a filled-in options and description. A blank description becomes `KiCadIndustrialLibs`, which is what washline's `tools/fix_lib_tables.py` writes. Rows are sorted by library name with that script's case-insensitive key, so the two tools do not rearrange each other. A rewrite uses LF line endings. `--check` compares lines, so a Windows checkout of those same lines with CRLF is not out of date. The `(version N)` header is left as it is.

The command prints what it added, removed, and path-fixed. `--dry-run` prints that summary and does not write. `--check` prints a diff and exits nonzero when a table is out of date, for a pre-commit hook or CI in the consumer repo. `--backup` writes `sym-lib-table.bak` before replacing a table. Git already tracks the table, so a backup is off unless you ask.

Schematic sheets are not edited. The script reads each `*.kicad_sch` next to the table and warns when a `lib_id` names a library the updated table does not list, and that library was in the old table or in the rename map from PR #16. The warning includes the replacement: `Power-Line`, `Fuse-IEC`, and `Transformer-IEC` move to `Power-IEC`, the other `Fuse-*` and `Transformer-*` libraries move to `Power-<brand>`, `Fuse` becomes `Fuse_1P`, and `Transformer_1P_1S` becomes `Transformer 1P`.

Add the submodule over SSH:

```
git submodule add git@github.com:bveenema/KiCadIndustrialLibs.git schematic/lib/KiCadIndustrialLibs
```

Check without writing:

```
python schematic/lib/KiCadIndustrialLibs/tools/sync_project_lib_table.py --check
```

Preview one project:

```
python schematic/lib/KiCadIndustrialLibs/tools/sync_project_lib_table.py --dry-run schematic/loader
```

PowerShell accepts these forward-slash paths. A project path or a URI typed with backslashes is accepted and written with forward slashes.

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

# Mizan: from amplifier specs to transistor sizes in seconds

**An analog design tool I built around the gm/ID method.** Type in the specs of an amplifier. Mizan sizes 30,000
versions of it in a few seconds, shows which ones meet every spec and what each choice costs, then checks the one you
pick in ngspice, next to its own prediction. It runs on your own computer with the SKY130 130 nm process.

*Mizan* is Arabic for "balance", which is what analog design is about.

![Design space of a two-stage Miller OTA: every point is a sized amplifier](docs/design_space_miller.png)

*Every point is one sized two-stage Miller OTA. Blue points meet all eight specs; the orange line is the best bandwidth
for each power level.*

## Highlights

| | |
|---|---|
| **Speed** | About 7,000 complete designs per second, each with its own solved operating point |
| **Accuracy** | Typical error against ngspice over 192 random designs: 0.03 dB in gain, 0.1% in bandwidth, 0.02 degrees in phase margin |
| **Circuits** | Five-transistor OTA and two-stage Miller OTA, each with an NMOS or a PMOS input pair |
| **Checked** | One click runs ngspice at any of five process corners and compares 17 quantities |
| **Tested** | Automatic tests for Kirchhoff's current law, textbook gain, finger scaling and agreement with ngspice |

**What it shows:** analog design (OTA sizing, compensation, corners, noise), device modelling, numerical methods (a
small SPICE-like solver written from scratch), and a full application around them in Python and JavaScript.

A short report with pictures is in [GmId_App_Report.pdf](GmId_App_Report.pdf).

## A design from start to finish

**1. Look at the transistors.** Charts come from ngspice data, not from the square law. The calculator sizes one device;
the orange dot is the answer.

![Transistor charts and sizing calculator](docs/transistors.png)

**2. Set the specs.** Each bar shows how many designs meet that spec alone, so the hard one is easy to see. Here it is the
CMRR.

![Specs of the Miller OTA](docs/specs_miller.png)

**3. Pick a design.** Mizan draws the schematic with every size, current and saturation margin.

![Schematic of the picked Miller OTA](docs/schematic_miller.png)

**4. Check it in ngspice.** Prediction, simulation and textbook formula side by side. Large errors are shown in red, not
hidden: the CMRR row here is explained under [Where the prediction is poor](#where-the-prediction-is-poor).

![Prediction against ngspice for the Miller OTA](docs/verify_miller.png)

The same pages for the 5T OTA: [design space](docs/design_space_5t.png), [schematic](docs/schematic_5t.png),
[check](docs/verify_5t.png).

## Results: two amplifiers from specs

`python3 demo/run_demo.py` runs both examples without the browser. All sizes and numbers are in
[demo/RESULTS.md](demo/RESULTS.md) and the netlists in [demo/netlists](demo/netlists). Both drive 5 pF from 1.8 V.

| | 5T OTA, target | ngspice | Miller OTA, target | ngspice |
|---|---|---|---|---|
| DC gain | at least 32 dB | **32.3 dB** | at least 70 dB | **75.1 dB** |
| GBW | at least 5 MHz | **5.16 MHz** | at least 10 MHz | **16.95 MHz** |
| Phase margin | at least 70 degrees | **88.3** | at least 60 degrees | **73.4** |
| CMRR | at least 70 dB | **72.1 dB** | at least 70 dB | **87.4 dB** |
| Supply current, without the reference | at most 20 uA | **19.4 uA** | no target | 241 uA |
| Slew rate | no target | 3.2 V/us | at least 8 V/us | **11.3 V/us** |
| Output swing | no target | 0.75 V | at least 1.4 V | **1.54 V** |
| Input range | 0.2 to 1.1 V | **0.18 to 1.26 V** | no target | 0.84 to 1.49 V |

The second stage buys 43 dB of gain and twice the swing, and costs twelve times the current.

**Process corners.** The search uses the typical corner only; the other four are simulated afterwards.

- **The Miller OTA** keeps its gain, GBW, phase margin and CMRR targets at all five corners.
- **The 5T OTA** does not. At fs (slow NMOS, fast PMOS) gain falls to 29.0 dB and CMRR to 37.5 dB, because the input
  pair loses its voltage headroom: with the input at 0.7 V instead of 0.5 V, the same design gives 32.9 dB and 61 dB.
  It also misses CMRR at ss, and gain and CMRR at ff.
- That is not one unlucky design. I simulated 24 designs that pass at the typical corner, and none kept gain, GBW and
  CMRR at fs or ff.

## How it works

```mermaid
flowchart LR
    A[ngspice sweeps<br>4 transistor types] --> B[Tables<br>gm, gds, C, noise]
    B --> C[Size each design<br>gm/ID, L, current]
    C --> D[Solve the<br>operating point]
    D --> E[Small-signal<br>and noise]
    E --> F[Filter by specs<br>Pareto front]
    F -->|refine| C
    F --> G[Check in ngspice]
```

**Tables.** ngspice sweeps standard and low-threshold NMOS and PMOS over VGS, VDS, VSB, length and finger width.

**Sizing.** A design is a set of choices: currents, gm/ID and L for each group of transistors, and the compensation
capacitor. The tables turn these into widths, rounded to whole fingers.

**Solving.** Rounding moves the bias slightly, so Mizan solves the real operating point again. This is what SPICE does,
but with tables in place of model equations. Around that point it solves the small-signal circuit for gain, bandwidth,
phase margin, CMRR, PSRR and noise.

**Search.** The first sweep spreads designs evenly over the ranges. *Refine* makes new designs near the best ones.

**Check.** The picked design becomes a SPICE netlist with its own testbenches.

### The gm/ID method in short

A transistor's gm/ID says how efficiently it turns current into transconductance. A high value (above
about 20 per volt) is weak inversion: efficient, but wide and slow. A low value (below about 8) is strong
inversion: fast and small, but it needs more current and more voltage.

The useful fact is that gm/ID, gm/gds, fT and ID/W hardly depend on the width. They depend on the length
and the bias. So the steps are:

1. The spec gives gm. For a 5T OTA, gm = 2 pi x GBW x CL.
2. Choose gm/ID. That gives the current: ID = gm / (gm/ID).
3. Choose L for the gain you need.
4. Read ID/W from the chart. That gives the width: W = ID / (ID/W).

No square-law formula is used, because it is wrong for short channels and for weak inversion.

### A detail that matters: finger width

The SKY130 models are split into bins by finger width and length. Two transistors with the same total
width but different finger widths do not carry the same current. The common shortcut "ID/W does not depend
on W" is therefore wrong for one wide finger. Current per width, relative to a 2 um finger at the same VGS:

```
    W (um)          1       2       5      10      20      50
    nfet       -10.4%   +0.0%  +14.5%  +35.9%  +53.7%  +62.9%
    pfet       +36.9%   +0.0%  -19.1%  -26.5%  -28.8%  -30.2%
    nfet_lvt    -8.6%   +0.0%  +18.0%  +30.3%  +31.1%  +31.6%
    pfet_lvt   +10.3%   +0.0%  -17.0%  -20.3%  -20.6%  -20.8%
```

So Mizan characterises fingers of 1, 2 and 5 um, and builds every transistor from whole fingers of one of
these widths. The check: for 1 to 50 fingers, ID, gm, gds and gate capacitance equal the one-finger value
times the number of fingers, with an error below 0.0001%. Run it with `python3 -m mizan.widthcheck`.

Lengths come only from the characterised list, so the app never interpolates between length bins.

## How accurate is it?

I simulated 192 random designs in ngspice, 48 for each circuit and input type. They were not hand-picked; the only
condition was that every transistor is at least 30 mV into saturation.

| Median error (worst error) | 5T OTA, 96 designs | Miller OTA, 96 designs |
|---|---|---|
| DC gain | 0.018 dB (0.10) | 0.040 dB (0.46) |
| Unity-gain frequency | 0.09% (0.64) | 0.10% (0.60) |
| Phase margin | 0.007 degrees (0.23) | 0.027 degrees (0.27) |
| CMRR at DC | 0.19 dB (2.9) | 0.23 dB (6.9) |
| Slew rate | 3.1% (87) | 17% (175) |

<details>
<summary>All quantities, with the textbook formulas for comparison</summary>

"Typical" is the median error, "90%" means nine designs in ten are better. Repeat it with
`python3 -m mizan.benchmark 48`.

| Quantity | Error in | Typical | 90% | Worst | Hand formula, typical | Not measured |
|---|---|---|---|---|---|---|
| DC gain | dB | 0.027 | 0.093 | 0.46 | 0.0624 | 0 |
| Unity-gain frequency | % | 0.097 | 0.43 | 0.64 | 9.5 | 0 |
| Bandwidth (-3 dB) | % | 0.25 | 0.98 | 4.3 | - | 0 |
| Phase margin | deg | 0.015 | 0.095 | 0.27 | 2.14 | 0 |
| CMRR at DC | dB | 0.22 | 0.62 | 6.9 | 25.8 | 0 |
| PSRR at DC | dB | 0.098 | 0.46 | 32 | - | 0 |
| Supply current (no reference) | % | 0.006 | 0.037 | 0.1 | - | 0 |
| Input noise at 1 kHz | % | 0.23 | 0.43 | 0.62 | - | 0 |
| Input noise at 100 kHz | % | 0.21 | 0.43 | 0.61 | - | 0 |
| Buffer output noise, total | % | 0.54 | 3.5 | 71 | - | 0 |
| Systematic offset | mV | 0.02 | 0.13 | 0.57 | - | 0 |
| Slew rate | % | 9.8 | 37 | 1.7e+02 | 17.8 | 20 |
| Input range, low | V | 0.026 | 0.065 | 0.092 | - | 0 |
| Input range, high | V | 0.04 | 0.073 | 0.099 | - | 0 |
| Output range, low | V | 0.0037 | 0.02 | 0.033 | - | 0 |
| Output range, high | V | 0.0025 | 0.015 | 0.024 | - | 0 |

</details>

### Where the prediction is poor

- **Slew rate.** It is a one-line formula, not a solved circuit. It is usable as a first guess for the 5T OTA and weak for
  the Miller OTA. It fails when the input gates are as large as the load, because the input step then couples straight
  to the output. For 20 of the 192 designs no slew rate could be measured.
- **CMRR above about 80 dB.** Such values come from two nearly equal effects cancelling, so a tiny error in either one
  shows. In a separate check of 80 designs, the error stayed below 1.2 dB for CMRR under 80 dB, but reached 13 dB between
  80 and 100 dB and 26 dB above that. Read a very high CMRR as "high", not as a number. Mismatch would limit it on a
  real chip anyway.
- **PSRR and total buffer noise.** Good typically, but the worst designs were 32 dB and 71% off.
- **Input range.** Off by up to 0.1 V. It comes from VGS and VDSAT, not from a sweep.

**What these numbers do not prove.** The tables and the check use the same SKY130 models. Good agreement means that
Mizan solves the circuit correctly. It does not mean that a real chip will match.

## Limits

- Typical corner and 27 C in the search. Other corners are simulated only for the design you pick.
- No random mismatch, so real offset and CMRR will be worse than shown.
- No layout parasitics, except estimated source and drain areas. Area is an estimate of active area only.
- Ideal reference current, compensation capacitor and resistor.

**Next:** search at all corners, add mismatch, add more circuits.

## Run it

You need Python 3.11, ngspice and the SKY130 PDK (`sky130A`).

```bash
python3 -m pip install -r requirements.txt
```

```bash
cp config.example.ini config.ini
```

Write the PDK folder and the ngspice program in `config.ini`, then start the app:

```bash
./run.sh
```

The first start builds the transistor tables, which takes about five minutes. After that the app opens at
<http://127.0.0.1:8130>. It only accepts connections from your own computer.

| Setting in `config.ini` | Environment variable (wins over the file) | Meaning |
|---|---|---|
| `pdk_root` | `PDK_ROOT` | Folder that contains `sky130A` |
| `ngspice` | `NGSPICE` | The ngspice program; empty means the one on PATH |
| `jobs` | `MIZAN_JOBS` | Most ngspice jobs at the same time; default 2 |

On a Mac, `./run.sh --window` opens it in its own window (needs the Xcode command line tools).

## Add a circuit

Write one class like [mizan/topologies/ota5t.py](mizan/topologies/ota5t.py) and add it to `CLASSES` in
`mizan/topologies/__init__.py`. The class holds:

- `mos`, `groups`, `internal`: the transistors, which ones share a size, and the internal nodes
- `knobs`: the design choices and their ranges
- `size()`: how the choices become widths, written once for the NMOS-input version
- `limits()`: input range, output range and slew rate
- `hand()`: textbook formulas, for comparison only
- `draw`: positions for the schematic

The solver, search, screens, netlist and checks need no change. The PMOS-input version is made by
swapping the supplies and the transistor types.

## Code map

| File | Job |
|---|---|
| `mizan/config.py` | Paths and job limit |
| `mizan/ngspice.py` | The only file that starts ngspice; job limit, cached results |
| `mizan/pdk.py` | Device list, model files, finger geometry |
| `mizan/characterize.py` | Builds the tables |
| `mizan/db.py` | Reads the tables; sizing calculator |
| `mizan/kernel.py` | The fast solver |
| `mizan/topologies/` | Circuits |
| `mizan/explore.py` | Sweep, filter, Pareto front, refine |
| `mizan/verify.py`, `export.py` | Netlist, testbenches, comparison, saved files |
| `mac/MizanWindow.swift` | The optional Mac window |
| `mizan/server.py`, `static/` | Web server and screens; no circuit calculations |

ngspice loads the complete SKY130 library in more than a minute. `pdk.header()` includes only the needed
model files and loads in a fraction of a second. A test confirms that both give the same currents.

## Tests

```bash
python3 -m pytest -m "not spice"
```

The line above needs the tables but no simulation. Plain `python3 -m pytest` also runs ngspice. The first full
run includes an 85-second load of the complete SKY130 library; later runs use cached results.

## Credits

The 5T OTA specs follow a 180 nm example from Dr. Hesham Omran's Analog IC Design course. Software and process data
that Mizan uses, with their licences, are in [THIRD_PARTY.md](THIRD_PARTY.md). No licence has been chosen for this code
yet, so please ask before reusing it.

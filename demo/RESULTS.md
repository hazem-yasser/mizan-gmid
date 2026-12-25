# Demo results

Written by `demo/run_demo.py`. All simulated numbers are from ngspice.

## Choosing the transistor types

The example behind these specs used a 180 nm process with |VTH| near 0.45 V. The standard SKY130 PMOS has |VTH| near 1 V, so the type has to be chosen again. Each row is a separate search: 8,000 random designs and two refinement rounds of 4,000. "Best" is over all valid designs of that search, not in one design.

| Input pair (PMOS) | Load (NMOS) | Best input range, high (V) | Best input range, low (V) | Best CMRR (dB) | Designs that meet every spec |
|---|---|---|---|---|---|
| standard | standard | 1.14 (need 1.1) | -0.37 (need 0.2) | 80 (need 70) | 0 |
| standard | low-VTH | 1.14 (need 1.1) | -0.50 (need 0.2) | 174 (need 70) | 0 |
| low-VTH | standard | 1.56 (need 1.1) | 0.16 (need 0.2) | 56 (need 70) | 0 |
| low-VTH | low-VTH | 1.58 (need 1.1) | 0.06 (need 0.2) | 136 (need 70) | 107 |

## 5T OTA, PMOS input

Specs: 5 pF load, 20 uA, 32 dB, 5 MHz, 70 degrees, 70 dB CMRR, input range 0.2 to 1.1 V. First sweep: 3 designs met every spec. After two refinement rounds: 170 of 30000 designs. Search time 3 s.

Conditions: VDD = 1.8 V, input common mode = 0.5 V, output = 0.55 V, CL = 5 pF, reference current = 10 uA, typical corner, 27 C.

### Sizes

| Device | Role | Type | Fingers x width (um) | L (um) | ID (uA) | gm/ID | gm/gds | VDS - VDSAT (mV) |
|---|---|---|---|---|---|---|---|---|
| M1 | Input pair | pfet_lvt | 57 x 5 | 1.5 | 9.72 | 17.3 | 67 | 307 |
| M2 | Input pair | pfet_lvt | 57 x 5 | 1.5 | 9.70 | 17.3 | 68 | 316 |
| M3 | Mirror load | nfet_lvt | 5 x 2 | 1.5 | 9.72 | 15.0 | 92 | 455 |
| M4 | Mirror load | nfet_lvt | 5 x 2 | 1.5 | 9.70 | 15.0 | 92 | 446 |
| M5 | Tail source | pfet | 37 x 2 | 2 | 19.42 | 12.9 | 901 | 748 |
| MB | Tail source | pfet | 19 x 2 | 2 | 10.00 | 12.9 | 1118 | 975 |

### Specs

| Spec | Target | Predicted | Simulated | Met in simulation |
|---|---|---|---|---|
| DC gain | >= 32 dB | 32.31 | 32.33 | yes |
| GBW (unity-gain frequency) | >= 5 MHz | 5.158 | 5.161 | yes |
| Phase margin | >= 70 deg | 88.25 | 88.26 | yes |
| Supply current | <= 20 uA | 19.42 | 19.42 | yes |
| CMRR at DC | >= 70 dB | 72.09 | 72.06 | yes |
| Input range, low | <= 0.2 V | 0.1933 | 0.1805 | yes |
| Input range, high | >= 1.1 V | 1.248 | 1.262 | yes |
| Smallest VDS - VDSAT | >= 30 mV | 306.7 | 306.9 | yes |

### Predicted against simulated

| Quantity | Unit | Predicted | ngspice | Error | Hand formula | Hand error |
|---|---|---|---|---|---|---|
| DC gain | dB | 32.31 | 32.33 | -0.03 dB | 32.37 | +0.0 dB |
| Unity-gain frequency | MHz | 5.158 | 5.161 | -0.06 % | 5.34 | +3.5 % |
| Bandwidth (-3 dB) | kHz | 125.2 | 124.8 | +0.27 % | - | - |
| Phase margin | deg | 88.25 | 88.26 | -0.01 deg | 88.96 | +0.7 deg |
| CMRR at DC | dB | 72.09 | 72.06 | +0.03 dB | 92.79 | +20.7 dB |
| PSRR at DC | dB | 93 | 93.04 | -0.05 dB | - | - |
| Supply current (no reference) | uA | 19.42 | 19.42 | -0.00 % | - | - |
| Power (no reference) | uW | 34.95 | 34.95 | -0.00 % | - | - |
| Input noise at 1 kHz | nV/rtHz | 104 | 104.1 | -0.07 % | - | - |
| Input noise at 100 kHz | nV/rtHz | 21.46 | 21.48 | -0.07 % | - | - |
| Buffer output noise, total | uVrms | 59.67 | 58.52 | +1.96 % | - | - |
| Systematic offset | mV | 0.2303 | 0.2302 | +0.00 mV | - | - |
| Slew rate | V/us | 3.163 | 3.197 | -1.08 % | 3.883 | +21.5 % |
| Input range, low | V | 0.1933 | 0.1805 | +0.01 V | - | - |
| Input range, high | V | 1.248 | 1.262 | -0.01 V | - | - |
| Output range, low | V | 0.1044 | 0.1074 | -0.00 V | - | - |
| Output range, high | V | 0.8661 | 0.8583 | +0.01 V | - | - |


### Process corners (ngspice only)

The search used the typical corner only, so nothing guarantees the specs at the other corners.

| Corner | Gain (dB) | GBW (MHz) | Phase margin (deg) | Supply current (uA) | CMRR (dB) | Specs missed |
|---|---|---|---|---|---|---|
| tt | 32.3 | 5.16 | 88.3 | 19.4 | 72.1 | none of these five |
| ss | 33.0 | 5.22 | 88.2 | 19.4 | 68.1 | CMRR at DC |
| ff | 30.8 | 5.15 | 88.2 | 19.5 | 59.1 | DC gain, CMRR at DC |
| sf | 32.8 | 5.25 | 88.3 | 19.4 | 78.3 | none of these five |
| fs | 29.0 | 4.94 | 88.7 | 19.5 | 37.5 | DC gain, GBW (unity-gain frequency), CMRR at DC |

## Two-stage Miller OTA, NMOS input

Own example specs, for more gain and swing than one stage can give. First sweep: 34 designs met every spec. After two refinement rounds: 1065 of 30000 designs. Search time 4 s.

Conditions: VDD = 1.8 V, input common mode = 1.1 V, output = 0.9 V, CL = 5 pF, reference current = 10 uA, typical corner, 27 C.

### Sizes

| Device | Role | Type | Fingers x width (um) | L (um) | ID (uA) | gm/ID | gm/gds | VDS - VDSAT (mV) |
|---|---|---|---|---|---|---|---|---|
| M1 | Input pair | nfet | 9 x 2 | 0.5 | 19.42 | 18.9 | 104 | 339 |
| M2 | Input pair | nfet | 9 x 2 | 0.5 | 19.44 | 18.9 | 102 | 328 |
| M3 | Mirror load | pfet | 13 x 2 | 0.5 | 19.42 | 14.0 | 133 | 907 |
| M4 | Mirror load | pfet | 13 x 2 | 0.5 | 19.44 | 14.0 | 134 | 918 |
| M5 | Current sources | nfet | 12 x 2 | 2 | 38.87 | 11.6 | 103 | 211 |
| M6 | Second-stage driver | pfet | 63 x 5 | 0.5 | 202.16 | 14.5 | 134 | 794 |
| M7 | Current sources | nfet | 60 x 2 | 2 | 202.16 | 11.5 | 196 | 749 |
| MB | Current sources | nfet | 3 x 2 | 2 | 10.00 | 11.5 | 180 | 574 |
| rz | resistor | ideal | 345 ohm | | | | | |
| cc | capacitor | ideal | 3.21 pF | | | | | |

### Specs

| Spec | Target | Predicted | Simulated | Met in simulation |
|---|---|---|---|---|
| DC gain | >= 70 dB | 75.03 | 75.07 | yes |
| GBW (unity-gain frequency) | >= 10 MHz | 16.88 | 16.95 | yes |
| Phase margin | >= 60 deg | 73.42 | 73.37 | yes |
| Slew rate | >= 8 V/us | 12.09 | 11.26 | yes |
| CMRR at DC | >= 70 dB | 92.68 | 87.37 | yes |
| Output swing | >= 1.4 V | 1.543 | 1.536 | yes |
| Input noise at 100 kHz | <= 150 nV/rtHz | 60.63 | 60.62 | yes |
| Smallest VDS - VDSAT | >= 50 mV | 210.7 | 210.9 | yes |

### Predicted against simulated

| Quantity | Unit | Predicted | ngspice | Error | Hand formula | Hand error |
|---|---|---|---|---|---|---|
| DC gain | dB | 75.03 | 75.07 | -0.04 dB | 75.06 | -0.0 dB |
| Unity-gain frequency | MHz | 16.88 | 16.95 | -0.41 % | 18.14 | +7.0 % |
| Bandwidth (-3 dB) | kHz | 3.103 | 3.103 | +0.01 % | - | - |
| Phase margin | deg | 73.42 | 73.37 | +0.06 deg | 78.99 | +5.6 deg |
| CMRR at DC | dB | 92.68 | 87.37 | +5.32 dB | 78.16 | -9.2 dB |
| PSRR at DC | dB | 71.52 | 70.86 | +0.66 dB | - | - |
| Supply current (no reference) | uA | 241 | 241 | +0.00 % | - | - |
| Power (no reference) | uW | 433.8 | 433.8 | +0.00 % | - | - |
| Input noise at 1 kHz | nV/rtHz | 413.3 | 413.2 | +0.02 % | - | - |
| Input noise at 100 kHz | nV/rtHz | 60.63 | 60.62 | +0.02 % | - | - |
| Buffer output noise, total | uVrms | 128.1 | 128.1 | +0.02 % | - | - |
| Systematic offset | mV | -0.1504 | -0.1555 | +0.01 mV | - | - |
| Slew rate | V/us | 12.09 | 11.26 | +7.41 % | 12.09 | +7.4 % |
| Input range, low | V | 0.8892 | 0.841 | +0.05 V | - | - |
| Input range, high | V | 1.428 | 1.491 | -0.06 V | - | - |
| Output range, low | V | 0.1505 | 0.1505 | +0.00 V | - | - |
| Output range, high | V | 1.694 | 1.686 | +0.01 V | - | - |


### Process corners (ngspice only)

The search used the typical corner only, so nothing guarantees the specs at the other corners.

| Corner | Gain (dB) | GBW (MHz) | Phase margin (deg) | Supply current (uA) | CMRR (dB) | Specs missed |
|---|---|---|---|---|---|---|
| tt | 75.1 | 16.95 | 73.4 | 241.0 | 87.4 | none of these five |
| ss | 75.8 | 16.41 | 73.0 | 240.4 | 86.6 | none of these five |
| ff | 74.1 | 17.51 | 73.5 | 241.6 | 86.9 | none of these five |
| sf | 74.6 | 17.39 | 72.4 | 241.8 | 74.7 | none of these five |
| fs | 74.9 | 16.41 | 74.2 | 240.3 | 98.1 | none of these five |

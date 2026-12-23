# Simulation data

The complete CSV contains 4,524 runs across 1,508 contingency groups and three loads.

| Load | Stable | Unstable |
|---|---:|---:|
| Light, 98% | 1,225 | 283 |
| Base, 100% | 1,069 | 439 |
| Heavy, 102% | 714 | 794 |

Voltage magnitude and bus frequency at buses 30–39 each contribute five features, giving 100 candidates. The summaries are endpoint, maximum, minimum, range, and population standard deviation. Nominal frequency is 50 Hz.

Cases involving a line fault use 1.17–1.67 s. Other disturbances use 1.00–1.50 s. Reference labels use rotor-angle separations among surviving generators from 1.00 to 10.00 s.

TSI = 100 × (360 − maximum separation) / (360 + maximum separation), with angles in degrees. Positive TSI means stable. Zero or negative TSI means unstable, encoded as class 1.

The two example traces belong to training contingencies. The notebook verifies their labels and all 100 exported features. The compact CSV stores 500-ms summaries. Other windows require original time-series measurements and feature re-extraction.

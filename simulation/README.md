# PSS/E simulation exporter

The supplied script automates single and paired disturbances, excludes line-outage combinations that split the network, and exports early measurement features and TSI labels.

Use a licensed PSS/E environment with psspy and dyntools configured. Set BASE_PATH to your case directory and assign a distinct PART_ID from 1 to 6 to each worker. The supplied PART_ID is 6.

The expected saved cases are IEEE39_base_dyn.sav, IEEE39_heavy_dyn.sav, and IEEE39_light_dyn.sav. Supply these files and matching dynamic models separately. Load compatible models in a fresh PSS/E session or set INPUT_SNAPSHOT to a matching snapshot. Review channel setup before executing.

Six parts each export 754 assigned runs. Merge the CSVs with unique simulation IDs to obtain the complete dataset. WINDOW_S controls feature extraction duration.

For paired line faults the supplied script clears fault index 1 twice. Verify this behavior against the PSS/E version and recorded traces when generating new data.

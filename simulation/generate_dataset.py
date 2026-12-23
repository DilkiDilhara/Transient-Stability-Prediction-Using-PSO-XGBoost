# ==============================================
# CONSOLIDATED SCRIPT: Line Faults, Load Disconnections, Generator Trips
# IEEE 39-bus System Dynamic Simulations with Multiple Operating Scenarios
#
# Exported quantities (ONLY):  FREQUENCY (FREQ_<bus>, Hz)  +  VOLTAGE (VOLT_<bus>, pu)
#                              + stability_label (Stable / Unstable)
# Rotor angles are still recorded in PSS/E, but only to compute TSI / the label.
# FREQ_<bus> = F_NOM * (1 + bus frequency deviation), taken from the PSS/E BUS FREQUENCY
#              CHANNEL (psspy.bus_frequency_channel). Set FREQ_SOURCE = "speed" to use the
#              generator speed channel instead.
#
# MAIN OUTPUT  -> Dataset_Part_<PART_ID>.csv (754 assigned runs per computer)
#   ONE ROW PER SIMULATION (one contingency in one operating scenario). For every
#   FREQ / VOLT channel it holds:
#       <ch>_at<N>ms : value at the END of the <N> ms window
#       <ch>_max, <ch>_min, <ch>_p2p, <ch>_std : computed inside the <N> ms window
#   WINDOW (500 ms, case dependent):
#       no line fault in the case        -> 1.00 s to 1.50 s  (T_EVENT .. T_EVENT + WINDOW_S)
#       ANY line fault in the case       -> 1.17 s to 1.67 s  (T_CLEAR .. T_CLEAR + WINDOW_S)
#                                           (also for mixed N-2 pairs, e.g. line fault + load/gen)
#   + stability_label (from the FULL 10 s run: TSI > 0 -> Stable)
#
# OPTIONAL outputs (switch on/off with the WRITE_* flags below):
#   Dataset_Features_ALL.csv       - one row per simulation, full 10 s run statistics
#   Dataset_TimeSeries_ALL.csv     - full-run time series (many rows per simulation)
#   Dataset_TimeSeries_<N>ms.csv   - window time series (many rows per simulation)
#   Data_Dictionary.csv            - column descriptions (always written)
#
# Scope: N-1 (34 lines, 12 loads, 10 generators) + all C(56,2)=1540 N-2 pairs,
#        x 3 operating scenarios = 4788 candidate simulations.
#        Contingencies that SPLIT THE NETWORK INTO ISLANDS are skipped (not simulated, no CSV
#        row): 1 N-1 + 87 N-2 per scenario = 264 -> 4524 simulations are run.
#        Two simultaneous line faults that do NOT island the network are kept.
# ==============================================

import psspy

import os
import re
import csv
import bisect
import itertools
import math
from tempfile import TemporaryDirectory
import dyntools

# ==============================================
# BASE PATH / FOLDER STRUCTURE
# ==============================================
# Assign a different number (1 through 6) to each computer.
PART_ID = 6
if PART_ID not in range(1, 7):
    raise ValueError("PART_ID must be an integer from 1 to 6")
BASE_PATH  = r"D:\Sem 07\Data Analytics in power systems\Assignment 1\Automating PSSE"
OUTPUT_DIR = os.path.join(BASE_PATH, "output", f"Part_{PART_ID}")
CSV_DIR    = os.path.join(BASE_PATH, "CSV")
# Optional: path to a clean .snp matching this part's case. With None, load the
# matching dynamic models in a fresh PSS/E session before running this script.
INPUT_SNAPSHOT = None

MASTER_TS_CSV = os.path.join(CSV_DIR, f"Dataset_TimeSeries_ALL_Part_{PART_ID}.csv")
MASTER_FEAT_CSV = os.path.join(CSV_DIR, f"Dataset_Features_ALL_Part_{PART_ID}.csv")
DICT_CSV = os.path.join(CSV_DIR, f"Data_Dictionary_Part_{PART_ID}.csv")

T_EVENT = 1.0      # disturbance applied
T_CLEAR = 1.17     # line-fault cleared
T_END = 10.0       # final simulation time
SAMPLE_TIME_TOL_S = 0.025  # allow a plotting step of 20 ms and float32 time error

# ==============================================
# FREQUENCY + EARLY-WINDOW SETTINGS
# ==============================================
WINDOW_S = 0.500                   # <<< CHANGE THIS to change the early window length (s)


def window_bounds(has_line_fault):
    """
    500 ms observation window (start, end) in seconds.
      no line fault in the case -> [T_EVENT, T_EVENT + WINDOW_S]  = 1.00 .. 1.50 s
      any line fault in the case -> [T_CLEAR, T_CLEAR + WINDOW_S] = 1.17 .. 1.67 s
    """
    start = T_CLEAR if has_line_fault else T_EVENT
    return start, round(start + WINDOW_S, 6)


WINDOW_TOL_S = 1e-6   # PSS/E stores float32 timestamps (1.17 -> 1.1699999...), so use a tolerance
WINDOW_MS = int(round(WINDOW_S * 1000))
MASTER_FEATWIN_CSV = os.path.join(CSV_DIR, f"Dataset_Part_{PART_ID}.csv")
MASTER_TSWIN_CSV = os.path.join(CSV_DIR, f"Dataset_TimeSeries_{WINDOW_MS}ms_Part_{PART_ID}.csv")

# ---- which optional CSVs to write (the main window-feature file is always written) ----
WRITE_FULL_FEATURES      = False   # Dataset_Features_ALL.csv   (1 row / simulation, full run) - DISABLED: full-run features leak the outcome, not used for the model
WRITE_FULL_TIMESERIES    = False   # Dataset_TimeSeries_ALL.csv (large)
WRITE_WINDOW_TIMESERIES  = False   # Dataset_TimeSeries_<N>ms.csv (many rows / simulation)

# ==============================================
# WHICH CHANNELS / BUSES ARE WRITTEN TO THE CSVs
# ==============================================
# FREQ_SOURCE:
#   "bus_channel" : frequency from PSS/E bus frequency channels (any bus, incl. load buses)
#   "speed"       : frequency derived from generator speed channels (generator buses only)
FREQ_SOURCE = "bus_channel"

# Buses whose frequency and voltage channels are RECORDED and EXPORTED:
# only the generator buses 30-39.  (Use None to keep every bus of the case.)
_GEN_BUSES = [30, 31, 32, 33, 34, 35, 36, 37, 38, 39]
FREQ_BUSES = list(_GEN_BUSES)
VOLT_BUSES = list(_GEN_BUSES)

# ==============================================
# TSI SETTINGS
# ==============================================
#   TSI = (360 - delta_max) / (360 + delta_max) * 100 ; TSI > 0 -> Stable
TSI_STABILITY_THRESHOLD = 0.0

os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(CSV_DIR, exist_ok=True)

# ==============================================
# SCENARIO .SAV FILES
# ==============================================
SCENARIO_SAV_FILES = {
    'base':       BASE_PATH + r"\IEEE39_base_dyn.sav",
    'heavy_load': BASE_PATH + r"\IEEE39_heavy_dyn.sav",
    'light_load': BASE_PATH + r"\IEEE39_light_dyn.sav",
}

OPERATING_SCENARIOS = {
    'base':       {'load_factor': 1.0,  'description': 'Base operating condition', 'suffix': 'Base'},
    'heavy_load': {'load_factor': 1.02, 'description': 'Heavy load condition',     'suffix': 'HeavyLoad'},
    'light_load': {'load_factor': 0.98, 'description': 'Light load condition',     'suffix': 'LightLoad'},
}

# ==============================================
# N-1 DISTURBANCE LISTS
# ==============================================
LINE_FAULTS = [
    (1, 2),  (1, 39), (2, 3),  (2, 25), (3, 4),  (3, 18),
    (4, 5),  (4, 14), (5, 6),  (5, 8),  (6, 7),  (6, 11),
    (7, 8),  (8, 9),  (9, 39), (10, 11),(10, 13),(13, 14),
    (14, 15),(15, 16),(16, 17),(16, 19),(16, 21),(16, 24),
    (17, 18),(17, 27),(21, 22),(22, 23),(23, 24),
    (25, 26),(26, 27),(26, 28),(26, 29),(28, 29),
]

LOAD_BUSES = [3, 4, 7, 8, 12, 15, 16, 18, 20, 21, 23, 24]

GENERATOR_BUSES = [30, 31, 32, 33, 34, 35, 36, 37, 38, 39]

# ==============================================
# N-2 CONTINGENCY PAIRS  (all C(56,2) = 1540)
# ==============================================
_N1_POOL = []
for (fb, tb) in LINE_FAULTS:
    _N1_POOL.append((f"LineFault_{fb}-{tb}", "LineFault", {"from_bus": fb, "to_bus": tb}))
for b in LOAD_BUSES:
    _N1_POOL.append((f"LoadDisconnect_{b}", "LoadDisconnect", {"bus": b}))
for b in GENERATOR_BUSES:
    _N1_POOL.append((f"GeneratorTrip_{b}", "GeneratorTrip", {"bus": b}))

N2_PAIRS = list(itertools.combinations(_N1_POOL, 2))

# ==============================================
# SKIP CONTINGENCIES THAT SPLIT THE NETWORK INTO ISLANDS
#   Standard IEEE 39-bus branches = the 34 lines in LINE_FAULTS + the 12 transformers below.
#   Only line faults change the topology (the faulted line is tripped after clearing):
#   a load disconnection removes only the load and a generator trip leaves its bus connected.
#   A contingency is skipped (not simulated, so no CSV row) if, after its line(s) are tripped,
#   the network is no longer ONE connected piece. Double line faults that do not island are kept.
#   For the standard case this skips 88 contingencies per scenario (1 N-1 + 87 N-2):
#     - N-1 line 16-19 and every N-2 pair containing it (55 pairs)
#     - 23 line+line pairs that split generators apart + 9 that leave a load-only / dead bus
#   NOTE: confirm your .sav files have the standard branch set; otherwise edit the lists.
# ==============================================
SKIP_ISLANDING = True

TRANSFORMER_BRANCHES = [
    (2, 30), (6, 31), (10, 32), (11, 12), (12, 13), (19, 20),
    (19, 33), (20, 34), (22, 35), (23, 36), (25, 37), (29, 38),
]
_ALL_BRANCHES = [frozenset(b) for b in LINE_FAULTS + TRANSFORMER_BRANCHES]
_TOPO_BUSES = sorted({b for br in _ALL_BRANCHES for b in br})


def creates_island(events):
    """True if tripping the line(s) of these events leaves the network in 2+ pieces."""
    removed = {frozenset((p["from_bus"], p["to_bus"]))
               for _tag, kind, p in events if kind == "LineFault"}
    if not removed:
        return False
    adj = {b: set() for b in _TOPO_BUSES}
    for br in _ALL_BRANCHES:
        if br in removed:
            continue
        i, j = tuple(br)
        adj[i].add(j)
        adj[j].add(i)
    seen, stack = set(), [_TOPO_BUSES[0]]
    while stack:
        x = stack.pop()
        if x in seen:
            continue
        seen.add(x)
        stack.extend(adj[x] - seen)
    return len(seen) < len(_TOPO_BUSES)


_SKIPPED_N1 = [ev[0] for ev in _N1_POOL if SKIP_ISLANDING and creates_island([ev])]
_RUN_N2_PAIRS = [(a, b) for a, b in N2_PAIRS
                 if not (SKIP_ISLANDING and creates_island([a, b]))]

# ==============================================
# CSV EXPORT HELPERS
# ==============================================
_headers_done = set()     # files whose header row has already been written
_schema = None            # fixed list of exported channel columns (same for EVERY simulation)

def reset_csv_outputs():
    # start fresh on every script run (fail loudly if a CSV is open in Excel)
    active_csvs = [MASTER_FEATWIN_CSV, DICT_CSV]
    if WRITE_FULL_FEATURES:
        active_csvs.append(MASTER_FEAT_CSV)
    if WRITE_FULL_TIMESERIES:
        active_csvs.append(MASTER_TS_CSV)
    if WRITE_WINDOW_TIMESERIES:
        active_csvs.append(MASTER_TSWIN_CSV)
    for _f in active_csvs:
        if os.path.exists(_f):
            try:
                os.remove(_f)
            except PermissionError:
                raise SystemExit(f"Cannot delete {_f} - close it in Excel and run again.")


def append_rows(path, header, rows):
    """
    Append rows to a CSV. The header is written once. Every row MUST have exactly as many
    cells as the header, so unnamed / misaligned columns can never be written.
    """
    new = path not in _headers_done
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(header)
            _headers_done.add(path)
        for r in rows:
            if len(r) != len(header):
                raise RuntimeError(
                    f"Row has {len(r)} cells but header has {len(header)} "
                    f"in {os.path.basename(path)}")
            w.writerow(r)


def get_schema(cols_first):
    """
    Fixed exported channel list: FREQ_* then VOLT_*.
    Built from FREQ_BUSES / VOLT_BUSES, so every simulation gets identical columns.
    If a list is None (= all buses) it is frozen from the first simulation read.
    """
    global _schema
    if _schema is None:
        freq = ([f"FREQ_{b}" for b in FREQ_BUSES] if FREQ_BUSES is not None
                else [c for c in cols_first if c.startswith("FREQ_")])
        if FREQ_SOURCE == "speed":
            freq = [c for c in freq if split_channel(c)[1] in GENERATOR_BUSES]
        volt = ([f"VOLT_{b}" for b in VOLT_BUSES] if VOLT_BUSES is not None
                else [c for c in cols_first if c.startswith("VOLT_")])
        _schema = freq + volt
    return _schema


_CH_RE = re.compile(r'^(ANG|SPD|FREQ|VOLT)_(\d+)$')


def split_channel(c):
    m = _CH_RE.match(c)
    if not m:
        return None, None
    return m.group(1), int(m.group(2))


def keep_channel(c):
    """Only FREQ / VOLT channels on the selected buses are exported."""
    pref, bus = split_channel(c)
    if pref not in _ALLOWED:
        return False
    allowed = _ALLOWED[pref]
    return True if allowed is None else bus in allowed


def is_masked(c, tripped):
    """
    Machine channels of a generator tripped in this run (not meaningful).
    Bus frequency is still valid at a tripped generator's bus, so FREQ is only masked
    when FREQ_SOURCE == "speed".
    """
    pref, bus = split_channel(c)
    masked_prefixes = ("ANG", "SPD") + (("FREQ",) if FREQ_SOURCE == "speed" else ())
    return pref in masked_prefixes and bus in tripped


def read_channels(output_file):
    """
    Read the PSSE .out file with dyntools.
    Columns: ANG_<bus> (deg, used only for TSI), SPD_<bus> (pu speed dev),
             BFRQ_<bus> (pu bus frequency dev), VOLT_<bus> (pu),
             FREQ_<bus> (Hz) = F_NOM * (1 + BFRQ or SPD, depending on FREQ_SOURCE).
    """
    chnf = dyntools.CHNF(output_file)
    _, chanid, chandata = chnf.get_data()

    time = list(chandata['time'])
    ch_nums = sorted(k for k in chandata.keys() if k != 'time')

    col_names = []
    data = {}
    unmatched = []
    for ch in ch_nums:
        label = str(chanid[ch])
        m_ang   = re.search(r'ANGL\w*\s+(\d+)', label)
        m_spd   = re.search(r'SPD\s+(\d+)', label)
        m_volt  = re.search(r'VOLT\w*\s+(\d+)', label)
        m_bfreq = re.search(r'(?:BSFREQ|BFREQ|FREQ)\w*\s+(\d+)', label)
        if m_ang:
            name = f"ANG_{m_ang.group(1)}"
        elif m_spd:
            name = f"SPD_{m_spd.group(1)}"
        elif m_volt:
            name = f"VOLT_{m_volt.group(1)}"
        elif m_bfreq:
            name = f"BFRQ_{m_bfreq.group(1)}"
        else:
            name = f"CH_{ch}"
            unmatched.append(label)
        if name in data:
            raise RuntimeError(f"{output_file}: duplicate channel {name}")
        col_names.append(name)
        data[name] = list(chandata[ch])

    # ---- frequency in Hz: FREQ_<bus> = F_NOM * (1 + deviation) ----
    src_prefix = "BFRQ_" if FREQ_SOURCE == "bus_channel" else "SPD_"
    src_cols = [c for c in col_names if c.startswith(src_prefix)]
    if not src_cols:
        raise RuntimeError(
            f"No {src_prefix}* channels found in {os.path.basename(output_file)} "
            f"(FREQ_SOURCE = '{FREQ_SOURCE}'). Channel labels that were not recognised: "
            f"{unmatched[:10]}. Send these labels so the name matching can be adjusted.")
    for c in src_cols:
        fname = "FREQ_" + c[len(src_prefix):]
        data[fname] = [F_NOM * (1.0 + x) for x in data[c]]
        col_names.append(fname)

    ang_cols  = [c for c in col_names if c.startswith("ANG_")]
    spd_cols  = [c for c in col_names if c.startswith("SPD_")]
    freq_cols = [c for c in col_names if c.startswith("FREQ_")]
    volt_cols = [c for c in col_names if c.startswith("VOLT_")]
    other     = [c for c in col_names
                 if c not in ang_cols + spd_cols + freq_cols + volt_cols]
    return time, ang_cols + spd_cols + freq_cols + volt_cols + other, data


def event_status(t, has_line_fault):
    """0 = pre-event, 1 = line fault applied, 2 = post-event"""
    if t < T_EVENT:
        return 0
    if has_line_fault and t < T_CLEAR:
        return 1
    return 2


def compute_stability(data_dedup, ang_cols, post_idx):
    """
    TSI from rotor angles (tripped machines already excluded from ang_cols).
    Returns (delta_max, tsi, label).
    """
    if len(ang_cols) < 2 or not post_idx:
        return None, None, "Unknown"

    delta_max = 0.0
    for idx in post_idx:
        vals = [data_dedup[c][idx] for c in ang_cols]
        sep = max(vals) - min(vals)
        if sep > delta_max:
            delta_max = sep

    tsi = (360.0 - delta_max) / (360.0 + delta_max) * 100.0
    label = "Stable" if tsi > TSI_STABILITY_THRESHOLD else "Unstable"
    return delta_max, tsi, label


def interp_at(t_list, y_list, tq):
    """Linear interpolation of y at time tq (t_list must be ascending)."""
    i = bisect.bisect_left(t_list, tq)
    if i <= 0:
        return y_list[0]
    if i >= len(t_list):
        return y_list[-1]
    t0, t1 = t_list[i - 1], t_list[i]
    if t1 == t0:
        return y_list[i]
    return y_list[i - 1] + (y_list[i] - y_list[i - 1]) * (tq - t0) / (t1 - t0)


def channel_stats(vals):
    """max, min, peak-to-peak, std (population) of a list of values"""
    vmax, vmin = max(vals), min(vals)
    mean_v = sum(vals) / len(vals)
    std_v = (sum((x - mean_v) ** 2 for x in vals) / len(vals)) ** 0.5
    return vmax, vmin, vmax - vmin, std_v


def export_to_csv(output_file, sim_id, scenario_key, scenario_cfg,
                  order, event_a, event_b="", has_line_fault=False, tripped=()):
    """
    Read the .out file and append to the CSVs.
      order          : "N-1" or "N-2"
      event_a/event_b: event tags (event_b empty for N-1)
      has_line_fault : True if any event in the run is a line fault
      tripped        : bus numbers of generators tripped in this run
    The channel schema is fixed. A required channel missing from the output
    raises an error. Speed-derived frequency for a tripped generator is masked.
    """
    tripped = set(tripped)
    time, cols, data = read_channels(output_file)
    context = f"Simulation {sim_id} ({os.path.basename(output_file)})"
    if (not time or not all(math.isfinite(t) for t in time)
            or any(b < a for a, b in zip(time, time[1:]))):
        raise RuntimeError(f"{context}: invalid or missing timestamps")
    if abs(time[-1] - T_END) > SAMPLE_TIME_TOL_S:
        raise RuntimeError(f"{context}: last sample is {time[-1]:.5f} s, expected {T_END} s")

    export_cols = get_schema(cols)
    # All machines were online when channels were assigned, before the trips.
    angle_cols = [f"ANG_{bus}" for bus in GENERATOR_BUSES]
    required = angle_cols + [c for c in export_cols if not is_masked(c, tripped)]
    bad = [c for c in required if c not in data or len(data[c]) != len(time)]
    if bad:
        raise RuntimeError(f"{context}: missing or incomplete channels: {', '.join(bad)}")

    # drop duplicated time stamps (PSSE repeats the instant at each restart) - keep last
    keep_idx = []
    for i, t in enumerate(time):
        if i + 1 < len(time) and abs(time[i + 1] - t) < 1e-9:
            continue
        keep_idx.append(i)

    time_dedup = [time[i] for i in keep_idx]
    data_dedup = {c: [data[c][i] for i in keep_idx] for c in cols}

    # ---- stability label (full run, tripped machines excluded) ----
    post_idx = [idx for idx, t in enumerate(time_dedup) if t >= T_EVENT]
    ang_active = [c for c in angle_cols if not is_masked(c, tripped)]
    if (len(ang_active) < 2 or not post_idx
            or time_dedup[post_idx[0]] > T_EVENT + SAMPLE_TIME_TOL_S):
        raise RuntimeError(f"{context}: incomplete post-event angle data")
    if any(not math.isfinite(data_dedup[c][i]) for c in ang_active for i in post_idx):
        raise RuntimeError(f"{context}: non-finite rotor angle in the TSI interval")
    delta_max, tsi, stability_label = compute_stability(data_dedup, ang_active, post_idx)

    def usable(c):
        return c in data_dedup and not is_masked(c, tripped)

    def cell(c, i):
        return data_dedup[c][i] if usable(c) else None

    # ==========================================================
    # MAIN: ONE ROW per simulation, values at WINDOW_S + stats inside the window
    # ==========================================================
    win_start, win_end = window_bounds(has_line_fault)
    win_idx = [i for i, t in enumerate(time_dedup)
               if win_start - WINDOW_TOL_S <= t <= win_end + WINDOW_TOL_S]
    n_win = len(win_idx)
    if (n_win < 2 or time_dedup[win_idx[0]] > win_start + SAMPLE_TIME_TOL_S
            or time_dedup[win_idx[-1]] < win_end - SAMPLE_TIME_TOL_S):
        raise RuntimeError(f"{context}: incomplete feature window {win_start:.2f}-{win_end:.2f} s")

    wf_header = ["sim_id", "scenario", "order", "event_a", "event_b"]
    wf_row = [sim_id, scenario_key, order, event_a, event_b]
    for c in export_cols:
        wf_header += [f"{c}_at{WINDOW_MS}ms", f"{c}_max", f"{c}_min", f"{c}_p2p", f"{c}_std"]
        if usable(c):
            v_all = data_dedup[c]
            vw = [v_all[i] for i in win_idx]
            vmax, vmin, p2p, std_v = channel_stats(vw)
            values = [interp_at(time_dedup, v_all, win_end), vmax, vmin, p2p, std_v]
            if not all(math.isfinite(value) for value in vw + values):
                raise RuntimeError(f"{context}: non-finite feature data in {c}")
            wf_row.extend(values)
        else:
            wf_row += [None] * 5
    wf_header += ["stability_label"]
    wf_row += [stability_label]
    append_rows(MASTER_FEATWIN_CSV, wf_header, [wf_row])

    # ==========================================================
    # OPTIONAL: full-run features, one row per simulation
    # ==========================================================
    if WRITE_FULL_FEATURES:
        stat_names = ["max", "min", "p2p", "std", "peak_abs", "t_peak", "final"]
        feat_header = ["sim_id", "scenario", "load_factor", "order", "event_a", "event_b"]
        feat_row = [sim_id, scenario_key, scenario_cfg['load_factor'], order, event_a, event_b]

        freq_max_dev = []
        t_end = time_dedup[-1]
        for c in export_cols:
            feat_header += [f"{c}_{s}" for s in stat_names]
            if not usable(c):
                feat_row += [None] * len(stat_names)
                continue
            v = [data_dedup[c][idx] for idx in post_idx]
            tt = [time_dedup[idx] for idx in post_idx]
            vmax, vmin, p2p, std_v = channel_stats(v)
            abs_v = [abs(x) for x in v]
            peak_abs = max(abs_v)
            t_peak = tt[abs_v.index(peak_abs)] - T_EVENT
            last = [data_dedup[c][idx] for idx, t in enumerate(time_dedup) if t >= t_end - 1.0]
            final_val = sum(last) / len(last)
            if c.startswith("FREQ_"):
                freq_max_dev.append(max(abs(x - F_NOM) for x in v))
            feat_row += [vmax, vmin, p2p, std_v, peak_abs, t_peak, final_val]

        feat_header += ["sys_max_freq_dev_hz", "sys_mean_freq_dev_hz"]
        if freq_max_dev:
            feat_row += [max(freq_max_dev), sum(freq_max_dev) / len(freq_max_dev)]
        else:
            feat_row += [None, None]
        feat_header += ["stability_label"]
        feat_row += [stability_label]
        append_rows(MASTER_FEAT_CSV, feat_header, [feat_row])

    # ==========================================================
    # OPTIONAL: full-run time series (many rows per simulation)
    # ==========================================================
    if WRITE_FULL_TIMESERIES:
        header = (["sim_id", "scenario", "load_factor", "order", "event_a", "event_b",
                   "time", "event_status"] + export_cols + ["stability_label"])
        rows = []
        for idx, t in enumerate(time_dedup):
            rows.append(
                [sim_id, scenario_key, scenario_cfg['load_factor'], order, event_a, event_b,
                 round(t, 6), event_status(t, has_line_fault)]
                + [cell(c, idx) for c in export_cols]
                + [stability_label]
            )
        append_rows(MASTER_TS_CSV, header, rows)

    # ==========================================================
    # OPTIONAL: window time series (many rows per simulation)
    # ==========================================================
    if WRITE_WINDOW_TIMESERIES and n_win:
        win_header = (["sim_id", "scenario", "order", "event_a", "event_b", "time", "event_status"]
                      + export_cols + ["stability_label"])
        win_rows = []
        for i in win_idx:
            t = time_dedup[i]
            win_rows.append(
                [sim_id, scenario_key, order, event_a, event_b,
                 round(t, 6), event_status(t, has_line_fault)]
                + [cell(c, i) for c in export_cols]
                + [stability_label]
            )
        append_rows(MASTER_TSWIN_CSV, win_header, win_rows)

    print(f"    Exported {n_win} samples per channel from "
          f"{win_start:.2f}-{win_end:.2f} s. TSI={tsi:.2f}, {stability_label}")


def write_data_dictionary():
    with open(DICT_CSV, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["column", "meaning", "unit"])
        w.writerow(["sim_id", "Simulation counter (one contingency in one scenario)", ""])
        w.writerow(["scenario", "base / heavy_load / light_load", ""])
        w.writerow(["load_factor", "Load scaling of the scenario (full-run files only)", ""])
        w.writerow(["order", "N-1 (single event) or N-2 (two simultaneous events)", ""])
        w.writerow(["event_a", "First event: LineFault_<from>-<to>, LoadDisconnect_<bus>, GeneratorTrip_<bus>", ""])
        w.writerow(["event_b", "Second event (empty for N-1)", ""])
        a0, a1 = window_bounds(False)
        b0, b1 = window_bounds(True)
        w.writerow(["(window)", f"{WINDOW_MS} ms window: {a0:.2f}-{a1:.2f} s for cases WITHOUT a line fault; {b0:.2f}-{b1:.2f} s (starts at fault clearing) for ANY case with a line fault, incl. mixed N-2", "s"])
        w.writerow(["FREQ_<bus>_at%dms" % WINDOW_MS, f"Frequency at the END of the {WINDOW_MS} ms window (t = {a1:.2f} s, or {b1:.2f} s if a line fault is in the case); F = {F_NOM}*(1+deviation), source = {FREQ_SOURCE}", "Hz"])
        w.writerow(["VOLT_<bus>_at%dms" % WINDOW_MS, f"Bus voltage magnitude at the END of the {WINDOW_MS} ms window (t = {a1:.2f} s, or {b1:.2f} s if a line fault is in the case)", "pu"])
        w.writerow(["<channel>_max", f"Maximum inside the {WINDOW_MS} ms window (1.00-1.50 s without line fault, 1.17-1.67 s with)", "same as channel"])
        w.writerow(["<channel>_min", "Minimum inside the window", "same as channel"])
        w.writerow(["<channel>_p2p", "Peak-to-peak (max - min) inside the window", "same as channel"])
        w.writerow(["<channel>_std", "Standard deviation inside the window", "same as channel"])
        if FREQ_SOURCE == "speed":
            w.writerow(["(blank FREQ cells)", "Speed-derived frequency for a tripped generator", ""])
        w.writerow(["stability_label", "Stable if TSI > 0 else Unstable, from the FULL 10 s run", ""])
        w.writerow(["(skipped runs)", f"Contingencies whose line trips split the network into islands are NOT simulated ({len(_SKIPPED_N1)} N-1 + {len(N2_PAIRS) - len(_RUN_N2_PAIRS)} N-2 per scenario); all other N-2 pairs, including two simultaneous line faults, are kept", ""])

# ==============================================
# SIMULATION INITIALIZATION
#   angle + speed + voltage channels are recorded;
#   frequency comes from the bus frequency channel (or speed if FREQ_SOURCE = "speed")
# ==============================================
def _freq_bus_list():
    """Buses that get a bus-frequency channel."""
    if FREQ_BUSES is not None:
        return list(FREQ_BUSES)
    ierr, ibus = psspy.abusint(-1, 1, "NUMBER")
    check_psse(ierr, "Read frequency bus numbers")
    return list(ibus[0])


def check_psse(ierr, operation):
    if ierr != 0:
        raise RuntimeError(f"{operation} failed with PSS/E return code {ierr}. "
                           "See the PSS/E Progress window for details.")


def save_channel_snapshot(snapshot_file):
    # Build VOLMAG monitors once. Repeated CHSB voltage setup can consume
    # monitoring resources even when the plot-channel list has been cleared.
    check_psse(psspy.delete_all_plot_channels(), "Clear existing plot channels")
    check_psse(psspy.chsb(0, 1, [-1, -1, -1, 1, 1, 0]), "Register rotor angles")
    if FREQ_SOURCE == "speed":
        check_psse(psspy.chsb(0, 1, [-1, -1, -1, 1, 7, 0]), "Register rotor speeds")
    if VOLT_BUSES is None:
        check_psse(psspy.chsb(0, 1, [-1, -1, -1, 1, 13, 0]), "Register bus voltages")
    else:
        for bus in VOLT_BUSES:        # voltage channel only on the selected buses
            check_psse(psspy.voltage_channel([-1, -1, -1, bus], ""), f"Register voltage at bus {bus}")
    if FREQ_SOURCE == "bus_channel":
        for bus in _freq_bus_list():
            check_psse(psspy.bus_frequency_channel([-1, bus], ""), f"Register frequency at bus {bus}")
    check_psse(psspy.snap([-1, -1, -1, -1, -1], snapshot_file), "Save channel snapshot")


def initialize_simulation(output_file):
    check_psse(psspy.set_relang(1, 31, "1"), "Set rotor-angle reference")
    check_psse(psspy.strt_2([1, 0], output_file), f"Initialize {output_file}")
    check_psse(psspy.change_channel_out_file(output_file), "Select output file")


# ==============================================
# LINE FAULT
# ==============================================
def run_line_fault(from_bus, to_bus, output_file, scenario_name):
    print(f"  Initializing line fault {from_bus}-{to_bus}...")
    initialize_simulation(output_file)

    check_psse(psspy.run(1, T_EVENT, 100, 1, 10), "Advance simulation")

    check_psse(psspy.dist_branch_fault(from_bus, to_bus, "1", 1, 345.0, [0.0, -0.2E+10]), "Apply line fault")
    check_psse(psspy.change_channel_out_file(output_file), "Select output file")
    check_psse(psspy.run(1, T_CLEAR, 100, 1, 10), "Advance simulation")

    check_psse(psspy.dist_clear_fault(1), "Clear line fault")
    check_psse(psspy.dist_branch_trip(from_bus, to_bus, "1"), "Trip faulted branch")
    check_psse(psspy.change_channel_out_file(output_file), "Select output file")
    check_psse(psspy.run(1, T_END, 100, 1, 10), "Advance simulation")

# ==============================================
# LOAD DISCONNECTION
# ==============================================
def disconnect_load(bus_num, load_id=None):
    """Disconnect the actual in-service loads at this bus (IDs preserved exactly as PSS/E returns them)."""
    ierr, int_data = psspy.aloadint(-1, 4, ["NUMBER", "STATUS"])
    if ierr != 0:
        raise RuntimeError(
            f"Cannot read load buses/status before disconnection at bus {bus_num}: "
            f"PSS/E error code {ierr}")
    ierr, char_data = psspy.aloadchar(-1, 4, ["ID"])
    if ierr != 0:
        raise RuntimeError(
            f"Cannot read load IDs before disconnection at bus {bus_num}: "
            f"PSS/E error code {ierr}")
    if (int_data is None or len(int_data) != 2
            or char_data is None or len(char_data) != 1
            or any(column is None for column in int_data)
            or char_data[0] is None):
        raise RuntimeError(f"Incomplete load data returned for bus {bus_num}")

    buses, statuses = int_data
    load_ids = char_data[0]
    if not (len(buses) == len(statuses) == len(load_ids)):
        raise RuntimeError("PSS/E returned inconsistent load-data array lengths")

    bus_loads = [(lid, status) for bus, lid, status
                 in zip(buses, load_ids, statuses) if bus == bus_num]
    if not bus_loads:
        raise RuntimeError(
            f"No load records exist at bus {bus_num} in the current case. "
            f"Available load buses: {sorted(set(buses))}. "
            "Check the scenario .sav file and disturbance bus list.")
    selected = [(lid, status) for lid, status in bus_loads
                if load_id is None or lid == load_id]
    if not selected:
        raise RuntimeError(
            f"Load ID {load_id!r} not found at bus {bus_num}. "
            f"Actual IDs: {[lid for lid, status in bus_loads]!r}")
    active_ids = [lid for lid, status in selected if status == 1]
    if not active_ids:
        raise RuntimeError(
            f"No selected in-service loads remain at bus {bus_num}; "
            "the requested disconnection would produce no load-status change.")

    print(f"    Disconnecting bus {bus_num} load IDs: {active_ids!r}")
    default_int = psspy.getdefaultint()
    default_real = psspy.getdefaultreal()
    default_char = psspy.getdefaultchar()
    for actual_id in active_ids:
        ierr = psspy.load_chng_7(
            bus_num, actual_id,
            [0] + [default_int] * 6,
            [default_real] * 8,
            default_char, default_char)
        if ierr != 0:
            raise RuntimeError(
                f"Load disconnection failed at bus {bus_num}, "
                f"actual load ID {actual_id!r}: PSS/E error code {ierr}")
    return active_ids


def run_load_disconnection(bus_num, output_file, scenario_name):
    print(f"  Initializing load disconnection at bus {bus_num}...")
    initialize_simulation(output_file)

    check_psse(psspy.run(1, T_EVENT, 100, 1, 10), "Advance simulation")

    disconnect_load(bus_num)
    check_psse(psspy.change_channel_out_file(output_file), "Select output file")
    check_psse(psspy.run(1, T_END, 100, 1, 10), "Advance simulation")

# ==============================================
# GENERATOR TRIP
# ==============================================
def run_generator_trip(bus_num, output_file, scenario_name):
    print(f"  Initializing generator trip at bus {bus_num}...")
    initialize_simulation(output_file)

    check_psse(psspy.run(1, T_EVENT, 100, 1, 10), "Advance simulation")

    check_psse(psspy.dist_machine_trip(bus_num, "1"), "Trip generator")
    check_psse(psspy.change_channel_out_file(output_file), "Select output file")
    check_psse(psspy.run(1, T_END, 100, 1, 10), "Advance simulation")

# ==============================================
# N-2 CONTINGENCY
# ==============================================
def run_n2_contingency(event_a, event_b, output_file, scenario_name):
    """Both events applied at t = T_EVENT; any line fault cleared at t = T_CLEAR."""
    tag_a, kind_a, params_a = event_a
    tag_b, kind_b, params_b = event_b
    print(f"  Initializing N-2 contingency: {tag_a} + {tag_b}...")

    initialize_simulation(output_file)
    check_psse(psspy.run(1, T_EVENT, 100, 1, 10), "Advance simulation")

    for kind, params in ((kind_a, params_a), (kind_b, params_b)):
        if kind == "LineFault":
            check_psse(psspy.dist_branch_fault(params["from_bus"], params["to_bus"],
                                    "1", 1, 345.0, [0.0, -0.2E+10]), "Apply line fault")
        elif kind == "LoadDisconnect":
            disconnect_load(params["bus"])
        elif kind == "GeneratorTrip":
            check_psse(psspy.dist_machine_trip(params["bus"], "1"), "Trip generator")

    check_psse(psspy.change_channel_out_file(output_file), "Select output file")
    check_psse(psspy.run(1, T_CLEAR, 100, 1, 10), "Advance simulation")

    # NOTE: with two simultaneous line faults, verify that the second
    # dist_clear_fault(1) really clears the second fault in your PSS/E version.
    cleared_any = False
    for kind, params in ((kind_a, params_a), (kind_b, params_b)):
        if kind == "LineFault":
            check_psse(psspy.dist_clear_fault(1), "Clear line fault")
            check_psse(psspy.dist_branch_trip(params["from_bus"], params["to_bus"], "1"), "Trip faulted branch")
            cleared_any = True

    if cleared_any:
        check_psse(psspy.change_channel_out_file(output_file), "Select output file")

    check_psse(psspy.run(1, T_END, 100, 1, 10), "Advance simulation")

# ==============================================
# SANITY-CHECK HELPERS
# ==============================================
def get_bus_voltages():
    buses = [30, 31, 32, 33, 34, 35, 36, 37, 38, 39]
    print("    Bus Voltages:")
    for bus in buses:
        try:
            ierr, voltage = psspy.busvolt(bus)
            if ierr == 0:
                print(f"      Bus {bus}: {voltage[0]:.4f} pu")
        except:
            pass
    print("")


def print_total_load():
    try:
        ierr, total_load = psspy.totld(1, 1, 1)
        if ierr == 0:
            print(f"    Total system load: {total_load[0]:.2f} MW, {total_load[1]:.2f} MVAR")
        else:
            print(f"    (totld returned error code {ierr})")
    except Exception as e:
        print(f"    (totld not available: {e})")

# ==============================================
# MAIN EXECUTION
# ==============================================
# Use the same order as version 9: eligible single events, then eligible pairs.
eligible = [(event,) for event in _N1_POOL if event[0] not in _SKIPPED_N1]
eligible.extend(_RUN_N2_PAIRS)
batch_size = 754
if len(eligible) != 2 * batch_size:
    raise RuntimeError(f"Expected 1508 eligible cases per scenario, found {len(eligible)}")

scenario_index, half = divmod(PART_ID - 1, 2)
scenario_key = ("base", "heavy_load", "light_load")[scenario_index]
config = OPERATING_SCENARIOS[scenario_key]
sav = SCENARIO_SAV_FILES[scenario_key]
suffix = config["suffix"]
start = half * batch_size
assigned = eligible[start:start + batch_size]
first_id = (PART_ID - 1) * batch_size + 1
print(f"Part {PART_ID}: {scenario_key}, global IDs {first_id} to {first_id + batch_size - 1}")
print(f"Training CSV: {MASTER_FEATWIN_CSV}")

check_psse(psspy.case(sav), f"Load {sav}")
if INPUT_SNAPSHOT:
    check_psse(psspy.rstr(INPUT_SNAPSHOT), f"Restore {INPUT_SNAPSHOT}")
ierr, F_NOM = psspy.base_frequency()
check_psse(ierr, "Read PSS/E base frequency")
if not math.isfinite(F_NOM) or F_NOM <= 0:
    raise RuntimeError(f"Invalid PSS/E base frequency: {F_NOM}")
print(f"PSS/E base frequency: {F_NOM:g} Hz")
print_total_load()
get_bus_voltages()

with TemporaryDirectory(prefix="channels_", dir=OUTPUT_DIR) as snapshot_dir:
    snapshot_file = os.path.join(snapshot_dir, "channels.snp")
    save_channel_snapshot(snapshot_file)
    reset_csv_outputs()
    written = 0
    for index, events in enumerate(assigned):
        sim_id = first_id + index
        check_psse(psspy.case(sav), f"Reload {sav} for simulation {sim_id}")
        check_psse(psspy.rstr(snapshot_file), f"Restore channels for simulation {sim_id}")
        tag, kind, params = events[0]
        second_tag = ""
        if len(events) == 2:
            second_tag = events[1][0]
            stem = f"N2({tag}+{second_tag})"
        elif kind == "LineFault":
            stem = f"LineFailure({params['from_bus']}-{params['to_bus']})"
        elif kind == "LoadDisconnect":
            stem = f"LoadDisconnection({params['bus']})"
        else:
            stem = f"GeneratorTrip({params['bus']})"
        output_file = os.path.join(OUTPUT_DIR, f"{stem}_{suffix}.out")
        print(f"[{index + 1}/{batch_size}] sim_id={sim_id} {scenario_key} {stem}")
        if len(events) == 2:
            run_n2_contingency(events[0], events[1], output_file, suffix)
        elif kind == "LineFault":
            run_line_fault(params["from_bus"], params["to_bus"], output_file, suffix)
        elif kind == "LoadDisconnect":
            run_load_disconnection(params["bus"], output_file, suffix)
        else:
            run_generator_trip(params["bus"], output_file, suffix)
        tripped = [p["bus"] for _, k, p in events if k == "GeneratorTrip"]
        has_line_fault = any(k == "LineFault" for _, k, p in events)
        export_to_csv(output_file, sim_id, scenario_key, config,
                      f"N-{len(events)}", tag, second_tag, has_line_fault, tripped)
        written += 1

write_data_dictionary()
print(f"Part {PART_ID}: {written} of {batch_size} training rows written to {MASTER_FEATWIN_CSV}")
"""Plot the reported observation-window comparison from the included CSV."""
import csv
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
with (ROOT / "results/window_sensitivity.csv").open(newline="") as handle:
    rows = list(csv.DictReader(handle))
windows = [int(row["Window_ms"]) for row in rows]
fixed = [float(row["Fixed_accuracy_pct"]) for row in rows]
pso = [float(row["PSO_accuracy_pct"]) for row in rows]
recall = [float(row["PSO_recall_pct"]) for row in rows]
fig, axes = plt.subplots(1, 2, figsize=(10, 3.7), constrained_layout=True)
axes[0].plot(windows, fixed, "o--", color="#687888", label="Fixed XGBoost")
axes[0].plot(windows, pso, "o-", color="#127568", label="PSO–XGBoost")
axes[0].set(ylabel="Test accuracy (%)", title="Classification accuracy")
axes[0].legend(frameon=False)
axes[1].plot(windows, recall, "o-", color="#127568")
axes[1].set(ylabel="Unstable recall (%)", title="Detection of unstable runs")
for axis in axes:
    axis.axvline(500, color="#687888", linestyle=":", linewidth=1)
    axis.set(xlabel="Observation window (ms)", xticks=windows)
    axis.grid(alpha=0.2)
    axis.spines[["top", "right"]].set_visible(False)
destination = ROOT / "results/figures/window_sensitivity.png"
destination.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(destination, dpi=180)
plt.close(fig)
print(destination.relative_to(ROOT))

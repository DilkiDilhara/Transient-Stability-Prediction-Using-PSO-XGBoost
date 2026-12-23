# Transient-Stability-Prediction-Using-PSO-XGBoost

This project predicts whether a power system will remain transiently stable after a disturbance, using only a 500 ms window of bus voltage and frequency measurements. The dataset contains 4,524 PSS/E simulations of the IEEE 39-bus system, covering 1,508 contingencies (line faults, generator trips and load disconnections, alone and in simultaneous pairs) at three load levels

**4,524 simulations · 1,508 contingencies · 3 load levels · 500-ms input window**

[Executed notebook](notebooks/EE4750_PSO_XGBoost_Final.ipynb) · [Conference paper](paper/conference_paper.pdf) · [Dataset](data/Dataset_FULL_COMPLETE.csv) · [Simulation script](simulation/generate_dataset.py)

## Results

Both classifiers correctly classified 661 of 681 test runs from 227 held-out contingencies.

| Test metric | Fixed XGBoost | PSO–XGBoost |
|---|---:|---:|
| Accuracy | 97.06% | 97.06% |
| Balanced accuracy | 96.69% | 96.91% |
| Unstable precision | 95.58% | 94.78% |
| Unstable recall | 95.58% | 96.46% |
| Unstable F1 | 0.9558 | 0.9561 |
| Missed unstable runs | 10 | 8 |
| False alarms | 10 | 12 |

PSO increased mean grouped-CV accuracy from 97.41% to 97.91%. On the test set it detected two more unstable runs and produced two additional false alarms. The paired 95% intervals for F1 and recall differences included zero.

![Held-out confusion matrices](results/figures/confusion_matrices.png)

## Method

1. Simulate line faults, generator trips, and load disconnections, alone and in simultaneous pairs, in PSS/E.
2. Calculate TSI labels from surviving-generator rotor-angle separations through 10 s.
3. Extract 100 features from 500 ms of bus voltage and frequency at buses 30–39.
4. Keep all three load variants of each contingency in the same data partition.
5. Retain IQR-flagged observations, prune correlated inputs, and select 32 features by training XGBoost total gain.
6. Search seven hyperparameters using 12 PSO particles, 10 generations, and five grouped training folds.
7. Check validation performance, refit both configurations on training plus validation, and compare their test predictions.

Training, validation, and test contain 3,162, 681, and 681 runs. A probability of instability of at least 0.50 gives an unstable prediction.

The implemented PSO fitness is mean grouped-CV accuracy minus 0.001 times mean grouped-CV log-loss.

![Feature selection](results/figures/feature_selection.png)

## Observation-window sensitivity

| Window | Fixed accuracy | PSO accuracy | PSO recall | PSO misses | PSO false alarms |
|---|---:|---:|---:|---:|---:|
| 200 ms | 96.04% | 95.74% | 92.48% | 17 | 12 |
| 300 ms | 96.77% | 96.33% | 92.04% | 18 | 7 |
| 400 ms | 96.92% | 96.92% | 95.13% | 11 | 10 |
| 500 ms | 97.06% | 97.06% | 96.46% | 8 | 12 |
| 600 ms | 97.80% | 98.24% | 98.23% | 4 | 8 |

The main experiment uses 500 ms. Reported 600-ms results improve accuracy and recall with another 100 ms of observation. For line faults, the 500-ms window ends 670 ms after fault onset, including the 170-ms fault-clearing interval.

![Observation-window comparison](results/figures/window_sensitivity.png)

Additional-window results are descriptive comparisons of the reported fitted pipelines. Their complete notebooks and time-series data are not part of this repository.

## Run in Google Colab

1. Download the executed notebook linked above.
2. In Google Colab choose **File → Upload notebook**.
3. Choose a CPU runtime and select **Runtime → Run all**.

The notebook embeds the complete CSV and two example traces, verifies their SHA-256 hashes, and installs its specified XGBoost version when needed. PSS/E is required only to generate new simulation data.

## Run locally

The recorded run used Python 3.13.18. Open a terminal at the repository root and create a virtual environment.

~~~bash
python -m venv .venv
~~~

Activate it with .venv\Scripts\activate on Windows or source .venv/bin/activate on macOS/Linux, then run:

~~~bash
python -m pip install -r requirements.txt
jupyter lab notebooks/EE4750_PSO_XGBoost_Final.ipynb
~~~

Run all cells. The notebook writes its results archive under ee4750_results in its working directory. Exact results can vary with the numerical environment. Included metrics describe the recorded run.

## Simulation and paper

Follow [simulation setup](simulation/README.md) to generate new data in a licensed PSS/E installation. The matching saved cases and dynamic models must be supplied separately.

To compile the paper, upload the contents of paper/latex to Overleaf and choose EE4750_Conference_Paper_Sensitivity.tex as the main document with pdfLaTeX.

## Repository contents

| Folder | Contents |
|---|---|
| notebooks/ | Executed grouped-CV notebook |
| simulation/ | Original PSS/E exporter and setup notes |
| data/ | Complete 500-ms CSV and two example traces |
| results/ | Recorded tables and figures |
| paper/ | Six-page paper and LaTeX source |
| scripts/ | Plotting script for window sensitivity |
| docs/ | GitHub upload instructions |

## Evaluation scope

- The experiment covers one connected network at three closely spaced load levels, a fixed clearing time, and a 10-s reference horizon.
- Feature selection precedes training CV, so gain ranking uses training-fold holdout labels and can make CV scores optimistic. Validation and test labels are excluded from feature selection.
- Per-run solver convergence logs are unavailable. Two original traces independently reproduce the exported features and labels.
- Example traces belong to training contingencies.
- Observation-window duration excludes communication, feature extraction, and inference time.

## People

Ranasinghe R. A. L. S.  and Dilhara P. H. G. D. 

Supervisor — Prof. W. D. Prasad, Department of Electrical Engineering, University of Moratuwa, Sri Lanka.

Prepared for EE4750, Data Analytics in Power Systems. The conference-style paper is included as a project report.

## References

T. Chen and C. Guestrin, “XGBoost: A Scalable Tree Boosting System,” 2016. DOI 10.1145/2939672.2939785.

J. Kennedy and R. Eberhart, “Particle swarm optimization,” 1995. DOI 10.1109/ICNN.1995.488968.

Additional references appear in the included paper.

## Reuse

The project authors have not selected a repository-wide reuse license. Contact the authors about reuse. PSS/E is third-party software with its own licensing requirements.

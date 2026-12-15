"""Explainable AI Early-Stage Cost Forecasting Engine using scikit-learn.

TRANSPARENCY DISCLOSURE:
This module uses a clearly labelled synthetic/normative residential benchmark dataset
(data/residential_benchmark_cost_data.csv) derived from Indian plinth-area and structural
cost norms — NOT historical contractor ledger records. It is designed strictly for
early-stage feasibility budgeting and comparative cost sensitivity, never to approve
structural designs or replace detailed IS 1200 BOQ measurements.
"""

import csv
from dataclasses import dataclass
import math
from pathlib import Path
from typing import Optional

import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from calculations import safe_float, safe_int

BASE_DIR = Path(__file__).resolve().parent
BENCHMARK_CSV_PATH = BASE_DIR / "data" / "residential_benchmark_cost_data.csv"

FOUNDATION_TYPES = ("Isolated Footing", "Raft / Mat", "Pile Foundation")
FINISH_GRADES = ("Economy", "Standard", "Premium")

DATASET_DISCLOSURE = (
    "Prototype Benchmark Dataset Notice: Trained on 240 clearly labelled normative benchmark "
    "residential samples (derived from plinth-area & material-index cost norms), NOT private "
    "contractor project history. Intended for early-stage budgeting only; detailed BOQ "
    "measurements govern final estimation."
)

NUMERIC_FEATURES = [
    "total_built_up_area_m2",
    "floors",
    "location_cost_index",
    "cement_price_index",
    "steel_price_index",
]
CATEGORICAL_FEATURES = ["foundation_type", "finish_grade"]


def ensure_benchmark_dataset(csv_path: Path = BENCHMARK_CSV_PATH) -> Path:
    """Generate the documented residential benchmark dataset deterministically if missing."""
    if csv_path.exists():
        return csv_path

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(2026)

    finish_base_rate = {"Economy": 15500.0, "Standard": 18500.0, "Premium": 23500.0}
    foundation_mult = {"Isolated Footing": 1.00, "Raft / Mat": 1.08, "Pile Foundation": 1.18}

    rows = []
    for _ in range(240):
        floors = int(rng.integers(1, 7))
        floor_area = float(rng.uniform(55.0, 200.0))
        total_area = round(floors * floor_area, 2)
        loc_idx = round(float(rng.uniform(0.85, 1.25)), 3)
        foundation = str(rng.choice(FOUNDATION_TYPES, p=[0.65, 0.22, 0.13]))
        finish = str(rng.choice(FINISH_GRADES, p=[0.25, 0.50, 0.25]))
        cem_idx = round(float(rng.uniform(0.85, 1.25)), 3)
        stl_idx = round(float(rng.uniform(0.85, 1.25)), 3)

        # Normative cost structure (~18% cement sensitivity, ~22% steel sensitivity, ~3% per extra floor)
        base_rate = finish_base_rate[finish]
        floor_factor = 1.0 + 0.03 * (floors - 1)
        material_factor = 0.60 + 0.18 * cem_idx + 0.22 * stl_idx
        normative_total = (
            total_area
            * base_rate
            * loc_idx
            * foundation_mult[foundation]
            * floor_factor
            * material_factor
        )
        # Add realistic +/- 3.5% site/specification noise
        noisy_total = round(float(normative_total * rng.normal(1.0, 0.035)), 2)
        rows.append(
            [
                total_area,
                floors,
                loc_idx,
                foundation,
                finish,
                cem_idx,
                stl_idx,
                max(noisy_total, 100_000.0),
            ]
        )

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(NUMERIC_FEATURES[:3] + CATEGORICAL_FEATURES + NUMERIC_FEATURES[3:] + ["total_cost_inr"])
        writer.writerows(rows)

    return csv_path


@dataclass
class TrainedForecastSuite:
    models: dict[str, Pipeline]
    metrics: list[dict]
    best_model_name: str
    train_count: int
    test_count: int
    dataset_path: str


_CACHED_SUITE: Optional[TrainedForecastSuite] = None


def get_trained_forecast_suite(csv_path: Path = BENCHMARK_CSV_PATH) -> TrainedForecastSuite:
    """Load the benchmark CSV, split 80/20, train 3 regression models, and compute test metrics."""
    global _CACHED_SUITE
    if _CACHED_SUITE is not None and str(csv_path) == _CACHED_SUITE.dataset_path:
        return _CACHED_SUITE

    path = ensure_benchmark_dataset(csv_path)
    records = []
    with path.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            records.append(
                {
                    "total_built_up_area_m2": float(row["total_built_up_area_m2"]),
                    "floors": int(row["floors"]),
                    "location_cost_index": float(row["location_cost_index"]),
                    "foundation_type": row["foundation_type"],
                    "finish_grade": row["finish_grade"],
                    "cement_price_index": float(row["cement_price_index"]),
                    "steel_price_index": float(row["steel_price_index"]),
                    "total_cost_inr": float(row["total_cost_inr"]),
                }
            )

    # Build structured numpy feature arrays for sklearn ColumnTransformer without needing pandas
    feature_cols = NUMERIC_FEATURES + CATEGORICAL_FEATURES
    X_rows = [[r[c] for c in feature_cols] for r in records]
    y_vals = np.array([r["total_cost_inr"] for r in records], dtype=float)

    X_train_raw, X_test_raw, y_train, y_test = train_test_split(
        X_rows, y_vals, test_size=0.20, random_state=42
    )

    def _to_arrays(rows_list):
        num_arr = np.array(
            [[float(r[i]) for i in range(len(NUMERIC_FEATURES))] for r in rows_list],
            dtype=float,
        )
        cat_arr = np.array(
            [[str(r[len(NUMERIC_FEATURES) + j]) for j in range(len(CATEGORICAL_FEATURES))] for r in rows_list],
            dtype=object,
        )
        return np.hstack([num_arr, cat_arr])

    X_train = _to_arrays(X_train_raw)
    X_test = _to_arrays(X_test_raw)

    num_idx = list(range(len(NUMERIC_FEATURES)))
    cat_idx = list(range(len(NUMERIC_FEATURES), len(feature_cols)))

    def _make_preprocessor():
        return ColumnTransformer(
            transformers=[
                ("num", StandardScaler(), num_idx),
                (
                    "cat",
                    OneHotEncoder(
                        categories=[list(FOUNDATION_TYPES), list(FINISH_GRADES)],
                        handle_unknown="ignore",
                        sparse_output=False,
                    ),
                    cat_idx,
                ),
            ]
        )

    monotonic_cst = [1] * len(NUMERIC_FEATURES) + [0] * (len(FOUNDATION_TYPES) + len(FINISH_GRADES))

    specs = {
        "Ridge Regression": Ridge(alpha=5.0),
        "Random Forest": RandomForestRegressor(n_estimators=120, random_state=42, monotonic_cst=monotonic_cst),
        "Gradient Boosting": HistGradientBoostingRegressor(
            max_iter=150,
            min_samples_leaf=5,
            max_depth=4,
            random_state=42,
            monotonic_cst=monotonic_cst,
        ),
    }

    trained_models: dict[str, Pipeline] = {}
    metrics_list: list[dict] = []

    for name, est in specs.items():
        pipe = Pipeline([("prep", _make_preprocessor()), ("model", est)])
        pipe.fit(X_train, y_train)
        preds = pipe.predict(X_test)
        mae = round(float(mean_absolute_error(y_test, preds)), 2)
        rmse = round(float(root_mean_squared_error(y_test, preds)), 2)
        r2 = round(float(r2_score(y_test, preds)), 4)
        trained_models[name] = pipe
        metrics_list.append(
            {
                "model_name": name,
                "test_mae": mae,
                "test_rmse": rmse,
                "test_r2": r2,
            }
        )

    metrics_list.sort(key=lambda m: m["test_rmse"])
    best_name = metrics_list[0]["model_name"]

    suite = TrainedForecastSuite(
        models=trained_models,
        metrics=metrics_list,
        best_model_name=best_name,
        train_count=len(X_train),
        test_count=len(X_test),
        dataset_path=str(path),
    )
    if str(csv_path) == str(BENCHMARK_CSV_PATH):
        _CACHED_SUITE = suite
    return suite


def _row_to_feature_array(
    total_area_m2: float,
    floors: int,
    location_index: float,
    foundation_type: str,
    finish_grade: str,
    cement_index: float,
    steel_index: float,
) -> np.ndarray:
    return np.array(
        [
            [
                float(total_area_m2),
                float(floors),
                float(location_index),
                float(cement_index),
                float(steel_index),
                str(foundation_type),
                str(finish_grade),
            ]
        ],
        dtype=object,
    )


def predict_project_cost(
    *,
    total_built_up_area_m2,
    floors,
    location_cost_index=1.0,
    foundation_type="Isolated Footing",
    finish_grade="Standard",
    cement_price_index=1.0,
    steel_price_index=1.0,
    model_name: Optional[str] = None,
    boq_grand_total: float = 0.0,
) -> dict:
    """Run explainable ML early-stage cost forecast with uncertainty interval and sensitivity."""
    area = safe_float(total_built_up_area_m2, "Total built-up area (m²)", min_value=10.0, max_value=50000.0)
    fl = safe_int(floors, "Floors", min_value=1, max_value=200)
    loc_idx = safe_float(location_cost_index, "Location cost index", min_value=0.5, max_value=2.0)
    cem_idx = safe_float(cement_price_index, "Cement price index", min_value=0.5, max_value=2.0)
    stl_idx = safe_float(steel_price_index, "Steel price index", min_value=0.5, max_value=2.0)

    if foundation_type not in FOUNDATION_TYPES:
        raise ValueError(f"Foundation type must be one of: {', '.join(FOUNDATION_TYPES)}.")
    if finish_grade not in FINISH_GRADES:
        raise ValueError(f"Finish grade must be one of: {', '.join(FINISH_GRADES)}.")

    suite = get_trained_forecast_suite()
    chosen_name = model_name if model_name in suite.models else suite.best_model_name
    model = suite.models[chosen_name]
    chosen_metrics = next(m for m in suite.metrics if m["model_name"] == chosen_name)

    X_query = _row_to_feature_array(area, fl, loc_idx, foundation_type, finish_grade, cem_idx, stl_idx)
    pred_total = round(float(model.predict(X_query)[0]), 2)
    pred_total = max(pred_total, 0.0)
    pred_per_sqm = round(pred_total / area, 2)

    half_band = round(1.96 * chosen_metrics["test_rmse"], 2)
    lower_bound = round(max(0.0, pred_total - half_band), 2)
    upper_bound = round(pred_total + half_band, 2)

    # Factor explanations via single-feature perturbation relative to neutral reference
    X_ref = _row_to_feature_array(area, 1, 1.0, "Isolated Footing", "Standard", 1.0, 1.0)
    ref_cost = float(model.predict(X_ref)[0])

    factors = []
    perturbations = [
        ("Storeys (height effect)", _row_to_feature_array(area, fl, 1.0, "Isolated Footing", "Standard", 1.0, 1.0), f"{fl} floor(s)"),
        ("Location Cost Index", _row_to_feature_array(area, 1, loc_idx, "Isolated Footing", "Standard", 1.0, 1.0), f"{loc_idx:.2f}×"),
        ("Foundation Type", _row_to_feature_array(area, 1, 1.0, foundation_type, "Standard", 1.0, 1.0), foundation_type),
        ("Finish Grade", _row_to_feature_array(area, 1, 1.0, "Isolated Footing", finish_grade, 1.0, 1.0), finish_grade),
        ("Cement Price Index", _row_to_feature_array(area, 1, 1.0, "Isolated Footing", "Standard", cem_idx, 1.0), f"{cem_idx:.2f}×"),
        ("Steel Price Index", _row_to_feature_array(area, 1, 1.0, "Isolated Footing", "Standard", 1.0, stl_idx), f"{stl_idx:.2f}×"),
    ]
    for label, x_p, setting in perturbations:
        delta = round(float(model.predict(x_p)[0]) - ref_cost, 2)
        factors.append({"factor": label, "setting": setting, "impact_inr": delta})

    # What-if analysis for cement & steel price shifts
    material_sensitivity = []
    for pct in (-15, -5, 0, 10, 20):
        mult = 1.0 + pct / 100.0
        c_val = round(float(model.predict(_row_to_feature_array(area, fl, loc_idx, foundation_type, finish_grade, cem_idx * mult, stl_idx))[0]), 2)
        s_val = round(float(model.predict(_row_to_feature_array(area, fl, loc_idx, foundation_type, finish_grade, cem_idx, stl_idx * mult))[0]), 2)
        both_val = round(float(model.predict(_row_to_feature_array(area, fl, loc_idx, foundation_type, finish_grade, cem_idx * mult, stl_idx * mult))[0]), 2)
        material_sensitivity.append(
            {
                "pct_change": pct,
                "cement_only_total": c_val,
                "steel_only_total": s_val,
                "both_materials_total": both_val,
            }
        )

    boq_diff = round(boq_grand_total - pred_total, 2) if boq_grand_total > 0 else None
    boq_diff_pct = round((boq_diff / pred_total) * 100.0, 2) if (boq_diff is not None and pred_total > 0) else None
    extrapolation_warning = ""
    if chosen_name in ("Gradient Boosting", "Random Forest") and (area > 1200.0 or fl > 6):
        extrapolation_warning = (
            f"Note: Selected inputs ({area:.2f} m², {fl} floor(s)) exceed the 55–1,200 m² / 1–6 floor normative "
            "training range; tree-based models plateau outside training bounds—select Ridge Regression for larger scales."
        )

    return {
        "selected_model": chosen_name,
        "model_metrics": suite.metrics,
        "chosen_metrics": chosen_metrics,
        "train_count": suite.train_count,
        "test_count": suite.test_count,
        "predicted_total": pred_total,
        "predicted_cost_per_sqm": pred_per_sqm,
        "lower_bound": lower_bound,
        "upper_bound": upper_bound,
        "reference_baseline": round(ref_cost, 2),
        "factors": factors,
        "material_sensitivity": material_sensitivity,
        "boq_grand_total": round(boq_grand_total, 2),
        "boq_minus_ml": boq_diff,
        "boq_diff_pct": boq_diff_pct,
        "extrapolation_warning": extrapolation_warning,
        "disclosure": DATASET_DISCLOSURE,
    }

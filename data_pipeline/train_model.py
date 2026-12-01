"""
XGBoost Abuse Detection Model Trainer for Project Prahari
Trains a regularized classifier (L1/L2, min_child_weight, gamma, early stopping,
optional DART tree dropout) using external ground-truth actor labels and IP-disjoint
StratifiedGroupKFold cross-validation, then calibrates decision thresholds from the
precision-recall curve for live two-tier gateway mitigation.
"""

import argparse
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.metrics import (
    classification_report,
    confusion_matrix,
    precision_recall_curve,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedGroupKFold, train_test_split

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

FEATURE_COLUMNS = [
    'status',
    'size',
    'hour',
    'url_depth',
    'has_query',
    'is_static',
    'ua_length',
    'is_bot_ua',
    'is_mobile_ua',
    'request_velocity',
    'requests_per_ip',
    'ip_4xx_ratio',
    'ip_404_ratio',
    'url_path_entropy',
]


def load_and_prepare_data(
    csv_path: str,
    labels_path: Optional[str] = None,
) -> Tuple[pd.DataFrame, pd.Series, Optional[pd.Series]]:
    logger.info(f"Loading dataset from {csv_path}")
    df = pd.read_csv(csv_path)

    if 'is_bot' in df.columns:
        y = df['is_bot'].astype(int)
    elif labels_path is not None:
        logger.info(f"Merging ground-truth actor labels from {labels_path}")
        labels_df = pd.read_csv(labels_path)
        if 'ip' not in labels_df.columns or 'is_bot' not in labels_df.columns:
            raise ValueError(f"Labels CSV {labels_path} must contain 'ip' and 'is_bot' columns.")
        if 'ip' not in df.columns:
            raise ValueError(f"Dataset CSV {csv_path} must contain 'ip' column to join labels.")

        labels_df = labels_df[['ip', 'is_bot']].drop_duplicates(subset=['ip'])
        df = df.merge(labels_df, on='ip', how='inner')
        if df.empty:
            raise ValueError("No rows matched between dataset IPs and labels CSV.")
        y = df['is_bot'].astype(int)
    else:
        raise ValueError(
            "Ground-truth labels required: include an 'is_bot' column in the CSV or pass --labels <path>."
        )

    logger.info(
        f"Dataset summary: Total={len(df)}, Benign={sum(y == 0)} ({sum(y == 0)/len(df):.1%}), "
        f"Bot/Abuse={sum(y == 1)} ({sum(y == 1)/len(df):.1%})"
    )

    available_features = [col for col in FEATURE_COLUMNS if col in df.columns]
    missing_features = set(FEATURE_COLUMNS) - set(available_features)
    if missing_features:
        logger.warning(f"Missing expected features, creating defaults for: {missing_features}")
        for col in missing_features:
            df[col] = 0

    X = df[FEATURE_COLUMNS].copy()
    for col in FEATURE_COLUMNS:
        if X[col].isnull().any():
            X[col] = X[col].fillna(X[col].median())

    groups = df['ip'] if 'ip' in df.columns else None
    return X, y, groups


def split_dataset(
    X: pd.DataFrame,
    y: pd.Series,
    groups: Optional[pd.Series],
    test_size: float = 0.2,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
    if groups is not None and groups.nunique() >= 5:
        n_splits = max(2, min(10, int(round(1.0 / test_size))))
        splitter = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=42)
        train_idx, test_idx = next(splitter.split(X, y, groups))
        logger.info(
            f"Using IP-disjoint StratifiedGroupKFold split: "
            f"Train IPs={groups.iloc[train_idx].nunique()}, Test IPs={groups.iloc[test_idx].nunique()}"
        )
        return X.iloc[train_idx], X.iloc[test_idx], y.iloc[train_idx], y.iloc[test_idx]

    return train_test_split(X, y, test_size=test_size, random_state=42, stratify=y)


def build_xgb_classifier(
    scale_pos_weight: float,
    booster: str = "gbtree",
    use_early_stopping: bool = True,
) -> xgb.XGBClassifier:
    params: Dict[str, Any] = {
        "n_estimators": 300,
        "max_depth": 4,
        "learning_rate": 0.06,
        "subsample": 0.8,
        "colsample_bytree": 0.75,
        "reg_alpha": 2.0,
        "reg_lambda": 8.0,
        "min_child_weight": 8,
        "gamma": 0.5,
        "scale_pos_weight": scale_pos_weight,
        "booster": booster,
        "eval_metric": "logloss",
        "random_state": 42,
    }
    if booster == "dart":
        params["rate_drop"] = 0.1
        params["skip_drop"] = 0.5
    elif use_early_stopping:
        params["early_stopping_rounds"] = 20

    return xgb.XGBClassifier(**params)


def cross_validate_model(
    X: pd.DataFrame,
    y: pd.Series,
    groups: Optional[pd.Series],
    booster: str = "gbtree",
    n_splits: int = 5,
) -> Dict[str, Any]:
    """Run IP-disjoint StratifiedGroupKFold CV to verify generalization across unseen IPs."""
    if groups is None or groups.nunique() < n_splits:
        return {}

    splitter = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=42)
    fold_aucs: List[float] = []
    oof_probs = np.zeros(len(y), dtype=np.float64)

    for fold_idx, (tr_idx, val_idx) in enumerate(splitter.split(X, y, groups), start=1):
        X_tr, X_val = X.iloc[tr_idx], X.iloc[val_idx]
        y_tr, y_val = y.iloc[tr_idx], y.iloc[val_idx]
        spw = sum(y_tr == 0) / max(sum(y_tr == 1), 1)

        clf = build_xgb_classifier(spw, booster=booster, use_early_stopping=(booster == "gbtree"))
        clf.fit(X_tr, y_tr, eval_set=[(X_val, y_val)], verbose=False)
        probs = clf.predict_proba(X_val)[:, 1]
        oof_probs[val_idx] = probs
        auc = roc_auc_score(y_val, probs)
        fold_aucs.append(float(auc))
        logger.info(f"CV Fold {fold_idx}/{n_splits}: ROC-AUC={auc:.4f}")

    return {
        "cv_folds": n_splits,
        "cv_roc_auc_mean": float(np.mean(fold_aucs)),
        "cv_roc_auc_std": float(np.std(fold_aucs)),
        "oof_probs": oof_probs,
    }


def calibrate_thresholds(y_true: pd.Series, y_prob: np.ndarray) -> Tuple[float, float]:
    """
    Derive two data-driven decision thresholds from the Precision-Recall curve:
      1. async_threshold: maximizes F1 subject to Precision >= 0.98 (low false positives).
      2. inline_threshold: high-confidence pre-request block threshold (Precision >= 0.995, >= 0.85).
    """
    precisions, recalls, thresholds = precision_recall_curve(y_true, y_prob)
    if len(thresholds) == 0:
        return 0.5, 0.90

    # Align arrays: precisions/recalls have length len(thresholds) + 1
    p = precisions[:-1]
    r = recalls[:-1]
    f1 = np.where((p + r) > 0, 2 * p * r / (p + r), 0.0)

    valid_async = np.where(p >= 0.98)[0]
    if len(valid_async) > 0:
        best_idx = valid_async[int(np.argmax(f1[valid_async]))]
    else:
        best_idx = int(np.argmax(f1))
    async_threshold = float(np.clip(thresholds[best_idx], 0.35, 0.85))

    valid_inline = np.where(p >= 0.995)[0]
    if len(valid_inline) > 0:
        inline_idx = valid_inline[int(np.argmax(r[valid_inline]))]
        inline_threshold = float(np.clip(thresholds[inline_idx], 0.85, 0.98))
    else:
        inline_threshold = 0.92

    inline_threshold = max(inline_threshold, round(async_threshold + 0.15, 4))
    inline_threshold = float(min(inline_threshold, 0.98))
    return round(async_threshold, 4), round(inline_threshold, 4)


def train_xgboost_model(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    booster: str = "gbtree",
) -> xgb.XGBClassifier:
    logger.info(f"Training Regularized XGBoost Classifier (booster={booster})...")

    neg_count = sum(y_train == 0)
    pos_count = sum(y_train == 1)
    scale_pos_weight = neg_count / max(pos_count, 1)

    model = build_xgb_classifier(
        scale_pos_weight=scale_pos_weight,
        booster=booster,
        use_early_stopping=(booster == "gbtree"),
    )

    model.fit(
        X_train,
        y_train,
        eval_set=[(X_train, y_train), (X_test, y_test)],
        verbose=False,
    )
    logger.info("Model training completed.")
    return model


def evaluate_model(
    model: xgb.XGBClassifier,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    threshold: float = 0.5,
) -> Dict[str, Any]:
    logger.info(f"Evaluating model performance on test set (threshold={threshold:.4f})...")
    y_prob = model.predict_proba(X_test)[:, 1]
    y_pred = (y_prob >= threshold).astype(int)

    report = classification_report(y_test, y_pred, target_names=['Benign', 'Bot/Abuse'], output_dict=True)
    auc = roc_auc_score(y_test, y_prob)
    cm = confusion_matrix(y_test, y_pred)

    print("\n" + "=" * 50)
    print("           MODEL EVALUATION REPORT")
    print("=" * 50)
    print(classification_report(y_test, y_pred, target_names=['Benign', 'Bot/Abuse']))
    print(f"ROC-AUC Score: {auc:.4f} (threshold={threshold:.4f})")
    print("\nConfusion Matrix:")
    print(f"  TN (Benign correctly identified): {cm[0][0]}")
    print(f"  FP (Benign falsely blocked):      {cm[0][1]}")
    print(f"  FN (Bot missed):                  {cm[1][0]}")
    print(f"  TP (Bot correctly caught):        {cm[1][1]}")

    print("\nFeature Importances:")
    importances = model.feature_importances_
    sorted_idx = np.argsort(importances)[::-1]
    for idx in sorted_idx:
        print(f"  - {FEATURE_COLUMNS[idx]:<20}: {importances[idx]:.4f}")
    print("=" * 50 + "\n")

    return {
        "roc_auc": float(auc),
        "threshold": float(threshold),
        "classification_report": report,
        "confusion_matrix": cm.tolist(),
        "feature_importances": {FEATURE_COLUMNS[i]: float(importances[i]) for i in sorted_idx},
    }


def export_artifacts(
    model: xgb.XGBClassifier,
    output_dir: str,
    metrics: Dict[str, Any],
    threshold: float,
    inline_threshold: float,
) -> None:
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    json_model_path = out_path / "xgboost_abuse_model.json"
    pkl_model_path = out_path / "xgboost_abuse_model.pkl"
    metadata_path = out_path / "feature_metadata.json"
    metrics_path = out_path / "evaluation_metrics.json"

    model.save_model(str(json_model_path))
    logger.info(f"Saved native model to {json_model_path}")

    joblib.dump(model, str(pkl_model_path))
    logger.info(f"Saved pickle model to {pkl_model_path}")

    metadata = {
        "model_type": "XGBClassifier",
        "feature_columns": FEATURE_COLUMNS,
        "num_features": len(FEATURE_COLUMNS),
        "target_classes": {0: "Benign", 1: "Bot/Abuse"},
        "threshold": threshold,
        "inline_threshold": inline_threshold,
        "min_requests_for_block": 3,
    }
    with open(metadata_path, 'w', encoding='utf-8') as f:
        json.dump(metadata, f, indent=2)
    logger.info(f"Saved feature metadata to {metadata_path}")

    with open(metrics_path, 'w', encoding='utf-8') as f:
        json.dump(metrics, f, indent=2)
    logger.info(f"Saved metrics to {metrics_path}")


def main(
    data_path: str,
    output_dir: str,
    test_size: float = 0.2,
    labels_path: Optional[str] = None,
    booster: str = "gbtree",
) -> None:
    X, y, groups = load_and_prepare_data(data_path, labels_path=labels_path)

    cv_results = cross_validate_model(X, y, groups, booster=booster, n_splits=5)
    if "oof_probs" in cv_results:
        async_threshold, inline_threshold = calibrate_thresholds(y, cv_results.pop("oof_probs"))
    else:
        async_threshold, inline_threshold = 0.5, 0.90

    logger.info(
        f"Calibrated decision thresholds from PR curve: "
        f"async_threshold={async_threshold}, inline_threshold={inline_threshold}"
    )

    X_train, X_test, y_train, y_test = split_dataset(X, y, groups, test_size=test_size)
    logger.info(f"Split data: Train={len(X_train)} samples, Test={len(X_test)} samples")

    model = train_xgboost_model(X_train, y_train, X_test, y_test, booster=booster)
    metrics = evaluate_model(model, X_test, y_test, threshold=async_threshold)
    metrics["inline_threshold"] = inline_threshold
    if cv_results:
        metrics["cross_validation"] = cv_results

    export_artifacts(model, output_dir, metrics, threshold=async_threshold, inline_threshold=inline_threshold)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train Regularized XGBoost Abuse Detection Model for Prahari")
    parser.add_argument("data", help="Path to processed CSV dataset")
    parser.add_argument("--labels", default=None, help="Path to ground-truth actor labels CSV (ip,is_bot)")
    parser.add_argument("--output-dir", default="models", help="Directory to save model artifacts")
    parser.add_argument("--test-size", type=float, default=0.2, help="Validation test split ratio")
    parser.add_argument("--booster", choices=["gbtree", "dart"], default="gbtree", help="XGBoost booster type")

    args = parser.parse_args()
    main(args.data, args.output_dir, args.test_size, labels_path=args.labels, booster=args.booster)

from pathlib import Path
import pytest

from data_pipeline.generate_sample_logs import generate_apache_access_logs
from data_pipeline.log_parser import process_logs
from data_pipeline.train_model import (
    FEATURE_COLUMNS,
    build_xgb_classifier,
    calibrate_thresholds,
    load_and_prepare_data,
    split_dataset,
)


def test_external_labels_required_and_ip_disjoint_split(tmp_path: Path):
    raw_log = tmp_path / "sample.log"
    labels_csv = tmp_path / "sample_labels.csv"
    processed_csv = tmp_path / "processed.csv"

    generate_apache_access_logs(str(raw_log), num_records=400, labels_file=str(labels_csv), seed=7)
    process_logs(str(raw_log), str(processed_csv), "apache_access", chunk_size=150)

    with pytest.raises(ValueError, match="Ground-truth labels required"):
        load_and_prepare_data(str(processed_csv))

    X, y, groups = load_and_prepare_data(str(processed_csv), labels_path=str(labels_csv))
    assert list(X.columns) == FEATURE_COLUMNS
    assert set(y.unique()).issubset({0, 1})
    assert groups is not None

    X_train, X_test, y_train, y_test = split_dataset(X, y, groups, test_size=0.2)
    train_ips = set(groups.loc[X_train.index])
    test_ips = set(groups.loc[X_test.index])
    assert train_ips.isdisjoint(test_ips)
    assert len(y_train) + len(y_test) == len(y)


def test_regularization_params_and_threshold_calibration():
    gbtree = build_xgb_classifier(scale_pos_weight=4.0, booster="gbtree")
    assert gbtree.max_depth == 4
    assert gbtree.reg_alpha == 2.0
    assert gbtree.reg_lambda == 8.0
    assert gbtree.min_child_weight == 8
    assert gbtree.gamma == 0.5
    assert gbtree.early_stopping_rounds == 20

    dart = build_xgb_classifier(scale_pos_weight=4.0, booster="dart")
    assert dart.booster == "dart"
    assert dart.get_params()["rate_drop"] == 0.1

    import numpy as np
    import pandas as pd

    y_true = pd.Series([0, 0, 0, 0, 1, 1, 1, 1])
    y_prob = np.array([0.05, 0.1, 0.2, 0.4, 0.72, 0.85, 0.94, 0.99])
    async_t, inline_t = calibrate_thresholds(y_true, y_prob)
    assert 0.35 <= async_t <= 0.85
    assert inline_t >= async_t + 0.15


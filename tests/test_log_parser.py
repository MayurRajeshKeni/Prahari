import json
from pathlib import Path
import pandas as pd
import pytest

from data_pipeline import log_parser
from data_pipeline.log_parser import (
    CheckpointManager,
    IPStateTracker,
    WriteAheadLog,
    process_logs,
    read_logs_chunked,
)


def _make_apache_access_lines(count: int, start_second: int = 0) -> list[str]:
    lines = []
    for i in range(count):
        sec = (start_second + i) % 60
        minute = ((start_second + i) // 60) % 60
        hour = 8 + ((start_second + i) // 3600) % 12
        ip = f"192.168.1.{(i % 5) + 10}"
        ua = "curl/8.4.0" if i % 3 == 0 else "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
        lines.append(
            f'{ip} - - [20/Aug/2026:{hour:02d}:{minute:02d}:{sec:02d} +0000] '
            f'"GET /api/v1/items?id={i} HTTP/1.1" 200 {500 + i} "-" "{ua}"\n'
        )
    return lines


def test_read_logs_chunked_backward_compatible(tmp_path: Path):
    log_file = tmp_path / "access.log"
    log_file.write_text("".join(_make_apache_access_lines(7)), encoding="utf-8")

    chunks = list(read_logs_chunked(str(log_file), "apache_access", chunk_size=3))
    assert [len(c) for c in chunks] == [3, 3, 1]
    assert all(isinstance(c, pd.DataFrame) for c in chunks)


def test_streaming_process_logs_multi_format(tmp_path: Path):
    access_log = tmp_path / "access.log"
    access_csv = tmp_path / "access.csv"
    access_log.write_text("".join(_make_apache_access_lines(15)), encoding="utf-8")

    ckpt = process_logs(str(access_log), str(access_csv), "apache_access", chunk_size=4)
    assert ckpt.status == "completed"
    assert ckpt.total_rows == 15
    assert ckpt.chunks_processed == 4

    df = pd.read_csv(access_csv)
    assert len(df) == 15
    assert "request_velocity" in df.columns
    assert not (tmp_path / "access.csv.wal.jsonl").exists()
    assert (tmp_path / "access.csv.ckpt.json").exists()

    # Verify apache_error and linux formats also stream cleanly
    err_log = tmp_path / "error.log"
    err_csv = tmp_path / "error.csv"
    err_log.write_text(
        "[Thu Aug 20 08:00:01 2026] [error] Connection refused\n"
        "[Thu Aug 20 08:00:02 2026] [warn] Slow upstream response\n",
        encoding="utf-8",
    )
    err_ckpt = process_logs(str(err_log), str(err_csv), "apache_error", chunk_size=1)
    assert err_ckpt.total_rows == 2
    assert len(pd.read_csv(err_csv)) == 2

    sys_log = tmp_path / "linux.log"
    sys_csv = tmp_path / "linux.csv"
    sys_log.write_text(
        "Aug 20 08:00:01 web-01 kernel: CPU0: Core temperature above threshold\n"
        "Aug 20 08:00:02 web-01 sshd: Accepted publickey for admin\n",
        encoding="utf-8",
    )
    sys_ckpt = process_logs(str(sys_log), str(sys_csv), "linux", chunk_size=1)
    assert sys_ckpt.total_rows == 2
    assert len(pd.read_csv(sys_csv)) == 2


def test_checkpoint_and_wal_resume_after_crash(tmp_path: Path, monkeypatch):
    log_file = tmp_path / "access.log"
    log_file.write_text("".join(_make_apache_access_lines(25)), encoding="utf-8")

    baseline_csv = tmp_path / "baseline.csv"
    process_logs(str(log_file), str(baseline_csv), "apache_access", chunk_size=5)
    baseline_text = baseline_csv.read_text(encoding="utf-8")

    crash_csv = tmp_path / "crashed.csv"
    real_apply = log_parser._apply_payload_to_output
    call_count = 0

    def crash_on_fourth_chunk(output_path: Path, offset: int, payload: str) -> int:
        nonlocal call_count
        call_count += 1
        if call_count == 4:
            # Simulate sudden process crash after WAL WRITE_CHUNK was persisted,
            # leaving a torn partial write in the CSV before COMMIT/checkpoint.
            with open(output_path, "r+b") as f:
                f.seek(offset)
                f.write(b"192.168.1.99,CORRUPT_PARTIAL_LINE")
                f.flush()
            raise RuntimeError("Simulated power loss mid-CSV write")
        return real_apply(output_path, offset, payload)

    monkeypatch.setattr(log_parser, "_apply_payload_to_output", crash_on_fourth_chunk)

    with pytest.raises(RuntimeError, match="Simulated power loss"):
        process_logs(
            str(log_file),
            str(crash_csv),
            "apache_access",
            chunk_size=5,
            checkpoint_interval=2,
        )

    # Restore normal apply and resume
    monkeypatch.setattr(log_parser, "_apply_payload_to_output", real_apply)

    resumed_ckpt = process_logs(
        str(log_file),
        str(crash_csv),
        "apache_access",
        chunk_size=5,
        resume=True,
        checkpoint_interval=2,
    )

    assert resumed_ckpt.status == "completed"
    assert resumed_ckpt.total_rows == 25
    assert crash_csv.read_text(encoding="utf-8") == baseline_text


def test_wal_corrupted_tail_discarded_safely(tmp_path: Path):
    log_file = tmp_path / "access.log"
    log_file.write_text("".join(_make_apache_access_lines(10)), encoding="utf-8")

    out_csv = tmp_path / "out.csv"
    wal_file = tmp_path / "out.csv.wal.jsonl"
    ckpt_file = tmp_path / "out.csv.ckpt.json"

    # First process 5 rows by running on 5-line file, or simulate 1 committed chunk
    baseline_csv = tmp_path / "baseline.csv"
    process_logs(str(log_file), str(baseline_csv), "apache_access", chunk_size=5)

    # Run 5 lines first to get a valid partial CSV + checkpoint state
    first_half = tmp_path / "first.log"
    first_half.write_text("".join(_make_apache_access_lines(5)), encoding="utf-8")
    state = process_logs(str(first_half), str(out_csv), "apache_access", chunk_size=5)

    # Point checkpoint to the full 10-line log and mark in_progress
    state.input_path = str(log_file)
    state.status = "in_progress"
    CheckpointManager(ckpt_file).save(state)

    # Append a corrupted/torn WAL record (bad CRC32 + partial JSON line)
    wal = WriteAheadLog(wal_file)
    wal.append_write_record(
        lsn=state.last_lsn + 1,
        chunk_index=1,
        input_start_offset=state.input_offset,
        input_end_offset=log_file.stat().st_size,
        output_offset=state.output_offset,
        row_count=5,
        columns=state.columns,
        payload="corrupted",
    )
    # Tamper CRC and add a truncated JSON tail
    raw_lines = wal_file.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(raw_lines[0])
    tampered["crc32"] = 0
    wal_file.write_text(json.dumps(tampered) + "\n" + '{"lsn": 99, "op": "WRITE_', encoding="utf-8")

    final_state = process_logs(str(log_file), str(out_csv), "apache_access", chunk_size=5, resume=True)
    assert final_state.status == "completed"
    assert final_state.total_rows == 10
    assert out_csv.read_text(encoding="utf-8") == baseline_csv.read_text(encoding="utf-8")


def test_resume_tails_newly_appended_logs(tmp_path: Path):
    log_file = tmp_path / "access.log"
    out_csv = tmp_path / "out.csv"

    lines = _make_apache_access_lines(12)
    log_file.write_text("".join(lines[:7]), encoding="utf-8")

    state1 = process_logs(str(log_file), str(out_csv), "apache_access", chunk_size=5)
    assert state1.total_rows == 7
    assert state1.status == "completed"

    # Re-running with --resume when nothing changed is a no-op
    state_noop = process_logs(str(log_file), str(out_csv), "apache_access", chunk_size=5, resume=True)
    assert state_noop.total_rows == 7

    # Append 5 new lines and resume
    with open(log_file, "a", encoding="utf-8") as f:
        f.write("".join(lines[7:]))

    state2 = process_logs(str(log_file), str(out_csv), "apache_access", chunk_size=5, resume=True)
    assert state2.total_rows == 12
    df = pd.read_csv(out_csv)
    assert len(df) == 12


def test_resume_rejects_mismatched_type_or_shrunken_input(tmp_path: Path):
    log_file = tmp_path / "access.log"
    out_csv = tmp_path / "out.csv"
    log_file.write_text("".join(_make_apache_access_lines(6)), encoding="utf-8")

    process_logs(str(log_file), str(out_csv), "apache_access", chunk_size=3)

    with pytest.raises(ValueError, match="log_type"):
        process_logs(str(log_file), str(out_csv), "linux", chunk_size=3, resume=True)

    # Truncate log file to simulate rotation/shrink
    log_file.write_text("".join(_make_apache_access_lines(1)), encoding="utf-8")
    with pytest.raises(ValueError, match="shrank"):
        process_logs(str(log_file), str(out_csv), "apache_access", chunk_size=3, resume=True)


def test_cross_chunk_ip_state_error_ratios_and_url_entropy(tmp_path: Path):
    log_file = tmp_path / "behavioral.log"
    out_csv = tmp_path / "behavioral.csv"

    # IP 10.0.0.1 enumerates unique URLs with 404/403 errors across chunk boundary (chunk_size=2)
    # IP 10.0.0.2 hammers the exact same URL with 200 OK
    lines = [
        '10.0.0.1 - - [20/Aug/2026:08:00:00 +0000] "GET /users?id=1 HTTP/1.1" 404 200 "-" "Mozilla/5.0"\n',
        '10.0.0.2 - - [20/Aug/2026:08:00:01 +0000] "GET /login HTTP/1.1" 200 500 "-" "curl/8.4.0"\n',
        # --- chunk boundary (chunk_size=2) ---
        '10.0.0.1 - - [20/Aug/2026:08:00:02 +0000] "GET /users?id=2 HTTP/1.1" 403 200 "-" "Mozilla/5.0"\n',
        '10.0.0.2 - - [20/Aug/2026:08:00:05 +0000] "GET /login HTTP/1.1" 200 500 "-" "curl/8.4.0"\n',
        # --- chunk boundary ---
        '10.0.0.1 - - [20/Aug/2026:08:00:03 +0000] "GET /users?id=3 HTTP/1.1" 200 200 "-" "Mozilla/5.0"\n',
        '10.0.0.1 - - [20/Aug/2026:08:00:04 +0000] "GET /users?id=4 HTTP/1.1" 404 200 "-" "Mozilla/5.0"\n',
    ]
    log_file.write_text("".join(lines), encoding="utf-8")

    process_logs(str(log_file), str(out_csv), "apache_access", chunk_size=2)
    df = pd.read_csv(out_csv)

    ip1 = df[df["ip"] == "10.0.0.1"].reset_index(drop=True)
    ip2 = df[df["ip"] == "10.0.0.2"].reset_index(drop=True)

    # Cross-chunk request_velocity & cumulative requests_per_ip
    assert list(ip1["requests_per_ip"]) == [1, 2, 3, 4]
    assert list(ip1["request_velocity"]) == [0.0, 2.0, 1.0, 1.0]
    assert list(ip2["requests_per_ip"]) == [1, 2]
    assert list(ip2["request_velocity"]) == [0.0, 4.0]

    # 4xx & 404 ratios per IP across chunks:
    # ip1 statuses: [404, 403, 200, 404] -> 4xx: 1/1, 2/2, 2/3, 3/4; 404: 1/1, 1/2, 1/3, 2/4
    assert ip1.loc[3, "ip_4xx_ratio"] == pytest.approx(0.75)
    assert ip1.loc[3, "ip_404_ratio"] == pytest.approx(0.50)
    assert list(ip2["ip_4xx_ratio"]) == [0.0, 0.0]

    # URL path entropy: sequential ID enumeration (4 distinct URLs -> log2(4) = 2.0 bits)
    # vs hammering /login (0.0 bits)
    assert ip1.loc[3, "url_path_entropy"] == pytest.approx(2.0)
    assert list(ip2["url_path_entropy"]) == [0.0, 0.0]


def test_ip_state_tracker_enforces_lru_bound():
    tracker = IPStateTracker(max_ips=2, url_window=4)
    tracker.record_request("1.1.1.1", 10.0, 200, "/a")
    tracker.record_request("2.2.2.2", 11.0, 200, "/b")
    # Touch 1.1.1.1 so 2.2.2.2 becomes LRU
    tracker.record_request("1.1.1.1", 12.0, 200, "/a")
    # Adding 3.3.3.3 should evict 2.2.2.2
    tracker.record_request("3.3.3.3", 13.0, 200, "/c")

    assert list(tracker._ips.keys()) == ["1.1.1.1", "3.3.3.3"]
    vel, cnt, _, _, _ = tracker.record_request("2.2.2.2", 15.0, 200, "/b")
    assert vel == 0.0
    assert cnt == 1



import argparse
import dataclasses
import json
import logging
import math
import os
import re
import zlib
from collections import Counter, OrderedDict, deque
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pandas as pd

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

CHUNK_SIZE = 10000

APACHE_ACCESS_PATTERN = re.compile(
    r'(?P<ip>\S+) \S+ \S+ \[(?P<timestamp>[^\]]+)\] "(?P<method>\S+) (?P<url>\S+) \S+" (?P<status>\d+) (?P<size>\S+) "(?P<referer>[^"]*)" "(?P<user_agent>[^"]*)"'
)

APACHE_ERROR_PATTERN = re.compile(
    r'\[(?P<timestamp>[^\]]+)\] \[(?P<level>\w+)\] (?P<message>.+)'
)

LINUX_SYSLOG_PATTERN = re.compile(
    r'(?P<timestamp>\w{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})\s+(?P<host>\S+)\s+(?P<service>\S+?):\s*(?P<message>.+)'
)

LOG_PATTERNS = {
    'apache_access': APACHE_ACCESS_PATTERN,
    'apache_error': APACHE_ERROR_PATTERN,
    'linux': LINUX_SYSLOG_PATTERN,
}


@dataclasses.dataclass
class PipelineCheckpoint:
    """Durable checkpoint state persisted atomically after committed chunks."""

    input_path: str
    output_path: str
    log_type: str
    chunk_size: int
    last_lsn: int = 0
    chunks_processed: int = 0
    input_offset: int = 0
    output_offset: int = 0
    total_rows: int = 0
    columns: Optional[List[str]] = None
    ip_state: Optional[Dict[str, Any]] = None
    status: str = "in_progress"


def _shannon_entropy(items: List[str]) -> float:
    """Compute Shannon entropy (in bits) over a window of URL strings."""
    n = len(items)
    if n <= 1:
        return 0.0
    counts = Counter(items)
    entropy = 0.0
    for count in counts.values():
        p = count / n
        entropy -= p * math.log2(p)
    return round(entropy, 6)


class IPStateTracker:
    """
    Bounded-memory (O(1) LRU) per-IP behavioral state tracker across streaming chunks.

    Tracks:
      - Last request timestamp (continuous request_velocity across chunk boundaries)
      - Cumulative requests_per_ip
      - 4xx and 404 response counters (ip_4xx_ratio, ip_404_ratio)
      - Sliding window of recent URLs (url_path_entropy for enumeration detection)
    """

    def __init__(self, max_ips: int = 10000, url_window: int = 64):
        if max_ips < 1:
            raise ValueError(f"max_ips must be >= 1, got {max_ips}")
        if url_window < 1:
            raise ValueError(f"url_window must be >= 1, got {url_window}")
        self.max_ips = max_ips
        self.url_window = url_window
        self._ips: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()

    def record_request(
        self,
        ip: str,
        ts_epoch: float,
        status: Optional[float],
        url: str,
    ) -> Tuple[float, int, float, float, float]:
        entry = self._ips.get(ip)
        if entry is None:
            if len(self._ips) >= self.max_ips:
                self._ips.popitem(last=False)
            entry = {
                "last_ts": None,
                "total_requests": 0,
                "error_4xx": 0,
                "error_404": 0,
                "recent_urls": deque(maxlen=self.url_window),
            }
            self._ips[ip] = entry
        else:
            self._ips.move_to_end(ip)

        prev_ts = entry["last_ts"]
        velocity = max(0.0, ts_epoch - prev_ts) if prev_ts is not None else 0.0
        entry["last_ts"] = ts_epoch
        entry["total_requests"] += 1

        if status is not None and not math.isnan(status):
            code = int(status)
            if 400 <= code < 500:
                entry["error_4xx"] += 1
            if code == 404:
                entry["error_404"] += 1

        entry["recent_urls"].append(url[:128])

        total = entry["total_requests"]
        ratio_4xx = round(entry["error_4xx"] / total, 6)
        ratio_404 = round(entry["error_404"] / total, 6)
        url_entropy = _shannon_entropy(list(entry["recent_urls"]))
        return velocity, total, ratio_4xx, ratio_404, url_entropy

    def export_entries(self, ips: List[str]) -> Dict[str, Dict[str, Any]]:
        """Serialize only the specified IPs' states (for compact WAL delta logging)."""
        exported: Dict[str, Dict[str, Any]] = {}
        for ip in ips:
            entry = self._ips.get(ip)
            if entry is not None:
                exported[ip] = {
                    "last_ts": entry["last_ts"],
                    "total_requests": entry["total_requests"],
                    "error_4xx": entry["error_4xx"],
                    "error_404": entry["error_404"],
                    "recent_urls": list(entry["recent_urls"]),
                }
        return exported

    def import_entries(self, entries: Dict[str, Dict[str, Any]]) -> None:
        """Apply serialized IP state entries (used during WAL REDO recovery)."""
        for ip, data in entries.items():
            if ip not in self._ips and len(self._ips) >= self.max_ips:
                self._ips.popitem(last=False)
            self._ips[ip] = {
                "last_ts": data["last_ts"],
                "total_requests": data["total_requests"],
                "error_4xx": data["error_4xx"],
                "error_404": data["error_404"],
                "recent_urls": deque(data["recent_urls"], maxlen=self.url_window),
            }
            self._ips.move_to_end(ip)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "max_ips": self.max_ips,
            "url_window": self.url_window,
            "entries": self.export_entries(list(self._ips.keys())),
        }

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "IPStateTracker":
        if not data:
            return cls()
        tracker = cls(
            max_ips=data.get("max_ips", 10000),
            url_window=data.get("url_window", 64),
        )
        tracker.import_entries(data.get("entries", {}))
        return tracker


def _fsync_file(file_obj) -> None:
    """Flush Python buffers and force OS page cache flush to disk."""
    file_obj.flush()
    os.fsync(file_obj.fileno())


def _compute_crc32(text: str) -> int:
    return zlib.crc32(text.encode("utf-8")) & 0xFFFFFFFF


class WriteAheadLog:
    """
    Append-only Write-Ahead Log (WAL) ensuring atomic, crash-recoverable chunk writes.

    Protocol per chunk:
      1. Append WRITE_CHUNK (LSN, byte offsets, CSV payload, CRC32) and fsync WAL.
      2. Truncate output CSV to output_offset, write payload, and fsync output CSV.
      3. Append COMMIT (LSN, end offsets) and fsync WAL.
    """

    def __init__(self, wal_path: Path):
        self.wal_path = wal_path

    def append_write_record(
        self,
        lsn: int,
        chunk_index: int,
        input_start_offset: int,
        input_end_offset: int,
        output_offset: int,
        row_count: int,
        columns: List[str],
        payload: str,
        ip_entries: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> None:
        self.wal_path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "lsn": lsn,
            "op": "WRITE_CHUNK",
            "chunk_index": chunk_index,
            "input_start_offset": input_start_offset,
            "input_end_offset": input_end_offset,
            "output_offset": output_offset,
            "row_count": row_count,
            "columns": columns,
            "payload": payload,
            "crc32": _compute_crc32(payload),
        }
        if ip_entries:
            record["ip_entries"] = ip_entries
        self._append_record(record)

    def append_commit_record(
        self,
        lsn: int,
        input_end_offset: int,
        output_end_offset: int,
        row_count: int,
    ) -> None:
        record = {
            "lsn": lsn,
            "op": "COMMIT",
            "input_end_offset": input_end_offset,
            "output_end_offset": output_end_offset,
            "row_count": row_count,
        }
        self._append_record(record)

    def _append_record(self, record: Dict[str, Any]) -> None:
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with open(self.wal_path, "a", encoding="utf-8") as f:
            f.write(line)
            _fsync_file(f)

    def read_valid_records(self) -> List[Dict[str, Any]]:
        """
        Read WAL records sequentially, discarding any incomplete or checksum-mismatched
        tail record left by a crash mid-WAL-write and truncating the WAL to the clean boundary.
        """
        if not self.wal_path.exists():
            return []

        records: List[Dict[str, Any]] = []
        valid_byte_end = 0

        with open(self.wal_path, "rb") as f:
            while True:
                line_bytes = f.readline()
                if not line_bytes:
                    break
                if not line_bytes.endswith(b"\n"):
                    logger.warning("Detected incomplete WAL tail record; discarding partial entry.")
                    break
                try:
                    rec = json.loads(line_bytes.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    logger.warning("Detected corrupted WAL record; truncating WAL at last valid record.")
                    break

                if rec.get("op") == "WRITE_CHUNK":
                    payload = rec.get("payload", "")
                    if _compute_crc32(payload) != rec.get("crc32"):
                        logger.warning(f"WAL CRC32 mismatch at LSN={rec.get('lsn')}; discarding tail.")
                        break

                records.append(rec)
                valid_byte_end = f.tell()

        current_size = self.wal_path.stat().st_size
        if valid_byte_end < current_size:
            with open(self.wal_path, "r+b") as f:
                f.truncate(valid_byte_end)
                _fsync_file(f)

        return records

    def truncate(self) -> None:
        """Reclaim WAL space once all records up to the latest checkpoint are durable."""
        if self.wal_path.exists():
            with open(self.wal_path, "wb") as f:
                _fsync_file(f)

    def remove(self) -> None:
        if self.wal_path.exists():
            self.wal_path.unlink()


class CheckpointManager:
    """Manages atomic checkpoint persistence via temp-file + fsync + os.replace."""

    def __init__(self, checkpoint_path: Path):
        self.checkpoint_path = checkpoint_path

    def load(self) -> Optional[PipelineCheckpoint]:
        if not self.checkpoint_path.exists():
            return None
        with open(self.checkpoint_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return PipelineCheckpoint(**data)

    def save(self, state: PipelineCheckpoint) -> None:
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.checkpoint_path.with_suffix(self.checkpoint_path.suffix + ".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(dataclasses.asdict(state), f, indent=2)
            _fsync_file(f)
        os.replace(tmp_path, self.checkpoint_path)

    def remove(self) -> None:
        if self.checkpoint_path.exists():
            self.checkpoint_path.unlink()


def parse_log_line(line: str, log_type: str) -> Optional[dict]:
    pattern = LOG_PATTERNS.get(log_type)
    if not pattern:
        raise ValueError(f"Unknown log type: {log_type}")
    match = pattern.match(line.strip())
    if not match:
        return None
    return match.groupdict()


def read_logs_chunks_with_offsets(
    file_path: str,
    log_type: str,
    chunk_size: int = CHUNK_SIZE,
    start_offset: int = 0,
) -> Iterator[Tuple[pd.DataFrame, int, int]]:
    """
    Stream log chunks as DataFrames alongside exact input byte offsets [start, end).
    Uses binary readline() so file.tell() remains exact across platforms and encodings.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Log file not found: {file_path}")
    if start_offset < 0:
        raise ValueError(f"start_offset must be non-negative, got {start_offset}")

    logger.info(
        f"Reading {log_type} logs from {file_path} in chunks of {chunk_size} (start_offset={start_offset})"
    )

    chunks: List[dict] = []
    chunk_start = start_offset

    with open(file_path, "rb") as f:
        if start_offset > 0:
            f.seek(start_offset)

        while True:
            line_bytes = f.readline()
            if not line_bytes:
                break
            line = line_bytes.decode("utf-8", errors="ignore")
            parsed = parse_log_line(line, log_type)
            if parsed:
                chunks.append(parsed)
            if len(chunks) >= chunk_size:
                chunk_end = f.tell()
                yield pd.DataFrame(chunks), chunk_start, chunk_end
                chunks = []
                chunk_start = chunk_end

        if chunks:
            chunk_end = f.tell()
            yield pd.DataFrame(chunks), chunk_start, chunk_end


def read_logs_chunked(
    file_path: str,
    log_type: str,
    chunk_size: int = CHUNK_SIZE,
    start_offset: int = 0,
) -> Iterator[pd.DataFrame]:
    """Generator yielding DataFrame chunks of parsed log lines in O(1) memory."""
    for df, _, _ in read_logs_chunks_with_offsets(file_path, log_type, chunk_size, start_offset):
        yield df


def extract_features(
    df: pd.DataFrame,
    log_type: str,
    ip_tracker: Optional[IPStateTracker] = None,
) -> pd.DataFrame:
    df = df.copy()

    if log_type == 'apache_access':
        df['timestamp'] = pd.to_datetime(df['timestamp'], format='%d/%b/%Y:%H:%M:%S %z', errors='coerce')
        df['status'] = pd.to_numeric(df['status'], errors='coerce')
        df['size'] = pd.to_numeric(df['size'].replace('-', '0'), errors='coerce')

        df['hour'] = df['timestamp'].dt.hour
        df['day_of_week'] = df['timestamp'].dt.dayofweek
        df['is_weekend'] = df['day_of_week'].isin([5, 6]).astype(int)

        df['url_path'] = df['url'].str.extract(r'([^?#]+)')
        df['url_depth'] = df['url_path'].str.count('/')
        df['has_query'] = df['url'].str.contains(r'\?').astype(int)
        df['is_static'] = df['url_path'].str.contains(
            r'\.(?:css|js|png|jpg|jpeg|gif|ico|woff|svg)$', case=False, regex=True, na=False
        ).astype(int)

        df['ua_length'] = df['user_agent'].str.len().fillna(0)
        df['is_bot_ua'] = df['user_agent'].str.contains(
            r'bot|crawler|spider|scraper|python|curl|wget|go-http', case=False, na=False
        ).astype(int)
        df['is_mobile_ua'] = df['user_agent'].str.contains(
            r'mobile|android|iphone', case=False, na=False
        ).astype(int)

        df = df.dropna(subset=['timestamp', 'ip'])

        tracker = ip_tracker if ip_tracker is not None else IPStateTracker()
        velocities: List[float] = []
        req_counts: List[int] = []
        ratios_4xx: List[float] = []
        ratios_404: List[float] = []
        url_entropies: List[float] = []

        for ip_val, ts_val, status_val, url_val in zip(
            df['ip'], df['timestamp'], df['status'], df['url']
        ):
            vel, cnt, r4xx, r404, ent = tracker.record_request(
                str(ip_val),
                ts_val.timestamp(),
                None if pd.isna(status_val) else float(status_val),
                "" if pd.isna(url_val) else str(url_val),
            )
            velocities.append(vel)
            req_counts.append(cnt)
            ratios_4xx.append(r4xx)
            ratios_404.append(r404)
            url_entropies.append(ent)

        df['request_velocity'] = velocities
        df['requests_per_ip'] = req_counts
        df['ip_4xx_ratio'] = ratios_4xx
        df['ip_404_ratio'] = ratios_404
        df['url_path_entropy'] = url_entropies

    elif log_type == 'apache_error':
        df['timestamp'] = pd.to_datetime(df['timestamp'], format='%a %b %d %H:%M:%S %Y', errors='coerce')
        df['level'] = df['level'].str.lower()
        df['is_error'] = (df['level'] == 'error').astype(int)
        df['is_warn'] = (df['level'] == 'warn').astype(int)
        df['is_notice'] = (df['level'] == 'notice').astype(int)
        df['msg_length'] = df['message'].str.len().fillna(0)
        df['has_exception'] = df['message'].str.contains(
            r'exception|error|fail|fatal', case=False, na=False
        ).astype(int)
        df = df.dropna(subset=['timestamp'])

    elif log_type == 'linux':
        df['timestamp'] = pd.to_datetime(df['timestamp'], format='%b %d %H:%M:%S', errors='coerce')
        df['service'] = df['service'].str.replace(':', '', regex=False)
        df['msg_length'] = df['message'].str.len().fillna(0)
        df['is_kernel'] = (df['service'] == 'kernel').astype(int)
        df['has_hardware'] = df['message'].str.contains(
            r'bios|memory|cpu|disk|usb|pci', case=False, na=False
        ).astype(int)
        df = df.dropna(subset=['timestamp'])

    return df


def clean_data(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df.copy()

    df = df.copy()
    df = df.drop_duplicates()

    numeric_cols = df.select_dtypes(include=['number']).columns
    for col in numeric_cols:
        if df[col].isnull().any():
            df[col] = df[col].fillna(df[col].median())

    return df


def _apply_payload_to_output(output_path: Path, offset: int, payload: str) -> int:
    """Truncate output file to exact pre-chunk offset, append payload, fsync, and return new size."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    mode = "r+b" if output_path.exists() else "wb"
    with open(output_path, mode) as f:
        if offset > 0:
            f.truncate(offset)
            f.seek(offset)
        else:
            f.truncate(0)
            f.seek(0)
        f.write(payload.encode("utf-8"))
        _fsync_file(f)
        return f.tell()


def _recover_from_checkpoint_and_wal(
    input_path: Path,
    output_path: Path,
    log_type: str,
    chunk_size: int,
    wal: WriteAheadLog,
    ckpt_mgr: CheckpointManager,
) -> PipelineCheckpoint:
    """
    Execute DBMS-style ARIES-inspired recovery:
      1. Load last durable checkpoint (if any).
      2. Replay committed/uncommitted WAL records with LSN > checkpoint.last_lsn.
      3. Persist a clean post-recovery checkpoint and truncate the WAL.
    """
    existing_ckpt = ckpt_mgr.load()
    input_size = input_path.stat().st_size

    if existing_ckpt is not None:
        if existing_ckpt.log_type != log_type:
            raise ValueError(
                f"Checkpoint log_type '{existing_ckpt.log_type}' does not match '{log_type}'."
            )
        if Path(existing_ckpt.input_path).resolve() != input_path.resolve():
            raise ValueError(
                f"Checkpoint input_path '{existing_ckpt.input_path}' does not match '{input_path}'."
            )
        if existing_ckpt.input_offset > input_size:
            raise ValueError(
                f"Input file shrank/rotated (checkpoint offset {existing_ckpt.input_offset} > size {input_size}); "
                "run without --resume to reprocess from scratch."
            )
        state = existing_ckpt
    else:
        state = PipelineCheckpoint(
            input_path=str(input_path),
            output_path=str(output_path),
            log_type=log_type,
            chunk_size=chunk_size,
        )

    records = wal.read_valid_records()
    write_records: Dict[int, Dict[str, Any]] = {}
    commit_records: Dict[int, Dict[str, Any]] = {}

    for rec in records:
        lsn = rec.get("lsn", 0)
        if lsn <= state.last_lsn:
            continue
        if rec.get("op") == "WRITE_CHUNK":
            write_records[lsn] = rec
        elif rec.get("op") == "COMMIT":
            commit_records[lsn] = rec

    ip_tracker = IPStateTracker.from_dict(state.ip_state)

    recovered_any = False
    for lsn in sorted(write_records.keys()):
        wrec = write_records[lsn]
        crec = commit_records.get(lsn)

        if crec is not None:
            current_out_size = output_path.stat().st_size if output_path.exists() else 0
            if current_out_size < crec["output_end_offset"]:
                logger.info(f"WAL REDO (lsn={lsn}): restoring missing output bytes.")
                _apply_payload_to_output(output_path, wrec["output_offset"], wrec["payload"])
            state.output_offset = crec["output_end_offset"]
        else:
            logger.info(
                f"WAL REDO (lsn={lsn}): uncommitted chunk found; truncating output to {wrec['output_offset']} and replaying."
            )
            new_out_offset = _apply_payload_to_output(
                output_path, wrec["output_offset"], wrec["payload"]
            )
            wal.append_commit_record(
                lsn=lsn,
                input_end_offset=wrec["input_end_offset"],
                output_end_offset=new_out_offset,
                row_count=wrec["row_count"],
            )
            state.output_offset = new_out_offset

        if wrec.get("ip_entries"):
            ip_tracker.import_entries(wrec["ip_entries"])

        state.last_lsn = lsn
        state.chunks_processed += 1
        state.input_offset = wrec["input_end_offset"]
        state.total_rows += wrec["row_count"]
        if state.columns is None:
            state.columns = wrec["columns"]
        state.status = "in_progress"
        recovered_any = True

    if recovered_any:
        state.ip_state = ip_tracker.to_dict()
        ckpt_mgr.save(state)
        wal.truncate()
        logger.info(
            f"Recovery complete: resumed at input_offset={state.input_offset}, "
            f"output_offset={state.output_offset}, total_rows={state.total_rows}"
        )
    elif existing_ckpt is not None:
        wal.truncate()
        logger.info(
            f"Loaded checkpoint: input_offset={state.input_offset}, "
            f"output_offset={state.output_offset}, total_rows={state.total_rows}, status={state.status}"
        )

    return state


def process_logs(
    input_path: str,
    output_path: str,
    log_type: str,
    chunk_size: int = CHUNK_SIZE,
    resume: bool = False,
    checkpoint_interval: int = 1,
    wal_path: Optional[str] = None,
    checkpoint_path: Optional[str] = None,
) -> PipelineCheckpoint:
    """
    Stream, parse, extract features, and durably append log chunks to CSV in O(1) memory
    using a Write-Ahead Log (WAL) and periodic atomic checkpoints.
    """
    if checkpoint_interval < 1:
        raise ValueError(f"checkpoint_interval must be >= 1, got {checkpoint_interval}")

    in_path = Path(input_path)
    out_path = Path(output_path)
    if not in_path.exists():
        raise FileNotFoundError(f"Log file not found: {input_path}")

    wal = WriteAheadLog(Path(wal_path) if wal_path else Path(f"{output_path}.wal.jsonl"))
    ckpt_mgr = CheckpointManager(
        Path(checkpoint_path) if checkpoint_path else Path(f"{output_path}.ckpt.json")
    )

    logger.info(
        f"Starting {log_type} log processing: {input_path} -> {output_path} "
        f"(resume={resume}, checkpoint_interval={checkpoint_interval})"
    )

    if resume:
        state = _recover_from_checkpoint_and_wal(
            in_path, out_path, log_type, chunk_size, wal, ckpt_mgr
        )
    else:
        wal.remove()
        ckpt_mgr.remove()
        if out_path.exists():
            out_path.unlink()
        state = PipelineCheckpoint(
            input_path=str(in_path),
            output_path=str(out_path),
            log_type=log_type,
            chunk_size=chunk_size,
        )

    input_size = in_path.stat().st_size
    if resume and state.status == "completed" and state.input_offset >= input_size:
        logger.info(
            f"Checkpoint already completed at offset {state.input_offset} ({state.total_rows} rows). Nothing to do."
        )
        wal.remove()
        return state

    if resume and state.input_offset < input_size:
        state.status = "in_progress"

    ip_tracker = IPStateTracker.from_dict(state.ip_state)
    chunks_since_ckpt = 0

    for df_chunk, chunk_start_offset, chunk_end_offset in read_logs_chunks_with_offsets(
        str(in_path), log_type, chunk_size=chunk_size, start_offset=state.input_offset
    ):
        logger.info(
            f"Processing chunk {state.chunks_processed + 1} "
            f"({len(df_chunk)} raw rows, bytes {chunk_start_offset}..{chunk_end_offset})"
        )
        processed = extract_features(df_chunk, log_type, ip_tracker=ip_tracker)
        processed = clean_data(processed)

        if processed.empty:
            state.chunks_processed += 1
            state.input_offset = chunk_end_offset
            chunks_since_ckpt += 1
            if chunks_since_ckpt >= checkpoint_interval:
                state.ip_state = ip_tracker.to_dict()
                ckpt_mgr.save(state)
                wal.truncate()
                chunks_since_ckpt = 0
            continue

        if state.columns is None:
            state.columns = list(processed.columns)
        else:
            processed = processed.reindex(columns=state.columns)

        include_header = state.output_offset == 0
        csv_payload = processed.to_csv(index=False, header=include_header, lineterminator="\n")

        next_lsn = state.last_lsn + 1
        row_count = len(processed)
        touched_ips = (
            processed["ip"].dropna().astype(str).unique().tolist()
            if "ip" in processed.columns
            else []
        )
        ip_entries_delta = ip_tracker.export_entries(touched_ips) if touched_ips else None

        # Step 1 (WAL): Persist write-ahead record before modifying target CSV
        wal.append_write_record(
            lsn=next_lsn,
            chunk_index=state.chunks_processed,
            input_start_offset=chunk_start_offset,
            input_end_offset=chunk_end_offset,
            output_offset=state.output_offset,
            row_count=row_count,
            columns=state.columns,
            payload=csv_payload,
            ip_entries=ip_entries_delta,
        )

        # Step 2 (Data): Apply chunk payload at exact output offset and fsync
        new_output_offset = _apply_payload_to_output(out_path, state.output_offset, csv_payload)

        # Step 3 (WAL Commit): Mark LSN durable in WAL
        wal.append_commit_record(
            lsn=next_lsn,
            input_end_offset=chunk_end_offset,
            output_end_offset=new_output_offset,
            row_count=row_count,
        )

        state.last_lsn = next_lsn
        state.chunks_processed += 1
        state.input_offset = chunk_end_offset
        state.output_offset = new_output_offset
        state.total_rows += row_count
        chunks_since_ckpt += 1

        # Step 4 (Checkpoint): Atomically update checkpoint and reclaim WAL
        if chunks_since_ckpt >= checkpoint_interval:
            state.ip_state = ip_tracker.to_dict()
            ckpt_mgr.save(state)
            wal.truncate()
            chunks_since_ckpt = 0

    # Finalize checkpoint at EOF and remove active WAL
    state.input_offset = max(state.input_offset, in_path.stat().st_size)
    state.ip_state = ip_tracker.to_dict()
    state.status = "completed"
    ckpt_mgr.save(state)
    wal.remove()

    if state.total_rows > 0:
        logger.info(f"Processed {state.total_rows} total rows. Saved to {output_path}")
    else:
        logger.warning("No valid log entries found")

    return state


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Parse and extract features from log files")
    parser.add_argument("input", help="Input log file path")
    parser.add_argument("output", help="Output CSV file path")
    parser.add_argument(
        "--type",
        choices=['apache_access', 'apache_error', 'linux'],
        required=True,
        help="Log format type",
    )
    parser.add_argument("--chunk-size", type=int, default=CHUNK_SIZE, help="Chunk size for processing")
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Recover from WAL/checkpoint and resume from last durable byte offset",
    )
    parser.add_argument(
        "--checkpoint-interval",
        type=int,
        default=1,
        help="Chunks between atomic checkpoint flushes (default: 1)",
    )

    args = parser.parse_args()
    process_logs(
        args.input,
        args.output,
        args.type,
        chunk_size=args.chunk_size,
        resume=args.resume,
        checkpoint_interval=args.checkpoint_interval,
    )

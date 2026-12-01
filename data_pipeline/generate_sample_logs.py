"""
Synthetic Log Generator for Project Prahari
Generates realistic Apache Access Logs across five overlapping traffic personas:
  1. Normal human browsing (is_bot=0, includes ~8% natural 404s from broken links)
  2. Bursty human page + static asset loading (is_bot=0, fast 0.02-0.18s asset bursts)
  3. Fast volumetric/scanner bot bursts (is_bot=1)
  4. Slow-and-low 404 probing bots with spoofed UAs (is_bot=1)
  5. 200-OK sequential enumeration scrapers with spoofed UAs (is_bot=1, mostly 200 OK)

Exports both raw Apache Combined logs and ground-truth actor labels
(`access_labels.csv`) so model training does not rely on circular feature heuristics.
"""

import argparse
import csv
import datetime
import random
from pathlib import Path
from typing import Dict, List, Tuple

NORMAL_HUMAN_IPS = [f"192.168.1.{i}" for i in range(10, 100)]
BURSTY_HUMAN_IPS = [f"10.0.1.{i}" for i in range(10, 40)]
FAST_BOT_IPS = [f"203.0.113.{i}" for i in range(1, 26)]
SLOW_BOT_IPS = [f"198.51.100.{i}" for i in range(1, 21)]
ENUM_200_BOT_IPS = [f"198.51.100.{i}" for i in range(21, 41)]

BENIGN_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Linux; Android 14; SM-S918B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.6099.144 Mobile Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
]

BOT_USER_AGENTS = [
    "python-requests/2.31.0",
    "curl/8.4.0",
    "Wget/1.21.4",
    "Scrapy/2.11.0 (+https://scrapy.org)",
    "Go-http-client/2.0",
    "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "Mozilla/5.0 (compatible; SemrushBot/7~bl; +http://www.semrush.com/bot.html)",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
]

BENIGN_PAGE_ENDPOINTS = [
    ("/index.html", "GET", 200, 4500),
    ("/about", "GET", 200, 3200),
    ("/products", "GET", 200, 12800),
    ("/products?category=electronics", "GET", 200, 15400),
    ("/products?id=101", "GET", 200, 6800),
    ("/api/v1/user/profile", "GET", 200, 1200),
    ("/api/v1/search?q=laptop", "GET", 200, 9400),
    ("/contact", "POST", 200, 850),
]

STATIC_ASSETS = [
    ("/static/css/main.css", "GET", 200, 8900),
    ("/static/css/theme.css", "GET", 200, 4100),
    ("/static/js/app.js", "GET", 200, 45200),
    ("/static/js/vendor.js", "GET", 200, 62100),
    ("/static/images/logo.png", "GET", 200, 18400),
    ("/static/images/hero.jpg", "GET", 200, 34200),
    ("/favicon.ico", "GET", 200, 1150),
]

BOT_ENDPOINTS = [
    ("/api/v1/users", "GET", [200, 429]),
    ("/api/v1/data/export", "GET", [200, 429, 403]),
    ("/admin", "GET", [403, 404]),
    ("/admin/login.php", "POST", [403, 401]),
    ("/.env", "GET", [404, 403]),
    ("/wp-login.php", "GET", [404]),
    ("/api/v1/products/dump", "GET", [429, 403]),
    ("/products?id=99999", "GET", [404, 429]),
    ("/api/v1/search?q=a", "GET", [200, 429]),
]


def _format_log_line(
    ip: str,
    req_time: datetime.datetime,
    method: str,
    endpoint: str,
    status: int,
    size: int,
    referer: str,
    ua: str,
) -> str:
    return (
        f'{ip} - - [{req_time.strftime("%d/%b/%Y:%H:%M:%S +0000")}] '
        f'"{method} {endpoint} HTTP/1.1" {status} {size} "{referer}" "{ua}"\n'
    )


def generate_apache_access_logs(
    output_file: str,
    num_records: int = 35000,
    labels_file: str = None,
    seed: int = 42,
) -> None:
    rng = random.Random(seed)
    path = Path(output_file)
    path.parent.mkdir(parents=True, exist_ok=True)

    if labels_file is None:
        labels_path = path.with_name(f"{path.stem}_labels.csv")
    else:
        labels_path = Path(labels_file)
        labels_path.parent.mkdir(parents=True, exist_ok=True)

    base_time = datetime.datetime(2026, 8, 20, 8, 0, 0, tzinfo=datetime.timezone.utc)
    all_ips = (
        NORMAL_HUMAN_IPS
        + BURSTY_HUMAN_IPS
        + FAST_BOT_IPS
        + SLOW_BOT_IPS
        + ENUM_200_BOT_IPS
    )
    ip_timers = {
        ip: base_time + datetime.timedelta(seconds=rng.uniform(0, 120))
        for ip in all_ips
    }
    ip_uas: Dict[str, str] = {}
    for ip in NORMAL_HUMAN_IPS + BURSTY_HUMAN_IPS + SLOW_BOT_IPS + ENUM_200_BOT_IPS:
        ip_uas[ip] = rng.choice(BENIGN_USER_AGENTS)
    for ip in FAST_BOT_IPS:
        ip_uas[ip] = rng.choice(BOT_USER_AGENTS)

    slow_bot_counters = {ip: 1000 for ip in SLOW_BOT_IPS}
    enum_200_counters = {ip: 5000 for ip in ENUM_200_BOT_IPS}
    entries: List[Tuple[datetime.datetime, str]] = []

    while len(entries) < num_records:
        roll = rng.random()

        if roll < 0.45:
            # Persona 1: Normal human browsing (includes ~8% natural 404s)
            ip = rng.choice(NORMAL_HUMAN_IPS)
            ua = ip_uas[ip]
            if rng.random() < 0.08:
                endpoint, method, status, size = rng.choice([
                    ("/old-promo-page", "GET", 404, 1200),
                    ("/blog/archived-post", "GET", 404, 1350),
                    ("/apple-touch-icon.png", "GET", 404, 512),
                ])
            else:
                endpoint, method, status, size = rng.choice(BENIGN_PAGE_ENDPOINTS + STATIC_ASSETS)
            ip_timers[ip] += datetime.timedelta(seconds=rng.uniform(1.5, 25.0))
            referer = "https://example.com/index.html" if rng.random() > 0.3 else "-"
            entries.append((
                ip_timers[ip],
                _format_log_line(ip, ip_timers[ip], method, endpoint, status, size, referer, ua),
            ))

        elif roll < 0.65:
            # Persona 2: Bursty human loading a page + parallel static assets rapidly
            ip = rng.choice(BURSTY_HUMAN_IPS)
            ua = ip_uas[ip]
            ip_timers[ip] += datetime.timedelta(seconds=rng.uniform(3.0, 20.0))
            page_ep, page_m, page_st, page_sz = rng.choice(BENIGN_PAGE_ENDPOINTS)
            entries.append((
                ip_timers[ip],
                _format_log_line(ip, ip_timers[ip], page_m, page_ep, page_st, page_sz, "https://example.com/", ua),
            ))
            burst_len = min(rng.randint(4, 7), num_records - len(entries))
            for asset_ep, asset_m, asset_st, asset_sz in rng.sample(STATIC_ASSETS, k=min(burst_len, len(STATIC_ASSETS))):
                if asset_ep == "/favicon.ico" and rng.random() < 0.15:
                    asset_st = 404
                ip_timers[ip] += datetime.timedelta(seconds=rng.uniform(0.02, 0.18))
                entries.append((
                    ip_timers[ip],
                    _format_log_line(ip, ip_timers[ip], asset_m, asset_ep, asset_st, asset_sz, f"https://example.com{page_ep}", ua),
                ))

        elif roll < 0.79:
            # Persona 3: Fast bot / DDoS / aggressive scanner
            ip = rng.choice(FAST_BOT_IPS)
            ua = ip_uas[ip]
            endpoint, method, status_opts = rng.choice(BOT_ENDPOINTS)
            status = rng.choice(status_opts)
            size = rng.randint(120, 1500)
            ip_timers[ip] += datetime.timedelta(seconds=rng.uniform(0.01, 0.45))
            referer = "-" if rng.random() > 0.1 else "http://bot-source.net"
            entries.append((
                ip_timers[ip],
                _format_log_line(ip, ip_timers[ip], method, endpoint, status, size, referer, ua),
            ))

        elif roll < 0.89:
            # Persona 4: Slow-and-low 404 probing bot (spoofed UA, 1-3s pacing)
            ip = rng.choice(SLOW_BOT_IPS)
            ua = ip_uas[ip]
            seq_id = slow_bot_counters[ip]
            slow_bot_counters[ip] += 1
            if seq_id % 4 == 0:
                endpoint = f"/api/v1/users/{seq_id}"
                status = 404 if rng.random() < 0.55 else 403
            else:
                endpoint = f"/products?id={seq_id}"
                status = 404 if rng.random() < 0.25 else 200
            size = rng.randint(250, 2400)
            ip_timers[ip] += datetime.timedelta(seconds=rng.uniform(1.0, 3.0))
            entries.append((
                ip_timers[ip],
                _format_log_line(ip, ip_timers[ip], "GET", endpoint, status, size, "-", ua),
            ))

        else:
            # Persona 5: 200-OK enumeration scraper (spoofed UA, mostly 200 OK, high URL entropy)
            ip = rng.choice(ENUM_200_BOT_IPS)
            ua = ip_uas[ip]
            seq_id = enum_200_counters[ip]
            enum_200_counters[ip] += 1
            endpoint = f"/products?id={seq_id}" if seq_id % 2 == 0 else f"/api/v1/items?page={seq_id}"
            status = 404 if rng.random() < 0.04 else 200
            size = rng.randint(3200, 14000)
            ip_timers[ip] += datetime.timedelta(seconds=rng.uniform(0.25, 1.4))
            entries.append((
                ip_timers[ip],
                _format_log_line(ip, ip_timers[ip], "GET", endpoint, status, size, "-", ua),
            ))

    entries.sort(key=lambda x: x[0])

    with open(path, 'w', encoding='utf-8') as f:
        for _, line in entries:
            f.write(line)

    with open(labels_path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(["ip", "is_bot", "persona"])
        for ip in NORMAL_HUMAN_IPS:
            writer.writerow([ip, 0, "normal_human"])
        for ip in BURSTY_HUMAN_IPS:
            writer.writerow([ip, 0, "bursty_human"])
        for ip in FAST_BOT_IPS:
            writer.writerow([ip, 1, "fast_bot"])
        for ip in SLOW_BOT_IPS:
            writer.writerow([ip, 1, "slow_probing_bot"])
        for ip in ENUM_200_BOT_IPS:
            writer.writerow([ip, 1, "enum_200_scraper"])

    print(f"Generated {len(entries)} access log entries at {path} and actor labels at {labels_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate realistic synthetic Apache access logs + labels")
    parser.add_argument("--output", default="data/raw/Apache/access.log", help="Output log file path")
    parser.add_argument("--labels", default=None, help="Output ground-truth actor labels CSV path")
    parser.add_argument("--count", type=int, default=35000, help="Number of log entries to generate")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    args = parser.parse_args()
    generate_apache_access_logs(args.output, args.count, args.labels, args.seed)

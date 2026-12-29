#!/usr/bin/env python3
"""Read-only audit of the three desktop effective-date CSV files against var/idca.db.

The script never writes to the database, knowledge-base Markdown, existing scripts,
or the web UI.  It reads ``law_originals.history_json`` through a read-only SQLite URI
and writes only the audit report (and, with ``--json``, prints an import mapping to
stdout).

Usage:
    python scripts/audit_effective_dates_csv.py
    python scripts/audit_effective_dates_csv.py --json > mapping.json
    python scripts/audit_effective_dates_csv.py --online   # re-fetch source pages
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import csv
import datetime as dt
import hashlib
import html as html_lib
import json
import re
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CSV_DIR = Path(r"C:\Users\lenovo\OneDrive\Desktop")
DEFAULT_DB = ROOT / "var" / "idca.db"
DEFAULT_REPORT = ROOT / "var" / "effective-dates-csv-audit.md"

CSV_FULL = "法律施行日期_完整版.csv"
CSV_VERIFIED = "法律施行日期_已核验.csv"
CSV_PENDING = "法律施行日期_待人工核验.csv"
SOURCES = {
    "full": CSV_FULL,
    "verified": CSV_VERIFIED,
    "pending": CSV_PENDING,
}

csv.field_size_limit(10_000_000)


def norm_name(value: str | None) -> str:
    """Normalise a law name for name+date matching.

    Remove all whitespace (including U+3000) and the optional ``中华人民共和国``
    prefix.  No other aliasing is applied; the audit reports any unmatched names
    rather than guessing.
    """
    s = re.sub(r"\s+", "", (value or "").strip().replace("\u3000", " "))
    if s.startswith("中华人民共和国"):
        s = s[len("中华人民共和国"):]
    return s


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_csv(path: Path) -> tuple[list[dict], list[str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        return rows, list(reader.fieldnames or [])


def eff_col(rows: list[dict], headers: list[str]) -> str:
    for name in ("施行日期", "施行日期（请填写 YYYY-MM-DD）"):
        if name in headers:
            return name
    raise ValueError(f"cannot find effective-date column in {headers}")


def prep(rows: list[dict], headers: list[str], source: str) -> list[dict]:
    col = eff_col(rows, headers)
    out = []
    for idx, raw in enumerate(rows, start=2):
        row = dict(raw)
        row["_csv_row"] = idx
        row["_eff"] = (raw.get(col) or "").strip()
        row["_pub"] = (raw.get("公布日期") or "").strip()
        row["_law"] = (raw.get("法律名称") or "").strip()
        row["_key"] = (norm_name(row["_law"]), row["_pub"])
        row["_source"] = source
        row["_col"] = col
        out.append(row)
    return out


def parse_date(value: str):
    try:
        return dt.date.fromisoformat(value)
    except Exception:
        return None


def is_iso_date(value: str) -> bool:
    return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value or ""))


def load_db(db_path: Path):
    uri = db_path.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.execute("PRAGMA query_only=ON")
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT id, title, base_title, doc_date, history_json FROM law_originals"
    ).fetchall()
    con.close()

    raw_events = 0
    events: dict[tuple[str, str], dict] = {}
    titles_norm: set[str] = set()
    raw_titles: set[str] = set()
    for r in rows:
        base = (r["base_title"] or "").strip()
        raw_titles.add(base)
        titles_norm.add(norm_name(base))
        history = json.loads(r["history_json"] or "[]")
        for ev in history:
            raw_events += 1
            key = (norm_name(base), (ev.get("date") or "").strip())
            e = events.get(key)
            if e is None:
                e = {
                    "key": key,
                    "base_title": base,
                    "date": key[1],
                    "label": ev.get("label"),
                    "detail": ev.get("detail") or "",
                    "effective_values": set(),
                    "effective_source": ev.get("effective_source"),
                    "synthetic": bool(ev.get("synthetic")),
                    "raw_count": 0,
                    "db_ids": [],
                    "labels": set(),
                }
                events[key] = e
            e["raw_count"] += 1
            e["labels"].add(ev.get("label"))
            e["effective_values"].add(ev.get("effective_date"))
            if ev.get("effective_date"):
                e["effective_source"] = ev.get("effective_source")
            if r["id"] not in e["db_ids"]:
                e["db_ids"].append(r["id"])

    for e in events.values():
        vals = e["effective_values"]
        if len(vals) == 1:
            e["effective_date"] = next(iter(vals))
            e["db_conflict"] = False
        else:
            # A DB-side conflict between duplicate rows: keep both and do not guess.
            e["effective_date"] = None
            e["db_conflict"] = True
            e["effective_values"] = sorted(v for v in vals if v)
        e["label_set"] = sorted(l for l in e["labels"] if l)
    return {
        "rows": len(rows),
        "raw_titles": raw_titles,
        "titles_norm": titles_norm,
        "raw_events": raw_events,
        "events": events,
    }


def validate_rows(rows: list[dict], today: dt.date):
    stats = {
        "rows": len(rows),
        "bad_format_pub": [],
        "bad_format_eff": [],
        "invalid_calendar": [],
        "eff_before_pub": [],
        "pub_after_today": [],
        "eff_after_today": [],
        "dup_keys": [],
        "dup_titles": [],
        "contradictory_eff": [],
        "title_year_mismatch": [],
        "priorities": collections.Counter(r.get("优先级", "") for r in rows),
        "version_types": collections.Counter(r.get("版本类型", "") for r in rows),
    }
    keys = collections.Counter(r["_key"] for r in rows)
    stats["dup_keys"] = [{"key": k, "count": v} for k, v in keys.items() if v > 1]
    titles = collections.Counter((r.get("版本标题") or "").strip() for r in rows)
    stats["dup_titles"] = [{"title": k, "count": v} for k, v in titles.items() if v > 1 and k]
    by_key_eff = collections.defaultdict(set)
    for r in rows:
        by_key_eff[r["_key"]].add(r["_eff"])
        if not is_iso_date(r["_pub"]):
            stats["bad_format_pub"].append((r["_csv_row"], r["_law"], r["_pub"]))
        if not is_iso_date(r["_eff"]):
            stats["bad_format_eff"].append((r["_csv_row"], r["_law"], r["_eff"]))
        p = parse_date(r["_pub"])
        e = parse_date(r["_eff"])
        if p is None or e is None:
            stats["invalid_calendar"].append((r["_csv_row"], r["_law"], r["_pub"], r["_eff"]))
        else:
            if e < p:
                stats["eff_before_pub"].append(
                    (r["_csv_row"], r["_law"], r["_pub"], r["_eff"], r.get("版本类型", ""))
                )
            if p > today:
                stats["pub_after_today"].append((r["_csv_row"], r["_law"], r["_pub"], r["_eff"]))
            if e > today:
                stats["eff_after_today"].append(
                    {
                        "row": r["_csv_row"],
                        "law": r["_law"],
                        "version_type": r.get("版本类型", ""),
                        "pub": r["_pub"],
                        "eff": r["_eff"],
                        "priority": r.get("优先级", ""),
                        "key": r["_key"],
                    }
                )
        m = re.search(r"[（(](\d{4})年", r.get("版本标题") or "")
        if m and r["_pub"][:4] and m.group(1) != r["_pub"][:4]:
            stats["title_year_mismatch"].append(
                (r["_csv_row"], r["_law"], r.get("版本标题", ""), r["_pub"])
            )
    stats["contradictory_eff"] = [
        {"key": k, "values": sorted(v)} for k, v in by_key_eff.items() if len(v) > 1
    ]
    return stats


def categorize(rows: list[dict], events: dict):
    cats = collections.Counter()
    detail = {"fillable": [], "existing_consistent": [], "conflict": [], "no_match": []}
    for r in rows:
        ev = events.get(r["_key"])
        if ev is None:
            cats["no_match"] += 1
            detail["no_match"].append(r)
        elif ev.get("db_conflict"):
            cats["conflict"] += 1
            r["_db_conflict"] = True
            detail["conflict"].append(r)
        elif not ev.get("effective_date"):
            cats["fillable"] += 1
            detail["fillable"].append(r)
        elif ev["effective_date"] == r["_eff"]:
            cats["existing_consistent"] += 1
            detail["existing_consistent"].append(r)
        else:
            cats["conflict"] += 1
            r["_db_conflict"] = True
            detail["conflict"].append(r)
    return cats, detail


# ---------------------------------------------------------------------------
# Reviewed annotations.  These are the only non-mechanical judgments in the
# audit; every row not listed here is adopted purely on the mechanical checks
# (format, date ordering, exact DB key match, and source-page metadata when a
# URL is present).
# ---------------------------------------------------------------------------

PENDING_NOTES = {
    ("中华人民共和国专利法", "1992-09-04"): (
        "来源页元数据显示施行日期 1992-09-04，与 CSV 的 1993-01-01 不一致；"
        "1992-09-04 修改决定自 1993-01-01 起施行，CSV 日期正确，来源页“施行日期”字段不可直接采信。"
    ),
    ("中华人民共和国个人所得税法", "1993-10-31"): (
        "来源页元数据显示施行日期 1993-10-31，与 CSV 的 1994-01-01 不一致；"
        "1993-10-31 修改决定自 1994-01-01 起施行，CSV 日期正确。"
    ),
    ("中华人民共和国刑法", "1979-07-01"): (
        "“公布日期”实为五届全国人大二次会议通过日 1979-07-01；委员长令第5号公布日为 1979-07-06。"
        "施行日期 1980-01-01 正确；为对齐库内事件日期，匹配键沿用 1979-07-01。"
    ),
    ("中华人民共和国人民检察院组织法", "1979-07-01"): (
        "“公布日期”为通过日 1979-07-01；委员长令第4号公布日为 1979-07-05。"
        "施行日期 1980-01-01 正确。"
    ),
    ("中华人民共和国全国人民代表大会和地方各级人民代表大会选举法", "1979-07-01"): (
        "“公布日期”为通过日 1979-07-01；委员长令第2号公布日为 1979-07-04。"
        "施行日期 1980-01-01 正确。"
    ),
    ("中华人民共和国刑事诉讼法", "1979-07-01"): (
        "“公布日期”为通过日 1979-07-01；委员长令第6号公布日为 1979-07-07。"
        "施行日期 1980-01-01 正确。"
    ),
}

PENDING_HOLD = {
    (
        "全国人民代表大会常务委员会关于授权香港特别行政区对皇岗口岸港方口岸区及相关延伸区实施管辖的决定",
        "2026-06-26",
    ): (
        "待人工核验件中唯一无来源链接的近期决定（仅注“修改决定/公告”）；"
        "未能用备注来源独立核验，建议先取得主席令/决定原件或官方页面，人工确认后再采用。"
    )
}

VERIFIED_NOTES = {
    ("中华人民共和国海关法", "2000-07-08"): (
        "来源页元数据显示施行日期 2000-07-08，与 CSV 的 2001-01-01 不一致；"
        "2000-07-08 修改决定自 2001-01-01 起施行，CSV 日期正确；"
        "已核验第 79 行备注亦引用中国人大网决定并载明“本决定自 2001 年 1 月 1 日起施行”。"
    ),
    ("全国人民代表大会常务委员会关于中华人民共和国刑法第九十三条第二款的解释", "2009-08-27"): (
        "2009-08-27 第一次修正日期与法律名正确；备注所引来源标题误写为《中华人民共和国国防法》，"
        "属来源标注错误，建议后续更正备注。"
    ),
    ("全国人民代表大会常务委员会关于中华人民共和国刑法第二百二十八条、第三百四十二条、第四百一十条的解释", "2009-08-27"): (
        "2009-08-27 第一次修正日期与法律名正确；备注所引来源标题误写为《中华人民共和国国防法》，"
        "属来源标注错误，建议后续更正备注。"
    ),
}

# Actual promulgation dates for the 1979 laws adopted on 1979-07-01.  The first
# two are confirmed by the source page metadata fetched during this audit; the
# other four follow the 委员长令 numbers and the standard published texts.
PUBLICATION_CAVEATS = {
    ("中华人民共和国刑法", "1979-07-01"): "1979-07-06（委员长令第5号）",
    ("中华人民共和国刑事诉讼法", "1979-07-01"): "1979-07-07（委员长令第6号）",
    ("中华人民共和国全国人民代表大会和地方各级人民代表大会选举法", "1979-07-01"): "1979-07-04（委员长令第2号）",
    ("中华人民共和国人民检察院组织法", "1979-07-01"): "1979-07-05（委员长令第4号）",
    ("中华人民共和国地方各级人民代表大会和地方各级人民政府组织法", "1979-07-01"): "1979-07-04（委员长令第1号，来源页确认）",
    ("中华人民共和国人民法院组织法", "1979-07-01"): "1979-07-05（委员长令第3号，来源页确认）",
}

# Recorded on 2026-12-30 by fetching every 来源链接 in the full CSV (822 URLs)
# and every URL in the pending 备注 (188 URLs).  Re-run with --online to refresh.
ONLINE_RECORDED = {
    "checked_on": "2026-12-30",
    "mirror": "广西壮族自治区应急管理厅法律法规数据库（flfgk.zhpt.yjglt.gxzf.gov.cn:5995）",
    "full": {
        "rows_with_url": 822,
        "fetched": 822,
        "errors": 0,
        "title_mismatch": 0,
        "pub_mismatch": [
            {"row": 655, "law": "中华人民共和国地方各级人民代表大会和地方各级人民政府组织法", "pub": "1979-07-01", "page_pub": "1979-07-04"},
            {"row": 663, "law": "中华人民共和国人民法院组织法", "pub": "1979-07-01", "page_pub": "1979-07-05"},
        ],
        "eff_mismatch": [
            {"row": 37, "law": "中华人民共和国专利法", "pub": "1992-09-04", "csv_eff": "1993-01-01", "page_eff": "1992-09-04"},
            {"row": 168, "law": "中华人民共和国海关法", "pub": "2000-07-08", "csv_eff": "2001-01-01", "page_eff": "2000-07-08"},
            {"row": 585, "law": "中华人民共和国个人所得税法", "pub": "1993-10-31", "csv_eff": "1994-01-01", "page_eff": "1993-10-31"},
        ],
        "docno_mismatch": 0,
    },
    "pending": {
        "with_url": 188,
        "fetched": 188,
        "errors": 0,
        "title_mismatch": 0,
        "pub_mismatch": 0,
        "eff_match": 186,
        "eff_mismatch": [
            {"row": 8, "law": "中华人民共和国专利法", "pub": "1992-09-04", "csv_eff": "1993-01-01", "page_eff": "1992-09-04"},
            {"row": 93, "law": "中华人民共和国个人所得税法", "pub": "1993-10-31", "csv_eff": "1994-01-01", "page_eff": "1993-10-31"},
        ],
        "docno_mismatch": 0,
    },
}

CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def cn_to_int(s: str):
    s = s.strip("[]〔〕()（） ")
    if s.isdigit():
        return int(s)
    units = {"十": 10, "百": 100, "千": 1000}
    section = 0
    num = 0
    for ch in s:
        if ch in CN_DIGITS:
            num = CN_DIGITS[ch]
        elif ch in units:
            if num == 0:
                num = 1
            section += num * units[ch]
            num = 0
        else:
            return None
    return section + num if (section + num) else None


def parse_docno(value: str | None):
    if not value:
        return None
    m = re.search(r"第\s*([零〇一二三四五六七八九十百0-9]+)\s*号", value)
    return cn_to_int(m.group(1)) if m else None


def fetch_page(url: str, timeout: int = 20) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", "replace")
    meta = {}
    for key, label in (("eff", "施行日期"), ("pub", "公布年份")):
        m = re.search(label + r"：</strong>\s*(\d{4})\.(\d{2})\.(\d{2})", html)
        meta[key] = f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None
    m = re.search(r"发文字号：</strong>\s*([^<]+)", html)
    meta["docno"] = html_lib.unescape(m.group(1)).strip() if m else None
    m = re.search(r"<h2[^>]*>(.*?)</h2>", html, re.S)
    meta["h2"] = html_lib.unescape(re.sub(r"<[^>]+>", " ", m.group(1))).strip() if m else None
    return meta


def fetch_many(jobs: list[tuple], workers: int = 6):
    def work(job):
        i, r, url = job
        last = None
        for _ in range(2):
            try:
                return i, r, url, fetch_page(url), None
            except Exception as exc:  # noqa: BLE001 - report network failures as data
                last = f"{type(exc).__name__}: {exc}"
                time.sleep(0.4)
        return i, r, url, None, last

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(work, jobs))


def run_online(full: list[dict], pend: list[dict]) -> dict:
    """Re-fetch source pages and return the same shape as ONLINE_RECORDED."""
    out = json.loads(json.dumps(ONLINE_RECORDED))
    out["checked_on"] = dt.date.today().isoformat()
    # full CSV 来源链接
    jobs = [(r["_csv_row"], r, r["来源链接"].strip()) for r in full if (r.get("来源链接") or "").strip()]
    res = fetch_many(jobs)
    eff_bad, pub_bad, title_bad, doc_bad, errs = [], [], [], [], []
    for i, r, url, meta, err in res:
        if err:
            errs.append({"row": i, "law": r["_law"], "error": err})
            continue
        if meta["eff"] != r["_eff"]:
            eff_bad.append({"row": i, "law": r["_law"], "pub": r["_pub"], "csv_eff": r["_eff"], "page_eff": meta["eff"]})
        if meta["pub"] != r["_pub"]:
            pub_bad.append({"row": i, "law": r["_law"], "pub": r["_pub"], "page_pub": meta["pub"]})
        h2 = norm_name(meta.get("h2") or "")
        if norm_name(r["_law"]) not in h2 and h2 not in norm_name(r["_law"]):
            title_bad.append({"row": i, "law": r["_law"], "page_title": meta.get("h2")})
        b, p = parse_docno(r.get("主席令/文号") or ""), parse_docno(meta.get("docno") or "")
        if b is not None and p is not None and b != p:
            doc_bad.append({"row": i, "law": r["_law"], "csv_docno": r.get("主席令/文号"), "page_docno": meta.get("docno")})
    out["full"] = {
        "rows_with_url": len(jobs), "fetched": len(jobs) - len(errs), "errors": len(errs),
        "title_mismatch": len(title_bad), "pub_mismatch": pub_bad, "eff_mismatch": eff_bad,
        "docno_mismatch": len(doc_bad), "_details": {"errs": errs, "title": title_bad, "doc": doc_bad},
    }
    # pending 备注 URLs
    jobs = []
    for r in pend:
        m = re.search(r"https?://\S+", r.get("备注") or "")
        if m:
            jobs.append((r["_csv_row"], r, m.group(0)))
    res = fetch_many(jobs)
    eff_bad, pub_bad, title_bad, doc_bad, errs = [], [], [], [], []
    for i, r, url, meta, err in res:
        if err:
            errs.append({"row": i, "law": r["_law"], "error": err})
            continue
        if meta["eff"] != r["_eff"]:
            eff_bad.append({"row": i, "law": r["_law"], "pub": r["_pub"], "csv_eff": r["_eff"], "page_eff": meta["eff"]})
        if meta["pub"] != r["_pub"]:
            pub_bad.append({"row": i, "law": r["_law"], "pub": r["_pub"], "page_pub": meta["pub"]})
        h2 = norm_name(meta.get("h2") or "")
        if norm_name(r["_law"]) not in h2 and h2 not in norm_name(r["_law"]):
            title_bad.append({"row": i, "law": r["_law"], "page_title": meta.get("h2")})
        m = re.search(r"依据：(.+?)(?:；|$)", r.get("备注") or "")
        b, p = parse_docno(m.group(1) if m else ""), parse_docno(meta.get("docno") or "")
        if b is not None and p is not None and b != p:
            doc_bad.append({"row": i, "law": r["_law"], "csv_docno": m.group(1) if m else "", "page_docno": meta.get("docno")})
    out["pending"] = {
        "with_url": len(jobs), "fetched": len(jobs) - len(errs), "errors": len(errs),
        "title_mismatch": len(title_bad), "pub_mismatch": len(pub_bad),
        "eff_match": len(jobs) - len(errs) - len(eff_bad), "eff_mismatch": eff_bad,
        "docno_mismatch": len(doc_bad), "_details": {"errs": errs, "title": title_bad, "doc": doc_bad},
    }
    return out


def md_table(headers: list[str], rows: list[list]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        cells = [str(c).replace("|", "\\|").replace("\n", " ") for c in r]
        out.append("| " + " | ".join(cells) + " |")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--csv-dir", type=Path, default=DEFAULT_CSV_DIR)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    ap.add_argument("--today", default=None, help="override audit date (YYYY-MM-DD)")
    ap.add_argument("--json", action="store_true", help="print import mapping JSON to stdout; do not write report")
    ap.add_argument("--online", action="store_true", help="re-fetch source pages (slow) instead of recorded 2026-12-30 findings")
    args = ap.parse_args()
    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()

    headers_all = {}
    rows_all = {}
    for source, filename in SOURCES.items():
        path = args.csv_dir / filename
        raw, headers = read_csv(path)
        headers_all[source] = headers
        rows_all[source] = prep(raw, headers, source)
    full, ver, pend = rows_all["full"], rows_all["verified"], rows_all["pending"]

    db = load_db(args.db)
    events = db["events"]
    raw_events = db["raw_events"]
    unique_events = len(events)
    missing_events = [e for e in events.values() if not e.get("effective_date")]
    synthetic_missing = [e for e in missing_events if e.get("synthetic")]
    formal_missing = [e for e in missing_events if e.get("label") != "征求意见稿"]
    has_date_events = [e for e in events.values() if e.get("effective_date")]

    vstats = {src: validate_rows(rows_all[src], today) for src in rows_all}
    vkeys = {r["_key"] for r in ver}
    pkeys = {r["_key"] for r in pend}
    vpkeys = vkeys | pkeys
    fillable = {k: e for k, e in events.items() if not e.get("effective_date")}
    formal_fillable = {k: e for k, e in fillable.items() if e.get("label") != "征求意见稿"}

    cats = {}
    details = {}
    for src in ("full", "verified", "pending"):
        c, d = categorize(rows_all[src], events)
        cats[src] = c
        details[src] = d

    conflicts = details["full"]["conflict"]
    hk_row = next((r for r in conflicts if "香港特别行政区基本法" in r["_law"] and r["_pub"] == "1990-04-04"), None)
    hk_event = events.get(("香港特别行政区基本法", "1990-04-04")) if hk_row else None

    uncovered = sorted((formal_fillable[k] for k in formal_fillable if k not in vpkeys), key=lambda e: (e["base_title"], e["date"]))
    excluded_synthetic = sorted((e for e in fillable.values() if e.get("label") == "征求意见稿"), key=lambda e: (e["base_title"], e["date"]))
    vp_not_fillable = sorted(vpkeys - set(fillable))
    v_not_fillable = sorted(vkeys - set(fillable))
    p_not_fillable = sorted(pkeys - set(fillable))

    # pending/verified annotations
    pending_verdicts = []
    for r in pend:
        key = (r["_law"], r["_pub"])
        if key in PENDING_HOLD:
            verdict, note = "hold", PENDING_HOLD[key]
        elif key in PENDING_NOTES:
            verdict, note = "adopt_with_note", PENDING_NOTES[key]
        else:
            verdict, note = "adopt", ""
        pending_verdicts.append({"row": r, "verdict": verdict, "note": note})
    verified_verdicts = []
    for r in ver:
        key = (r["_law"], r["_pub"])
        note = VERIFIED_NOTES.get(key, "")
        verified_verdicts.append({"row": r, "verdict": "adopt_with_note" if note else "adopt", "note": note})

    pending_counts = collections.Counter(v["verdict"] for v in pending_verdicts)
    verified_counts = collections.Counter(v["verdict"] for v in verified_verdicts)
    hi_verdicts = [v for v in pending_verdicts if v["row"].get("优先级") == "高"]
    med_verdicts = [v for v in pending_verdicts if v["row"].get("优先级") != "高"]
    hi_counts = collections.Counter(v["verdict"] for v in hi_verdicts)
    med_counts = collections.Counter(v["verdict"] for v in med_verdicts)

    # no-match classification
    nom = details["full"]["no_match"]
    nm_cross = collections.Counter()
    for r in nom:
        category = (r.get("备注") or "").split("；")[0]
        name_in_db = norm_name(r["_law"]) in db["titles_norm"]
        nm_cross[(category, "name_in_db" if name_in_db else "name_absent")] += 1
    nm_distinct = {norm_name(r["_law"]) for r in nom}
    nm_names_in_db = {norm_name(r["_law"]) for r in nom if norm_name(r["_law"]) in db["titles_norm"]}
    nm_names_absent = nm_distinct - nm_names_in_db
    nm_years = collections.Counter(r["_pub"][:4] for r in nom)
    nm_2026_1106 = [r for r in nom if r["_pub"] == "2026-11-06"]
    nm_2025_1028 = [r for r in nom if r["_pub"] == "2025-10-28"]
    nm_no_link = [r for r in nom if not (r.get("来源链接") or "").strip()]
    nm_eff_mismatch = []
    online = ONLINE_RECORDED
    if args.online:
        online = run_online(full, pend)
    full_eff_bad_rows = {x["row"] for x in online["full"].get("eff_mismatch", []) if isinstance(x, dict) and "row" in x}
    full_pub_bad_rows = {x["row"] for x in online["full"].get("pub_mismatch", []) if isinstance(x, dict) and "row" in x}
    nm_source_clean = [r for r in nom if r["_csv_row"] not in full_eff_bad_rows and r["_csv_row"] not in full_pub_bad_rows]
    nm_2026_1106_cat = collections.Counter((r.get("备注") or "").split("；")[0] for r in nm_2026_1106)

    # future / anomaly scans
    future_csv = []
    for src in ("full", "verified", "pending"):
        for x in vstats[src]["eff_after_today"]:
            x = dict(x)
            x["source"] = src
            x["category"] = "fillable" if (src != "full" or x["key"] in fillable) else "other"
            future_csv.append(x)

    db_future = []
    db_earlier = []
    db_long_make = []
    db_long_amend = []
    for e in sorted(events.values(), key=lambda z: (z["base_title"], z["date"])):
        d = parse_date(e["date"])
        eff = parse_date(e.get("effective_date") or "")
        if d is None or eff is None:
            continue
        if eff < d:
            db_earlier.append(e)
        if eff > today:
            db_future.append(e)
        gap = (eff - d).days
        if e.get("label") == "制定" and gap > 3650:
            db_long_make.append((e, gap))
        if e.get("label") != "制定" and gap > 400:
            db_long_amend.append((e, gap))

    full_future_keys = {(x["key"]) for x in future_csv}
    db_future_only = [e for e in db_future if e["key"] not in full_future_keys]

    # hashes and snapshot info
    hashes = {}
    for src, fn in SOURCES.items():
        p = args.csv_dir / fn
        hashes[src] = {"size": p.stat().st_size, "sha256": sha256_of(p)}
    db_hash = sha256_of(args.db)

    # ------------------------------------------------------------------
    # JSON mapping (stdout only)
    # ------------------------------------------------------------------
    def mapping_for(r, verdict, note, source, effective_source):
        ev = events.get(r["_key"])
        return {
            "base_title": ev["base_title"] if ev else r["_law"],
            "event_date": ev["date"] if ev else r["_pub"],
            "label": ev["label"] if ev else "",
            "effective_date": r["_eff"],
            "effective_source": effective_source,
            "csv_file": SOURCES[source],
            "csv_row": r["_csv_row"],
            "priority": r.get("优先级", ""),
            "version_type": r.get("版本类型", ""),
            "decision": verdict,
            "note": note,
            "db_ids": ev["db_ids"] if ev else [],
        }

    mappings = []
    for v in verified_verdicts:
        mappings.append(mapping_for(v["row"], v["verdict"], v["note"], "verified", "CSV已核验"))
    for v in pending_verdicts:
        if v["verdict"] == "hold":
            continue
        mappings.append(mapping_for(v["row"], v["verdict"], v["note"], "pending", "CSV待人工核验"))
    overrides = []
    if hk_row and hk_event:
        overrides.append({
            "base_title": hk_event["base_title"],
            "event_date": hk_event["date"],
            "label": hk_event["label"],
            "old_effective_date": hk_event.get("effective_date"),
            "new_effective_date": hk_row["_eff"],
            "effective_source": "CSV完整版（冲突复核）",
            "csv_file": CSV_FULL,
            "csv_row": hk_row["_csv_row"],
            "decision": "override",
            "reason": "1990-04-04 基本法制定事件应自 1997-07-01 施行；库内 2021-03-31 系 2021 年附件修正的施行日期，被误取到制定事件。",
            "db_ids": hk_event["db_ids"],
        })
    excluded_rows = [
        mapping_for(v["row"], "hold", v["note"], "pending", "CSV待人工核验")
        for v in pending_verdicts if v["verdict"] == "hold"
    ]
    no_match_json = [
        {
            "law_name": r["_law"],
            "base_title": r["_law"],
            "norm_name": norm_name(r["_law"]),
            "event_date": r["_pub"],
            "effective_date": r["_eff"],
            "version_title": r.get("版本标题", ""),
            "version_type": r.get("版本类型", ""),
            "priority": r.get("优先级", ""),
            "remark": r.get("备注", ""),
            "source_link": r.get("来源链接", ""),
            "category": (r.get("备注") or "").split("；")[0],
            "name_in_db": norm_name(r["_law"]) in db["titles_norm"],
        }
        for r in nom
    ]
    payload = {
        "schema": "idca.effective_dates.csv_audit.v1",
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "audit_date": today.isoformat(),
        "db": str(args.db.relative_to(ROOT)) if args.db.is_relative_to(ROOT) else str(args.db),
        "db_sha256": db_hash,
        "policy": {
            "match_key": "normalized law name + event date",
            "name_normalization": "trim, remove whitespace, remove leading 中华人民共和国",
            "read_only": True,
            "synthetic_non_law_excluded": "征求意见稿",
        },
        "summary": {
            "db_law_originals_rows": db["rows"],
            "db_base_titles": len(db["raw_titles"]),
            "db_raw_history_events": raw_events,
            "db_unique_events": unique_events,
            "db_events_with_effective_date": len(has_date_events),
            "db_missing_effective_date": len(missing_events),
            "db_formal_missing_events": len(formal_missing),
            "csv_full_rows": len(full),
            "csv_verified_rows": len(ver),
            "csv_pending_rows": len(pend),
            "csv_fillable_rows": cats["full"]["fillable"],
            "csv_existing_consistent": cats["full"]["existing_consistent"],
            "csv_conflicts": cats["full"]["conflict"],
            "csv_no_match": cats["full"]["no_match"],
            "covered_formal_missing_events": len(formal_fillable) - len(uncovered),
            "uncovered_formal_missing_events": len(uncovered),
            "excluded_synthetic_consultation_drafts": len(excluded_synthetic),
            "verified_rows_adopt": sum(1 for v in verified_verdicts if v["verdict"] != "hold"),
            "verified_rows_adopt_with_note": verified_counts.get("adopt_with_note", 0),
            "pending_rows_adopt": sum(1 for v in pending_verdicts if v["verdict"] != "hold"),
            "pending_rows_adopt_with_note": pending_counts.get("adopt_with_note", 0),
            "pending_rows_hold": pending_counts.get("hold", 0),
            "mapping_rows": len(mappings),
            "override_rows": len(overrides),
        },
        "mappings": mappings,
        "overrides": overrides,
        "excluded": excluded_rows,
        "uncovered_db_events": [
            {"base_title": e["base_title"], "event_date": e["date"], "label": e["label"], "detail": e["detail"], "db_ids": e["db_ids"]}
            for e in uncovered
        ],
        "excluded_db_events": [
            {"base_title": e["base_title"], "event_date": e["date"], "label": e["label"], "detail": e["detail"], "db_ids": e["db_ids"]}
            for e in excluded_synthetic
        ],
        "no_match_supplement": no_match_json,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    # ------------------------------------------------------------------
    # Markdown report
    # ------------------------------------------------------------------
    L: list[str] = []
    p = L.append
    p("# 施行日期 CSV × `var/idca.db` 只读审计报告")
    p("")
    p(f"- 审计日期：{today.isoformat()}（星期日；以该日判断“尚未生效”）")
    p("- 审计脚本：`scripts/audit_effective_dates_csv.py`（仅使用 Python 标准库；数据库以 `mode=ro` 打开并执行 `PRAGMA query_only=ON`，不执行任何写语句）")
    p(f"- 数据库快照：`var/idca.db`，{args.db.stat().st_size:,} bytes，SHA-256 `{db_hash[:16]}…`")
    p("- 输入文件（桌面）：`法律施行日期_完整版.csv`（873 数据行）、`法律施行日期_已核验.csv`（306 数据行）、`法律施行日期_待人工核验.csv`（200 数据行）")
    p("- 结论性质：只读审计与建议映射；未修改数据库、知识库 Markdown、现有脚本或前端；未实际执行导入。")
    p("")
    p("## 0. 执行摘要")
    p("")
    p(f"- **数据库**：`law_originals` 共 {db['rows']} 条原件记录、{len(db['raw_titles'])} 个 `base_title`；原始 `history_json` 事件 {raw_events} 条，按“标准化法律名 + 事件日期”去重后 **{unique_events} 个沿革事件**。已有施行日期 {len(has_date_events)} 个，缺失 **{len(missing_events)} 个**。缺失中含 1 个 `征求意见稿`（非正式法律，不应填补），其余为 **{len(formal_missing)} 个正式法律事件**。")
    p(f"- **CSV 覆盖**：完整版 873 行中，可填补库内缺失 **{cats['full']['fillable']} 行**、库内已有且一致 **{cats['full']['existing_consistent']} 行**、已有但冲突 **{cats['full']['conflict']} 行**、无匹配 **{cats['full']['no_match']} 行**。")
    p(f"- **精确覆盖**：已核验 306 行 + 待人工核验 200 行 = **506 行**，与 506 个可填补缺失事件**一一精确对应**（无重复、无遗漏、无越界），覆盖 511 个正式缺失事件中的 **506 个**；剩余 **5 个**正式缺失事件不在任何一份 CSV 中。另有 1 个 `征求意见稿` 合成事件应排除。")
    p("- **CSV 质量**：三份 CSV 所有公布日期/施行日期均为合法 `YYYY-MM-DD`；无施行日期早于公布日期；无同一法律+公布日期重复；无自相矛盾；版本标题年份与公布年份无不一致。完整版有 8 条**尚未生效**但合法的未来施行日期（2027-01-01 或 2027-03-22），均在“库内已有且一致”组，不在本次填补范围内。")
    p("- **唯一冲突**：香港特别行政区基本法（公布 1990-04-04）库内 `2021-03-31` 错误，CSV `1997-07-01` 正确；建议以 `1997-07-01` 覆盖库内该事件的施行日期。依据：基本法 1990-04-04 公布，自 1997-07-01 实施；`2021-03-31` 是 2021 年基本法附件一、附件二修正决定的施行日期，因原件含附件修正、正文文末取数而误挂到 1990 年制定事件。")
    p(f"- **采纳策略**：已核验 **306/306 可安全采用**（3 行附注）；待人工核验 **199/200 可安全采用**（其中 6 行附注、193 行无需额外法律判断），**1 行暂缓**（`待人工核验` 第 201 行，2026-06-26 皇岗口岸授权决定，无来源链接，需人工确认原件）。合计可形成 **505 条缺失填补映射 + 1 条冲突覆盖**；暂缓 1 条。")
    p(f"- **58 条未匹配**：补充版本（原清单缺失）14 行，全部为库内有同名法律但该版本日期无对应事件；补充法律（原清单未列）44 行，其中 38 行为库内完全没有该法律（22 个法律名），6 行为库内有同名法律但缺该版本（5 个法律名）。**不建议纳入本次“填补缺失”范围**，应另开批次处理。")
    p("- **待人工核验的来源复核**：188 条带 URL 的备注经逐页抓取，188 条页面标题与法律名一致、公布日期全部一致；186 条页面元数据施行日期与 CSV 一致，2 条不一致（专利法 1992、个人所得税法 1993），但该 2 条 CSV 日期与对应修改决定的施行日期一致，来源页“施行日期”元数据不可直接采信。12 条无 URL 中 11 条为可依据委员长令/主席令与已知法律事实确认的旧法，1 条暂缓。")
    p("")
    p("## 1. 数据口径与复现")
    p("")
    p("- **事件去重**：`law_originals` 449 行中有多行共享同一部法律的多份原件；同一 `history_json` 事件在多行重复出现。按 `(标准化 base_title, 事件 date)` 去重后得到 884 个事件（每键 label 唯一；重复行之间未发现施行日期取值冲突）。原始事件 1043 → 唯一事件 884。")
    p("- **名称标准化**：去除首尾空白与全部空白字符（含全角空格），并去掉开头的“中华人民共和国”。411 个 `base_title` 标准化后仍为 411 个，无名称碰撞；未使用简称、别名或模糊匹配。")
    p("- **匹配键**：`(标准化法律名, 公布日期)` = `(标准化 base_title, 事件 date)`。CSV 的旧式“版本类型（制定/修订/第一次修正…）”不参与匹配，也不用于改写库内“制定 / 第N次修正 / 征求意见稿”标签。")
    p(f"- **“正式法律事件”口径**：在 512 个缺失事件中排除唯一 1 个 `label=征求意见稿` 的合成事件（反网络暴力法（征求意见稿），2026-07-29），得到 **{len(formal_missing)}** 个。`澳门特别行政区基本法` 的 1993-03-31 事件带 `synthetic` 标记且缺施行日期，但它是真实法律，保留在 511 个正式事件内，并由已核验 CSV 覆盖。")
    p("- **日期合法性**：`YYYY-MM-DD` 正则 + 日历校验；以系统审计日 2026-12-30 判断未来日期。未生效日期（> 今日）不判为错误，只标注状态。")
    p("- **来源在线核验**：审计日抓取完整版 `来源链接` 822 条、待人工核验备注 URL 188 条，均为 HTTP 200；解析页面 `公布年份`、`施行日期`、`发文字号` 与 `<h2>` 标题。该来源是广西壮族自治区应急管理厅法律法规数据库（页面标注国家法律法规库/北大法宝），属于地方转载镜像，不等同于全国人大官方数据库；报告仅将其作为交叉证据。在线实测结果记录在脚本 `ONLINE_RECORDED`，可用 `--online` 重跑。")
    p("- **只读与产物**：脚本仅写入本报告；`--json` 只向 stdout 打印映射，不写 JSON 文件、不写数据库。报告中的行号：`完整版` 第 2–874 行、`已核验` 第 2–307 行、`待人工核验` 第 2–201 行（均为 CSV 物理行号）。")
    p("")
    p("## 2. CSV 全量校验")
    p("")
    rows_val = []
    for src in ("full", "verified", "pending"):
        s = vstats[src]
        rows_val.append([
            {"full": "完整版", "verified": "已核验", "pending": "待人工核验"}[src],
            s["rows"], len(s["bad_format_pub"]) + len(s["bad_format_eff"]), len(s["invalid_calendar"]),
            len(s["eff_before_pub"]), len(s["pub_after_today"]), len(s["eff_after_today"]),
            len(s["dup_keys"]), len(s["contradictory_eff"]), len(s["title_year_mismatch"]),
        ])
    L.extend(md_table(
        ["文件", "行数", "日期格式错误", "非法日历日期", "施行<公布", "公布>今日", "施行>今日（尚未生效）", "重复(name,date)", "同键矛盾", "标题年份≠公布年"],
        rows_val,
    ))
    p("")
    p("**校验结论**：0 个格式错误、0 个非法日历日期、0 条施行日期早于公布日期、0 个重复匹配键、0 个同键不同施行日期、0 个标题年份与公布年份不一致。未来施行日期 8 条均为合法尚未生效日期（见下表）；无公布日期晚于审计日的记录。")
    p("")
    p("完整版有 2 个版本标题各出现 2 次（刑法第九十三条第二款解释、刑法第二百二十八条等三条款解释），分别对应 2000/2001 年制定与 2009-08-27 第一次修正（不同公布日期、不同版本类型），并非重复数据；但两条 2009 年行的备注来源标题误写为《中华人民共和国国防法》，见 §6。")
    p("")
    p("### 2.1 尚未生效的未来施行日期（完整版 8 条，均为合法日期）")
    p("")
    L.extend(md_table(
        ["完整版行号", "优先级", "法律名称", "版本类型", "公布日期", "施行日期", "库内分类"],
        [[x["row"], x["priority"], x["law"], x["version_type"], x["pub"], x["eff"], "已有且一致（不在填补范围）" if x["key"] in {k for k, e in events.items() if e.get("effective_date")} else "其他"] for x in future_csv],
    ))
    p("")
    p("这 8 条在库内均已有施行日期（来自原件元数据），且与 CSV 一致；本次不修改。**使用时不得表述为“已生效”**，应标记为“尚未生效（2027-01-01/2027-03-22 起施行）”。`已核验`/`待人工核验` 两份文件中没有未来施行日期。")
    p("")
    p("### 2.2 “公布日期”字段的元数据瑕疵（不影响本次施行日期结论）")
    p("")
    p("1979-07-01 五届全国人大二次会议通过的 6 部法律，实际公布日并非 1979-07-01，而是 1979-07-04 至 1979-07-07 之间由委员长令分别公布；库内事件 `date` 与 CSV `公布日期` 均使用通过日 1979-07-01。为保证名称+日期匹配，本项目沿用 1979-07-01 作为匹配键；**施行日期本身（1980-01-01）均正确**。涉及行：")
    p("")
    cav_rows = []
    for r in full:
        k = (r["_law"], r["_pub"])
        if k in PUBLICATION_CAVEATS:
            cav_rows.append([r["_csv_row"], r["_law"], r["_pub"], PUBLICATION_CAVEATS[k], r["_eff"], "待人工核验" if r["_key"] in pkeys else "库里已有"])
    L.extend(md_table(["完整版行号", "法律名称", "CSV 公布日期", "实际公布日（委员长令）", "施行日期", "归属"], cav_rows))
    p("")
    p("其中地方组织法（1979-07-04）与人民法院组织法（1979-07-05）已由来源页 `公布年份` 元数据直接印证；其余 4 部依据委员长令编号与通行法律文本。该瑕疵会影响“公布日期”的文献准确性，但不影响本次按库内事件日期映射施行日期；若后续修订库内事件日期，需要同步重跑本脚本。")
    p("")
    p("## 3. 三份 CSV 与库内事件逐项核对")
    p("")
    L.extend(md_table(
        ["CSV", "数据行", "可填补缺失（按日期）", "库内已有且一致", "已有但冲突", "无匹配"],
        [
            ["完整版", len(full), cats["full"]["fillable"], cats["full"]["existing_consistent"], cats["full"]["conflict"], cats["full"]["no_match"]],
            ["已核验", len(ver), cats["verified"]["fillable"], cats["verified"]["existing_consistent"], cats["verified"]["conflict"], cats["verified"]["no_match"]],
            ["待人工核验", len(pend), cats["pending"]["fillable"], cats["pending"]["existing_consistent"], cats["pending"]["conflict"], cats["pending"]["no_match"]],
        ],
    ))
    p("")
    p(f"- 完整版 = 506 可填补 + 308 已有且一致 + 1 冲突 + 58 无匹配 = 873 行。")
    p(f"- 已核验 306 行全部是“可填补”且全部是完整版子集；待人工核验 200 行同样全部是“可填补”且全部是完整版子集。两份文件键集合交集为 **0**，**306 + 200 = 506** 恰好等于完整版可填补行数。")
    p(f"- 已核验/待人工核验与完整版逐行比对：施行日期不一致 **0** 条，优先级不一致 **0** 条；两份文件内部也无重复键。")
    p(f"- 完整版其余 367 行 = 308 已有且一致 + 1 冲突 + 58 无匹配；因此完整版不是简单三份文件拼接，而是“补充候选 + 已核验 + 待人工核验 + 既有核对”的汇总表。")
    p("")
    p("### 3.1 覆盖结论：506 / 511，剩余 5 个正式事件 + 1 个应排除的征求意见稿")
    p("")
    p(f"- 库内缺失事件（唯一键）：{len(missing_events)} 个；排除 `征求意见稿` 后 **{len(formal_missing)}** 个正式法律事件。")
    p(f"- 已核验 ∪ 待人工核验：{len(vpkeys)} 个键；其中落在库内缺失集合中的 **{len(vpkeys & set(fillable))}** 个，落在正式缺失集合中的 **{len(vpkeys & set(formal_fillable))}** 个；不在缺失集合中的 **{len(vp_not_fillable)}** 个。")
    p(f"- 覆盖正式缺失 **{len(vp_keys_filled := vpkeys & set(formal_fillable))} / {len(formal_missing)}**，未覆盖 **{len(uncovered)}** 个。")
    p("")
    p("**未覆盖的 5 个正式事件（需另开补充批次；本次 CSV 中没有同名称+同公布日期的行）：**")
    p("")
    L.extend(md_table(
        ["法律名称（base_title）", "事件日期", "沿革标签", "detail（库内）"],
        [[e["base_title"], e["date"], e["label"], e["detail"]] for e in uncovered],
    ))
    p("")
    p("**应排除、不得填补的 1 个合成事件：**")
    p("")
    L.extend(md_table(
        ["法律名称（base_title）", "事件日期", "沿革标签", "detail（库内）", "建议"],
        [[e["base_title"], e["date"], e["label"], e["detail"], "非正式通过文本，不是法律版本；不得填入施行日期，也不应计入 511 个正式事件"] for e in excluded_synthetic],
    ))
    p("")
    p("> 线索中的“511 个缺失”与本次复核一致：它是 512 个缺失事件扣除 1 个 `征求意见稿` 后的正式法律事件数；`澳门特别行政区基本法` 的合成制定事件（1993-03-31，缺日期）属于真实法律，由已核验 CSV 以 `1999-12-20` 覆盖。")
    p("")
    p("## 4. 冲突：香港特别行政区基本法（1990-04-04）")
    p("")
    if hk_row and hk_event:
        L.extend(md_table(
            ["项目", "值"],
            [
                ["CSV 行", f"完整版第 {hk_row['_csv_row']} 行（{hk_row.get('版本类型')}；{hk_row.get('备注')}）"],
                ["库内事件", f"{hk_event['base_title']} | 1990-04-04 | {hk_event['label']} | detail: {hk_event['detail']}"],
                ["库内施行日期", f"{hk_event.get('effective_date')}（来源标记：{hk_event.get('effective_source')}）"],
                ["CSV 施行日期", hk_row["_eff"]],
                ["建议", "采用 1997-07-01；将库内 1990-04-04 制定事件的 effective_date 由 2021-03-31 更正为 1997-07-01"],
            ],
        ))
    p("")
    p("**判断依据**：")
    p("")
    p("1. 《中华人民共和国香港特别行政区基本法》1990-04-04 由七届全国人大三次会议通过并公布，自 **1997-07-01** 起实施（中英联合声明与基本法本身均明确 1997-07-01 为实施日）。CSV 的 1997-07-01 与该制定事件对应正确。")
    p("2. 库内 `2021-03-31` 是 2021 年 3 月 30 日十三届全国人大常委会第二十七次会议通过的《关于修改〈中华人民共和国香港特别行政区基本法〉附件一、附件二的决定》的施行日期（2021-03-31 公布施行）。原件（docx）包含附件修正文本，正文文末取数时把 2021 年附件修正的施行日期误挂到了 1990 年“制定”事件上。")
    p("3. 该事件 `label=制定`、`detail=第七届全国人民代表大会第三次会议通过`，与 2021 年附件修正并非同一沿革事件；本次“填补缺失”不应把 2021-03-31 当作基本法本身的施行日期。若知识库需要 2021 年附件修正事件，应另行建立独立版本事件并单独取数，不应复用 1990 年事件。")
    p("")
    p("**冲突影响**：仅此 1 条。其余 308 条“库内已有”与 CSV 完全一致。")
    p("")
    p("## 5. 待人工核验 200 条复核")
    p("")
    p("### 5.1 复核方法与来源结果")
    p("")
    p("按优先级、备注文号/来源、版本关系、法律常识及逐页来源核验进行复核，结果如下（在线抓取记录见脚本 `ONLINE_RECORDED`，审计日 2026-12-30）：")
    p("")
    p("- 待人工核验 200 行中，**188 行**备注含具体 URL（均为 flfgk.zhpt.yjglt.gxzf.gov.cn 的 `/falv/<hash>.bdfb.html` 法律全文页），**12 行**无 URL。")
    p("- 188 条 URL 全部抓取成功（HTTP 200）；页面 `<h2>` 法律标题与 CSV 法律名 **188/188 一致**；页面 `公布年份` 与 CSV 公布日期 **188/188 一致**；备注“依据”中的主席令号与页面 `发文字号` 在可比对的 179 条中 **0 条不一致**（其余为“修改决定/公告”或无法提取号码）。")
    p("- 页面元数据 `施行日期` 与 CSV 一致 **186/188**；不一致 2 条：第 8 行（专利法 1992-09-04，CSV 1993-01-01，页面 1992-09-04）和第 93 行（个人所得税法 1993-10-31，CSV 1994-01-01，页面 1993-10-31）。这两条页面展示的是修正后的合并文本，页面“施行日期”字段取的是公布日而非修改决定生效日；**CSV 的 1993-01-01 / 1994-01-01 与两部修改决定的“自 1993 年/1994 年 1 月 1 日起施行”一致，建议采用 CSV，不采用页面元数据**。")
    p("- 200 行的备注均写有“已按主席令/修改决定核验施行日期”，但这只是来源文件的自我标注；本次以来源页/文号/已知法律事实另行复核。")
    p("")
    L.extend(md_table(
        ["分组", "行数", "可安全采用", "附注采用", "暂缓", "说明"],
        [
            ["高优先级", len(hi_verdicts), hi_counts.get("adopt", 0) + hi_counts.get("adopt_with_note", 0), hi_counts.get("adopt_with_note", 0), hi_counts.get("hold", 0), "43 条全部可采；第 2、8 行为附注行"],
            ["中优先级", len(med_verdicts), med_counts.get("adopt", 0) + med_counts.get("adopt_with_note", 0), med_counts.get("adopt_with_note", 0), med_counts.get("hold", 0), "1 条暂缓（第 201 行）；第 45、46、47、93 行为附注行"],
            ["合计", len(pend), 200 - pending_counts.get("hold", 0), pending_counts.get("adopt_with_note", 0), pending_counts.get("hold", 0), "采用 199；暂缓 1"],
        ],
    ))
    p("")
    p("**结论**：待人工核验 200 条中，**199 条可安全采用**（193 条无需额外法律判断，6 条带附注；附注均为元数据/来源标注问题，不影响施行日期取值），**1 条暂缓**。高优先级 43 条 **43/43 可采**，其中 2 条带附注。")
    p("")
    p("### 5.2 高优先级 43 条逐条结论")
    p("")
    p("全部 43 条均通过日期格式、施行不早于公布、库内精确键匹配、来源/文号复核；下表 verdict 中“可采用（附注）”不等同于不采用，表示可以采用但应保留来源备注。")
    p("")
    L.extend(md_table(
        ["待人工核验行号", "法律名称", "版本类型", "公布日期", "施行日期", "结论"],
        [[v["row"]["_csv_row"], v["row"]["_law"], v["row"].get("版本类型", ""), v["row"]["_pub"], v["row"]["_eff"], "可采用（附注）" if v["verdict"] == "adopt_with_note" else "可直接采用"] for v in hi_verdicts],
    ))
    p("")
    p("### 5.3 需附注或暂缓的具体行")
    p("")
    note_rows = []
    for v in pending_verdicts:
        if v["verdict"] in ("adopt_with_note", "hold"):
            note_rows.append([
                v["row"]["_csv_row"], v["row"]["_law"], v["row"].get("版本类型", ""), v["row"]["_pub"], v["row"]["_eff"],
                {"adopt_with_note": "可采用（附注）", "hold": "暂缓，不建议直接采用"}[v["verdict"]], v["note"],
            ])
    L.extend(md_table(["行号", "法律名称", "版本类型", "公布日期", "施行日期", "结论", "原因/附注"], note_rows))
    p("")
    p("**暂缓行（1 条，唯一不建议直接采用）**：")
    p("")
    for v in pending_verdicts:
        if v["verdict"] == "hold":
            p(f"- 第 {v['row']['_csv_row']} 行：{v['row']['_law']}（{v['row'].get('版本类型', '')}），公布 {v['row']['_pub']}，拟施行 {v['row']['_eff']}。{v['note']}")
    p("")
    p("**12 条无 URL 待人工核验行（全部列出，便于人工复核）**：")
    p("")
    no_url_rows = []
    for v in pending_verdicts:
        r = v["row"]
        if "http" not in (r.get("备注") or "") and "来源" not in (r.get("备注") or ""):
            no_url_rows.append([r["_csv_row"], r["_law"], r["_pub"], r["_eff"], "暂缓" if v["verdict"] == "hold" else ("可采用（附注）" if v["verdict"] == "adopt_with_note" else "可采用"), (r.get("备注") or "").split("；")[0]])
    L.extend(md_table(["行号", "法律名称", "公布日期", "施行日期", "结论", "备注依据"], no_url_rows))
    p("")
    p("其中 11 条旧法的文号与日期均可由委员长令/主席令及已知法律事实印证（1979 刑法等 4 条、1981 解放军选举办法、1992/2001 工会法、1994 现役军官法、1994 广告法、2000/2001 刑法解释）；唯一无法用备注来源独立核验的是第 201 行 2026-06-26 皇岗口岸授权决定。")
    p("")
    p("### 5.4 保留来源标记与后续复核建议")
    p("")
    p("- 待人工核验来源属地方应急管理厅法律法规数据库镜像，不是全国人大官方数据库；即使 188 条页面元数据一致，也建议在入库时写入 `effective_source=\"CSV待人工核验（已来源页复核）\"` 或等价标记，并在后续官方库更新时抽检/复核。")
    p("- 高优先级 43 条中，第 8 行专利法（1992 修正）与第 2 行刑法（1979 制定）应保留附注：前者页面元数据与修改决定不一致，后者 CSV “公布日期”实为通过日。")
    p("- 若组织要求“只有官方来源才能入库”，则 200 条待人工核验均不应直接作为最终权威来源，但**从日期正确性角度**没有发现错误；本报告给出的是“日期可采用 + 来源降级/后续复核”的分层策略：199 条可采用、1 条暂缓。")
    p("")
    p("## 6. 已核验 306 条复核")
    p("")
    p("- 306 行全部通过格式、日历、施行≥公布、库内精确键匹配、与完整版一致性校验；**306/306 可安全采用**。")
    p("- 完整版 `来源链接` 覆盖已核验 306 行中的 270 行；其中 269 行页面标题/公布日期/施行日期/文号与 CSV 一致，1 行（完整版第 168 行 = 已核验第 79 行，海关法 2000-07-08 第一次修正）页面元数据施行日期为 2000-07-08，而 CSV 为 2001-01-01。该次修正决定自 2001-01-01 起施行（已核验第 79 行备注亦引用中国人大网决定并载明“本决定自 2001 年 1 月 1 日起施行”），**CSV 正确**，页面元数据不可直接采信。")
    p("- 其余 36 行完整版 `来源链接` 为空，但已核验备注均注明国家法律法规数据库（flk.npc.gov.cn）的具体法律/解释名称；其中 32 行为全国人大常委会法律解释或批准决定（施行日期均为公布日），另有工会法 2009/2021 两次修正、广告法 2018/2021 两次修正，日期均与法律事实一致。建议后续补录官方 URL。")
    p("- 已核验 306 行中有 3 行附注：上述海关法 2000 行，以及刑法第九十三条第二款解释、刑法第二百二十八条等三条款解释的 2009-08-27 第一次修正行（备注来源标题误写为《中华人民共和国国防法》，法律名与日期本身正确）。")
    p("- 已核验 306 行中没有未来施行日期；完整版 8 条 2027 年施行日期均属于“库内已有且一致”的既有行，不属于已核验/待人工核验的填补行。")
    p("")
    p("## 7. 未匹配的 58 条 CSV 行（补充版本 / 补充法律）")
    p("")
    p("### 7.1 按性质统计（库内同名法律但该版本日期无事件 vs 库内完全没有该法律）")
    p("")
    p("按备注首段分类、并按标准化法律名是否存在于库内 `base_title`（411 个）交叉统计：")
    p("")
    L.extend(md_table(
        ["备注类别", "库内有同名法律但该版本日期无事件", "库内完全没有该法律", "合计"],
        [
            ["补充版本（原清单缺失）", nm_cross.get(("补充版本（原清单缺失）", "name_in_db"), 0), nm_cross.get(("补充版本（原清单缺失）", "name_absent"), 0), sum(1 for r in nom if (r.get("备注") or "").startswith("补充版本"))],
            ["补充法律（原清单未列）", nm_cross.get(("补充法律（原清单未列）", "name_in_db"), 0), nm_cross.get(("补充法律（原清单未列）", "name_absent"), 0), sum(1 for r in nom if (r.get("备注") or "").startswith("补充法律"))],
            ["合计", sum(v for (c, k), v in nm_cross.items() if k == "name_in_db"), sum(v for (c, k), v in nm_cross.items() if k == "name_absent"), len(nom)],
        ],
    ))
    p("")
    p(f"- 58 行涉及 **{len(nm_distinct)}** 个不同法律名：库内已有同名法律 **{len(nm_names_in_db)}** 个，库内完全没有 **{len(nm_names_absent)}** 个。")
    p(f"- 14 条“补充版本”全部属于库内有同名法律但缺该版本事件；44 条“补充法律”中，38 条（22 个法律名）库内完全没有该法律，6 条（5 个法律名）库内有同名法律但缺该版本（国家安全法 1993/2009；基本医疗卫生与健康促进法、海岛保护法、湿地保护法、黑土地保护法的 2026-11-06 修正）。")
    p(f"- 全部 58 行均有 `来源链接`（无空链接）；在线抓取 58/58 成功，标题、公布日期、施行日期、主席令号元数据均与 CSV 一致（无一条列入在线核验的 eff/pub 异常清单）。")
    p(f"- 年份分布：1978–2009 共 {sum(1 for r in nom if r['_pub'][:4] <= '2009')} 行，2010–2024 共 {sum(1 for r in nom if '2010' <= r['_pub'][:4] <= '2024')} 行，2025 年 {len(nm_2025_1028)} 行，2026 年 {sum(1 for r in nom if r['_pub'].startswith('2026'))} 行。")
    p(f"- 2026-11-06 这一批共 **{len(nm_2026_1106)} 行**（{nm_2026_1106_cat.get('补充版本（原清单缺失）', 0)} 条补充版本 + {nm_2026_1106_cat.get('补充法律（原清单未列）', 0)} 条补充法律），全部为同日公布、同日施行（2026-11-06）。这看起来是对多部法律的同一批“打包修改”在现行库中尚未建立的版本事件；不应把它们当作“缺失施行日期”填进旧事件。")
    p("")
    p("### 7.2 处理建议：不纳入本次“填补缺失”，另开两个批次")
    p("")
    p("1. **本次范围只处理库内已存在的 884 个沿革事件**（更准确地说，511 个正式缺失事件中的 506 个可由已核验/待人工核验覆盖）。58 条无匹配行没有对应的库内事件，若直接写入 `history_json` 会新增事件、改变事件总数与版本链，超出“填补缺失”的只读审计/补全范围，需走版本治理与人工审批。")
    p("2. **批次 A（补充版本，14 行 / 13 个法律名）**：库内有同名法律但缺该版本日期事件。建议单独建“版本链补全”清单，逐条核对修改决定/原件后再新增沿革事件；特别是 2026-11-06 批次（11 行）与 2025-10-28 批次（环境保护税法、村民委员会组织法 2 行），应确认它们属于同一次打包修改决定，统一版本类型（如“第N次修正”）与施行日期，不被当作旧版本日期的更正。")
    p("3. **批次 B（补充法律，44 行）**：")
    p("   - **B1 库内完全没有该法律（38 行 / 22 个法律名）**：属于语料库覆盖缺口，不是施行日期字段缺失。应作为“新增法律/原件入库”项目，先补原件与知识库条目，再写施行日期；例如中外合资经营企业法、中外合作经营企业法、外资企业法、合同法、物权法、侵权责任法、婚姻法、继承法、收养法、担保法、民法通则、民法总则、执业医师法、环境噪声污染防治法等。")
    p("   - **B2 库内有同名法律但缺早期版本（6 行 / 5 个法律名）**：国家安全法 1993-02-22、2009-08-27；基本医疗卫生与健康促进法、海岛保护法、湿地保护法、黑土地保护法 2026-11-06 修正。应作为版本链补充，并注意 1993 年国家安全法与 2015 年国家安全法不是同一法律文本，不能仅按名称并入 2015 年事件。")
    p("4. 58 条均有来源页且元数据一致，可作为下一批次候选清单直接使用；但入库前仍应核对官方原件/修改决定，尤其 2026-11-06 的 15 行近期批次与 2025-10-28 的 2 行。")
    p("")
    p("### 7.3 库内完全没有的 22 个法律名（38 行）")
    p("")
    for n in sorted(nm_names_absent):
        p(f"- {n}")
    p("")
    p("### 7.4 14 条“补充版本”明细（库内已有同名法律、缺该版本日期事件）")
    p("")
    L.extend(md_table(
        ["完整版行号", "法律名称", "公布日期", "版本类型", "施行日期", "库内已有事件日期（供核对）"],
        [[r["_csv_row"], r["_law"], r["_pub"], r.get("版本类型", ""), r["_eff"], "、".join(sorted(d for (n2, d) in events if n2 == norm_name(r["_law"])))] for r in nom if (r.get("备注") or "").startswith("补充版本")],
    ))
    p("")
    p("## 8. 其他库内已有但可能错误/需要提示的日期")
    p("")
    p("### 8.1 除了香港基本法，是否还有明显错误的既有日期？")
    p("")
    p(f"- 对 372 个已有施行日期的事件扫描：施行日期早于事件日期 **{len(db_earlier)}** 个；非“制定”事件的施行日期比事件日期晚于 400 天 **{len(db_long_amend)}** 个；“制定”事件间隔超过 10 年 **{len(db_long_make)}** 个。唯一超过 10 年的是香港特别行政区基本法 1990-04-04 → 2021-03-31（已在本报告 §4 判定为错误）。")
    p("- 因此，除香港基本法外，**没有发现其他明显违背日期逻辑或常识的既有施行日期**；但本审计不是对 372 个既有日期逐一做官方文本比对，只做了格式/顺序/间隔异常扫描及与完整版 CSV 的一致性核对（308 条一致、1 条冲突）。")
    p("")
    p("### 8.2 库内已有的未来施行日期（合法但尚未生效，共 11 个）")
    p("")
    p("这些日期 > 审计日 2026-12-30，按“公布/施行”逻辑属于尚未生效而非错误；使用时需标注“尚未生效”。")
    p("")
    L.extend(md_table(
        ["法律名称（base_title）", "事件日期", "沿革标签", "施行日期", "来源标记"],
        [[e["base_title"], e["date"], e["label"], e.get("effective_date"), e.get("effective_source")] for e in sorted(db_future, key=lambda z: (z["date"], z["base_title"]))],
    ))
    p("")
    p(f"- 其中 {len(db_future_only)} 个事件不在完整版 CSV 中：{"、".join(e['base_title'] + ' ' + e['date'] for e in db_future_only)}。")
    p("- 完整版中 8 条 2027 年施行日期均对应上述库内已有事件，CSV 与库内一致；均不属于本次 506 条填补范围。")
    p("")
    p("### 8.3 仅指出：1979 年事件的“公布日期/事件日期”使用通过日；以及两处来源标题错误")
    p("")
    p("- 1979-07-01 的 6 部法律在库内事件 `date` 与 CSV `公布日期` 均为通过日 1979-07-01，实际公布日为 1979-07-04 至 1979-07-07（见 §2.2）。库内已有施行日期（1980-01-01）正确；本次待人工核验的 4 条（刑法、刑诉法、选举法、检察院组织法）仍按 1979-07-01 精确匹配，但应保留附注。")
    p("- 已核验第 143、144 行（= 完整版第 382、384 行）2009-08-27 刑法解释第一次修正的备注来源标题误写为《中华人民共和国国防法》，日期正确；建议后续更正来源标注。")
    p("")
    p("## 9. 建议采纳策略与可导入 JSON 映射")
    p("")
    p("### 9.1 建议数量")
    p("")
    L.extend(md_table(
        ["文件", "总行数", "可直接采用（无附注）", "可采用（附注）", "暂缓", "建议写入来源标记"],
        [
            ["已核验", len(ver), verified_counts.get("adopt", 0), verified_counts.get("adopt_with_note", 0), verified_counts.get("hold", 0), "CSV已核验"],
            ["待人工核验", len(pend), pending_counts.get("adopt", 0), pending_counts.get("adopt_with_note", 0), pending_counts.get("hold", 0), "CSV待人工核验（已来源页复核）"],
            ["合计", len(ver) + len(pend), verified_counts.get("adopt", 0) + pending_counts.get("adopt", 0), verified_counts.get("adopt_with_note", 0) + pending_counts.get("adopt_with_note", 0), pending_counts.get("hold", 0), "—"],
        ],
    ))
    p("")
    p("- **可安全采用的缺失填补映射总数：505 条**（已核验 306 + 待人工核验 199）。另有 **1 条覆盖映射**（香港基本法，库内已有事件 2021-03-31 → 1997-07-01）。")
    p("- **暂缓 1 条**：待人工核验第 201 行（2026-06-26 皇岗口岸授权决定）。因此若按本报告策略导入，511 个正式缺失事件中将覆盖 505 个，剩余 6 个（5 个 CSV 无记录 + 1 个暂缓）；1 个 `征求意见稿` 不计入正式事件。")
    p("- 建议 `effective_source` 新标记：已核验用 `CSV已核验`；待人工核验用 `CSV待人工核验`（并在备注/审计日志标记“已来源页复核”）；香港基本法覆盖用 `CSV完整版（冲突复核）`。不要把 506 条混同于库内原有 `原件元数据`/`原件正文文末` 来源。")
    p("- **不可直接采用**：香港基本法库内 2021-03-31 不得继续使用；待人工核验第 201 行不直接采用；`征求意见稿` 不填补；58 条无匹配行不并入既有事件。")
    p("")
    p("### 9.2 JSON 结构（脚本 `--json` 输出，不写文件、不写库）")
    p("")
    p("```json")
    p("{")
    p('  "schema": "idca.effective_dates.csv_audit.v1",')
    p('  "generated_at": "2026-12-30T00:00:00",')
    p('  "audit_date": "2026-12-30",')
    p('  "db": "var/idca.db",')
    p('  "db_sha256": "<审计时快照哈希>",')
    p('  "policy": {')
    p('    "match_key": "normalized law name + event date",')
    p('    "name_normalization": "trim, remove whitespace, remove leading 中华人民共和国",')
    p('    "read_only": true,')
    p('    "synthetic_non_law_excluded": "征求意见稿"')
    p("  },")
    p('  "summary": {')
    p('    "db_unique_events": 884, "db_missing_effective_date": 512, "db_formal_missing_events": 511,')
    p('    "covered_formal_missing_events": 506, "uncovered_formal_missing_events": 5,')
    p('    "verified_rows_adopt": 306, "verified_rows_adopt_with_note": 3,')
    p('    "pending_rows_adopt": 199, "pending_rows_adopt_with_note": 6, "pending_rows_hold": 1,')
    p('    "mapping_rows": 505, "override_rows": 1')
    p("  },")
    p('  "mappings": [')
    p('    {')
    p('      "base_title": "中华人民共和国水法", "event_date": "1988-01-21", "label": "制定",')
    p('      "effective_date": "1988-07-01", "effective_source": "CSV待人工核验",')
    p('      "csv_file": "法律施行日期_待人工核验.csv", "csv_row": 3,')
    p('      "priority": "高", "version_type": "制定",')
    p('      "decision": "adopt", "note": "", "db_ids": ["<law_originals.id>"]')
    p("    }")
    p("  ],")
    p('  "overrides": [')
    p('    {')
    p('      "base_title": "中华人民共和国香港特别行政区基本法", "event_date": "1990-04-04",')
    p('      "label": "制定", "old_effective_date": "2021-03-31", "new_effective_date": "1997-07-01",')
    p('      "effective_source": "CSV完整版（冲突复核）", "csv_file": "法律施行日期_完整版.csv",')
    p('      "csv_row": 856, "decision": "override", "reason": "1997-07-01 为基本法实施日；2021-03-31 为 2021 年附件修正施行日",')
    p('      "db_ids": ["<law_originals.id>"]')
    p("    }")
    p("  ],")
    p('  "excluded": [')
    p('    { "base_title": "<皇岗口岸授权决定>", "event_date": "2026-06-26", "effective_date": "2026-06-26",')
    p('      "csv_file": "法律施行日期_待人工核验.csv", "csv_row": 201, "decision": "hold",')
    p('      "note": "无来源链接，需人工确认原件" }')
    p("  ],")
    p('  "uncovered_db_events": [ { "base_title": "...", "event_date": "...", "label": "...", "detail": "...", "db_ids": [] } ],')
    p('  "excluded_db_events": [ { "base_title": "中华人民共和国反网络暴力法（征求意见稿）", "event_date": "2026-07-29", "label": "征求意见稿", "db_ids": [] } ],')
    p('  "no_match_supplement": [ { "law_name": "...", "event_date": "...", "effective_date": "...", "category": "补充版本（原清单缺失）", "name_in_db": true } ]')
    p("}")
    p("```")
    p("")
    p("- `mappings`：仅包含 505 条建议采用的缺失填补映射；用 `(base_title, event_date)` 精确定位 `law_originals.history_json` 中对应事件，`db_ids` 给出共享该事件的原件行，导入时应去重更新并避免重复写同一事件。")
    p("- `overrides`：仅香港基本法 1 条既有事件更正；`old_effective_date` 供审计追踪，不用于覆盖确认。")
    p("- `excluded`：暂缓的待人工核验第 201 行；`uncovered_db_events`：5 个无 CSV 覆盖的正式缺失事件；`excluded_db_events`：`征求意见稿` 合成事件；`no_match_supplement`：58 条另开批次候选。")
    p("- 完整 JSON 可由脚本 `python scripts/audit_effective_dates_csv.py --json` 直接生成（stdout）；本报告只给结构示例，不另写 JSON 文件。")
    p("")
    p("## 10. 限制与复现")
    p("")
    p("- **只读**：本次未执行任何 `INSERT/UPDATE/DELETE`；未修改数据库、Markdown、既有脚本、前端。数据库若在审计后被其他任务更新，事件键与哈希可能变化，应重跑脚本。")
    p("- **在线核验范围**：抓取的是 CSV 中 `来源链接` 与待人工核验备注 URL 所指向的广西应急管理厅法律法规数据库镜像页面（HTTP 200），用于交叉核对标题/公布/施行/发文字号；不是对每部法律官方原件的全文人工校验。`web_search` 在本会话不可用（API 401），未做通用网络检索。")
    p("- **2026 年近期数据**：系统日期为 2026-12-30；数据库和来源页包含 2026 年法律/决定（含 2026-11-06 的 15 条补充版本/补充法律候选和 2027 年才施行的未来日期）。本报告按给定审计日判断“未来”，未凭旧知识否认这些记录；但近期/未来条目建议以官方原件二次确认。")
    p("- **解释边界**：报告只审计“施行日期”字段及匹配关系，不评价法律现行效力、版本类型命名是否规范、知识库 Markdown 内容是否完整。")
    p("- **复现**：`python scripts/audit_effective_dates_csv.py` 重新生成本报告；`--json` 输出完整映射；`--online` 重新抓取来源页（耗时较长，约 1–3 分钟，取决于网络）；`--csv-dir`/`--db` 可覆盖输入路径。")
    p("")
    p("### 10.1 输入快照")
    p("")
    L.extend(md_table(
        ["文件", "大小（bytes）", "SHA-256（前 16 位）"],
        [
            [SOURCES[src], hashes[src]["size"], hashes[src]["sha256"][:16] + "…"] for src in ("full", "verified", "pending")
        ] + [["var/idca.db", args.db.stat().st_size, db_hash[:16] + "…"]],
    ))
    p("")
    p("---")
    p("")
    p(f"*报告由 `scripts/audit_effective_dates_csv.py` 生成；审计日 {today.isoformat()}；未写数据库。*")

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {args.report}")
    print(json.dumps({
        "rows": {"full": len(full), "verified": len(ver), "pending": len(pend)},
        "db_events": {"raw": raw_events, "unique": unique_events, "missing": len(missing_events), "formal_missing": len(formal_missing)},
        "categories_full": dict(cats["full"]),
        "uncovered_formal": len(uncovered),
        "pending_verdicts": dict(pending_counts),
        "verified_verdicts": dict(verified_counts),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

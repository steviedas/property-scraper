from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from multiprocessing import Pool, cpu_count
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from property_scraper.db import get_session_maker
from property_scraper.models import OutwardCode, Postcode, PostcodeGroup, PostcodeGroupMember, Property

BASE_URL = "https://www.rightmove.co.uk"
SOURCE_WEBSITE = "Rightmove"
LISTING_ID_RE = re.compile(r"/properties/(\d+)")
INDEX_PARAM_RE = re.compile(r"[?&]index=(\d+)")
UK_POSTCODE_OUTWARD_RE = re.compile(r"^([A-Z]{1,2}\d[A-Z\d]?)\s*[A-Z\d]{3}$")
LAT_LON_PAIRS = [
    (re.compile(r'"latitude"\s*:\s*(-?\d+(?:\.\d+)?)\s*,\s*"longitude"\s*:\s*(-?\d+(?:\.\d+)?)', re.IGNORECASE), False),
    (re.compile(r'"longitude"\s*:\s*(-?\d+(?:\.\d+)?)\s*,\s*"latitude"\s*:\s*(-?\d+(?:\.\d+)?)', re.IGNORECASE), True),
    (re.compile(r'"lat"\s*:\s*(-?\d+(?:\.\d+)?)\s*,\s*"(?:lng|lon)"\s*:\s*(-?\d+(?:\.\d+)?)', re.IGNORECASE), False),
    (re.compile(r'"(?:lng|lon)"\s*:\s*(-?\d+(?:\.\d+)?)\s*,\s*"lat"\s*:\s*(-?\d+(?:\.\d+)?)', re.IGNORECASE), True),
]
DEFAULT_POSTCODE_DIR = "data/postcodes"
DEFAULT_POSTCODE_COLUMN = "Postcode"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36"
)
DB_WRITE_BATCH_SIZE = 10000


@dataclass(slots=True)
class PostcodeTarget:
    search_outward_code: str
    postcode_group_id: int | None


@dataclass(slots=True)
class PostcodeScanResult:
    search_outward_code: str
    listing_sources: list[tuple[str, str]]


@dataclass(slots=True)
class ListingScanResult:
    listing_id: int | None
    listing_url: str
    source_search_url: str
    source_website: str
    search_outward_code: str
    postcode_group_id: int | None
    price: int | None
    latitude: float | None
    longitude: float | None
    title: str
    description: str
    error: str = ""


_WORKER_SESSION: requests.Session | None = None


def init_worker() -> None:
    global _WORKER_SESSION
    _WORKER_SESSION = requests.Session()
    _WORKER_SESSION.headers.update({"User-Agent": USER_AGENT})


def log_line(message: str, *, error: bool = False) -> None:
    stream = sys.stderr if error else sys.stdout
    try:
        print(message, file=stream, flush=True)
    except OSError:
        return


def default_worker_count() -> int:
    return max(1, min(cpu_count(), 16))


def chunked(values: list[dict], size: int) -> Iterator[list[dict]]:
    for i in range(0, len(values), size):
        yield values[i : i + size]


def normalize_postcode_value(value: str) -> str:
    return " ".join(value.strip().upper().split())


def outward_postcode(value: str) -> str:
    text = normalize_postcode_value(value)
    if not text:
        return ""
    match = UK_POSTCODE_OUTWARD_RE.match(text)
    if match:
        return match.group(1)
    return text.split()[0]


def parse_comma_values(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def canonical_group_name(value: str) -> str:
    text = value.strip()
    text = re.sub(r"[_\-]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s*postcodes?$", "", text, flags=re.IGNORECASE).strip()
    if not text:
        return ""
    return text.title()


def group_name_from_file(path: Path) -> str:
    name = canonical_group_name(path.stem)
    if not name:
        raise ValueError(f"Could not derive group name from filename: {path.name}")
    return name


def rightmove_search_url(search_outward_code: str, index: int = 0) -> str:
    base = f"{BASE_URL}/property-for-sale/{search_outward_code}.html"
    if index <= 0:
        return base
    return f"{base}?index={index}"


def fetch(url: str, session: requests.Session, timeout: float = 20.0) -> str:
    response = session.get(url, timeout=timeout)
    response.raise_for_status()
    return response.text


def extract_listing_urls(search_html: str) -> list[str]:
    soup = BeautifulSoup(search_html, "lxml")
    found: set[str] = set()
    for link in soup.select("a[href]"):
        href = link.get("href", "")
        match = LISTING_ID_RE.search(href)
        if match:
            found.add(f"{BASE_URL}/properties/{match.group(1)}")
    for listing_id in set(LISTING_ID_RE.findall(search_html)):
        found.add(f"{BASE_URL}/properties/{listing_id}")
    return sorted(found)


def extract_page_indices(search_html: str) -> list[int]:
    soup = BeautifulSoup(search_html, "lxml")
    indices: set[int] = {0}
    for link in soup.select("a[href]"):
        href = link.get("href", "")
        match = INDEX_PARAM_RE.search(href)
        if match:
            indices.add(int(match.group(1)))
    for match in INDEX_PARAM_RE.findall(search_html):
        indices.add(int(match))
    return sorted(indices)


def extract_description_text(listing_html: str) -> str:
    soup = BeautifulSoup(listing_html, "lxml")
    selectors = [
        "div[data-testid='property-description']",
        "section[data-testid='description']",
        "div.STw8udCxUaBUMfOOZu0iL",
        "div._2uQQ3SV0eMHL1P6t5ZDo2q",
    ]
    for selector in selectors:
        node = soup.select_one(selector)
        if node:
            text = node.get_text(" ", strip=True)
            if text:
                return text

    for script in soup.select("script[type='application/ld+json']"):
        if not script.string:
            continue
        try:
            payload = json.loads(script.string)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            text = payload.get("description")
            if isinstance(text, str) and text.strip():
                return text.strip()
    return soup.get_text(" ", strip=True)


def extract_title(listing_html: str) -> str:
    soup = BeautifulSoup(listing_html, "lxml")
    selectors = [
        "h1[data-testid='headline']",
        "h1",
    ]
    for selector in selectors:
        node = soup.select_one(selector)
        if node:
            text = node.get_text(" ", strip=True)
            if text:
                return text
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    return ""


def extract_price(listing_html: str) -> int | None:
    soup = BeautifulSoup(listing_html, "lxml")
    selectors = [
        "[data-testid='price']",
        "[itemprop='price']",
        ".property-header-price",
    ]
    for selector in selectors:
        node = soup.select_one(selector)
        if not node:
            continue
        digits = re.sub(r"[^\d]", "", node.get_text(" ", strip=True))
        if digits:
            return int(digits)
    for match in re.findall(r"(?:£|Â£)\s*[\d,]+", listing_html):
        digits = re.sub(r"[^\d]", "", match)
        if digits:
            return int(digits)
    return None


def as_float(value: object) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def is_valid_lat_lon(latitude: float | None, longitude: float | None) -> bool:
    if latitude is None or longitude is None:
        return False
    return -90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0


def find_coordinates_in_json(value: object) -> tuple[float | None, float | None]:
    if isinstance(value, dict):
        latitude = as_float(value.get("latitude"))
        longitude = as_float(value.get("longitude"))
        if is_valid_lat_lon(latitude, longitude):
            return latitude, longitude

        latitude = as_float(value.get("lat"))
        longitude = as_float(value.get("lng"))
        if is_valid_lat_lon(latitude, longitude):
            return latitude, longitude

        longitude = as_float(value.get("lon"))
        if is_valid_lat_lon(latitude, longitude):
            return latitude, longitude

        for nested in value.values():
            lat, lon = find_coordinates_in_json(nested)
            if is_valid_lat_lon(lat, lon):
                return lat, lon
        return None, None

    if isinstance(value, list):
        for item in value:
            lat, lon = find_coordinates_in_json(item)
            if is_valid_lat_lon(lat, lon):
                return lat, lon
    return None, None


def extract_coordinates(listing_html: str) -> tuple[float | None, float | None]:
    soup = BeautifulSoup(listing_html, "lxml")
    for script in soup.select("script[type='application/ld+json']"):
        if not script.string:
            continue
        try:
            payload = json.loads(script.string)
        except json.JSONDecodeError:
            continue
        latitude, longitude = find_coordinates_in_json(payload)
        if is_valid_lat_lon(latitude, longitude):
            return latitude, longitude

    for pattern, swap in LAT_LON_PAIRS:
        match = pattern.search(listing_html)
        if not match:
            continue
        first = as_float(match.group(1))
        second = as_float(match.group(2))
        if first is None or second is None:
            continue

        latitude, longitude = (second, first) if swap else (first, second)

        if is_valid_lat_lon(latitude, longitude):
            return latitude, longitude

    return None, None


def listing_id_from_url(url: str) -> int | None:
    match = LISTING_ID_RE.search(url)
    if not match:
        return None
    return int(match.group(1))


def read_postcodes_from_csv(csv_path: Path, column_name: str) -> list[str]:
    if not csv_path.exists():
        raise ValueError(f"CSV not found: {csv_path}")

    postcodes: set[str] = set()
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"CSV has no headers: {csv_path}")
        if column_name not in reader.fieldnames:
            raise ValueError(
                f"Column '{column_name}' not found in {csv_path}. "
                f"Available: {', '.join(reader.fieldnames)}"
            )
        for row in reader:
            raw = (row.get(column_name) or "").strip()
            if raw:
                postcodes.add(normalize_postcode_value(raw))
    return sorted(postcodes)


def seed_postcode_dimensions(db: Session, csv_dir: Path, column_name: str) -> tuple[int, int, int]:
    if not csv_dir.exists():
        raise ValueError(f"Postcode directory does not exist: {csv_dir}")

    csv_files = sorted(csv_dir.glob("*.csv"))
    if not csv_files:
        raise ValueError(f"No CSV files found in {csv_dir}")
    log_line(f"Found {len(csv_files)} CSV file(s) in {csv_dir.resolve()}")

    group_to_postcodes: dict[str, set[str]] = {}
    group_to_source_file: dict[str, str] = {}

    for csv_file in csv_files:
        group_name = group_name_from_file(csv_file)
        if group_name in group_to_postcodes:
            raise ValueError(f"Duplicate group name '{group_name}' from file names in {csv_dir}")
        log_line(f"Reading CSV: {csv_file.resolve()}")
        postcodes = set(read_postcodes_from_csv(csv_file, column_name))
        log_line(
            f"Ingesting file '{csv_file.name}' as group '{group_name}' "
            f"({len(postcodes)} unique postcodes)"
        )
        group_to_postcodes[group_name] = postcodes
        group_to_source_file[group_name] = csv_file.name

    all_postcodes = sorted({pc for pcs in group_to_postcodes.values() for pc in pcs})
    all_outward_codes = sorted({outward_postcode(pc) for pc in all_postcodes if outward_postcode(pc)})

    if all_outward_codes:
        rows = [{"code": code} for code in all_outward_codes]
        for batch in chunked(rows, DB_WRITE_BATCH_SIZE):
            stmt = pg_insert(OutwardCode).values(batch).on_conflict_do_nothing(index_elements=["code"])
            db.execute(stmt)

    outward_map = dict(db.execute(select(OutwardCode.code, OutwardCode.id)).all())

    postcode_batch: list[dict] = []
    for postcode in all_postcodes:
        outward = outward_postcode(postcode)
        outward_code_id = outward_map.get(outward)
        if outward_code_id is None:
            continue
        postcode_batch.append(
            {
                "postcode": postcode,
                "outward_code_id": outward_code_id,
            }
        )
        if len(postcode_batch) >= DB_WRITE_BATCH_SIZE:
            stmt = pg_insert(Postcode).values(postcode_batch)
            stmt = stmt.on_conflict_do_update(
                index_elements=["postcode"],
                set_={"outward_code_id": stmt.excluded.outward_code_id},
            )
            db.execute(stmt)
            postcode_batch = []
    if postcode_batch:
        stmt = pg_insert(Postcode).values(postcode_batch)
        stmt = stmt.on_conflict_do_update(
            index_elements=["postcode"],
            set_={"outward_code_id": stmt.excluded.outward_code_id},
        )
        db.execute(stmt)

    group_rows = [
        {"group_name": name, "source_file": group_to_source_file[name]}
        for name in sorted(group_to_postcodes)
    ]
    if group_rows:
        for batch in chunked(group_rows, DB_WRITE_BATCH_SIZE):
            stmt = pg_insert(PostcodeGroup).values(batch)
            stmt = stmt.on_conflict_do_update(
                index_elements=["group_name"],
                set_={"source_file": stmt.excluded.source_file},
            )
            db.execute(stmt)

    group_map = dict(db.execute(select(PostcodeGroup.group_name, PostcodeGroup.id)).all())
    postcode_map = dict(db.execute(select(Postcode.postcode, Postcode.id)).all())

    group_ids = [group_map[name] for name in group_to_postcodes if name in group_map]
    if group_ids:
        db.execute(delete(PostcodeGroupMember).where(PostcodeGroupMember.group_id.in_(group_ids)))

    member_rows: list[dict] = []
    for group_name, postcodes in group_to_postcodes.items():
        group_id = group_map.get(group_name)
        if group_id is None:
            continue
        for postcode in postcodes:
            postcode_id = postcode_map.get(postcode)
            if postcode_id is not None:
                member_rows.append({"group_id": group_id, "postcode_id": postcode_id})
            if len(member_rows) >= DB_WRITE_BATCH_SIZE:
                stmt = pg_insert(PostcodeGroupMember).values(member_rows)
                stmt = stmt.on_conflict_do_nothing(index_elements=["group_id", "postcode_id"])
                db.execute(stmt)
                member_rows = []

    if member_rows:
        stmt = pg_insert(PostcodeGroupMember).values(member_rows)
        stmt = stmt.on_conflict_do_nothing(index_elements=["group_id", "postcode_id"])
        db.execute(stmt)

    db.commit()
    return len(group_to_postcodes), len(all_postcodes), len(all_outward_codes)


def resolve_targets(db: Session, raw_postcodes: str | None, group_names: list[str]) -> list[PostcodeTarget]:
    targets: set[tuple[str, int | None]] = set()

    for value in parse_comma_values(raw_postcodes):
        outward = outward_postcode(value)
        if outward:
            targets.add((outward, None))

    for group_name in group_names:
        normalized_name = canonical_group_name(group_name)
        if not normalized_name:
            raise ValueError(f"Invalid postcode group value: {group_name}")
        group_row = db.execute(
            select(PostcodeGroup.id).where(func.lower(PostcodeGroup.group_name) == normalized_name.lower())
        ).one_or_none()
        if group_row is None:
            raise ValueError(f"Postcode group not found: {group_name}")
        group_id = int(group_row[0])
        outward_rows = db.execute(
            select(OutwardCode.code)
            .join(Postcode, Postcode.outward_code_id == OutwardCode.id)
            .join(PostcodeGroupMember, PostcodeGroupMember.postcode_id == Postcode.id)
            .where(PostcodeGroupMember.group_id == group_id)
            .distinct()
        ).scalars()
        for outward in outward_rows:
            targets.add((outward, group_id))

    if not targets:
        raise ValueError("No targets resolved. Provide --postcode and/or --postcode-group.")

    return [
        PostcodeTarget(search_outward_code=outward, postcode_group_id=group_id)
        for outward, group_id in sorted(targets, key=lambda item: (item[0], item[1] or 0))
    ]


def scan_postcode(task: tuple[str, int]) -> PostcodeScanResult:
    search_outward_code, max_pages_per_postcode = task
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    seen_indices: set[int] = set()
    pending_indices: list[int] = [0]
    listing_sources: dict[str, str] = {}
    pages_visited = 0

    while pending_indices:
        index = pending_indices.pop(0)
        if index in seen_indices:
            continue
        if max_pages_per_postcode > 0 and pages_visited >= max_pages_per_postcode:
            break

        seen_indices.add(index)
        pages_visited += 1

        search_url = rightmove_search_url(search_outward_code, index)
        try:
            html = fetch(search_url, session)
        except requests.RequestException:
            continue

        for listing_url in extract_listing_urls(html):
            listing_sources.setdefault(listing_url, search_url)

        for discovered in extract_page_indices(html):
            if discovered not in seen_indices and discovered not in pending_indices:
                pending_indices.append(discovered)

    return PostcodeScanResult(
        search_outward_code=search_outward_code,
        listing_sources=sorted(listing_sources.items(), key=lambda item: item[0]),
    )


def scan_listing(task: tuple[str, int | None, str, str, float]) -> ListingScanResult:
    search_outward_code, postcode_group_id, listing_url, source_search_url, delay_seconds = task
    session = _WORKER_SESSION
    if session is None:
        session = requests.Session()
        session.headers.update({"User-Agent": USER_AGENT})

    try:
        listing_html = fetch(listing_url, session)
        latitude, longitude = extract_coordinates(listing_html)
        result = ListingScanResult(
            listing_id=listing_id_from_url(listing_url),
            listing_url=listing_url,
            source_search_url=source_search_url,
            source_website=SOURCE_WEBSITE,
            search_outward_code=search_outward_code,
            postcode_group_id=postcode_group_id,
            price=extract_price(listing_html),
            latitude=latitude,
            longitude=longitude,
            title=extract_title(listing_html),
            description=extract_description_text(listing_html),
        )
    except requests.RequestException as exc:
        result = ListingScanResult(
            listing_id=listing_id_from_url(listing_url),
            listing_url=listing_url,
            source_search_url=source_search_url,
            source_website=SOURCE_WEBSITE,
            search_outward_code=search_outward_code,
            postcode_group_id=postcode_group_id,
            price=None,
            latitude=None,
            longitude=None,
            title="",
            description="",
            error=str(exc),
        )
    finally:
        time.sleep(max(0.0, delay_seconds))

    return result


def upsert_properties(db: Session, rows: list[ListingScanResult]) -> int:
    valid_rows = [row for row in rows if not row.error and row.listing_id is not None]
    if not valid_rows:
        return 0

    outward_codes = sorted({row.search_outward_code for row in valid_rows})
    stmt = pg_insert(OutwardCode).values([{"code": code} for code in outward_codes])
    stmt = stmt.on_conflict_do_nothing(index_elements=["code"])
    db.execute(stmt)

    outward_id_map = dict(
        db.execute(select(OutwardCode.code, OutwardCode.id).where(OutwardCode.code.in_(outward_codes))).all()
    )

    payload = []
    for row in valid_rows:
        outward_code_id = outward_id_map.get(row.search_outward_code)
        if outward_code_id is None:
            continue
        payload.append(
            {
                "listing_id": row.listing_id,
                "listing_url": row.listing_url,
                "source_search_url": row.source_search_url,
                "source_website": row.source_website,
                "outward_code_id": outward_code_id,
                "postcode_group_id": row.postcode_group_id,
                "price": row.price,
                "latitude": row.latitude,
                "longitude": row.longitude,
                "title": row.title,
                "description": row.description,
            }
        )

    if not payload:
        return 0

    stmt = pg_insert(Property).values(payload)
    stmt = stmt.on_conflict_do_update(
        index_elements=[Property.listing_id],
        set_={
            "listing_url": stmt.excluded.listing_url,
            "source_search_url": stmt.excluded.source_search_url,
            "source_website": stmt.excluded.source_website,
            "outward_code_id": stmt.excluded.outward_code_id,
            "postcode_group_id": stmt.excluded.postcode_group_id,
            "price": stmt.excluded.price,
            "latitude": stmt.excluded.latitude,
            "longitude": stmt.excluded.longitude,
            "title": stmt.excluded.title,
            "description": stmt.excluded.description,
            "last_seen_at": func.now(),
        },
    )
    db.execute(stmt)
    db.commit()
    return len(payload)


def run_scrape(
    db: Session,
    targets: list[PostcodeTarget],
    workers: int,
    delay_seconds: float,
    max_pages_per_postcode: int,
    batch_size: int,
) -> tuple[int, int]:
    if workers < 1:
        raise ValueError("Workers must be >= 1")

    unique_outward_codes = sorted({target.search_outward_code for target in targets})
    log_line(f"Scanning {len(unique_outward_codes)} outward codes with {workers} worker(s)...")

    postcode_tasks = [(code, max_pages_per_postcode) for code in unique_outward_codes]
    postcode_results: list[PostcodeScanResult] = []
    if workers == 1:
        postcode_results = [scan_postcode(task) for task in postcode_tasks]
    else:
        with Pool(processes=workers, initializer=init_worker) as pool:
            for result in pool.imap_unordered(scan_postcode, postcode_tasks):
                postcode_results.append(result)

    result_map = {result.search_outward_code: result.listing_sources for result in postcode_results}
    for code in unique_outward_codes:
        log_line(f"[{code}] found {len(result_map.get(code, []))} listing URLs")

    deduped_listing_targets: dict[str, tuple[str, int | None, str]] = {}
    ordered_targets = sorted(targets, key=lambda t: (t.postcode_group_id is None, t.search_outward_code))
    for target in ordered_targets:
        for listing_url, source_search_url in result_map.get(target.search_outward_code, []):
            if listing_url not in deduped_listing_targets:
                deduped_listing_targets[listing_url] = (
                    target.search_outward_code,
                    target.postcode_group_id,
                    source_search_url,
                )

    listing_tasks = [
        (search_outward_code, postcode_group_id, listing_url, source_search_url, delay_seconds)
        for listing_url, (search_outward_code, postcode_group_id, source_search_url) in deduped_listing_targets.items()
    ]
    log_line(f"Scanning {len(listing_tasks)} listing pages...")

    stored_count = 0
    error_count = 0
    buffer: list[ListingScanResult] = []

    def handle_result(result: ListingScanResult) -> tuple[int, int]:
        nonlocal buffer
        local_stored = 0
        local_errors = 0
        if result.error:
            local_errors += 1
            log_line(f"[{result.search_outward_code}] ERROR {result.listing_url} -> {result.error}", error=True)
            return local_stored, local_errors

        price_text = str(result.price) if result.price is not None else "n/a"
        coord_text = (
            f"{result.latitude:.6f},{result.longitude:.6f}"
            if result.latitude is not None and result.longitude is not None
            else "n/a"
        )
        log_line(f"[{result.search_outward_code}] FOUND price={price_text} coords={coord_text} {result.listing_url}")
        buffer.append(result)
        if len(buffer) >= batch_size:
            local_stored += upsert_properties(db, buffer)
            buffer = []
        return local_stored, local_errors

    if workers == 1:
        for task in listing_tasks:
            added, errors = handle_result(scan_listing(task))
            stored_count += added
            error_count += errors
    else:
        with Pool(processes=workers, initializer=init_worker) as pool:
            for result in pool.imap_unordered(scan_listing, listing_tasks):
                added, errors = handle_result(result)
                stored_count += added
                error_count += errors

    if buffer:
        stored_count += upsert_properties(db, buffer)

    return stored_count, error_count


def command_seed_postcodes(args: argparse.Namespace) -> int:
    session_local = get_session_maker(args.database_url)
    with session_local() as db:
        group_count, postcode_count, outward_count = seed_postcode_dimensions(
            db=db,
            csv_dir=Path(args.csv_dir),
            column_name=args.postcode_column,
        )

    log_line(f"Loaded {group_count} postcode groups")
    log_line(f"Loaded {postcode_count} postcodes into properties.postcodes")
    log_line(f"Loaded {outward_count} outward codes into properties.outward_codes")
    return 0


def command_scrape(args: argparse.Namespace) -> int:
    session_local = get_session_maker(args.database_url)
    with session_local() as db:
        selected_groups: list[str] = args.postcode_group or []
        if args.all_groups:
            all_group_names = list(
                db.execute(select(PostcodeGroup.group_name).order_by(PostcodeGroup.group_name)).scalars()
            )
            if not all_group_names:
                raise ValueError("No postcode groups found. Run `seed-postcodes` first.")
            selected_groups = sorted(set(selected_groups + all_group_names))

        targets = resolve_targets(
            db=db,
            raw_postcodes=args.postcode,
            group_names=selected_groups,
        )
        stored_count, error_count = run_scrape(
            db=db,
            targets=targets,
            workers=max(1, args.workers),
            delay_seconds=max(0.0, args.delay_seconds),
            max_pages_per_postcode=max(0, args.max_pages_per_postcode),
            batch_size=max(1, args.batch_size),
        )

    log_line(f"Stored/updated {stored_count} properties in properties.properties")
    if error_count:
        log_line(f"Completed with {error_count} listing fetch errors", error=True)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Rightmove property collector with PostgreSQL star schema storage.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    seed_parser = subparsers.add_parser(
        "seed-postcodes",
        help="Load all postcode CSV files from a directory into dimension tables.",
    )
    seed_parser.add_argument(
        "--csv-dir",
        default=DEFAULT_POSTCODE_DIR,
        help=f"Directory containing postcode CSV files. Default: {DEFAULT_POSTCODE_DIR}",
    )
    seed_parser.add_argument(
        "--postcode-column",
        default=DEFAULT_POSTCODE_COLUMN,
        help=f"CSV column containing postcodes. Default: {DEFAULT_POSTCODE_COLUMN}",
    )
    seed_parser.add_argument(
        "--database-url",
        help="Optional DB URL override. Otherwise uses DATABASE_URL env var.",
    )
    seed_parser.set_defaults(func=command_seed_postcodes)

    scrape_parser = subparsers.add_parser("scrape", help="Scrape properties and store them in properties.properties.")
    scrape_parser.add_argument(
        "--postcode",
        help="Comma-separated postcode values to target (e.g. 'SE27,BH21 6AS').",
    )
    scrape_parser.add_argument(
        "--postcode-group",
        "--group",
        action="append",
        help="Postcode group name(s) loaded from CSV filenames (repeat flag for multiple groups).",
    )
    scrape_parser.add_argument(
        "--all-groups",
        action="store_true",
        help="Scrape every postcode group currently seeded in properties.postcode_groups.",
    )
    scrape_parser.add_argument(
        "--workers",
        type=int,
        default=default_worker_count(),
        help=f"Worker processes for scrape tasks. Default: {default_worker_count()}",
    )
    scrape_parser.add_argument(
        "--delay-seconds",
        type=float,
        default=0.5,
        help="Delay between listing page fetches inside each worker. Default: 0.5",
    )
    scrape_parser.add_argument(
        "--max-pages-per-postcode",
        type=int,
        default=0,
        help="Maximum search pages per outward code (0 means all pages). Default: 0",
    )
    scrape_parser.add_argument(
        "--batch-size",
        type=int,
        default=200,
        help="Number of property rows per DB upsert batch. Default: 200",
    )
    scrape_parser.add_argument(
        "--database-url",
        help="Optional DB URL override. Otherwise uses DATABASE_URL env var.",
    )
    scrape_parser.set_defaults(func=command_scrape)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return int(args.func(args))
    except ValueError as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        log_line("Interrupted by user.", error=True)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

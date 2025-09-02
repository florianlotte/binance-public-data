import logging
import requests
import sys
import argparse
from pathlib import Path
from datetime import datetime, timezone

import pandas as pd
from questdb.ingress import Sender, IngressError

logging.basicConfig(level=logging.INFO)
LOGGER = logging.getLogger(__name__)

BLACKLIST = {"data", "daily"}

# Define column structures per data type
COLUMNS_BY_TYPE = {
    "klines": {
        "columns": [
            "open_time", "open", "high", "low", "close", "volume",
            "close_time", "quote_asset_volume", "number_of_trades",
            "taker_buy_base_asset_volume", "taker_buy_quote_asset_volume", "ignore"
        ],
        "createDB": """
            CREATE TABLE IF NOT EXISTS {tableName} (
                open_time TIMESTAMP,
                open DOUBLE,
                high DOUBLE,
                low DOUBLE,
                close DOUBLE,
                volume DOUBLE,
                close_time TIMESTAMP,
                quote_asset_volume DOUBLE,
                number_of_trades INT,
                taker_buy_base_asset_volume DOUBLE,
                taker_buy_quote_asset_volume DOUBLE,
                ignore INT
            )
            TIMESTAMP(open_time)
            PARTITION BY DAY
            DEDUP UPSERT KEYS(open_time);
        """
    },
    "trades": {
        "columns": [
            "id", "price", "qty", "quoteQty", "time", "isBuyerMaker", "isBestMatch"
        ],
        "createDB": """"
            CREATE TABLE IF NOT EXISTS {tableName} (
                id LONG,
                price DOUBLE,
                qty DOUBLE,
                quoteQty DOUBLE,
                time TIMESTAMP,
                isBuyerMaker BOOLEAN,
                isBestMatch BOOLEAN
            )
            TIMESTAMP(time)
            PARTITION BY DAY
            DEDUP UPSERT KEYS(id);
        """
    },
    "bookDepth": {
        "columns": [
            "lastUpdateId", "bidPrice", "bidQty", "askPrice", "askQty", "timestamp"
        ],
        "createDB": """
            REATE TABLE IF NOT EXISTS {tableName} (
                lastUpdateId LONG,
                bidPrice DOUBLE,
                bidQty DOUBLE,
                askPrice DOUBLE,
                askQty DOUBLE,
                timestamp TIMESTAMP
            )
            TIMESTAMP(timestamp)
            PARTITION BY DAY
            DEDUP UPSERT KEYS(lastUpdateId);
        """
    }
}

def execute_sql(sql: str, host: str, port: int):
    url = f"http://{host}:{port}/exec"
    try:
        resp = requests.get(url, params={"query": sql})
        resp.raise_for_status()
        LOGGER.info("Table created or already exists.")
    except Exception as e:
        LOGGER.error(f"Failed to execute SQL: {e}")
        sys.exit(1)

def infer_table_name_from_prefix(prefix: str) -> str:
    parts = Path(prefix).parts
    filtered_parts = [p for p in parts if p not in BLACKLIST]
    return "binance_" + "_".join(filtered_parts)

def infer_data_type_from_prefix(prefix: str) -> str:
    parts = Path(prefix).parts
    for part in parts:
        if part in COLUMNS_BY_TYPE:
            return part
    raise ValueError(f"Unable to infer data type from prefix: {prefix}")

def write_metadata_file(csv_path: Path):
    metadata_path = csv_path.with_suffix(".metadata")
    timestamp = datetime.now(timezone.utc).isoformat(timespec='seconds').replace("+00:00", "Z")
    with open(metadata_path, "w", encoding="utf-8") as f:
        f.write(f"inserted_at={timestamp}\n")
    LOGGER.info(f"[META] Created: {metadata_path}")

def detect_timestamp_unit(series: pd.Series) -> str:
    """
    Detect whether timestamp values are in milliseconds or nanoseconds.
    """
    max_val = series.dropna().max()
    if max_val > 1e17:   # au-dessus de ~10^17 → nanosecondes
        return "ns"
    elif max_val > 1e14: # entre ~10^14 et ~10^17 → microsecondes
        return "us"
    # en-dessous → millisecondes
    return "ms"

def send_csv_to_questdb(csv_path: Path, table: str, sender: Sender, columns: list):
    df = pd.read_csv(csv_path, header=None, names=columns, dtype="object")

    # Try to convert numeric columns
    for col in df.columns:
        try:
            df[col] = pd.to_numeric(df[col])
        except ValueError:
            continue  # leave as string if not numeric

    # Detect timestamp column and its unit
    timestamp_col = None
    for ts_col in ["timestamp", "time", "ts", "open_time", "close_time"]:
        if ts_col in df.columns:
            unit = detect_timestamp_unit(df[ts_col])
            LOGGER.debug(f"Detected timestamp unit: {unit}")
            df[ts_col] = pd.to_datetime(df[ts_col], unit=unit)
            if not timestamp_col:
                timestamp_col = ts_col

    if timestamp_col:
        LOGGER.info(f"Timestamp column: {timestamp_col}")
    else:
        raise ValueError(f"No timestamp column found in {csv_path.name}")

    # Detect symbol columns
    symbols = [col for col in df.columns if df[col].dtype == "object"]

    LOGGER.debug(df.iloc[0])
    try:
        sender.dataframe(
            df,
            table_name=table,
            symbols=symbols,
            at=timestamp_col
        )
        logging.info(f"[OK] Inserted {csv_path.name} ({len(df)} rows)")
    except IngressError as e:
        raise RuntimeError(f"[ERROR] Failed to insert {csv_path.name}: {e}")

def send_csvs_to_questdb(prefix: str, table: str, host: str, port: int, force: bool):
    data_type = infer_data_type_from_prefix(prefix)
    config = COLUMNS_BY_TYPE.get(data_type)
    if not config or "columns" not in config:
        raise ValueError(f"No column definition for data type: {data_type}")

    columns = config["columns"]

    # Execute table creation if createDB SQL is defined
    create_sql = config.get("createDB")
    if create_sql:
        LOGGER.info(f"Executing CREATE TABLE for data type: {data_type}")
        execute_sql(create_sql.format(tableName=table_name), host, port)

    csv_files = list(Path(prefix).rglob("*.csv"))
    LOGGER.info(f"Found {len(csv_files)} CSV files under '{prefix}'")
    LOGGER.info(f"Detected data type: {data_type}")

    with Sender.from_conf(f"http::addr={host}:{port};") as sender:
        for csv_file in csv_files:
            metadata_file = csv_file.with_suffix(".metadata")
            if metadata_file.exists() and not force:
                LOGGER.info(f"[SKIP] {csv_file.name} (metadata exists)")
                continue
            try:
                LOGGER.info(f"[SEND] {csv_file.name}")
                send_csv_to_questdb(csv_file, table, sender, columns)
                write_metadata_file(csv_file)
            except Exception as e:
                LOGGER.error(f"{e}", file=sys.stderr)

# Entry point
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Send headerless CSV files to QuestDB using Pandas + ILP.")
    parser.add_argument("--prefix", required=True, help="Folder containing CSV files")
    parser.add_argument("--host", default="localhost", help="QuestDB host (default: localhost)")
    parser.add_argument("--port", type=int, default=9000, help="QuestDB ILP HTTP port (default: 9000)")
    parser.add_argument("--table", help="Optional table name. If not set, inferred from prefix.")
    parser.add_argument("-f", "--force", action="store_true", help="Force send even if .metadata exists")
    args = parser.parse_args()

    table_name = args.table or infer_table_name_from_prefix(args.prefix)
    LOGGER.info(f"Using table: {table_name}")
    if args.force:
        LOGGER.info("[INFO] Force mode enabled")

    send_csvs_to_questdb(args.prefix, table_name, args.host, args.port, args.force)

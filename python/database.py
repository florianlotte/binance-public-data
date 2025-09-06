import logging
import requests
import sys
from pathlib import Path
from datetime import datetime, timezone

import pandas as pd
from questdb.ingress import Sender, IngressError
from enums import *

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
                ignore BOOLEAN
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

def is_table_exists(table_name: str, host: str, port: int) -> bool:
    sql = f"tables() WHERE table_name = '{table_name}'"
    resp = execute_sql(sql, host, port)
    if resp is not None:
        return resp.get("count", 0) > 0
    return False

def get_table_name(trading_type, market_data_type, symbol, interval=None) -> str:
    return f"binance_{trading_type}_{market_data_type}_{symbol}"

def create_table(trading_type, market_data_type, symbol, interval=None, host=QUESTDB_DEFAULT_HOST, port=QUESTDB_DEFAULT_PORT) -> str:
    config = COLUMNS_BY_TYPE[market_data_type]
    table_name = get_table_name(trading_type, market_data_type, symbol, interval)
    if not is_table_exists(table_name, host, port):
        LOGGER.info(f"Create table: {table_name}")
        create_sql = config.get("createDB")
        if create_sql:
            execute_sql(create_sql.format(tableName=table_name), host, port)
    else:
        LOGGER.info(f"Table already exists: {table_name}")
    return table_name

def execute_sql(sql: str, host: str, port: int):
    url = f"http://{host}:{port}/exec"
    try:
        resp = requests.get(url, params={"query": sql})
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        LOGGER.error(f"Failed to execute SQL: {e}")
        sys.exit(1)
    return None

def write_metadata_file(file_path: str):
    metadata_path = Path(file_path).with_suffix(".metadata")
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

def send_csv_to_questdb(file_path: str, table_name: str, host: str, port: int, force: bool = False):
    metadata_file = Path(file_path).with_suffix(".metadata")
    csv_file = Path(file_path)
    if metadata_file.exists() and not force:
        LOGGER.info(f"[SKIP] {csv_file.name} (metadata exists)")
        write_metadata_file(file_path)
    else:
        # Get column from table
        resp = execute_sql(f"SELECT * FROM {table_name} LIMIT 1", host, port)
        columns = [col['name'] for col in resp['columns']]
        df = pd.read_csv(csv_file, header=None, names=columns, dtype="object")

        # Try to convert numeric columns
        for col in df.columns:
            try:
                df[col] = pd.to_numeric(df[col])
            except ValueError:
                continue  # leave as string if not numeric

        # If column ignore is present, try to map to boolean
        if "ignore" in df.columns:
            df["ignore"] = df["ignore"].astype(bool)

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
            raise ValueError(f"No timestamp column found in {csv_file.name}")

        # Detect symbol columns
        symbols = [col for col in df.columns if df[col].dtype == "object"]
        try:
            with Sender.from_conf(f"http::addr={host}:{port};") as sender:
                sender.dataframe(
                    df,
                    table_name=table_name,
                    symbols=symbols,
                    at=timestamp_col
                )
                logging.info(f"[OK] Inserted {csv_file.name} ({len(df)} rows)")
        except IngressError as e:
            raise RuntimeError(f"[ERROR] Failed to insert {csv_file.name}: {e}")

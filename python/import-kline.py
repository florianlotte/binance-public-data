#!/usr/bin/env python

"""
  script to download klines.
  set the absolute path destination folder for STORE_DIRECTORY, and run

  e.g. STORE_DIRECTORY=/data/ ./download-kline.py

"""
import sys
from datetime import *
import pandas as pd
from enums import *
from utility import get_all_symbols, get_parser, convert_to_date_object, get_path, import_file
from database import create_table


def import_monthly_klines(trading_type, symbols, num_symbols, intervals, years, months, start_date, end_date, folder, host, port):
  current = 0

  if not start_date:
    start_date = START_DATE
  else:
    start_date = convert_to_date_object(start_date)

  if not end_date:
    end_date = END_DATE
  else:
    end_date = convert_to_date_object(end_date)

  print("Found {} symbols".format(num_symbols))

  for symbol in symbols:
    print("[{}/{}] - start import monthly {} klines ".format(current+1, num_symbols, symbol))
    for interval in intervals:
      path = get_path(trading_type, "klines", "monthly", symbol, interval)
      table_name = create_table(trading_type, "klines", symbol, interval, host, port)
      for year in years:
        for month in months:
          current_date = convert_to_date_object('{}-{}-01'.format(year, month))
          if current_date >= start_date and current_date <= end_date:
            file_name = "{}-{}-{}-{}.csv".format(symbol.upper(), interval, year, '{:02d}'.format(month))
            import_file(path, file_name, folder, table_name, host, port)

    current += 1

def import_daily_klines(trading_type, symbols, num_symbols, intervals, dates, start_date, end_date, folder, host, port):
  current = 0

  if not start_date:
    start_date = START_DATE
  else:
    start_date = convert_to_date_object(start_date)

  if not end_date:
    end_date = END_DATE
  else:
    end_date = convert_to_date_object(end_date)

  #Get valid intervals for daily
  intervals = list(set(intervals) & set(DAILY_INTERVALS))
  print("Found {} symbols".format(num_symbols))

  for symbol in symbols:
    print("[{}/{}] - start import daily {} klines ".format(current+1, num_symbols, symbol))
    for interval in intervals:
      path = get_path(trading_type, "klines", "daily", symbol, interval)
      table_name = create_table(trading_type, "klines", symbol, interval, host, port)
      for date in dates:
        current_date = convert_to_date_object(date)
        if current_date >= start_date and current_date <= end_date:
          file_name = "{}-{}-{}.zip".format(symbol.upper(), interval, date)
          import_file(path, file_name, folder, table_name, host, port)

    current += 1

if __name__ == "__main__":
    parser = get_parser(['klines', 'questdb'])
    args = parser.parse_args(sys.argv[1:])

    if not args.symbols:
      print("importing all symbols from exchange")
      symbols = get_all_symbols(args.type)
      num_symbols = len(symbols)
    else:
      symbols = args.symbols
      num_symbols = len(symbols)
      print("importing {} symbols from exchange".format(num_symbols))

    if args.dates:
      dates = args.dates
    else:
      period = convert_to_date_object(datetime.today().strftime('%Y-%m-%d')) - convert_to_date_object(PERIOD_START_DATE)
      dates = pd.date_range(end=datetime.today(), periods=period.days + 1).to_pydatetime().tolist()
      dates = [date.strftime("%Y-%m-%d") for date in dates]
      if args.skip_monthly == 0:
        import_monthly_klines(args.type, symbols, num_symbols, args.intervals, args.years, args.months, args.startDate, args.endDate, args.folder, args.host, args.port)
    if args.skip_daily == 0:
      pass
      #import_daily_klines(args.type, symbols, num_symbols, args.intervals, dates, args.startDate, args.endDate, args.folder, args.checksum)


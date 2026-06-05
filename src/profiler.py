"""
profiler.py - Data Profiler for Mindex Data Challenge
"""

import json
from datetime import datetime
from pathlib import Path
import numpy as np
import pandas as pd

def try_coerce_numeric(series: pd.Series) -> pd.Series | None:
    """
    Attempt to coerce a non-numeric series to float if it contains numeric-like strings
    (e.g., currency symbols, commas). Returns the coerced series or None.
    """
    if pd.api.types.is_numeric_dtype(series):
        return None
    
    non_nulls = series.dropna()
    if len(non_nulls) == 0:
        return None
        
    # Attempt cleaning characters commonly found in money strings
    cleaned = non_nulls.astype(str).str.replace('$', '', regex=False).str.replace(',', '', regex=False).str.strip()
    coerced = pd.to_numeric(cleaned, errors='coerce')
    
    # If the majority (arbitrary > 80%) of non-null values can be parsed as numbers, we coerce it
    if coerced.notna().sum() / len(non_nulls) > 0.8:
        full_cleaned = series.astype(str).str.replace('$', '', regex=False).str.replace(',', '', regex=False).str.strip()
        return pd.to_numeric(full_cleaned, errors='coerce')
        
    return None

def profile(df: pd.DataFrame, name: str, today: datetime = datetime(2026, 6, 2)) -> dict:
    """
    Generate a quality profile summary for a given DataFrame.
    
    Parameters:
        df: pd.DataFrame - The DataFrame to profile
        name: str - The name of the dataset (e.g., 'stores')
        today: datetime - The reference date to determine future dates
        
    Returns:
        dict - Quality profile summary
    """
    row_count = len(df)
    col_count = len(df.columns)
    
    # Duplicate rows count
    duplicate_row_count = int(df.duplicated().sum())
    
    columns_profile = {}
    
    for col in df.columns:
        series = df[col]
        null_count = int(series.isna().sum())
        null_percentage = float((null_count / row_count) * 100) if row_count > 0 else 0.0
        
        needs_cleaning = False
        
        if null_count > 0:
            needs_cleaning = True
            
        col_info = {
            "null_count": null_count,
            "null_percentage": round(null_percentage, 2)
        }
        
        # Check if we can coerce numeric-like strings (e.g. total_amount with currency symbols)
        coerced_series = try_coerce_numeric(series)
        working_series = series
        if coerced_series is not None:
            working_series = coerced_series
            needs_cleaning = True
            col_info["was_coerced_for_profiling"] = True
        
        # Check if numeric (or coerced to numeric)
        if pd.api.types.is_numeric_dtype(working_series):
            valid_nums = working_series.dropna()
            if len(valid_nums) > 0:
                col_info.update({
                    "min": float(valid_nums.min()),
                    "max": float(valid_nums.max()),
                    "mean": float(valid_nums.mean()),
                    "zero_count": int((valid_nums == 0).sum()),
                    "negative_count": int((valid_nums < 0).sum())
                })
            else:
                col_info.update({
                    "min": None,
                    "max": None,
                    "mean": None,
                    "zero_count": 0,
                    "negative_count": 0
                })
                
        # Check if it appears to contain dates
        is_date_col = False
        if pd.api.types.is_datetime64_any_dtype(series):
            is_date_col = True
            parsed_dates = series
        elif "date" in col.lower():
            parsed_dates = pd.to_datetime(series, errors='coerce', utc=True)
            if parsed_dates.dt.tz is not None:
                parsed_dates = parsed_dates.dt.tz_localize(None)
            is_date_col = True
            
            # Check if there are mixed formats (i.e. standard parsing of YYYY-MM-DD fails on non-null values)
            try:
                pd.to_datetime(series.dropna(), format="%Y-%m-%d", errors="raise")
            except:
                needs_cleaning = True
            
        if is_date_col:
            valid_dates = parsed_dates.dropna()
            if len(valid_dates) > 0:
                ref_today = today.replace(tzinfo=None)
                
                min_date_val = valid_dates.min()
                max_date_val = valid_dates.max()
                
                min_date_str = min_date_val.strftime("%Y-%m-%d")
                max_date_str = max_date_val.strftime("%Y-%m-%d")
                
                future_dates = int((valid_dates.dt.tz_localize(None) > ref_today).sum())
                
                col_info.update({
                    "min_date": min_date_str,
                    "max_date": max_date_str,
                    "future_date_count": future_dates
                })
                if future_dates > 0:
                    needs_cleaning = True
            else:
                col_info.update({
                    "min_date": None,
                    "max_date": None,
                    "future_date_count": 0
                })
                
        # Zip code checks (malformed Greek zip code NY 0938 is < 5 digits when formatted as number or string)
        if "zip" in col.lower() or "postal" in col.lower():
            invalid_zips = False
            for val in series.dropna():
                try:
                    s_val = str(int(float(val)))
                    if len(s_val) != 5:
                        invalid_zips = True
                        break
                except:
                    invalid_zips = True
                    break
            if invalid_zips:
                needs_cleaning = True
                
        col_info["needs_cleaning"] = needs_cleaning
        columns_profile[col] = col_info
        
    return {
        "dataset_name": name,
        "row_count": row_count,
        "column_count": col_count,
        "duplicate_row_count": duplicate_row_count,
        "columns": columns_profile
    }

def run_profiler(raw_dir: Path, output_file: Path, today: datetime = datetime(2026, 6, 2)) -> dict:
    """
    Run profiling against stores, products, and transactions raw CSVs,
    and save the combined output to output_file.
    """
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    files = {
        "stores": raw_dir / "stores.csv",
        "products": raw_dir / "products.csv",
        "transactions": raw_dir / "transactions.csv"
    }
    
    combined_report = {}
    
    for name, path in files.items():
        if not path.exists():
            raise FileNotFoundError(f"Source file not found: {path}")
        df = pd.read_csv(path)
        combined_report[name] = profile(df, name, today)
        
    with open(output_file, "w") as f:
        json.dump(combined_report, f, indent=4)
        
    return combined_report

if __name__ == "__main__":
    base_dir = Path(__file__).resolve().parent.parent
    run_profiler(base_dir / "data" / "raw", base_dir / "output" / "profiling_report.json")
    print("Profiling report saved successfully.")

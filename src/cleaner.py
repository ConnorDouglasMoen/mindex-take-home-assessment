"""
cleaner.py - Data Cleaner for Mindex Data Challenge
"""

from datetime import datetime
from pathlib import Path
import pandas as pd
import numpy as np

def clean_stores(df: pd.DataFrame) -> pd.DataFrame:
    """
    Clean the stores DataFrame:
    - Pad 4-digit zip codes to 5-digit strings.
    - Deduplicate store_id (keep first occurrence).
    - Impute NULL regions for Portland stores (S013, S014) to 'West'.
    """
    df_clean = df.copy()
    
    # Pad zip codes (e.g. 938 -> 00938)
    # Handle floats/ints/strings
    df_clean['zip_code'] = df_clean['zip_code'].apply(
        lambda x: str(int(float(x))).zfill(5) if pd.notna(x) and str(x).strip() != '' else ''
    )
    
    # Deduplicate store_id, keep first
    df_clean = df_clean.drop_duplicates(subset=['store_id'], keep='first')
    
    # Impute NULL regions for Portland (city='Portland', state='OR') to 'West'
    portland_mask = (df_clean['city'] == 'Portland') & (df_clean['state'] == 'OR') & (df_clean['region'].isna())
    df_clean.loc[portland_mask, 'region'] = 'West'
    
    return df_clean

def clean_products(df: pd.DataFrame) -> pd.DataFrame:
    """
    Clean the products DataFrame:
    - Deduplicate exact duplicate product rows (e.g. P012).
    - Fill null categories by matching the category of other products from the same supplier_id.
    - Flag zero-price products (P027) with an 'is_zero_price' flag.
    - Keep multiple prices for P005 (to be handled as SCD Type 2 in the loader).
    """
    df_clean = df.copy()
    
    # Deduplicate exact duplicate product rows (i.e., keep one version of duplicate rows)
    # We drop duplicates across all columns to keep P005 (which has different prices)
    # but drop P012 (which has identical rows)
    df_clean = df_clean.drop_duplicates(keep='first')
    
    # Build a supplier to category mapping using rows with non-null categories
    # Note: We assume a supplier only provides products in a single category.
    non_null_cats = df_clean[df_clean['category'].notna()]
    supplier_cat_map = non_null_cats.groupby('supplier_id')['category'].first().to_dict()
    
    # Fill null categories using the mapping
    null_cats_mask = df_clean['category'].isna()
    df_clean.loc[null_cats_mask, 'category'] = df_clean.loc[null_cats_mask, 'supplier_id'].map(supplier_cat_map)
    
    # Fallback to 'Unknown' if any categories are still null
    df_clean['category'] = df_clean['category'].fillna('Unknown')
    
    # Flag zero-price products
    df_clean['is_zero_price'] = (df_clean['unit_price'] == 0.00).astype(int)
    
    return df_clean

def parse_date(date_val) -> pd.Timestamp:
    """Helper to robustly parse mixed date formats."""
    if pd.isna(date_val):
        return pd.NaT
    date_str = str(date_val).strip()
    # Attempt common formats
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            return pd.to_datetime(date_str, format=fmt)
        except (ValueError, TypeError):
            continue
    # Fallback to pandas default parsing
    try:
        return pd.to_datetime(date_str, errors='coerce')
    except:
        return pd.NaT

def clean_transactions(df: pd.DataFrame, today: datetime = datetime(2026, 6, 2)) -> tuple[pd.DataFrame, list[dict]]:
    """
    Clean the transactions DataFrame:
    - Parse dates using multi-format handling.
    - Clean total_amount strings (remove '$', convert to float).
    - Drop zero-quantity rows.
    - Deduplicate on transaction_id (keep first).
    - Flag price mismatches (total_amount != quantity * unit_price).
    - Identify and drop future-dated transactions (> today), returning them for investigation.
    """
    df_clean = df.copy()
    
    # 1. Parse dates
    df_clean['transaction_date'] = df_clean['transaction_date'].apply(parse_date)
    # Format date as YYYY-MM-DD string for representation
    df_clean['transaction_date_str'] = df_clean['transaction_date'].dt.strftime('%Y-%m-%d')
    
    # 2. Clean total_amount
    def clean_amount(val):
        if pd.isna(val):
            return 0.0
        if isinstance(val, str):
            val = val.replace('$', '').replace(',', '').strip()
        try:
            return float(val)
        except ValueError:
            return 0.0
            
    df_clean['total_amount'] = df_clean['total_amount'].apply(clean_amount)
    df_clean['unit_price'] = df_clean['unit_price'].astype(float)
    df_clean['quantity'] = df_clean['quantity'].astype(int)
    
    # 3. Drop zero-quantity rows
    df_clean = df_clean[df_clean['quantity'] != 0]
    
    # 4. Deduplicate on transaction_id, keep first
    df_clean = df_clean.drop_duplicates(subset=['transaction_id'], keep='first')
    
    # 5. Flag price mismatches (difference > $0.01)
    df_clean['has_price_mismatch'] = (
        (df_clean['total_amount'] - (df_clean['quantity'] * df_clean['unit_price'])).abs() > 0.01
    ).astype(int)
    
    # 6. Drop future-dated transactions, keep them for logging
    future_mask = df_clean['transaction_date'] > today
    dropped_future = df_clean[future_mask]
    
    dropped_records = []
    for _, row in dropped_future.iterrows():
        dropped_records.append({
            "transaction_id": row['transaction_id'],
            "transaction_date": row['transaction_date_str'],
            "store_id": row['store_id'],
            "product_id": row['product_id'],
            "quantity": row['quantity'],
            "total_amount": row['total_amount']
        })
        
    df_clean = df_clean[~future_mask]
    
    # Drop temp date col, copy transaction_date_str to transaction_date
    df_clean['transaction_date'] = df_clean['transaction_date_str']
    df_clean = df_clean.drop(columns=['transaction_date_str'])
    
    return df_clean, dropped_records

def run_cleaning_pipeline(raw_dir: Path, today: datetime = datetime(2026, 6, 2)) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, list[dict]]:
    """
    Load raw CSVs, apply cleaning functions, and return cleaned DataFrames.
    """
    df_stores = pd.read_csv(raw_dir / "stores.csv")
    df_products = pd.read_csv(raw_dir / "products.csv")
    df_transactions = pd.read_csv(raw_dir / "transactions.csv")
    
    clean_st = clean_stores(df_stores)
    clean_pr = clean_products(df_products)
    clean_tx, dropped_future = clean_transactions(df_transactions, today)
    
    return clean_st, clean_pr, clean_tx, dropped_future

if __name__ == "__main__":
    base_dir = Path(__file__).resolve().parent.parent
    st, pr, tx, dropped = run_cleaning_pipeline(base_dir / "data" / "raw")
    print("Stores clean rows:", len(st))
    print("Products clean rows:", len(pr))
    print("Transactions clean rows:", len(tx))
    print("Dropped future transactions count:", len(dropped))
    print("Dropped records:", dropped)

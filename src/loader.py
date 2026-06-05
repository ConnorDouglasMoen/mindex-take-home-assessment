"""
loader.py - SQLite Data Warehouse Loader for Mindex Data Challenge
"""

import sqlite3
from pathlib import Path
import pandas as pd

def create_tables(conn: sqlite3.Connection):
    """Create the dimension and fact tables in SQLite database."""
    cursor = conn.cursor()
    
    # Enable foreign keys
    cursor.execute("PRAGMA foreign_keys = ON;")
    
    # Create dim_date
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS dim_date (
        date_key TEXT PRIMARY KEY,
        year INTEGER NOT NULL,
        month INTEGER NOT NULL,
        day INTEGER NOT NULL,
        day_of_week INTEGER NOT NULL,
        day_name TEXT NOT NULL,
        quarter INTEGER NOT NULL,
        is_weekend INTEGER NOT NULL
    );
    """)
    
    # Create dim_store
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS dim_store (
        store_key TEXT PRIMARY KEY,
        store_name TEXT NOT NULL,
        city TEXT NOT NULL,
        state TEXT NOT NULL,
        zip_code TEXT NOT NULL,
        region TEXT NOT NULL,
        opened_date TEXT NOT NULL
    );
    """)
    
    # Create dim_product (SCD Type 2)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS dim_product (
        product_key INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id TEXT NOT NULL,
        product_name TEXT NOT NULL,
        category TEXT NOT NULL,
        unit_price REAL NOT NULL,
        supplier_id TEXT NOT NULL,
        is_zero_price INTEGER NOT NULL,
        effective_start_date TEXT NOT NULL,
        effective_end_date TEXT NOT NULL,
        is_current INTEGER NOT NULL
    );
    """)
    
    # Create fact_sales
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS fact_sales (
        transaction_id TEXT PRIMARY KEY,
        date_key TEXT NOT NULL,
        store_key TEXT NOT NULL,
        product_key INTEGER NOT NULL,
        customer_id TEXT,
        quantity INTEGER NOT NULL,
        unit_price REAL NOT NULL,
        total_amount REAL NOT NULL,
        has_price_mismatch INTEGER NOT NULL,
        FOREIGN KEY (date_key) REFERENCES dim_date(date_key),
        FOREIGN KEY (store_key) REFERENCES dim_store(store_key),
        FOREIGN KEY (product_key) REFERENCES dim_product(product_key)
    );
    """)
    
    conn.commit()

def generate_dim_date(start_date: str, end_date: str) -> pd.DataFrame:
    """Generate date dimension records for the transaction window range."""
    dates = pd.date_range(start=start_date, end=end_date)
    df_date = pd.DataFrame()
    df_date['date_key'] = dates.strftime('%Y-%m-%d')
    df_date['year'] = dates.year
    df_date['month'] = dates.month
    df_date['day'] = dates.day
    df_date['day_of_week'] = dates.dayofweek + 1  # 1 = Monday, 7 = Sunday
    df_date['day_name'] = dates.day_name()
    df_date['quarter'] = dates.quarter
    df_date['is_weekend'] = (dates.dayofweek >= 5).astype(int)
    return df_date

def load_warehouse(db_path: Path, df_stores: pd.DataFrame, df_products: pd.DataFrame, df_transactions: pd.DataFrame) -> None:
    """
    Populate the SQLite warehouse, resolving SCD Type 2 product keys
    and inserting placeholders for orphaned store/product IDs.
    """
    # Delete old database file if it exists to ensure a clean run
    if db_path.exists():
        db_path.unlink()
        
    db_path.parent.mkdir(parents=True, exist_ok=True)
    
    conn = sqlite3.connect(str(db_path))
    try:
        create_tables(conn)
        
        # 1. Identify and handle orphaned store IDs in transactions
        stores_in_tx = set(df_transactions['store_id'].unique())
        stores_in_dim = set(df_stores['store_id'].unique())
        orphaned_stores = stores_in_tx - stores_in_dim
        
        df_stores_prep = df_stores.copy()
        if orphaned_stores:
            print(f"  Inserting placeholders for {len(orphaned_stores)} orphaned stores: {orphaned_stores}")
            rows_to_add = []
            for sid in orphaned_stores:
                rows_to_add.append({
                    "store_id": sid,
                    "store_name": f"Unknown Store {sid}",
                    "city": "Unknown",
                    "state": "Unknown",
                    "zip_code": "00000",
                    "region": "Unknown",
                    "opened_date": "1970-01-01"
                })
            df_stores_prep = pd.concat([df_stores_prep, pd.DataFrame(rows_to_add)], ignore_index=True)
            
        # Rename store_id to store_key for SQLite dimension
        df_stores_prep = df_stores_prep.rename(columns={"store_id": "store_key"})
        df_stores_prep.to_sql("dim_store", conn, if_exists="append", index=False)
        
        # 2. Identify and handle orphaned product IDs in transactions
        products_in_tx = set(df_transactions['product_id'].unique())
        products_in_dim = set(df_products['product_id'].unique())
        orphaned_products = products_in_tx - products_in_dim
        
        # Prepare products with SCD Type 2 rules
        # Sort and group by product_id to identify multiple prices
        df_products_prep = []
        
        # Group products in dim
        for pid, group in df_products.groupby("product_id"):
            if len(group) == 1:
                row = group.iloc[0].copy()
                df_products_prep.append({
                    "product_id": pid,
                    "product_name": row["product_name"],
                    "category": row["category"],
                    "unit_price": row["unit_price"],
                    "supplier_id": row["supplier_id"],
                    "is_zero_price": row["is_zero_price"],
                    "effective_start_date": "1970-01-01",
                    "effective_end_date": "9999-12-31",
                    "is_current": 1
                })
            else:
                # SCD Type 2 handling for multiple prices (P005)
                # Sort ascending by unit_price
                sorted_group = group.sort_values("unit_price")
                n_records = len(sorted_group)
                for i in range(n_records):
                    row = sorted_group.iloc[i].copy()
                    if i == 0:
                        # Old version
                        df_products_prep.append({
                            "product_id": pid,
                            "product_name": row["product_name"],
                            "category": row["category"],
                            "unit_price": row["unit_price"],
                            "supplier_id": row["supplier_id"],
                            "is_zero_price": row["is_zero_price"],
                            "effective_start_date": "1970-01-01",
                            "effective_end_date": "2026-05-31", # old price ends
                            "is_current": 0
                        })
                    elif i == n_records - 1:
                        # Current version
                        df_products_prep.append({
                            "product_id": pid,
                            "product_name": row["product_name"],
                            "category": row["category"],
                            "unit_price": row["unit_price"],
                            "supplier_id": row["supplier_id"],
                            "is_zero_price": row["is_zero_price"],
                            "effective_start_date": "2026-06-01", # new price starts
                            "effective_end_date": "9999-12-31",
                            "is_current": 1
                        })
                    else:
                        # Intermediate version (if any)
                        df_products_prep.append({
                            "product_id": pid,
                            "product_name": row["product_name"],
                            "category": row["category"],
                            "unit_price": row["unit_price"],
                            "supplier_id": row["supplier_id"],
                            "is_zero_price": row["is_zero_price"],
                            "effective_start_date": f"2026-06-0{i}",
                            "effective_end_date": f"2026-06-0{i}",
                            "is_current": 0
                        })
                        
        if orphaned_products:
            print(f"  Inserting placeholders for {len(orphaned_products)} orphaned products: {orphaned_products}")
            for pid in orphaned_products:
                # Find matching price in transactions if possible
                tx_match = df_transactions[df_transactions['product_id'] == pid]
                price = float(tx_match.iloc[0]['unit_price']) if len(tx_match) > 0 else 0.0
                df_products_prep.append({
                    "product_id": pid,
                    "product_name": f"Unknown Product {pid}",
                    "category": "Unknown",
                    "unit_price": price,
                    "supplier_id": "Unknown",
                    "is_zero_price": 1 if price == 0.0 else 0,
                    "effective_start_date": "1970-01-01",
                    "effective_end_date": "9999-12-31",
                    "is_current": 1
                })
                
        df_products_df = pd.DataFrame(df_products_prep)
        df_products_df.to_sql("dim_product", conn, if_exists="append", index=False)
        
        # 3. Read back dim_product with sqlite auto-increment keys
        df_dim_product_db = pd.read_sql_query("SELECT product_key, product_id, effective_start_date, effective_end_date FROM dim_product", conn)
        
        # 4. Generate and load dim_date
        min_date_str = df_transactions['transaction_date'].min()
        max_date_str = df_transactions['transaction_date'].max()
        df_date = generate_dim_date(min_date_str, max_date_str)
        df_date.to_sql("dim_date", conn, if_exists="append", index=False)
        
        # 5. Build fact_sales with foreign key mapping
        # Join with dim_product on product_id
        merged = pd.merge(df_transactions, df_dim_product_db, on="product_id")
        
        # Filter for the row where transaction_date is within [effective_start_date, effective_end_date]
        mask = (merged['transaction_date'] >= merged['effective_start_date']) & (merged['transaction_date'] <= merged['effective_end_date'])
        df_fact = merged[mask].copy()
        
        # Check if we mapped all transactions
        if len(df_fact) != len(df_transactions):
            missing_count = len(df_transactions) - len(df_fact)
            print(f"  WARNING: {missing_count} transaction rows could not be matched to products!")
            
        # Select and rename columns for fact_sales
        df_fact = df_fact.rename(columns={
            "transaction_date": "date_key",
            "store_id": "store_key"
        })
        
        fact_cols = [
            "transaction_id", "date_key", "store_key", "product_key",
            "customer_id", "quantity", "unit_price", "total_amount", "has_price_mismatch"
        ]
        
        df_fact = df_fact[fact_cols]
        df_fact.to_sql("fact_sales", conn, if_exists="append", index=False)
        
        conn.commit()
        print("Warehouse database created and populated successfully.")
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        conn.close()

if __name__ == "__main__":
    from cleaner import run_cleaning_pipeline
    base_dir = Path(__file__).resolve().parent.parent
    st, pr, tx, dropped = run_cleaning_pipeline(base_dir / "data" / "raw")
    load_warehouse(base_dir / "output" / "warehouse.db", st, pr, tx)

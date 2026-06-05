"""
test_pipeline.py - Pytest Unit Tests for the Data Engineering Pipeline
"""

import sys
import tempfile
import sqlite3
from pathlib import Path
import pandas as pd
import pytest
from datetime import datetime

# Add src/ to system path
src_dir = Path(__file__).resolve().parent.parent / "src"
sys.path.append(str(src_dir))

from profiler import profile
from cleaner import clean_stores, clean_products, clean_transactions
from loader import load_warehouse, create_tables
from analytics import run_analytics

# ── 1. Profiler Tests ────────────────────────────────────────────────────────

def test_profile_empty_df():
    """Test profiler with an empty DataFrame (edge case)."""
    df = pd.DataFrame(columns=["id", "name", "val"])
    res = profile(df, "empty_dataset")
    
    assert res["dataset_name"] == "empty_dataset"
    assert res["row_count"] == 0
    assert res["column_count"] == 3
    assert res["duplicate_row_count"] == 0
    assert res["columns"]["id"]["null_count"] == 0
    assert res["columns"]["id"]["null_percentage"] == 0.0

def test_profile_all_nulls_and_date():
    """Test profiler with a DataFrame containing all nulls and date columns."""
    data = {
        "num_col": pd.Series([None, None, None], dtype=float),
        "date_col": ["2026-06-01", "2026-06-02", "2026-06-05"]
    }
    df = pd.DataFrame(data)
    res = profile(df, "nulls_and_dates", today=datetime(2026, 6, 2))
    
    # Check null count stats
    assert res["columns"]["num_col"]["null_count"] == 3
    assert res["columns"]["num_col"]["null_percentage"] == 100.0
    # Numeric fields should be None for min/max/mean
    assert res["columns"]["num_col"]["min"] is None
    
    # Check date stats
    date_stats = res["columns"]["date_col"]
    assert date_stats["min_date"] == "2026-06-01"
    assert date_stats["max_date"] == "2026-06-05"
    assert date_stats["future_date_count"] == 1  # 2026-06-05 is after 2026-06-02

def test_profile_smart_coercion():
    """Test profiler's on-the-fly currency coercion and cleaning flags."""
    df = pd.DataFrame({
        "price_col": ["$10.50", "$20.00", "$15.50"],
        "zip_col": ["123", "12345", "12345"]
    })
    res = profile(df, "smart_coercion")
    
    assert res["columns"]["price_col"]["was_coerced_for_profiling"] is True
    assert res["columns"]["price_col"]["needs_cleaning"] is True
    assert res["columns"]["price_col"]["min"] == 10.50
    assert res["columns"]["price_col"]["max"] == 20.00
    
    assert res["columns"]["zip_col"]["needs_cleaning"] is True

# ── 2. Cleaner Tests ─────────────────────────────────────────────────────────

def test_clean_stores_zip_and_region():
    """Test store cleaning zip-code padding, deduplication, and region imputation."""
    raw_stores = pd.DataFrame([
        # S003: 4-digit zip -> should be padded
        ("S003", "Greece Store", "Greece", "NY", "938", None, "2012-06-20"),
        # S013: Portland store -> region should be West
        ("S013", "Portland Store", "Portland", "OR", "97220", None, "2019-05-14"),
        # S007: Duplicates -> keep first
        ("S007", "Rochester Mall", "Rochester", "NY", "14604", "Northeast", "2006-01-22"),
        ("S007", "Rochester Downtown", "Rochester", "NY", "14604", "Northeast", "2006-01-22"),
    ], columns=["store_id", "store_name", "city", "state", "zip_code", "region", "opened_date"])
    
    cleaned = clean_stores(raw_stores)
    
    # Assert deduplication
    assert len(cleaned) == 3
    assert "Rochester Mall" in cleaned["store_name"].values
    assert "Rochester Downtown" not in cleaned["store_name"].values
    
    # Assert zip code padding
    greece_row = cleaned[cleaned["store_id"] == "S003"].iloc[0]
    assert greece_row["zip_code"] == "00938"
    
    # Assert region imputation
    portland_row = cleaned[cleaned["store_id"] == "S013"].iloc[0]
    assert portland_row["region"] == "West"

def test_clean_products_imputation():
    """Test product category imputation using supplier mapping."""
    raw_products = pd.DataFrame([
        ("P001", "Prod A", "Electronics", 99.99, "SUP001"),
        ("P002", "Prod B", "Electronics", 49.99, "SUP001"),
        ("P003", "Prod C", None, 19.99, "SUP001"),  # Category is Null -> should map to Electronics
        ("P004", "Prod D", "Apparel", 29.99, "SUP002"),
        ("P005", "Prod E", None, 39.99, "SUP002"),  # Category is Null -> should map to Apparel
        ("P027", "Free Item", "Apparel", 0.00, "SUP002"),  # Zero price -> check flag
    ], columns=["product_id", "product_name", "category", "unit_price", "supplier_id"])
    
    cleaned = clean_products(raw_products)
    
    p003_row = cleaned[cleaned["product_id"] == "P003"].iloc[0]
    assert p003_row["category"] == "Electronics"
    
    p005_row = cleaned[cleaned["product_id"] == "P005"].iloc[0]
    assert p005_row["category"] == "Apparel"
    
    p027_row = cleaned[cleaned["product_id"] == "P027"].iloc[0]
    assert p027_row["is_zero_price"] == 1

def test_clean_transactions_dates_and_mismatch():
    """Test transactions dates formatting, amount cleaning, zero-qty drop, and mismatch flags."""
    raw_tx = pd.DataFrame([
        # Standard date and valid amount
        ("TXN101", "2026-05-10", "S001", "P001", "C001", 2, 10.00, 20.00),
        # Mixed date format (US) and string amount with '$'
        ("TXN102", "05/12/2026", "S001", "P001", "C001", 1, 15.00, "$15.00"),
        # European date, zero quantity (should be dropped)
        ("TXN103", "14-05-2026", "S001", "P001", "C001", 0, 15.00, 0.00),
        # Future date (should be dropped)
        ("TXN104", "2026-06-15", "S001", "P001", "C001", 2, 10.00, 20.00),
        # Price mismatch (silent discount) -> check flag
        ("TXN105", "2026-05-15", "S001", "P001", "C001", 2, 10.00, 16.00),
    ], columns=["transaction_id", "transaction_date", "store_id", "product_id", "customer_id", "quantity", "unit_price", "total_amount"])
    
    cleaned, dropped = clean_transactions(raw_tx, today=datetime(2026, 6, 2))
    
    # Assert future date and zero quantity rows are dropped
    # TXN103 (qty 0) and TXN104 (future) dropped. Length should be 3
    assert len(cleaned) == 3
    assert "TXN103" not in cleaned["transaction_id"].values
    assert "TXN104" not in cleaned["transaction_id"].values
    
    # Check dropped list contains future date
    assert len(dropped) == 1
    assert dropped[0]["transaction_id"] == "TXN104"
    
    # Assert date formatting of TXN102 (05/12/2026 -> 2026-05-12)
    txn102_row = cleaned[cleaned["transaction_id"] == "TXN102"].iloc[0]
    assert txn102_row["transaction_date"] == "2026-05-12"
    assert txn102_row["total_amount"] == 15.00
    
    # Assert price mismatch flag on TXN105 (2 * 10 = 20 != 16)
    txn105_row = cleaned[cleaned["transaction_id"] == "TXN105"].iloc[0]
    assert txn105_row["has_price_mismatch"] == 1
    
    # Valid TXN101 should not be flagged
    txn101_row = cleaned[cleaned["transaction_id"] == "TXN101"].iloc[0]
    assert txn101_row["has_price_mismatch"] == 0

# ── 3. Analytics Integration Test ───────────────────────────────────────────

def test_analytics_with_mock_fixture():
    """Load mock dimensions/fact sales into temp database and verify analytics results."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "warehouse_test.db"
        
        # Connect and create tables
        conn = sqlite3.connect(str(db_path))
        create_tables(conn)
        conn.close()
        
        # Setup mock dimensions data
        stores = pd.DataFrame([
            {"store_id": "S001", "store_name": "Test Mall East", "city": "Rochester", "state": "NY", "zip_code": "14623", "region": "Northeast", "opened_date": "2010-01-01"},
            {"store_id": "S002", "store_name": "Test Mall West", "city": "Seattle", "state": "WA", "zip_code": "98101", "region": "West", "opened_date": "2012-01-01"}
        ])
        
        # Products (include P005 for SCD Type 2 price change test)
        products = pd.DataFrame([
            {"product_id": "P001", "product_name": "Product A", "category": "Electronics", "unit_price": 100.00, "supplier_id": "SUP01", "is_zero_price": 0},
            {"product_id": "P002", "product_name": "Product B", "category": "Apparel", "unit_price": 50.00, "supplier_id": "SUP02", "is_zero_price": 0},
            # Two records for P005 to simulate price change
            {"product_id": "P005", "product_name": "Product E", "category": "Office Supplies", "unit_price": 10.00, "supplier_id": "SUP03", "is_zero_price": 0},
            {"product_id": "P005", "product_name": "Product E", "category": "Office Supplies", "unit_price": 15.00, "supplier_id": "SUP03", "is_zero_price": 0}
        ])
        
        # Transactions (between 2026-05-01 and 2026-06-02)
        transactions = pd.DataFrame([
            # Regular sales
            {"transaction_id": "TXN01", "transaction_date": "2026-05-05", "store_id": "S001", "product_id": "P001", "customer_id": "CUST001", "quantity": 1, "unit_price": 100.00, "total_amount": 100.00, "has_price_mismatch": 0},
            {"transaction_id": "TXN02", "transaction_date": "2026-05-10", "store_id": "S002", "product_id": "P002", "customer_id": "CUST001", "quantity": 2, "unit_price": 50.00, "total_amount": 100.00, "has_price_mismatch": 0},
            # Return transaction
            {"transaction_id": "TXN03", "transaction_date": "2026-05-15", "store_id": "S002", "product_id": "P002", "customer_id": "CUST001", "quantity": -1, "unit_price": 50.00, "total_amount": -50.00, "has_price_mismatch": 0},
            # Transaction for price changed P005 (old price 10.00, transaction date 2026-05-20)
            {"transaction_id": "TXN04", "transaction_date": "2026-05-20", "store_id": "S001", "product_id": "P005", "customer_id": "CUST002", "quantity": 2, "unit_price": 10.00, "total_amount": 20.00, "has_price_mismatch": 0},
        ])
        
        # Load warehouse
        load_warehouse(db_path, stores, products, transactions)
        
        # Run analytics on the populated temp database
        out_report = Path(tmpdir) / "analytics_test.json"
        res = run_analytics(db_path, out_report)
        
        # Verify Question 1: Top stores by revenue in 30d
        # Store S001 revenue = TXN01 (100) + TXN04 (20) = 120
        # Store S002 revenue = TXN02 (100) + TXN03 (-50) = 50
        top_stores = res["top_5_stores_30d"]
        assert len(top_stores) >= 2
        assert top_stores[0]["store_id"] == "S001"
        assert top_stores[0]["net_revenue"] == 120.00
        assert top_stores[1]["store_id"] == "S002"
        assert top_stores[1]["net_revenue"] == 50.00
        
        # Verify Question 3: Return rates
        # Store S002 has 2 transactions: TXN02 (qty 2) and TXN03 (qty -1). Return rate is 1/2 = 50% (exceeds 10%)
        # Store S001 has 2 transactions: TXN01 (qty 1) and TXN04 (qty 2). Return rate is 0/2 = 0%
        return_rates = {r["store_id"]: r for r in res["return_rate_by_store"]}
        assert return_rates["S002"]["return_rate"] == 0.50
        assert return_rates["S002"]["exceeds_10_percent"] == 1
        assert return_rates["S001"]["return_rate"] == 0.00
        assert return_rates["S001"]["exceeds_10_percent"] == 0
        
        # Verify Question 4: Region avg transaction values (exclude returns)
        # Northeast (S001): TXN01 (100) and TXN04 (20). Avg = (100 + 20) / 2 = 60.00
        # West (S002): TXN02 (100) (excluding TXN03 return). Avg = 100.00
        regions = {r["region"]: r for r in res["avg_transaction_value_by_region"]}
        assert regions["Northeast"]["avg_transaction_value"] == 60.00
        assert regions["West"]["avg_transaction_value"] == 100.00
        
        # Verify Question 5: Top customers by lifetime spend (exclude guest)
        # CUST001: TXN01 (100) + TXN02 (100) + TXN03 (-50) = 150.00 spend, 3 transactions, avg = 50.00
        # CUST002: TXN04 (20) = 20.00 spend, 1 transaction
        customers = res["top_10_customers_lifetime"]
        assert customers[0]["customer_id"] == "CUST001"
        assert customers[0]["lifetime_spend"] == 150.00
        assert customers[0]["transaction_count"] == 3
        assert round(customers[0]["avg_order_value"], 2) == 50.00

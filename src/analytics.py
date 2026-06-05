"""
analytics.py - Run Analytics Queries against the Data Warehouse
"""

import json
import sqlite3
from pathlib import Path
import pandas as pd

def run_analytics(db_path: Path, output_file: Path) -> dict:
    """Run the five analytics queries against SQLite and save results to output_file."""
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    conn = sqlite3.connect(str(db_path))
    results = {}
    
    try:
        # 1. Top 5 stores by net revenue in the most recent 30-day window
        # Returns should reduce revenue, not be excluded.
        query_1 = """
        WITH max_dt AS (
            SELECT MAX(date_key) as max_date FROM fact_sales
        )
        SELECT 
            s.store_key as store_id,
            s.store_name,
            ROUND(SUM(f.total_amount), 2) as net_revenue
        FROM fact_sales f
        JOIN dim_store s ON f.store_key = s.store_key
        CROSS JOIN max_dt
        WHERE f.date_key >= date(max_dt.max_date, '-29 days')
        GROUP BY s.store_key, s.store_name
        ORDER BY net_revenue DESC
        LIMIT 5;
        """
        df_1 = pd.read_sql_query(query_1, conn)
        results["top_5_stores_30d"] = df_1.to_dict(orient="records")
        
        # 2. Month-over-month revenue change (%) by product category
        query_2 = """
        WITH monthly_rev AS (
            SELECT 
                p.category,
                strftime('%Y-%m', f.date_key) as year_month,
                SUM(f.total_amount) as revenue
            FROM fact_sales f
            JOIN dim_product p ON f.product_key = p.product_key
            GROUP BY p.category, year_month
        ),
        lagged_rev AS (
            SELECT 
                category,
                year_month,
                revenue,
                LAG(revenue) OVER (PARTITION BY category ORDER BY year_month) as prev_revenue
            FROM monthly_rev
        )
        SELECT 
            category,
            year_month,
            ROUND(revenue, 2) as revenue,
            ROUND(prev_revenue, 2) as prev_revenue,
            CASE 
                WHEN prev_revenue IS NULL THEN NULL
                WHEN prev_revenue = 0 THEN NULL
                ELSE ROUND(((revenue - prev_revenue) / prev_revenue) * 100, 2)
            END as mom_pct_change
        FROM lagged_rev
        ORDER BY category, year_month;
        """
        df_2 = pd.read_sql_query(query_2, conn)
        # Convert NaN/None values to None (JSON null)
        df_2 = df_2.replace({pd.NA: None, float('nan'): None})
        results["mom_revenue_change_by_category"] = df_2.to_dict(orient="records")
        
        # 3. Return rate by store (return transactions / total transactions)
        # Flag any store where return rate exceeds 10%.
        query_3 = """
        SELECT 
            s.store_key as store_id,
            s.store_name,
            SUM(CASE WHEN f.quantity < 0 THEN 1 ELSE 0 END) as return_transactions,
            COUNT(*) as total_transactions,
            ROUND(CAST(SUM(CASE WHEN f.quantity < 0 THEN 1 ELSE 0 END) AS REAL) / COUNT(*), 4) as return_rate,
            CASE 
                WHEN CAST(SUM(CASE WHEN f.quantity < 0 THEN 1 ELSE 0 END) AS REAL) / COUNT(*) > 0.10 THEN 1 
                ELSE 0 
            END as exceeds_10_percent
        FROM fact_sales f
        JOIN dim_store s ON f.store_key = s.store_key
        GROUP BY s.store_key, s.store_name
        ORDER BY return_rate DESC;
        """
        df_3 = pd.read_sql_query(query_3, conn)
        results["return_rate_by_store"] = df_3.to_dict(orient="records")
        
        # 4. Average transaction value by region (exclude return transactions)
        query_4 = """
        SELECT 
            s.region,
            ROUND(AVG(f.total_amount), 2) as avg_transaction_value
        FROM fact_sales f
        JOIN dim_store s ON f.store_key = s.store_key
        WHERE f.quantity > 0
        GROUP BY s.region
        ORDER BY avg_transaction_value DESC;
        """
        df_4 = pd.read_sql_query(query_4, conn)
        results["avg_transaction_value_by_region"] = df_4.to_dict(orient="records")
        
        # 5. Top 10 customers by lifetime spend (exclude guest/anonymous)
        # Include transaction count and average order value.
        query_5 = """
        SELECT 
            customer_id,
            ROUND(SUM(total_amount), 2) as lifetime_spend,
            COUNT(*) as transaction_count,
            ROUND(AVG(total_amount), 2) as avg_order_value
        FROM fact_sales
        WHERE customer_id IS NOT NULL AND customer_id != ''
        GROUP BY customer_id
        ORDER BY lifetime_spend DESC
        LIMIT 10;
        """
        df_5 = pd.read_sql_query(query_5, conn)
        results["top_10_customers_lifetime"] = df_5.to_dict(orient="records")
        
        # Write to JSON file
        with open(output_file, "w") as f:
            json.dump(results, f, indent=4)
            
        print("Analytics queries executed and results saved.")
        return results
        
    finally:
        conn.close()

if __name__ == "__main__":
    base_dir = Path(__file__).resolve().parent.parent
    run_analytics(base_dir / "output" / "warehouse.db", base_dir / "output" / "analytics.json")

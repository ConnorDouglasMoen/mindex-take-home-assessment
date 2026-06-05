"""
pipeline.py - Orchestrator for Mindex Data Engineering Challenge
"""

from pathlib import Path
from datetime import datetime
from profiler import run_profiler
from cleaner import run_cleaning_pipeline
from loader import load_warehouse
from analytics import run_analytics

def main():
    base_dir = Path(__file__).resolve().parent.parent
    raw_dir = base_dir / "data" / "raw"
    output_dir = base_dir / "output"
    
    profiling_report = output_dir / "profiling_report.json"
    db_path = output_dir / "warehouse.db"
    analytics_report = output_dir / "analytics.json"
    
    # Standard challenge baseline date
    today_dt = datetime(2026, 6, 2)
    
    print("="*60)
    print("MINDEX DATA ENGINEERING PIPELINE")
    print("="*60)
    
    # Step 1: Profiling
    print("\n[Step 1/4] Profiling raw datasets...")
    run_profiler(raw_dir, profiling_report, today_dt)
    print(f"-> Saved profiling report to {profiling_report}")
    
    # Step 2: Cleaning
    print("\n[Step 2/4] Cleaning raw datasets...")
    st, pr, tx, dropped = run_cleaning_pipeline(raw_dir, today_dt)
    print(f"-> Cleaned Stores: {len(st)} rows")
    print(f"-> Cleaned Products: {len(pr)} rows")
    print(f"-> Cleaned Transactions: {len(tx)} rows")
    print(f"-> Dropped {len(dropped)} future-dated transactions.")
    
    # Step 3: Loading
    print("\n[Step 3/4] Creating star schema and loading SQLite Warehouse...")
    load_warehouse(db_path, st, pr, tx)
    print(f"-> Saved warehouse.db to {db_path}")
    
    # Step 4: Analytics
    print("\n[Step 4/4] Executing business analytics queries...")
    results = run_analytics(db_path, analytics_report)
    print(f"-> Saved analytics report to {analytics_report}")
    
    print("\n"+"="*60)
    print("PIPELINE EXECUTION COMPLETED SUCCESSFULY!")
    print("="*60)

if __name__ == "__main__":
    main()

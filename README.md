# Mindex Legacy Retail Data Warehouse Pipeline

This pipeline ingests, profiles, cleans, and models legacy retail data into a SQLite-based star schema data warehouse, then answers key business intelligence questions.

---

## 1. Architecture Overview

```
                        +------------------+
                        |  Raw CSV Source  |
                        |      Files       |
                        +--------+---------+
                                 |
                                 v
                        +------------------+
                        |   src/cleaner.py | <--- Cleans formats, deduplicates, imputes categories
                        +--------+---------+
                                 |
                                 v
                        +------------------+
                        |   src/loader.py  | <--- Builds Star Schema (SCD Type 2 & placeholders)
                        +--------+---------+
                                 |
                                 v
                        +------------------+
                        |  output/         |
                        |  warehouse.db    |
                        +--------+---------+
                                 |
                                 v
                        +------------------+
                        | src/analytics.py | <--- Executes business questions using SQL
                        +--------+---------+
                                 |
                                 v
                        +------------------+
                        |  output/         |
                        |  analytics.json  |
                        +------------------+
```

### Components
1. **Profiler (`src/profiler.py`)**: Runs on raw files, outputting quality reports to `output/profiling_report.json`.
2. **Cleaner (`src/cleaner.py`)**: Resolves dirty inputs (dates, currency, duplicates, missing regions/categories).
3. **Loader (`src/loader.py`)**: Implements star schema modeling in SQLite at `output/warehouse.db`.
4. **Analytics (`src/analytics.py`)**: Runs standard queries against the warehouse, writing results to `output/analytics.json`.
5. **Orchestrator (`src/pipeline.py`)**: Controls the end-to-end execution of the pipeline.

---

## 2. Setup & Execution

### Prerequisites
* Python 3.10+
* SQLite standard library

### Installation
Install the necessary packages:
```bash
python -m pip install -r requirements.txt
```

### Execution
Run the full pipeline:
```bash
python src/pipeline.py
```

Run tests:
```bash
python -m pytest tests/
```

---

## 3. Data Quality Findings

Every issue discovered during profiling has been handled programmatically. Here is a summary of the data quality decisions and rationale:

| Issue | File | Count | Decision | Rationale |
|---|---|---|---|---|
| Malformed zip code | `stores.csv` | 1 | Left-pad string to 5 digits (Greece NY `938` -> `00938`) | Maintains standard US zip code format. |
| Store near-duplicate | `stores.csv` | 1 | Drop duplicate store row for S007 | `S007` was duplicated with slightly different names ("Downtown Rochester" vs "Rochester Downtown"). Kept the first. |
| Store has NULL region | `stores.csv` | 2 | Impute S013 and S014 to `"West"` | Both stores are in Portland, OR, which belongs to the West region (as inferred from the WA record). |
| Product exact duplicate | `products.csv` | 1 | Drop exact duplicate row for `P012` | Clean data extraction errors. |
| Product has NULL category | `products.csv` | 5 | Impute category from other products from the same `supplier_id` | Based on the assumption that a supplier belongs to a single category. Analysis shows SUP001 is Electronics, SUP003 is Home & Garden, SUP004 is Food & Beverage. |
| Product has zero unit price | `products.csv` | 1 | Retain in catalog and flag with `is_zero_price` = 1 | `P027` is priced at `0.00`. Retaining is important for promo inventory, but flagging allows analysts to exclude if necessary. |
| Product with multiple prices | `products.csv` | 1 | Implement SCD Type 2 | `P005` has two different prices. While historical prices are in transactions, modeling this as SCD Type 2 in `dim_product` is much more robust for warehouse auditing. |
| Transactions with mixed date formats | `transactions.csv` | 20 | Parse dates using mixed formats and standardize | Standardized to ISO string (`YYYY-MM-DD`). |
| Transactions with string-formatted amounts | `transactions.csv` | 25 | Remove `$` and cast to float | Enables mathematical operations on the revenue metrics. |
| Price mismatches (silent discount) | `transactions.csv` | 20 | Retain transaction price/amount, flag with `has_price_mismatch` | Actual revenue collected is the source of truth, but we flag anomalies for review. There could have been a sale! |
| Transaction contains `store_id` not found in `stores.csv` | `transactions.csv` | 5 | Insert placeholder stores in `dim_store` | Keeps transaction history in `fact_sales` while preserving referential integrity. |
| Transaction contains `product_id` not found in `products.csv` | `transactions.csv` | 3 | Insert placeholder products in `dim_product` | Keeps transaction history in `fact_sales` while preserving referential integrity. |
| Transaction has NULL `customer_id` | `transactions.csv` | 40 | Keep as NULL | Represents guest checkout. Valid transaction revenue should not be dropped. |
| Transactions with zero-quantity rows | `transactions.csv` | 5 | Drop | Quantities of `0` have no business meaning and represent empty logs. |
| Transactions with future dates | `transactions.csv` | 3 | Drop and log for investigation | Transactions cannot occur in the future (after the pipeline reference date `2026-06-02`). Logged for audit. |
| Transaction has exact duplicates | `transactions.csv` | 15 | Drop | Prevents double-counting revenue. |
| Return transactions | `transactions.csv` | 30 | Keep as negative quantity/amount | Standard financial practice. Returns correctly offset gross revenue. |

Additonal Notes
 - store's zip_code profiling doesn't need to output mean, but it's not worth complicating the code to avoid.
 - Implemented some temporary cleaning/coersion for non-numeric fields that should be treated as numeric (like total_amounts) during profiling. Flagged offending columns.

---

## 4. Schema Design & Modeling Decisions

### Star Schema Model

```
       +------------------------------------+
       |              dim_date              |
       +------------------------------------+
       | date_key (TEXT, PK)                |
       | year (INTEGER)                     |
       | month (INTEGER)                    |
       | day (INTEGER)                      |
       | day_of_week (INTEGER)              |
       | day_name (TEXT)                    |
       | quarter (INTEGER)                  |
       | is_weekend (INTEGER)               |
       +-----------------+------------------+
                         |
                         | 1:N
                         |
                         v
  +----------------------+--------------------+
  |                    fact_sales             |
  +-------------------------------------------+
  | transaction_id (TEXT, PK)                 |
  | date_key (TEXT, FK -> dim_date)           |
  | store_key (TEXT, FK -> dim_store)         |
  | product_key (INTEGER, FK -> dim_product)  |
  | customer_id (TEXT, NULL)                  |
  | quantity (INTEGER)                        |
  | unit_price (REAL)                         |
  | total_amount (REAL)                       |
  | has_price_mismatch (INTEGER)              |
  +----------------------+----------+---------+
                         ^          ^
                     1:N |      1:N |
                         |          |
       +-----------------+          +-----------------+
       |                                              |
+------+-------------------------+             +------+-------------------------+
|            dim_store           |             |           dim_product           |
+--------------------------------+             +--------------------------------+
| store_key (TEXT, PK)           |             | product_key (INTEGER, PK AUTO) |
| store_name (TEXT)              |             | product_id (TEXT)              |
| city (TEXT)                    |             | product_name (TEXT)            |
| state (TEXT)                   |             | category (TEXT)                |
| zip_code (TEXT)                |             | unit_price (REAL)              |
| region (TEXT)                  |             | supplier_id (TEXT)             |
| opened_date (TEXT)             |             | is_zero_price (INTEGER)        |
+--------------------------------+             | effective_start_date (TEXT)    |
                                               | effective_end_date (TEXT)      |
                                               | is_current (INTEGER)           |
                                               +--------------------------------+
```

### Key Modeling Decisions
* **Slowly Changing Dimensions (SCD Type 2)**: Added to `dim_product` to track history for product price changes. `P005` has two rows in `dim_product` mapped with different effective date ranges:
  - Version 1 (Price `141.61`): Effective `1970-01-01` to `2026-05-31` (`is_current = 0`)
  - Version 2 (Price `150.11`): Effective `2026-06-01` to `9999-12-31` (`is_current = 1`)
  During ingestion, transactions are joined to `dim_product` by matching `product_id` and ensuring `transaction_date` falls within the product's effective date window.
* **Orphaned Records & Referencing Integrity**: Placeholders are inserted into dimensions for transaction references to undefined stores (`S016`–`S019`) and products (`P031`–`P032`). This maintains referential integrity (foreign keys in SQLite) without discarding transactional revenue.
* **Price Mismatch Flags**: Added `has_price_mismatch` flag to `fact_sales` to highlight transactions where `total_amount` deviates from `quantity * unit_price` (e.g. silent discount).
* **Future Customer Dimension**: Did not build a `dim_customer` table due to sparse data (only `customer_id` is currently available). However, a `dim_customer` should be added when demographics or signup attributes are acquired.
* **Why only dim/fact tables?**: I subscribe to the ELT preference of pipeline structure. If the assessment didn't ask for the data to be cleaned before being loaded, I would have loaded raw data and then cleaned it in the staging layer.

---

## 5. Productionizing the Pipeline

1. **Orchestration**: Transition from the local script execution to a tool like **Apache Airflow** or **Prefect**. Each step (Profiling, Cleaning, Loading, Analytics) would be mapped to a task, with sensor checks verifying file arrivals.
2. **Incremental Loads**: Rather than rebuilding the tables from scratch (full reload), implement incremental loading using a staging area and `MERGE` (`UPSERT`) operations:
   - Tracks the `last_processed_timestamp` or `transaction_date` in a metadata table.
   - For SCD Type 2 dimensions, implement logic to invalidate old versions (update `effective_end_date` and `is_current = 0`) and insert new records when attributes change.
3. **Observability & Monitoring**:
   - Integrate **Great Expectations or dbt** for data quality tests at the gateway (e.g., verifying `unit_price >= 0` and column structures).
   - Configure alert integrations (Slack/PagerDuty) to notify engineers when a step fails, when duplicates exceed a threshold, or when return rates spike unexpectedly.

---

## 6. What to Do Differently with More Time

* **Database Choice**: Transition from SQLite to a serverless analytics database (such as Snowflake or BigQuery) to support distributed querying and large datasets.
* **dbt (Data Build Tool)**: Model staging, cleaning, and dimensional layers using dbt. This provides automated documentation, linters, and native testing capabilities out of the box.
* **Historical Date Parsing**: Implement more sophisticated pre-processing for date columns to handle custom timestamps or multi-region datetime strings.

import re

def execute_sql(cursor, sql, params):
    """Cleans the SQL string, converts placeholders, and executes."""
    
    # 1. Remove comments
    sql_cleaned = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--")).strip()
    
    # 2. Safely handle the % signs and placeholders
    # First, replace $1 with a temporary unique string
    for i in range(1, len(params) + 1):
        sql_cleaned = sql_cleaned.replace(f'${i}', f'__PLACEHOLDER_{i}__')
        
    # Now, escape ALL percent signs (this protects ILIKE '%')
    sql_cleaned = sql_cleaned.replace('%', '%%')
    
    # Finally, replace our temporary strings with the correct psycopg format
    for i in range(1, len(params) + 1):
        sql_cleaned = sql_cleaned.replace(f'__PLACEHOLDER_{i}__', f'%(p{i})s')
    
    # 3. Convert params tuple to dictionary
    param_dict = {f'p{i+1}': val for i, val in enumerate(params)}
    
    # 4. Execute
    cursor.execute(sql_cleaned, param_dict)
#!/usr/bin/env python3
"""
Check database schema
"""

import sqlite3
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.config import Config

def check_schema():
    """Check database schema"""
    try:
        with sqlite3.connect(Config.DB_FILE) as conn:
            cur = conn.cursor()
            
            # Get table schema
            cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='peripherals'")
            schema = cur.fetchone()
            
            if schema:
                print("Peripherals table schema:")
                print(schema[0])
                print()
            else:
                print("❌ peripherals table not found")
                return
            
            # Get column info
            cur.execute("PRAGMA table_info(peripherals)")
            columns = cur.fetchall()
            
            print("Columns:")
            for col in columns:
                print(f"  {col[1]} ({col[2]})")
            
            print()
            
            # Get sample data
            cur.execute("SELECT * FROM peripherals LIMIT 3")
            rows = cur.fetchall()
            
            if rows:
                print("Sample data:")
                for row in rows:
                    print(f"  {row}")
            else:
                print("No data in peripherals table")
                
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    check_schema()

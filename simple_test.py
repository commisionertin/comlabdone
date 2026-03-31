#!/usr/bin/env python3
"""
Simple test without Unicode issues
"""

import sys
import os
import sqlite3

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def test_basic_functionality():
    """Test basic functionality without Unicode"""
    print("Testing Basic Functionality")
    print("=" * 50)
    
    try:
        from app.config import Config
        from app.utils.device_detector import get_connected_devices, WIN32_AVAILABLE, IS_WINDOWS
        import platform
        
        print(f"Platform: {platform.system()}")
        print(f"Database: {Config.DB_FILE}")
        print()
        
        # Test USB detection
        if platform.system() == "Windows" and IS_WINDOWS and WIN32_AVAILABLE:
            devices = get_connected_devices() or []
            print(f"Connected USB devices: {len(devices)}")
            
            if devices:
                for i, device in enumerate(devices[:3], 1):
                    print(f"Device {i}: {device.get('name', 'Unknown')}")
                    print(f"  VID: {device.get('vendor', 'N/A')}")
                    print(f"  PID: {device.get('product', 'N/A')}")
                    print(f"  Unique: {device.get('unique_id', 'N/A')[:30]}...")
                    print()
        else:
            print("USB detection not available")
        
        # Test database
        with sqlite3.connect(Config.DB_FILE) as conn:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM peripherals WHERE unique_id IS NOT NULL AND unique_id != ''")
            count = cur.fetchone()[0]
            print(f"Registered devices with unique_id: {count}")
            
            if count > 0:
                cur.execute("SELECT unique_id, status FROM peripherals WHERE unique_id IS NOT NULL LIMIT 3")
                rows = cur.fetchall()
                print("Sample devices:")
                for row in rows:
                    print(f"  {row[0][:30]}... -> {row[1]}")
        
        print("Basic functionality test: PASSED")
        return True
        
    except Exception as e:
        print(f"Test failed: {e}")
        return False

if __name__ == "__main__":
    test_basic_functionality()

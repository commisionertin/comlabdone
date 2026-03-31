#!/usr/bin/env python3
"""
Test script for the real-time USB monitor
"""

import sys
import os
import time
import sqlite3

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def test_database_connection():
    """Test database connection and check registered devices"""
    print("Testing Database Connection...")
    print("=" * 50)
    
    try:
        from app.config import Config
        
        with sqlite3.connect(Config.DB_FILE) as conn:
            cur = conn.cursor()
            
            # Check if peripherals table exists
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='peripherals'")
            if not cur.fetchone():
                print("❌ peripherals table not found")
                return False
            
            # Get registered devices
            cur.execute("""
                SELECT id, assigned_pc, name, brand, unique_id, status
                FROM peripherals 
                WHERE unique_id IS NOT NULL AND unique_id != ''
                LIMIT 10
            """)
            devices = cur.fetchall()
            
            print(f"✅ Found {len(devices)} registered devices with unique_id")
            
            if devices:
                print("\nSample registered devices:")
                for device in devices:
                    print(f"  ID: {device[0]}, PC: {device[1]}, Type: {device[2]}")
                    print(f"    Brand: {device[3]}, Status: {device[5]}")
                    print(f"    Unique ID: {device[4][:30]}..." if len(device[4]) > 30 else f"    Unique ID: {device[4]}")
                    print()
            
            return True
            
    except Exception as e:
        print(f"X Database error: {e}")
        return False

def test_usb_detection():
    """Test USB device detection"""
    print("Testing USB Device Detection...")
    print("=" * 50)
    
    try:
        from app.utils.device_detector import get_connected_devices, WIN32_AVAILABLE, IS_WINDOWS
        import platform
        
        print(f"Platform: {platform.system()}")
        print(f"Windows Available: {IS_WINDOWS}")
        print(f"Win32 Available: {WIN32_AVAILABLE}")
        print()
        
        if platform.system() != "Windows" or not IS_WINDOWS or not WIN32_AVAILABLE:
            print(f"X USB detection not available on this system")
            return False
        
        devices = get_connected_devices() or []
        print(f"✅ Found {len(devices)} connected USB devices")
        
        if devices:
            print("\nConnected devices:")
            for i, device in enumerate(devices[:5], 1):  # Show first 5
                print(f"  Device {i}:")
                print(f"    Name: {device.get('name', 'Unknown')}")
                print(f"    Type: {device.get('type', 'Unknown')}")
                print(f"    VID: {device.get('vendor', 'N/A')}")
                print(f"    PID: {device.get('product', 'N/A')}")
                print(f"    Unique ID: {device.get('unique_id', 'N/A')[:30]}..." if device.get('unique_id') else "    Unique ID: N/A")
                print()
        
        return True
        
    except Exception as e:
        print(f"X USB detection error: {e}")
        return False

def test_monitor_initialization():
    """Test monitor initialization"""
    print("Testing Monitor Initialization...")
    print("=" * 50)
    
    try:
        from startup.real_time_usb_monitor import RealTimeUSBMonitor
        
        monitor = RealTimeUSBMonitor()
        print("✅ Monitor initialized successfully")
        
        # Test device retrieval
        connected = monitor.get_connected_devices()
        registered = monitor.get_registered_devices()
        
        print(f"✅ Connected devices: {len(connected)}")
        print(f"✅ Registered devices: {len(registered)}")
        
        return True
        
    except Exception as e:
        print(f"X Monitor initialization error: {e}")
        return False

def test_status_update():
    """Test direct status update functionality"""
    print("Testing Status Update...")
    print("=" * 50)
    
    try:
        from startup.real_time_usb_monitor import RealTimeUSBMonitor
        
        monitor = RealTimeUSBMonitor()
        registered = monitor.get_registered_devices()
        
        if not registered:
            print(f"X No registered devices to test with")
            return False
        
        # Get first device for testing
        test_unique_id = list(registered.keys())[0]
        original_status = registered[test_unique_id]['status']
        
        print(f"Testing with device: {test_unique_id[:30]}...")
        print(f"Original status: {original_status}")
        
        # Test status update
        success = monitor.update_device_status(test_unique_id, "Connected", "Test update")
        
        if success:
            print("✅ Status update successful")
            
            # Verify the change
            with sqlite3.connect(monitor.db_file) as conn:
                cur = conn.cursor()
                cur.execute("SELECT status FROM peripherals WHERE unique_id = ?", (test_unique_id,))
                new_status = cur.fetchone()[0]
                
            print(f"New status: {new_status}")
            
            # Restore original status
            monitor.update_device_status(test_unique_id, original_status, "Restore original")
            print("✅ Original status restored")
            
            return True
        else:
            print("X Status update failed")
            return False
            
    except Exception as e:
        print(f"X Status update test error: {e}")
        return False

def run_all_tests():
    """Run all tests"""
    print("Real-Time USB Monitor - Comprehensive Test")
    print("=" * 60)
    
    tests = [
        ("Database Connection", test_database_connection),
        ("USB Detection", test_usb_detection),
        ("Monitor Initialization", test_monitor_initialization),
        ("Status Update", test_status_update)
    ]
    
    results = {}
    
    for test_name, test_func in tests:
        print(f"\n{'='*20} {test_name} {'='*20}")
        try:
            results[test_name] = test_func()
        except Exception as e:
            print(f"X Test crashed: {e}")
            results[test_name] = False
    
    # Summary
    print("\n" + "=" * 60)
    print("TEST SUMMARY:")
    
    passed = 0
    total = len(results)
    
    for test_name, result in results.items():
        status = "OK PASS" if result else "X FAIL"
        print(f"{test_name}: {status}")
        if result:
            passed += 1
    
    print(f"\nOverall: {passed}/{total} tests passed")
    
    if passed == total:
        print("\n* All tests passed! The real-time monitor should work correctly.")
        print("\nTo start the monitor:")
        print("1. Run: python run.py")
        print("2. The monitor will start automatically")
        print("3. Check /monitor_status endpoint for live statistics")
    else:
        print("\nX Some tests failed. Please check the errors above.")
    
    return passed == total

if __name__ == "__main__":
    run_all_tests()

#!/usr/bin/env python3
"""
Test script to verify USB detection functionality
"""

import sys
import os

# Add the project root to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def test_device_detector():
    """Test the device detector module directly"""
    print("Testing USB Device Detection...")
    print("=" * 50)
    
    try:
        from app.utils.device_detector import get_connected_devices, WIN32_AVAILABLE, IS_WINDOWS
        import platform
        
        print(f"Platform: {platform.system()}")
        print(f"Windows Available: {IS_WINDOWS}")
        print(f"Win32 Available: {WIN32_AVAILABLE}")
        print()
        
        if platform.system() != "Windows":
            print("X USB detection only works on Windows")
            return False
            
        if not IS_WINDOWS or not WIN32_AVAILABLE:
            print("X pywin32 not available. Install with: pip install pywin32")
            return False
        
        print("OK Dependencies available, scanning for USB devices...")
        devices = get_connected_devices()
        
        if not devices:
            print("X No USB devices detected")
            return False
            
        print(f"OK Found {len(devices)} USB device(s):")
        print()
        
        for i, device in enumerate(devices, 1):
            print(f"Device {i}:")
            print(f"  Name: {device.get('name', 'Unknown')}")
            print(f"  Manufacturer: {device.get('manufacturer', 'Unknown')}")
            print(f"  Type: {device.get('type', 'Unknown')}")
            print(f"  Vendor ID: {device.get('vendor', 'N/A')}")
            print(f"  Product ID: {device.get('product', 'N/A')}")
            print(f"  Serial Number: {device.get('serial_number', 'N/A')}")
            print(f"  Unique ID: {device.get('unique_id', 'N/A')}")
            print()
        
        return True
        
    except ImportError as e:
        print(f"X Import error: {e}")
        return False
    except Exception as e:
        print(f"X Error during detection: {e}")
        return False

def test_flask_route_logic():
    """Test the Flask route logic without running the server"""
    print("\nTesting Flask Route Logic...")
    print("=" * 50)
    
    try:
        from app.utils.device_detector import get_connected_devices, WIN32_AVAILABLE, IS_WINDOWS
        import platform
        
        # Simulate the Flask route logic
        if platform.system() != "Windows" or not IS_WINDOWS or not WIN32_AVAILABLE:
            print("X Route would return: USB detection only available on Windows with pywin32")
            return False
        
        connected_devices = get_connected_devices() or []
        formatted_devices = []
        
        for device in connected_devices:
            formatted_device = {
                "unique_id": device.get("unique_id", "") or "",
                "vendor_id": device.get("vendor", "") or "",
                "product_id": device.get("product", "") or "",
                "serial_number": device.get("serial_number", "") or "",
                "device_name": device.get("name", "") or "",
                "manufacturer": device.get("manufacturer", "") or "",
                "device_type": device.get("type", "") or "",
                "device_key": device.get("device_key", "") or ""
            }
            formatted_devices.append(formatted_device)
        
        print(f"OK Route would return {len(formatted_devices)} formatted device(s)")
        
        if formatted_devices:
            print("Sample formatted device:")
            for key, value in formatted_devices[0].items():
                print(f"  {key}: {value}")
        
        return True
        
    except Exception as e:
        print(f"X Route logic test failed: {e}")
        return False

if __name__ == "__main__":
    print("USB Detection Implementation Test")
    print("=" * 60)
    
    detector_success = test_device_detector()
    route_success = test_flask_route_logic()
    
    print("\n" + "=" * 60)
    print("TEST SUMMARY:")
    print(f"Device Detector: {'OK PASS' if detector_success else 'X FAIL'}")
    print(f"Flask Route Logic: {'OK PASS' if route_success else 'X FAIL'}")
    
    if detector_success and route_success:
        print("\n* All tests passed! USB detection implementation is working correctly.")
        print("\nTo use the feature:")
        print("1. Start the Flask application: python run.py")
        print("2. Log in to the system")
        print("3. Open 'Add Peripheral Manually' modal")
        print("4. Click 'Detect Connected USB Devices' button")
        print("5. Select a device from the list to auto-fill the form")
    else:
        print("\nX Some tests failed. Please check the error messages above.")

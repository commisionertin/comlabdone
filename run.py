"""Application entry point"""
import os
import threading
import time
from app import create_app
from app.config import Config
from flask import jsonify, session
import sqlite3

app = create_app()

# Global monitor instance
usb_monitor = None
monitor_thread = None

def start_usb_monitor():
    """Start the real-time USB monitor in background"""
    global usb_monitor, monitor_thread
    
    try:
        # Import the monitor
        from startup.real_time_usb_monitor import RealTimeUSBMonitor
        
        if usb_monitor is None:
            usb_monitor = RealTimeUSBMonitor()
            
        # Start monitor in background thread
        monitor_thread = threading.Thread(target=usb_monitor.start, daemon=True)
        monitor_thread.start()
        
        print("OK Real-time USB Monitor started successfully")
        
    except Exception as e:
        print(f"X Failed to start USB monitor: {e}")
        # Don't crash the app if monitor fails to start

# Start monitor when app is created
@app.before_request
def initialize_monitor():
    """Initialize USB monitor before first request"""
    if not hasattr(app, '_monitor_initialized'):
        start_usb_monitor()
        app._monitor_initialized = True


@app.route("/get_active_usb")
def get_active_usb():
    """
    Return all currently connected USB devices.
    Used for real-time USB device detection and form auto-fill.
    """
    # Keep consistent with other endpoints: only allow while logged in.
    if "username" not in session:
        return jsonify({"success": False, "message": "Authentication required", "devices": []}), 401

    try:
        # Import the device detector to get current USB devices
        from app.utils.device_detector import get_connected_devices, WIN32_AVAILABLE, IS_WINDOWS
        import platform
        
        # Only available on Windows with proper dependencies
        if platform.system() != "Windows" or not IS_WINDOWS or not WIN32_AVAILABLE:
            return jsonify({
                "success": False, 
                "message": "USB detection only available on Windows with pywin32", 
                "devices": []
            })
        
        # Get all currently connected devices
        connected_devices = get_connected_devices() or []
        
        # Filter and format the devices for the frontend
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
        
        return jsonify({
            "success": True,
            "devices": formatted_devices,
            "count": len(formatted_devices)
        })
        
    except Exception as e:
        return jsonify({"success": False, "message": str(e), "devices": []}), 500


@app.route("/monitor_status")
def monitor_status():
    """Check if USB monitor is running and get device statistics"""
    if "username" not in session:
        return jsonify({"success": False, "message": "Authentication required"}), 401
    
    try:
        global usb_monitor
        
        # Get current device counts
        with sqlite3.connect(Config.DB_FILE) as conn:
            cur = conn.cursor()
            
            # Count devices by status
            cur.execute("SELECT status, COUNT(*) as count FROM peripherals GROUP BY status")
            status_counts = dict(cur.fetchall())
            
            # Get total registered devices
            cur.execute("SELECT COUNT(*) FROM peripherals WHERE unique_id IS NOT NULL AND unique_id != ''")
            total_registered = cur.fetchone()[0]
            
            # Get latest unregistered device
            cur.execute("""
                SELECT unique_id, vendor_id, product_id, serial_number, detected_at
                FROM latest_usb_detection 
                ORDER BY detected_at DESC 
                LIMIT 1
            """)
            latest_device = cur.fetchone()
        
        # Get connected devices count
        try:
            from app.utils.device_detector import get_connected_devices, WIN32_AVAILABLE, IS_WINDOWS
            import platform
            
            if platform.system() == "Windows" and IS_WINDOWS and WIN32_AVAILABLE:
                connected_devices = get_connected_devices() or []
                connected_count = len(connected_devices)
            else:
                connected_count = 0
        except:
            connected_count = 0
        
        return jsonify({
            "success": True,
            "monitor_running": usb_monitor is not None and usb_monitor.running if usb_monitor else False,
            "statistics": {
                "total_registered": total_registered,
                "connected_now": connected_count,
                "status_breakdown": status_counts,
                "latest_unregistered": {
                    "unique_id": latest_device[0] if latest_device else None,
                    "vendor_id": latest_device[1] if latest_device else None,
                    "product_id": latest_device[2] if latest_device else None,
                    "serial_number": latest_device[3] if latest_device else None,
                    "detected_at": latest_device[4] if latest_device else None
                }
            }
        })
        
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


@app.route("/get_peripheral_statuses")
def get_peripheral_statuses():
    """
    Return current statuses of all peripherals for real-time updates.
    Used by frontend to update status badges without page refresh.
    """
    # Keep consistent with other endpoints: only allow while logged in.
    if "username" not in session:
        return jsonify({"success": False, "message": "Authentication required", "peripherals": []}), 401

    try:
        with sqlite3.connect(Config.DB_FILE) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("""
                SELECT 
                    id,
                    pc_tag,
                    peripheral_type,
                    brand_model,
                    serial_number,
                    unique_id,
                    vendor_id,
                    product_id,
                    status,
                    updated_at
                FROM peripherals 
                ORDER BY pc_tag, peripheral_type
            """)
            rows = cur.fetchall()

        peripherals = []
        for row in rows:
            peripherals.append({
                "id": row["id"],
                "pc_tag": row["pc_tag"],
                "peripheral_type": row["peripheral_type"],
                "brand_model": row["brand_model"],
                "serial_number": row["serial_number"],
                "unique_id": row["unique_id"],
                "vendor_id": row["vendor_id"],
                "product_id": row["product_id"],
                "status": row["status"],
                "updated_at": row["updated_at"]
            })

        return jsonify({
            "success": True,
            "peripherals": peripherals,
            "count": len(peripherals)
        })
        
    except Exception as e:
        return jsonify({"success": False, "message": str(e), "peripherals": []}), 500


@app.route("/get_last_detected_usb")
@app.route("/get_latest_usb")
def get_last_detected_usb():
    """
    Return the last detected but unregistered USB device identifiers.
    Used by the 'Add Peripheral Manually' modal auto-fill.
    """
    # Keep consistent with other endpoints: only allow while logged in.
    if "username" not in session:
        return jsonify({"success": False, "message": "Authentication required", "device": None}), 401

    try:
        with sqlite3.connect(Config.DB_FILE) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("""
                SELECT
                    unique_id,
                    vendor_id,
                    product_id,
                    serial_number
                FROM latest_usb_detection
                ORDER BY id DESC
                LIMIT 1
            """)
            row = cur.fetchone()

        if not row:
            return jsonify({"success": True, "device": None})

        return jsonify({
            "success": True,
            "device": {
                "unique_id": row["unique_id"] or "",
                "vendor_id": row["vendor_id"] or "",
                "product_id": row["product_id"] or "",
                "serial_number": row["serial_number"] or ""
            }
        })
    except sqlite3.OperationalError:
        # Table might not exist yet if background detector hasn't started.
        return jsonify({"success": True, "device": None})
    except Exception as e:
        return jsonify({"success": False, "message": str(e), "device": None}), 500


if __name__ == "__main__":
    # Environment-based configuration
    env = os.environ.get('FLASK_ENV', 'development')
    debug_mode = env == 'development'
    
    # Run on all network interfaces (0.0.0.0) to allow mobile access
    # Set host='127.0.0.1' if you only want localhost access
    app.run(debug=debug_mode, host='0.0.0.0', port=5000)


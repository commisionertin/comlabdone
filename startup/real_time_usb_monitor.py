#!/usr/bin/env python3
"""
Real-time USB Device Monitor with Direct Database Updates
This script continuously monitors USB devices and updates their status in real-time.
"""

import sys
import time
import threading
import sqlite3
from pathlib import Path
from collections import defaultdict, deque
from datetime import datetime

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

# Configuration
CHECK_INTERVAL_S = 2  # Check every 2 seconds
UNPLUGGED_DELAY_S = 5  # Mark as unplugged after 5 seconds
MISSING_DELAY_S = 30   # Mark as missing after 30 seconds
FAULTY_TOGGLE_COUNT = 5  # Mark as faulty after 5 toggles
FAULTY_TOGGLE_WINDOW_S = 60  # Within 60 seconds

class RealTimeUSBMonitor:
    def __init__(self):
        from app.config import Config
        
        self.running = False
        self.db_file = Config.DB_FILE
        self.check_interval = CHECK_INTERVAL_S
        
        # Device state tracking
        self.device_timers = {}  # unique_id -> {unplugged_since, missing_deadline}
        self.device_toggle_events = defaultdict(deque)  # unique_id -> [timestamps]
        self.last_seen_devices = set()  # Track last seen unique_ids
        
        print(f"Real-time USB Monitor initialized")
        print(f"Database: {self.db_file}")
        print(f"Check interval: {self.check_interval}s")
        
    def get_connected_devices(self):
        """Get currently connected USB devices"""
        try:
            from app.utils.device_detector import get_connected_devices, WIN32_AVAILABLE, IS_WINDOWS
            import platform
            
            if platform.system() != "Windows" or not IS_WINDOWS or not WIN32_AVAILABLE:
                print("Warning: USB detection not available on this system")
                return []
                
            devices = get_connected_devices() or []
            connected_unique_ids = set()
            
            for device in devices:
                unique_id = device.get("unique_id", "") or ""
                if unique_id:
                    connected_unique_ids.add(unique_id)
                    
            return connected_unique_ids
            
        except Exception as e:
            print(f"Error getting connected devices: {e}")
            return set()
    
    def get_registered_devices(self):
        """Get all registered devices from database"""
        try:
            with sqlite3.connect(self.db_file) as conn:
                conn.row_factory = sqlite3.Row
                cur = conn.cursor()
                cur.execute("""
                    SELECT id, unique_id, status, assigned_pc, name, brand
                    FROM peripherals 
                    WHERE unique_id IS NOT NULL AND unique_id != ''
                """)
                rows = cur.fetchall()
                
                devices = {}
                for row in rows:
                    devices[row['unique_id']] = {
                        'id': row['id'],
                        'status': row['status'],
                        'assigned_pc': row['assigned_pc'],
                        'name': row['name'],
                        'brand': row['brand']
                    }
                return devices
                
        except Exception as e:
            print(f"Error getting registered devices: {e}")
            return {}
    
    def update_device_status(self, unique_id, new_status, reason=""):
        """Direct database status update with immediate commit"""
        try:
            with sqlite3.connect(self.db_file) as conn:
                cur = conn.cursor()
                
                # Update status
                cur.execute("""
                    UPDATE peripherals 
                    SET status = ?, status_updated_at = CURRENT_TIMESTAMP, status_reason = ?
                    WHERE unique_id = ?
                """, (new_status, reason, unique_id))
                
                # Log the change (if alerts table exists)
                try:
                    cur.execute("""
                        INSERT INTO alerts (pc_tag, peripheral_type, alert_type, message, created_at)
                        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                    """, (
                        self.get_device_pc_tag(unique_id),
                        self.get_device_type(unique_id),
                        'status_change',
                        f"Status changed to {new_status}: {reason}"
                    ))
                except sqlite3.OperationalError:
                    # Alerts table might not exist, that's okay
                    pass
                
                conn.commit()
                print(f"[{datetime.now().strftime('%H:%M:%S')}] {unique_id[:20]}... -> {new_status} ({reason})")
                return True
                
        except Exception as e:
            print(f"Error updating status for {unique_id}: {e}")
            return False
    
    def get_device_pc_tag(self, unique_id):
        """Get PC tag for device"""
        try:
            with sqlite3.connect(self.db_file) as conn:
                cur = conn.cursor()
                cur.execute("SELECT assigned_pc FROM peripherals WHERE unique_id = ?", (unique_id,))
                result = cur.fetchone()
                return result[0] if result else "Unknown"
        except:
            return "Unknown"
    
    def get_device_type(self, unique_id):
        """Get device type"""
        try:
            with sqlite3.connect(self.db_file) as conn:
                cur = conn.cursor()
                cur.execute("SELECT name FROM peripherals WHERE unique_id = ?", (unique_id,))
                result = cur.fetchone()
                return result[0] if result else "Unknown"
        except:
            return "Unknown"
    
    def check_faulty_device(self, unique_id):
        """Check if device should be marked as faulty"""
        now = time.time()
        toggle_events = self.device_toggle_events[unique_id]
        
        # Remove old events outside the window
        while toggle_events and now - toggle_events[0] > FAULTY_TOGGLE_WINDOW_S:
            toggle_events.popleft()
        
        # Check if we have enough toggles
        if len(toggle_events) >= FAULTY_TOGGLE_COUNT:
            return True
        return False
    
    def monitor_devices(self):
        """Main monitoring loop"""
        print("Starting real-time USB monitoring...")
        
        while self.running:
            try:
                now = time.time()
                current_connected = self.get_connected_devices()
                registered_devices = self.get_registered_devices()
                
                # Process each registered device
                for unique_id, device_info in registered_devices.items():
                    is_connected = unique_id in current_connected
                    current_status = device_info['status'].lower()
                    
                    # Device is connected
                    if is_connected:
                        if unique_id not in self.last_seen_devices:
                            # Device just reconnected
                            self.device_toggle_events[unique_id].append(now)
                            
                            # Check for faulty condition
                            if self.check_faulty_device(unique_id):
                                self.update_device_status(unique_id, "Faulty", 
                                    f"Toggled {FAULTY_TOGGLE_COUNT} times in {FAULTY_TOGGLE_WINDOW_S}s")
                            else:
                                self.update_device_status(unique_id, "Connected", "Device reconnected")
                        
                        # Clear any unplugged/missing timers
                        if unique_id in self.device_timers:
                            del self.device_timers[unique_id]
                    
                    # Device is not connected
                    else:
                        if unique_id in self.last_seen_devices:
                            # Device just disconnected
                            self.device_toggle_events[unique_id].append(now)
                            
                            # Start unplugged timer
                            self.device_timers[unique_id] = {
                                'unplugged_at': now,
                                'marked_unplugged': False,
                                'marked_missing': False
                            }
                            
                            print(f"[{datetime.now().strftime('%H:%M:%S')}] {unique_id[:20]}... disconnected")
                    
                    # Check timers for unplugged/missing status
                    if unique_id in self.device_timers:
                        timer_info = self.device_timers[unique_id]
                        time_since_unplugged = now - timer_info['unplugged_at']
                        
                        # Mark as unplugged after 5 seconds
                        if not timer_info['marked_unplugged'] and time_since_unplugged >= UNPLUGGED_DELAY_S:
                            if current_status != 'unplugged':
                                self.update_device_status(unique_id, "Unplugged", 
                                    f"Device missing for {UNPLUGGED_DELAY_S}s")
                            timer_info['marked_unplugged'] = True
                        
                        # Mark as missing after 30 seconds
                        if not timer_info['marked_missing'] and time_since_unplugged >= MISSING_DELAY_S:
                            if current_status != 'missing':
                                self.update_device_status(unique_id, "Missing", 
                                    f"Device missing for {MISSING_DELAY_S}s")
                            timer_info['marked_missing'] = True
                
                # Check for replaced devices (new device on same port)
                for unique_id in current_connected:
                    if unique_id not in registered_devices and unique_id not in self.last_seen_devices:
                        # This is a new device that wasn't registered before
                        print(f"[{datetime.now().strftime('%H:%M:%S')}] New unregistered device: {unique_id[:20]}...")
                
                # Update last seen devices
                self.last_seen_devices = current_connected.copy()
                
                # Sleep before next check
                time.sleep(self.check_interval)
                
            except KeyboardInterrupt:
                print("\nMonitoring stopped by user")
                break
            except Exception as e:
                print(f"Error in monitoring loop: {e}")
                time.sleep(self.check_interval)
    
    def start(self):
        """Start the monitoring"""
        if self.running:
            print("Monitor already running")
            return
        
        self.running = True
        
        # Start monitoring in a separate thread
        monitor_thread = threading.Thread(target=self.monitor_devices, daemon=True)
        monitor_thread.start()
        
        print("Real-time USB Monitor started successfully!")
        print("Press Ctrl+C to stop monitoring")
        
        try:
            # Keep main thread alive
            while self.running:
                time.sleep(60)
        except KeyboardInterrupt:
            print("\nStopping monitor...")
            self.running = False

if __name__ == "__main__":
    monitor = RealTimeUSBMonitor()
    monitor.start()

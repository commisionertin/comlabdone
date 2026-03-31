"""Background device detector that updates peripheral states in real-time."""

import sys
import time
import threading
from collections import deque
from pathlib import Path

import sqlite3

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))


class BackgroundDeviceDetector:
    """Monitor USB devices and update peripheral status timers."""

    # Timers / rules (seconds)
    UNPLUGGED_DELAY_S = 5
    MISSING_DELAY_S = 30
    FAULTY_TOGGLE_COUNT = 5
    FAULTY_TOGGLE_WINDOW_S = 60

    # How often to refresh registered-peripheral mapping
    REGISTER_REFRESH_S = 15

    def __init__(self):
        from app.config import Config

        self.running = False
        self.check_interval_s = 1  # Poll fast enough for 5s/30s timers
        self.updated_by = "system"
        self.db_file = Config.DB_FILE

        # port_key -> port_state
        # port_key is device_detector.device_key (VID_PID_INSTANCE)
        self.port_states = {}

        # unique_id -> deque[timestamps], used for faulty detection
        self.device_toggle_events = {}

        self.registered_unique_ids = set()
        self.unique_id_to_peripheral_id = {}
        self._last_register_refresh_ts = 0.0

        self._ensure_schema()
        self._refresh_registered_peripherals()
        self._prime_from_current_connections()

    def _ensure_schema(self):
        """Create/patch tables/columns used by status updates and caches."""
        from app.config import Config

        with sqlite3.connect(Config.DB_FILE) as conn:
            cur = conn.cursor()

            # peripheral_status_history (used by StatusHistory model)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS peripheral_status_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    peripheral_id INTEGER NOT NULL,
                    old_status TEXT,
                    new_status TEXT NOT NULL,
                    reason TEXT,
                    updated_by TEXT,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (peripheral_id) REFERENCES peripherals(id)
                )
            """)

            # Ensure status tracking columns exist on peripherals
            cur.execute("PRAGMA table_info(peripherals)")
            columns = {row[1] for row in cur.fetchall()}

            if "status_updated_by" not in columns:
                try:
                    cur.execute("ALTER TABLE peripherals ADD COLUMN status_updated_by TEXT")
                except sqlite3.OperationalError:
                    pass
            if "status_updated_at" not in columns:
                try:
                    cur.execute("ALTER TABLE peripherals ADD COLUMN status_updated_at TEXT")
                except sqlite3.OperationalError:
                    pass
            if "status_reason" not in columns:
                try:
                    cur.execute("ALTER TABLE peripherals ADD COLUMN status_reason TEXT")
                except sqlite3.OperationalError:
                    pass

            # Create peripheral_alerts (used by AlertService.create_alert and admin UI)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS peripheral_alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    serial_number TEXT,
                    alert_type TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    device_name TEXT,
                    location TEXT,
                    event_type TEXT,
                    device_type TEXT,
                    user_id TEXT,
                    deleted INTEGER DEFAULT 0
                )
            """)

            # Create peripheral_logs (compat with previous implementation)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS peripheral_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    unique_id TEXT,
                    event_type TEXT,
                    device_type TEXT,
                    timestamp TEXT,
                    device_name TEXT
                )
            """)

            # Create usb_devices (used by admin USB anomaly pages)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS usb_devices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT,
                    device_type TEXT,
                    vendor TEXT,
                    product TEXT,
                    unique_id TEXT,
                    username TEXT,
                    timestamp TEXT,
                    pc_tag TEXT,
                    user_id TEXT,
                    device_name TEXT,
                    location TEXT
                )
            """)

            # Latest unregistered USB cache (for /get_latest_usb)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS latest_usb_detection (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    unique_id TEXT,
                    vendor_id TEXT,
                    product_id TEXT,
                    serial_number TEXT,
                    device_type TEXT,
                    device_name TEXT,
                    manufacturer TEXT,
                    device_key TEXT,
                    detected_at TEXT NOT NULL
                )
            """)

            conn.commit()

    def _refresh_registered_peripherals(self):
        """Refresh mapping of registered peripherals by unique_id."""
        from app.config import Config

        with sqlite3.connect(Config.DB_FILE) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("""
                SELECT id, unique_id
                FROM peripherals
                WHERE unique_id IS NOT NULL AND unique_id != ''
            """)
            rows = cur.fetchall()

        self.unique_id_to_peripheral_id = {str(r["unique_id"]): int(r["id"]) for r in rows if r["unique_id"]}
        self.registered_unique_ids = set(self.unique_id_to_peripheral_id.keys())
        self._last_register_refresh_ts = time.time()

    def _detect_devices_by_port(self):
        """Return dict of {port_key: device_dict} for currently connected devices."""
        import platform
        from app.utils.device_detector import get_connected_devices, WIN32_AVAILABLE, IS_WINDOWS

        if platform.system() != "Windows":
            return {}
        if not IS_WINDOWS or not WIN32_AVAILABLE:
            return {}

        devices = get_connected_devices() or []
        by_port = {}
        for dev in devices:
            port_key = dev.get("device_key") or ""
            unique_id = dev.get("unique_id") or ""
            if not port_key:
                continue
            by_port[port_key] = dev
            # Ensure unique_id exists (device_detector should provide it)
            if not unique_id:
                by_port[port_key]["unique_id"] = ""
        return by_port

    def _get_db_peripheral_id(self, unique_id: str):
        if not unique_id:
            return None
        return self.unique_id_to_peripheral_id.get(str(unique_id))

    def _get_current_peripheral_status_lower(self, peripheral_id: int):
        try:
            with sqlite3.connect(self.db_file) as conn:
                cur = conn.cursor()
                cur.execute("SELECT status FROM peripherals WHERE id = ?", (peripheral_id,))
                row = cur.fetchone()
                return (row[0] or "").lower() if row else ""
        except Exception:
            return ""

    def _update_status(self, unique_id: str, new_status_lower: str, reason: str):
        """Update peripheral status safely (creates alerts/history via StatusService)."""
        from app.services.status_service import StatusService

        peripheral_id = self._get_db_peripheral_id(unique_id)
        if not peripheral_id:
            return

        # Avoid illegal/no-op transitions like faulty->faulty by checking current DB status.
        current_status = self._get_current_peripheral_status_lower(peripheral_id)
        if current_status == new_status_lower:
            return

        try:
            StatusService.update_status(peripheral_id, new_status_lower, reason=reason, updated_by=self.updated_by)
        except Exception:
            # If schema/state transition is invalid, skip rather than crashing the detector loop.
            return

    def _cache_latest_unregistered(self, device: dict):
        """Store latest unregistered device info for /get_latest_usb auto-fill."""
        from app.utils.helpers import get_current_timestamp

        payload = {
            "unique_id": device.get("unique_id", "") or "",
            "vendor_id": device.get("vendor", "") or "",
            "product_id": device.get("product", "") or "",
            "serial_number": device.get("serial_number", "") or "",
            "device_type": device.get("type", "") or "",
            "device_name": device.get("name", "") or "",
            "manufacturer": device.get("manufacturer", "") or "",
            "device_key": device.get("device_key", "") or "",
            "detected_at": get_current_timestamp(),
        }

        with sqlite3.connect(self.db_file) as conn:
            cur = conn.cursor()
            # Keep only latest record to satisfy "last detected" semantics.
            cur.execute("DELETE FROM latest_usb_detection")
            cur.execute("""
                INSERT INTO latest_usb_detection
                (unique_id, vendor_id, product_id, serial_number, device_type, device_name, manufacturer, device_key, detected_at)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, (
                payload["unique_id"],
                payload["vendor_id"],
                payload["product_id"],
                payload["serial_number"],
                payload["device_type"],
                payload["device_name"],
                payload["manufacturer"],
                payload["device_key"],
                payload["detected_at"],
            ))
            conn.commit()

    def _record_toggle_event_and_maybe_faulty(self, unique_id: str):
        """Record connect/disconnect events and mark faulty if threshold is reached."""
        if not unique_id or unique_id not in self.registered_unique_ids:
            return

        now = time.time()
        dq = self.device_toggle_events.get(unique_id)
        if dq is None:
            dq = deque()
            self.device_toggle_events[unique_id] = dq

        dq.append(now)
        # Trim older than faulty window
        window_start = now - self.FAULTY_TOGGLE_WINDOW_S
        while dq and dq[0] < window_start:
            dq.popleft()

        if len(dq) >= self.FAULTY_TOGGLE_COUNT:
            # Mark faulty if not already faulty.
            self._update_status(unique_id, "faulty", reason="faulty: 5 plug/unplug toggles within 1 minute")
            # Prevent repeated noisy updates: clear history for this device once marked.
            self.device_toggle_events[unique_id] = deque()

    def _prime_from_current_connections(self):
        """Initial snapshot: set connected statuses immediately for registered devices."""
        from app.utils.helpers import get_current_timestamp

        current_by_port = self._detect_devices_by_port()
        now = time.time()

        for port_key, device in current_by_port.items():
            unique_id = device.get("unique_id", "") or ""
            is_registered = unique_id in self.registered_unique_ids

            self.port_states[port_key] = {
                "current_connected_unique_id": unique_id,
                "active_registered_unique_id": unique_id if is_registered else None,
                "pending_unplug_deadline": None,  # set on physical disconnect
                "pending_unplug_unique_id": None,
                "unplugged_since": None,
                "missing_deadline": None,
            }

            if is_registered:
                self._update_status(unique_id, "connected", reason="connected: detected at startup")
            else:
                self._cache_latest_unregistered(device)

        # Also ensure we don't keep stale port states that aren't present anymore.
        # (We only prime using the first snapshot.)

    def _handle_physical_disconnect(self, port_key: str, port_state: dict, now_ts: float):
        unique_id = port_state.get("current_connected_unique_id") or ""
        active_registered_unique_id = port_state.get("active_registered_unique_id")

        # Port is now physically disconnected
        port_state["current_connected_unique_id"] = None

        if active_registered_unique_id:
            # Schedule unplugged update after 5 seconds, only if still disconnected then.
            port_state["pending_unplug_unique_id"] = active_registered_unique_id
            port_state["pending_unplug_deadline"] = now_ts + self.UNPLUGGED_DELAY_S
            port_state["unplugged_since"] = None
            port_state["missing_deadline"] = None

            # Faulty detection counts plug/unplug toggles.
            self._record_toggle_event_and_maybe_faulty(active_registered_unique_id)
        else:
            # Unregistered device disconnected; nothing to update in DB.
            pass

    def _handle_physical_connect(self, port_key: str, port_state: dict, device: dict, now_ts: float):
        new_unique_id = device.get("unique_id", "") or ""
        old_active_registered_unique_id = port_state.get("active_registered_unique_id")

        # Replacement check: a new unique_id on a port previously assigned to another registered device.
        if old_active_registered_unique_id and old_active_registered_unique_id != new_unique_id:
            self._update_status(
                old_active_registered_unique_id,
                "replaced",
                reason="replaced: different unique_id detected on same USB port",
            )
            # Cancel pending unplug/missing timers for the old device since it's now replaced.
            port_state["pending_unplug_deadline"] = None
            port_state["pending_unplug_unique_id"] = None
            port_state["unplugged_since"] = None
            port_state["missing_deadline"] = None

        # Update physical presence
        port_state["current_connected_unique_id"] = new_unique_id

        new_is_registered = new_unique_id in self.registered_unique_ids
        if new_is_registered:
            port_state["active_registered_unique_id"] = new_unique_id
            # If connected, set connected immediately.
            self._update_status(new_unique_id, "connected", reason="connected: device plugged in")
            # Faulty detection counts plug/unplug toggles; we record only on unplug events
            # (handled in _handle_physical_disconnect) to match the 5 toggles in 1 minute rule.

            # Connected cancels any pending unplug/missing states.
            port_state["pending_unplug_deadline"] = None
            port_state["pending_unplug_unique_id"] = None
            port_state["unplugged_since"] = None
            port_state["missing_deadline"] = None
        else:
            # Unregistered: update auto-fill cache and clear registered tracking for this port.
            port_state["active_registered_unique_id"] = None
            self._cache_latest_unregistered(device)
            port_state["pending_unplug_deadline"] = None
            port_state["pending_unplug_unique_id"] = None
            port_state["unplugged_since"] = None
            port_state["missing_deadline"] = None

    def _check_timers_and_update_db(self, now_ts: float):
        """Apply unplugged/missing timers if the port is still disconnected."""
        for port_key, ps in list(self.port_states.items()):
            # Unplugged timer (5s)
            pending_deadline = ps.get("pending_unplug_deadline")
            pending_unique_id = ps.get("pending_unplug_unique_id")
            if pending_deadline is not None and pending_unique_id:
                if ps.get("current_connected_unique_id") is None and now_ts >= pending_deadline:
                    # Only update if peripheral is still in 'connected' (or at least not faulty/replaced/missing).
                    current_peripheral_id = self._get_db_peripheral_id(pending_unique_id)
                    if current_peripheral_id:
                        current_status = self._get_current_peripheral_status_lower(current_peripheral_id)
                    else:
                        current_status = ""

                    if current_status in ("connected", ""):
                        self._update_status(pending_unique_id, "unplugged", reason="unplugged: removed for 5 seconds")
                    # Move to unplugged timeline regardless (so missing can occur)
                    ps["pending_unplug_deadline"] = None
                    ps["pending_unplug_unique_id"] = None
                    ps["unplugged_since"] = now_ts
                    ps["missing_deadline"] = now_ts + self.MISSING_DELAY_S

            # Missing timer (30s after unplugged)
            missing_deadline = ps.get("missing_deadline")
            active_unique_id = ps.get("active_registered_unique_id")
            if missing_deadline is not None and active_unique_id:
                if ps.get("current_connected_unique_id") is None and now_ts >= missing_deadline:
                    pid = self._get_db_peripheral_id(active_unique_id)
                    if pid:
                        current_status = self._get_current_peripheral_status_lower(pid)
                    else:
                        current_status = ""

                    # Requirement: Missing if stays 'Unplugged' for 30 seconds.
                    if current_status == "unplugged":
                        self._update_status(active_unique_id, "missing", reason="missing: unplugged for 30 seconds")

                    ps["missing_deadline"] = None

    def monitor_devices(self):
        """Main monitoring loop."""
        while self.running:
            try:
                now_ts = time.time()

                if (now_ts - self._last_register_refresh_ts) >= self.REGISTER_REFRESH_S:
                    self._refresh_registered_peripherals()

                current_by_port = self._detect_devices_by_port()
                current_port_keys = set(current_by_port.keys())

                # Handle disconnects
                for port_key, ps in list(self.port_states.items()):
                    if port_key in current_port_keys:
                        continue
                    # If we were tracking a connected device, schedule unplugged timer.
                    if ps.get("current_connected_unique_id") is not None or ps.get("active_registered_unique_id") is not None:
                        self._handle_physical_disconnect(port_key, ps, now_ts)

                # Handle connects / replacements
                for port_key, device in current_by_port.items():
                    if port_key not in self.port_states:
                        # New port state
                        unique_id = device.get("unique_id", "") or ""
                        is_registered = unique_id in self.registered_unique_ids
                        self.port_states[port_key] = {
                            "current_connected_unique_id": unique_id,
                            "active_registered_unique_id": unique_id if is_registered else None,
                            "pending_unplug_deadline": None,
                            "pending_unplug_unique_id": None,
                            "unplugged_since": None,
                            "missing_deadline": None,
                        }

                        # If registered, mark connected immediately.
                        if is_registered:
                            self._update_status(unique_id, "connected", reason="connected: detected on new port")
                        else:
                            self._cache_latest_unregistered(device)
                        continue

                    ps = self.port_states[port_key]
                    old_unique = ps.get("current_connected_unique_id")
                    new_unique = device.get("unique_id", "") or ""

                    if old_unique != new_unique:
                        # Connect or replacement
                        self._handle_physical_connect(port_key, ps, device, now_ts)
                    else:
                        # Still connected with same unique_id; no state change.
                        ps["current_connected_unique_id"] = new_unique

                # Apply delayed timers
                self._check_timers_and_update_db(now_ts)

                time.sleep(self.check_interval_s)
            except Exception as e:
                # Never crash the detector loop.
                print(f"Error in monitor_devices: {e}")
                time.sleep(self.check_interval_s)

    def start(self):
        """Start background device detection."""
        if self.running:
            return
        self.running = True

        monitor_thread = threading.Thread(target=self.monitor_devices, daemon=True)
        monitor_thread.start()
        print("Background device detector started.")

        # Keep main thread alive
        try:
            while True:
                time.sleep(60)
        except KeyboardInterrupt:
            print("\nStopping background device detector...")
            self.running = False


if __name__ == "__main__":
    detector = BackgroundDeviceDetector()
    detector.start()



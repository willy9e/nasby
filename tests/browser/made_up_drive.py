"""A made-up drive's report, put where the health container leaves them, so that the trial NAS has a drive to be asked about."""
import json
import os

KEY = "MADEUP-1"
REPORT = {"device": {"name": "/dev/sda", "type": "sat", "protocol": "ATA"}, "model_name": "Made-up Disk 1000", "serial_number": KEY,
          "rotation_rate": 5400, "user_capacity": {"bytes": 1000204886016}, "smart_status": {"passed": True}, "temperature": {"current": 35},
          "power_on_time": {"hours": 8736}, "power_cycle_count": 1210,
          "ata_smart_attributes": {"table": [{"id": 5, "name": "Reallocated_Sector_Ct", "value": 100, "worst": 100, "thresh": 50, "raw": {"value": 64, "string": "64"}}]}}


def put(nas):
    smart = os.path.join(nas.work, "state", "smart")
    os.makedirs(smart, exist_ok=True)
    with open(os.path.join(smart, "9.json"), "w", encoding="utf-8") as f:
        json.dump(REPORT, f)

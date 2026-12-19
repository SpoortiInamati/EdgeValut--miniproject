"""Optional Supabase sync client for employee records and login audit logs."""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List

import httpx

from backend.config import settings

logger = logging.getLogger("edgevault.supabase")

LEDGER_PATH = settings.BASE_DIR / "backend" / "supabase_sync_ledger.json"


class SupabaseService:
    def __init__(self):
        self.project_id = settings.SUPABASE_PROJECT_ID
        self.base_url = settings.SUPABASE_URL
        self.api_key = settings.SUPABASE_SERVICE_ROLE_KEY or settings.SUPABASE_ANON_KEY
        self.ledger_file = LEDGER_PATH

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    def _read_ledger(self) -> Dict[str, Any]:
        if not self.ledger_file.exists():
            return {
                "project_id": self.project_id,
                "supabase_url": self.base_url,
                "employees": [],
                "login_logs": [],
            }
        try:
            with open(self.ledger_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to read sync ledger: %s", exc)
            return {
                "project_id": self.project_id,
                "supabase_url": self.base_url,
                "employees": [],
                "login_logs": [],
            }

    def _write_ledger(self, data: Dict[str, Any]) -> None:
        try:
            with open(self.ledger_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError as exc:
            logger.error("Failed to write sync ledger: %s", exc)

    def set_key(self, key: str) -> None:
        self.api_key = key.strip()
        settings.SUPABASE_ANON_KEY = self.api_key

    def store_employee(self, employee_data: Dict[str, Any]) -> Dict[str, Any]:
        """Record employee metadata in the local ledger and optionally push to Supabase."""
        record = {
            "full_name": employee_data.get("full_name"),
            "employee_id": employee_data.get("employee_id"),
            "email": employee_data.get("email"),
            "role": employee_data.get("role"),
            "department": employee_data.get("department", "Operations"),
            "status": employee_data.get("status", "Active"),
            "created_at": employee_data.get("created_at") or datetime.now(timezone.utc).isoformat(),
        }

        ledger = self._read_ledger()
        ledger["employees"] = [e for e in ledger.get("employees", []) if e.get("email") != record["email"]]
        ledger["employees"].append(record)
        ledger["last_sync"] = datetime.now(timezone.utc).isoformat()
        self._write_ledger(ledger)

        cloud_status = "LOCAL_LEDGER_ONLY"
        if self.is_configured:
            headers = {
                "apikey": self.api_key,
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Prefer": "resolution=merge-duplicates",
            }
            try:
                with httpx.Client(timeout=2.0) as client:
                    resp = client.post(f"{self.base_url}/rest/v1/employees", headers=headers, json=record)
                    if resp.status_code in (200, 201, 204):
                        cloud_status = "SUPABASE_CLOUD_COMMITTED"
                    else:
                        cloud_status = f"SUPABASE_RESPONSE_{resp.status_code}"
            except httpx.HTTPError as exc:
                logger.warning("Supabase employee sync failed: %s", exc)
                cloud_status = f"SYNC_DEFERRED: {exc}"

        return {
            "status": "SUCCESS",
            "cloud_status": cloud_status,
            "project_id": self.project_id,
            "supabase_url": self.base_url,
            "employee": record,
        }

    def store_login(self, login_data: Dict[str, Any]) -> Dict[str, Any]:
        """Record a login event in the local ledger and optionally push to Supabase."""
        record = {
            "email": login_data.get("email"),
            "employee_id": login_data.get("employee_id"),
            "role": login_data.get("role"),
            "login_time": login_data.get("login_time") or datetime.now(timezone.utc).isoformat(),
            "status": login_data.get("status", "SUCCESS"),
        }

        ledger = self._read_ledger()
        logs = ledger.get("login_logs", [])
        logs.insert(0, record)
        ledger["login_logs"] = logs[:100]
        self._write_ledger(ledger)

        cloud_status = "LOCAL_LEDGER_ONLY"
        if self.is_configured:
            endpoint = f"{self.base_url}/rest/v1/login_logs"
            headers = {
                "apikey": self.api_key,
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
            try:
                with httpx.Client(timeout=2.0) as client:
                    resp = client.post(endpoint, headers=headers, json=record)
                    if resp.status_code in (200, 201, 204):
                        cloud_status = "SUPABASE_CLOUD_COMMITTED"
                    else:
                        cloud_status = f"SUPABASE_RESPONSE_{resp.status_code}"
            except httpx.HTTPError as exc:
                logger.warning("Supabase login sync failed: %s", exc)
                cloud_status = f"SYNC_DEFERRED: {exc}"

        return {
            "status": "SUCCESS",
            "cloud_status": cloud_status,
            "project_id": self.project_id,
            "login_log": record,
        }

    def get_status(self) -> Dict[str, Any]:
        ledger = self._read_ledger()
        return {
            "configured": self.is_configured,
            "project_id": self.project_id,
            "supabase_url": self.base_url,
            "has_key": bool(self.api_key),
            "stored_employees_count": len(ledger.get("employees", [])),
            "stored_logins_count": len(ledger.get("login_logs", [])),
            "employees": ledger.get("employees", []),
            "recent_logins": ledger.get("login_logs", [])[:10],
            "last_sync": ledger.get("last_sync"),
        }

    def sync_all_to_cloud(self, users_list: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Push all supplied users and buffered login logs to Supabase."""
        results: Dict[str, Any] = {"employees_synced": 0, "logins_synced": 0, "errors": []}
        if not self.is_configured:
            results["errors"].append("Supabase is not configured.")
            return results

        for user in users_list:
            res = self.store_employee(user)
            if "COMMITTED" in res.get("cloud_status", ""):
                results["employees_synced"] += 1
            else:
                results["errors"].append(f"{user.get('email')}: {res.get('cloud_status')}")

        ledger = self._read_ledger()
        for log in ledger.get("login_logs", []):
            res_log = self.store_login(log)
            if "COMMITTED" in res_log.get("cloud_status", ""):
                results["logins_synced"] += 1

        return results


supabase_service = SupabaseService()

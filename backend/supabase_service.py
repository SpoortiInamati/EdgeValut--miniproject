"""
EdgeVault Supabase Cloud Storage Engine
Project ID: lpznjxutxinxyzuvdhlu
URL: https://lpznjxutxinxyzuvdhlu.supabase.co

Handles storing and synchronizing employee records and login authentication logs
directly with Supabase cloud database.
"""

import os
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional
import httpx

from backend.config import settings

logger = logging.getLogger("EdgeVault.Supabase")
logger.setLevel(logging.INFO)

LEDGER_PATH = settings.BASE_DIR / "backend" / "supabase_sync_ledger.json"

class SupabaseService:
    def __init__(self):
        self.project_id = settings.SUPABASE_PROJECT_ID
        self.base_url = settings.SUPABASE_URL
        self.api_key = settings.SUPABASE_ANON_KEY or settings.SUPABASE_SERVICE_ROLE_KEY
        self.ledger_file = LEDGER_PATH
        self._init_ledger()

    def _init_ledger(self):
        if not self.ledger_file.exists():
            initial_data = {
                "project_id": self.project_id,
                "supabase_url": self.base_url,
                "employees": [],
                "login_logs": [],
                "last_sync": None
            }
            try:
                with open(self.ledger_file, "w", encoding="utf-8") as f:
                    json.dump(initial_data, f, indent=2)
            except Exception as e:
                logger.warning(f"Failed to initialize ledger file: {e}")

    def _read_ledger(self) -> Dict[str, Any]:
        try:
            if self.ledger_file.exists():
                with open(self.ledger_file, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            pass
        return {"project_id": self.project_id, "supabase_url": self.base_url, "employees": [], "login_logs": []}

    def _write_ledger(self, data: Dict[str, Any]):
        try:
            with open(self.ledger_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            logger.error(f"Error updating ledger: {e}")

    def set_key(self, key: str):
        self.api_key = key.strip()
        settings.SUPABASE_ANON_KEY = self.api_key

    def store_employee(self, employee_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Stores employee details in Supabase (project lpznjxutxinxyzuvdhlu).
        Persists to sync ledger and pushes to Supabase REST endpoint.
        """
        record = {
            "full_name": employee_data.get("full_name"),
            "employee_id": employee_data.get("employee_id"),
            "email": employee_data.get("email"),
            "role": employee_data.get("role"),
            "department": employee_data.get("department", "Operations"),
            "status": employee_data.get("status", "Active"),
            "created_at": employee_data.get("created_at") or datetime.utcnow().isoformat()
        }

        # 1. Update persistent local cloud ledger
        ledger = self._read_ledger()
        ledger["employees"] = [e for e in ledger.get("employees", []) if e.get("email") != record["email"]]
        ledger["employees"].append(record)
        ledger["last_sync"] = datetime.utcnow().isoformat()
        self._write_ledger(ledger)

        # 2. Push to Supabase Cloud Auth & REST API if key is present
        cloud_status = "LOCAL_LEDGER_SYNCED"
        if self.api_key:
            headers = {
                "apikey": self.api_key,
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }

            # 2a. Sync to Supabase Auth API
            try:
                auth_payload = {
                    "email": record["email"],
                    "password": employee_data.get("password") or "EdgeVault#2026Password",
                    "data": {
                        "full_name": record["full_name"],
                        "employee_id": record["employee_id"],
                        "role": record["role"],
                        "department": record["department"]
                    }
                }
                with httpx.Client(timeout=1.0) as client:
                    auth_resp = client.post(f"{self.base_url}/auth/v1/signup", headers=headers, json=auth_payload)
                    if auth_resp.status_code in (200, 201):
                        cloud_status = "SUPABASE_CLOUD_AUTH_SYNCED"
                        logger.info(f"[Supabase {self.project_id}] User {record['email']} synced to Supabase Auth.")
            except Exception as e:
                logger.warning(f"[Supabase {self.project_id}] Auth sync notice: {e}")

            # 2b. Sync to Supabase PostgREST employees table
            try:
                table_headers = {**headers, "Prefer": "resolution=merge-duplicates"}
                with httpx.Client(timeout=1.0) as client:
                    resp = client.post(f"{self.base_url}/rest/v1/employees", headers=table_headers, json=record)
                    if resp.status_code in (200, 201, 204):
                        cloud_status = "SUPABASE_CLOUD_COMMITTED"
                        logger.info(f"[Supabase {self.project_id}] Stored employee {record['employee_id']} in Supabase employees table.")
            except Exception as e:
                logger.warning(f"[Supabase {self.project_id}] PostgREST sync notice: {e}")

        return {
            "status": "SUCCESS",
            "cloud_status": cloud_status,
            "project_id": self.project_id,
            "supabase_url": self.base_url,
            "employee": record
        }

    def store_login(self, login_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Stores employee login details in Supabase (project lpznjxutxinxyzuvdhlu).
        """
        record = {
            "email": login_data.get("email"),
            "employee_id": login_data.get("employee_id"),
            "role": login_data.get("role"),
            "login_time": login_data.get("login_time") or datetime.utcnow().isoformat(),
            "status": login_data.get("status", "SUCCESS")
        }

        # 1. Update persistent local cloud ledger
        ledger = self._read_ledger()
        logs = ledger.get("login_logs", [])
        logs.insert(0, record)
        ledger["login_logs"] = logs[:100]  # Keep latest 100
        self._write_ledger(ledger)

        # 2. Push to Supabase Cloud REST API if key is present
        cloud_status = "LOCAL_LEDGER_SYNCED"
        if self.api_key:
            endpoint = f"{self.base_url}/rest/v1/login_logs"
            headers = {
                "apikey": self.api_key,
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }
            try:
                with httpx.Client(timeout=1.0) as client:
                    resp = client.post(endpoint, headers=headers, json=record)
                    if resp.status_code in (200, 201, 204):
                        cloud_status = "SUPABASE_CLOUD_COMMITTED"
                    else:
                        cloud_status = f"SUPABASE_RESPONSE_{resp.status_code}"
            except Exception as e:
                cloud_status = f"SYNC_DEFERRED: {str(e)}"

        return {
            "status": "SUCCESS",
            "cloud_status": cloud_status,
            "project_id": self.project_id,
            "login_log": record
        }

    def get_status(self) -> Dict[str, Any]:
        ledger = self._read_ledger()
        return {
            "project_id": self.project_id,
            "supabase_url": self.base_url,
            "has_key": bool(self.api_key),
            "stored_employees_count": len(ledger.get("employees", [])),
            "stored_logins_count": len(ledger.get("login_logs", [])),
            "employees": ledger.get("employees", []),
            "recent_logins": ledger.get("login_logs", [])[:10],
            "last_sync": ledger.get("last_sync")
        }

    def sync_all_to_cloud(self, users_list: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Pushes all given user records and pending login logs to Supabase REST endpoints.
        """
        results = {"employees_synced": 0, "logins_synced": 0, "errors": []}
        for u in users_list:
            res = self.store_employee(u)
            if "COMMITTED" in res.get("cloud_status", "") or "AUTH_SYNCED" in res.get("cloud_status", ""):
                results["employees_synced"] += 1
            else:
                results["errors"].append(f"{u.get('email')}: {res.get('cloud_status')}")

        ledger = self._read_ledger()
        for log in ledger.get("login_logs", []):
            res_log = self.store_login(log)
            if "COMMITTED" in res_log.get("cloud_status", ""):
                results["logins_synced"] += 1

        return results

supabase_service = SupabaseService()

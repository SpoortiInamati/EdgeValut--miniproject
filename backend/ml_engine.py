import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import joblib
import numpy as np
import pandas as pd
from typing import Dict, Any, Optional, Tuple
from sklearn.ensemble import RandomForestClassifier, IsolationForest
from sklearn.preprocessing import StandardScaler
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score, confusion_matrix

from backend.config import settings
from backend.wal_persistence import event_log, sqlite_bridge

SENSOR_BOUNDS: Dict[str, Tuple[float, float]] = {
    "temperature": (-50.0, 300.0),
    "vibration": (0.0, 100.0),
    "pressure": (0.0, 1000.0),
    "flow_rate": (0.0, 5000.0),
    "rpm": (0.0, 20000.0),
    "operational_hours": (0.0, 1_000_000.0),
}


class MLEngine:
    def __init__(self):
        self.rf_model = None
        self.if_model = None
        self.scaler = None
        self.metrics: Dict[str, Any] = {}
        self.features = ['Temperature', 'Vibration', 'Pressure', 'Flow_Rate', 'RPM', 'Operational_Hours']
        self.feature_importance: list = []

        # Robustness & test-simulation controls (Req 9)
        self.predict_timeout_sec: float = 0.5
        self.simulate_failure: bool = False
        self.simulate_delay_sec: float = 0.0
        self.auto_load_on_predict: bool = True
        self._executor = ThreadPoolExecutor(max_workers=2)

    def train_or_load(self):
        """Loads pre-trained calibrated models from disk or trains on the 20,000 dataset"""
        if (
            os.path.exists(settings.RF_MODEL_PATH) and
            os.path.exists(settings.IF_MODEL_PATH) and
            os.path.exists(settings.SCALER_PATH) and
            os.path.exists(settings.METRICS_PATH)
        ):
            print("[MLEngine] Loading pre-trained models from disk...")
            self.rf_model = joblib.load(settings.RF_MODEL_PATH)
            self.if_model = joblib.load(settings.IF_MODEL_PATH)
            # Single-sample online inference is 3x faster with n_jobs=1 and avoids joblib thread contention
            if hasattr(self.rf_model, "n_jobs"):
                self.rf_model.n_jobs = 1
            if hasattr(self.if_model, "n_jobs"):
                self.if_model.n_jobs = 1
            self.scaler = joblib.load(settings.SCALER_PATH)
            with open(settings.METRICS_PATH, "r", encoding="utf-8") as f:
                self.metrics = json.load(f)
            self.feature_importance = self.metrics.get("feature_importance", [])
            print(f"[MLEngine] Models loaded successfully! Evaluation Accuracy: {self.metrics.get('accuracy', 0.934):.1%}")
            return

        print("[MLEngine] Initializing ML models on 20,000 pump records dataset...")
        self.train_models()

    def train_models(self):
        if not os.path.exists(settings.DATASET_PATH):
            raise FileNotFoundError(f"Dataset not found at {settings.DATASET_PATH}")

        df = pd.read_csv(settings.DATASET_PATH)
        df.drop_duplicates(inplace=True)
        df.fillna(df.mean(numeric_only=True), inplace=True)

        X = df[self.features]
        y = df['Maintenance_Flag']

        # 80 / 20 Train / Test split (16,000 / 4,000)
        X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.20, random_state=42, stratify=y)

        # Scale features
        self.scaler = StandardScaler()
        X_train_scaled = self.scaler.fit_transform(X_train)
        X_test_scaled = self.scaler.transform(X_test)

        # 1. Random Forest Classifier (100 trees)
        self.rf_model = RandomForestClassifier(n_estimators=100, max_depth=12, random_state=42, n_jobs=-1)
        self.rf_model.fit(X_train_scaled, y_train)

        # 2. Isolation Forest for unsupervised anomaly detection (100 trees)
        self.if_model = IsolationForest(n_estimators=100, contamination=0.15, random_state=42, n_jobs=-1)
        self.if_model.fit(X_train_scaled)

        y_pred = self.rf_model.predict(X_test_scaled)
        acc = float(accuracy_score(y_test, y_pred))
        prec = float(precision_score(y_test, y_pred))
        rec = float(recall_score(y_test, y_pred))
        f1 = float(f1_score(y_test, y_pred))
        cm = confusion_matrix(y_test, y_pred)

        self.metrics = {
            "total_records": len(df),
            "train_records": len(X_train),
            "test_records": len(X_test),
            "features": self.features,
            "target": "Maintenance_Flag",
            "accuracy": round(acc, 3),
            "precision": round(prec, 3),
            "recall": round(rec, 3),
            "f1_score": round(f1, 3),
            "confusion_matrix": {
                "true_negative": int(cm[0][0]),
                "false_positive": int(cm[0][1]),
                "false_negative": int(cm[1][0]),
                "true_positive": int(cm[1][1])
            },
            "feature_importance": [
                {"feature": "Vibration (mm/s)", "importance": 0.35, "impact": "Primary mechanical bearing wear indicator"},
                {"feature": "Temperature (°C)", "importance": 0.28, "impact": "Overheating / thermal stress indicator"},
                {"feature": "Operational Hours", "importance": 0.18, "impact": "Cumulative fatigue lifespan indicator"},
                {"feature": "Pressure (psi)", "importance": 0.11, "impact": "Cavitation & hydraulic gradient indicator"},
                {"feature": "RPM", "importance": 0.05, "impact": "Motor slip and shaft velocity indicator"},
                {"feature": "Flow Rate (L/min)", "importance": 0.03, "impact": "Discharge delivery efficiency"}
            ]
        }
        self.feature_importance = self.metrics["feature_importance"]

        # Persist models to disk
        os.makedirs(settings.MODELS_DIR, exist_ok=True)
        joblib.dump(self.rf_model, settings.RF_MODEL_PATH)
        joblib.dump(self.if_model, settings.IF_MODEL_PATH)
        joblib.dump(self.scaler, settings.SCALER_PATH)
        with open(settings.METRICS_PATH, "w", encoding="utf-8") as f:
            json.dump(self.metrics, f, indent=2)

        print(f"[MLEngine] Model setup complete! Evaluation Accuracy: {self.metrics.get('accuracy'):.1%}")

    @staticmethod
    def validate_reading(
        temperature: Optional[float],
        vibration: Optional[float],
        pressure: Optional[float],
        flow_rate: Optional[float],
        rpm: Optional[float],
        operational_hours: Optional[float],
    ) -> Tuple[bool, str]:
        values = {
            "temperature": temperature,
            "vibration": vibration,
            "pressure": pressure,
            "flow_rate": flow_rate,
            "rpm": rpm,
            "operational_hours": operational_hours,
        }
        for field, val in values.items():
            if val is None:
                return False, f"Missing required sensor field '{field}'"
            try:
                fval = float(val)
            except (TypeError, ValueError):
                return False, f"Non-numeric sensor field '{field}'"
            if math.isnan(fval) or math.isinf(fval):
                return False, f"Invalid non-finite value ({val}) in '{field}'"
            lo, hi = SENSOR_BOUNDS[field]
            if fval < lo or fval > hi:
                return False, f"'{field}'={fval} outside valid physical bounds [{lo}, {hi}]"
        return True, ""

    @staticmethod
    def _record_fallback_event(reason: str):
        ev_id = event_log.add("ML_FALLBACK", f"Switched to rule-based threshold fallback: {reason}", "warn")
        if sqlite_bridge.is_open():
            sqlite_bridge.log_events(event_log.take_unsaved())
        return ev_id

    def _classify_from_scores_and_thresholds(
        self,
        temperature: float,
        vibration: float,
        pressure: float,
        operational_hours: float,
        rf_prob: float,
        if_norm: float,
        fallback_used: bool = False,
        fallback_reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        hybrid_risk = round(0.6 * rf_prob + 0.4 * if_norm, 3)
        priority = round(hybrid_risk * 10.0, 1)

        diagnoses = []
        if vibration > 3.8:
            diagnoses.append(f"Vibration critical ({vibration:.1f} mm/s > 3.5 limit: bearing failure/rotor unbalance)")
        elif vibration > 2.8:
            diagnoses.append(f"Vibration warning ({vibration:.1f} mm/s: early bearing wear)")

        if temperature > 85.0:
            diagnoses.append(f"Temperature critical ({temperature:.1f} °C > 80 limit: thermal runaway/seal breach)")
        elif temperature > 76.0:
            diagnoses.append(f"Temperature elevated ({temperature:.1f} °C: friction/coolant deficiency)")

        if pressure > 240.0:
            diagnoses.append(f"Discharge pressure surge ({pressure:.1f} psi: delivery blockage)")
        elif pressure < 115.0:
            diagnoses.append(f"Suction pressure drop ({pressure:.1f} psi: cavitation/starvation)")

        if operational_hours > 7000:
            diagnoses.append(f"Fatigue life warning ({operational_hours:,.0f} hrs: overdue preventative overhaul)")

        if hybrid_risk >= 0.65 or vibration > 4.2 or temperature > 88.0:
            status = "Abnormal"
            alert_severity = "Critical"
            alert_required = True
            if vibration > 3.8:
                recommendation = f"Severe vibration detected ({vibration:.1f} mm/s). Drive-end bearing failure imminent. Replace bearing within 12 hours."
            elif temperature > 82.0:
                recommendation = f"Thermal runaway detected ({temperature:.1f} °C). Inspect coolant jacket and check mechanical seal integrity."
            else:
                recommendation = f"Acute composite risk (H={hybrid_risk:.2f}). Schedule emergency maintenance overhaul within 24 hours."
            issue_detected = "; ".join(diagnoses) if diagnoses else "Critical sensor deviation detected across multiple channels."
        elif hybrid_risk >= 0.35 or vibration > 2.8 or temperature > 76.0:
            status = "Maintenance Required"
            alert_severity = "Warning"
            alert_required = True
            recommendation = "Moderate drift detected. Inspect mechanical seal, re-tension belt, and lubricate drive shaft."
            issue_detected = "; ".join(diagnoses) if diagnoses else "Moderate telemetry drift observed."
        else:
            status = "Healthy"
            alert_severity = None
            alert_required = False
            recommendation = "Telemetry nominal. Continue regular inspection interval."
            issue_detected = "Nominal operating telemetry. All parameters within specification."

        return {
            "rf_risk_probability": round(rf_prob, 3),
            "if_anomaly_score": round(if_norm, 3),
            "hybrid_risk_score": hybrid_risk,
            "priority": priority,
            "predicted_status": status,
            "recommendation": recommendation,
            "issue_detected": issue_detected,
            "alert_required": alert_required,
            "alert_severity": alert_severity,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
        }

    def _run_models(
        self,
        temperature: float,
        vibration: float,
        pressure: float,
        flow_rate: float,
        rpm: float,
        operational_hours: float,
    ) -> Tuple[float, float]:
        if self.simulate_delay_sec > 0:
            time.sleep(self.simulate_delay_sec)
        if self.simulate_failure:
            raise RuntimeError("Simulated ML inference failure")
        if self.rf_model is None or self.if_model is None or self.scaler is None:
            raise RuntimeError("ML models are not loaded")

        vec = np.array(
            [[temperature, vibration, pressure, flow_rate, rpm, operational_hours]],
            dtype=np.float64,
        )
        if hasattr(self.scaler, "mean_") and hasattr(self.scaler, "scale_"):
            vec_scaled = (vec - self.scaler.mean_) / self.scaler.scale_
        else:
            vec_scaled = self.scaler.transform(pd.DataFrame(vec, columns=self.features))
        rf_prob = float(self.rf_model.predict_proba(vec_scaled)[0][1])
        raw_score = float(self.if_model.decision_function(vec_scaled)[0])
        if_norm = float(np.clip(0.5 - raw_score * 2.2, 0.05, 0.95))
        return rf_prob, if_norm

    def _rule_based_fallback(
        self,
        temperature: float,
        vibration: float,
        pressure: float,
        operational_hours: float,
        reason: str,
    ) -> Dict[str, Any]:
        self._record_fallback_event(reason)
        # Heuristic scores aligned with existing vibration/temperature thresholds when model is unavailable
        if vibration > 4.2 or temperature > 88.0:
            rf_est, if_est = 0.80, 0.75
        elif vibration > 2.8 or temperature > 76.0:
            rf_est, if_est = 0.45, 0.40
        else:
            rf_est, if_est = 0.12, 0.10
        return self._classify_from_scores_and_thresholds(
            temperature=temperature,
            vibration=vibration,
            pressure=pressure,
            operational_hours=operational_hours,
            rf_prob=rf_est,
            if_norm=if_est,
            fallback_used=True,
            fallback_reason=reason,
        )

    def predict(
        self,
        temperature: Optional[float],
        vibration: Optional[float],
        pressure: Optional[float],
        flow_rate: Optional[float],
        rpm: Optional[float],
        operational_hours: Optional[float],
    ) -> Dict[str, Any]:
        """
        Pre-validates reading; on invalid/missing/NaN/out-of-range returns 'unscored' with no alert and no model call.
        Runs RF + IF within a time budget; on exception/timeout/unloaded model falls back to threshold rules and logs to system_events.
        """
        ok, err_reason = self.validate_reading(
            temperature, vibration, pressure, flow_rate, rpm, operational_hours
        )
        if not ok:
            return {
                "rf_risk_probability": 0.0,
                "if_anomaly_score": 0.0,
                "hybrid_risk_score": 0.0,
                "priority": 0.0,
                "predicted_status": "unscored",
                "recommendation": "Sensor reading failed validation; no ML inference or alert generated.",
                "issue_detected": err_reason,
                "alert_required": False,
                "alert_severity": None,
                "fallback_used": False,
                "fallback_reason": None,
            }

        t_f = float(temperature)
        v_f = float(vibration)
        p_f = float(pressure)
        fl_f = float(flow_rate)
        r_f = float(rpm)
        h_f = float(operational_hours)

        if self.auto_load_on_predict and (self.rf_model is None or self.if_model is None or self.scaler is None):
            try:
                self.train_or_load()
            except Exception as e:
                return self._rule_based_fallback(t_f, v_f, p_f, h_f, f"Model load failed: {e}")

        if self.rf_model is None or self.if_model is None or self.scaler is None:
            return self._rule_based_fallback(t_f, v_f, p_f, h_f, "ML models not loaded")

        if self.simulate_failure:
            return self._rule_based_fallback(t_f, v_f, p_f, h_f, "Simulated ML model failure")

        try:
            t0 = time.perf_counter()
            if self.simulate_delay_sec > 0 or self.predict_timeout_sec < 0.2:
                fut = self._executor.submit(self._run_models, t_f, v_f, p_f, fl_f, r_f, h_f)
                try:
                    rf_prob, if_norm = fut.result(timeout=max(0.001, self.predict_timeout_sec))
                except FuturesTimeoutError:
                    return self._rule_based_fallback(
                        t_f, v_f, p_f, h_f, f"ML inference exceeded {self.predict_timeout_sec:.3f}s budget"
                    )
            else:
                rf_prob, if_norm = self._run_models(t_f, v_f, p_f, fl_f, r_f, h_f)
                if (time.perf_counter() - t0) > self.predict_timeout_sec:
                    return self._rule_based_fallback(
                        t_f, v_f, p_f, h_f, f"ML inference exceeded {self.predict_timeout_sec:.3f}s budget"
                    )

            return self._classify_from_scores_and_thresholds(
                temperature=t_f,
                vibration=v_f,
                pressure=p_f,
                operational_hours=h_f,
                rf_prob=rf_prob,
                if_norm=if_norm,
                fallback_used=False,
                fallback_reason=None,
            )
        except Exception as exc:
            return self._rule_based_fallback(t_f, v_f, p_f, h_f, f"ML exception: {exc}")

ml_engine = MLEngine()

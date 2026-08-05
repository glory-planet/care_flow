import json
import os

DEFAULT_STORE_PATH = os.path.join(os.path.dirname(__file__), "data", "store.json")


def authenticate_user(path, username, password):
    """username/password로 사용자를 인증한다. 성공 시 user dict, 실패 시 None."""
    store = load_store(path)
    users = store.get("users", [])
    for user in users:
        if user["username"] == username and user["password"] == password:
            return user
    return None


def load_store(path):
    if not os.path.exists(path):
        return {"patients": [], "assignments": [], "sessions": [], "chat_logs": []}

    with open(path, "r", encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError:
            return {"patients": [], "assignments": [], "sessions": [], "chat_logs": []}

    data.setdefault("patients", [])
    data.setdefault("assignments", [])
    data.setdefault("sessions", [])
    data.setdefault("chat_logs", [])
    return data


def get_patients(path):
    store = load_store(path)
    return store["patients"]


def get_patient(path, patient_id):
    store = load_store(path)
    return next((p for p in store["patients"] if p["id"] == patient_id), None)


def get_patient_assignments(path, patient_id):
    store = load_store(path)
    return [a for a in store["assignments"] if a.get("patient_id") == patient_id]


def get_patient_sessions(path, patient_id):
    store = load_store(path)
    return [s for s in store["sessions"] if s.get("patient_id") == patient_id]


def save_assignments(path, assignments):
    store = load_store(path)
    store["assignments"] = assignments
    _write(path, store)


def save_patient_assignments(path, patient_id, assignments):
    store = load_store(path)
    other = [a for a in store["assignments"] if a.get("patient_id") != patient_id]
    for a in assignments:
        a["patient_id"] = patient_id
    store["assignments"] = other + assignments
    _write(path, store)


def append_session(path, session):
    store = load_store(path)
    store["sessions"].append(session)
    _write(path, store)


def append_chat_log(path, entry):
    store = load_store(path)
    store["chat_logs"].append(entry)
    _write(path, store)


def get_patient_chat_logs(path, patient_id, limit=None):
    store = load_store(path)
    logs = [c for c in store["chat_logs"] if c.get("patient_id") == patient_id]
    logs.sort(key=lambda c: c.get("timestamp", ""))
    if limit is not None:
        logs = logs[-limit:] if limit else []
    return logs


def _write(path, store):
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, indent=2)

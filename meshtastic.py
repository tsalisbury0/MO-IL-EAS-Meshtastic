import requests
import subprocess
import time
from datetime import datetime, timedelta, timezone
import os
import pickle
import signal
import sys
import logging
from dateutil.parser import isoparse

# Force UTF-8 environment for the script
os.environ["PYTHONIOENCODING"] = "utf-8"
os.environ["LC_ALL"] = "C.utf8"

# Setup logging
logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# CAP-EAS API URLs for Missouri (MO) and Illinois (IL)
CAP_API_URLS = {
    "MO": "https://api.weather.gov/alerts/active?area=MO",
    "IL": "https://api.weather.gov/alerts/active?area=IL"
}

# Shared event types for ALL channels
COMMON_EVENT_TYPES = [
    "Severe Thunderstorm Warning",
    "Tornado Warning",
    "Flash Flood Warning",
    "Tornado Watch",
    "Severe Thunderstorm Watch",
    "Flood Advisory",
    "Air Quality Alert",
    "Extreme Heat Watch",
    "Extreme Heat Warning",
    "Dense Fog Advisory",
    "Snow Squall Warning"
]

# Per-channel SAME codes
CHANNEL_SAME_CODES = {
    0: {"029163", "029139", "029113", "029219", "029183", "029189", "029510", "029073", "029071", "029099", "017013", "017061", "017083", "017117", "017119", "017133", "017163"},
    1: {"029187", "029186", "029221", "029179", "029157", "029123", "029093", "017157"},
    2: {"017135", "017005", "017027", "017189", "017051", "017121", "017081", "017049", "017025", "017191"},
    3: {"029125", "029169", "029161", "029055", "029065", "029215"},
}

CHANNEL_EVENT_TYPES = {ch: COMMON_EVENT_TYPES for ch in CHANNEL_SAME_CODES.keys()}

CHANNEL_PREFIXES = {
    0: "MeshSTL Alert:",
    1: "MAC Alert:",
    2: "ILMesh Alert:",
    3: "Rolla Alert:",
}

SAME_CODE_MAP = {
    "029071": ("Franklin County, MO", "MO"),
    "029099": ("Jefferson County, MO", "MO"),
    "029189": ("St. Louis County, MO", "MO"),
    "029510": ("St. Louis City, MO", "MO"),
    "017013": ("Calhoun County, IL", "IL"),
    "017083": ("Jersey County, IL", "IL"),
    "017119": ("Madison County, IL", "IL"),
    "017133": ("Monroe County, IL", "IL"),
    "017163": ("St. Clair County, IL", "IL"),
    "029183": ("St. Charles County, MO", "MO"),
    "029221": ("Washington County, MO", "MO"),
    "029187": ("St. Francois County, MO", "MO"),
    "029186": ("Ste. Genevieve County, MO", "MO"),
    "029113": ("Lincoln County, MO", "MO"),
    "029219": ("Warren County, MO", "MO"),
    "017005": ("Bond County, IL", "IL"),
    "017027": ("Clinton County, IL", "IL"),
    "017157": ("Randolph County, IL", "IL"),
    "017189": ("Washington County, IL", "IL"),
    "029055": ("Crawford County, MO", "MO"),
    "029073": ("Gasconade County, MO", "MO"),
    "029139": ("Montgomery County, MO", "MO"),
    "029161": ("Phelps County, MO", "MO"),
    "029169": ("Pulaski County, MO", "MO"),
    "029065": ("Dent County, MO", "MO"),
    "029125": ("Maries County, MO", "MO"),
    "017117": ("Macoupin County, IL", "IL"),
    "017135": ("Montgomery County, IL", "IL"),
    "029215": ("Texas County, MO", "MO"),
    "029179": ("Reynolds County, MO", "MO"),
    "029157": ("Perry County, MO", "MO"),
    "029123": ("Madison County, MO", "MO"),
    "029093": ("Iron County, MO", "MO"),
    "029163": ("Pike County, MO", "MO"),
    "017061": ("Greene County, IL", "IL"),
    "017191": ("Wayne County, IL", "IL"),
    "017049": ("Effingham County, IL", "IL"),
    "017121": ("Marion County, IL", "IL"),
    "017081": ("Jefferson County, IL", "IL"),
    "017025": ("Clay County, IL", "IL"),
    "017051": ("Fayette County, IL", "IL"),
}

SENT_ALERTS_FILE = "/home/tsalisbury0/meshtastic/sent_alerts.pkl"
ACTIVE_KEY = "__active_alerts__"
LOCK_FILE = "/tmp/meshtastic_send.lock"
MAX_LOCK_AGE = 300
CHECK_INTERVAL = int(os.getenv("CAP_CHECK_INTERVAL", 60))
ALERT_EXPIRY_HOURS = 24
DRY_RUN = "--dry-run" in sys.argv
MESHTASTIC_PATH = "/home/tsalisbury0/meshtastic/venv/bin/meshtastic"

def load_sent_alerts():
    if os.path.exists(SENT_ALERTS_FILE):
        try:
            with open(SENT_ALERTS_FILE, "rb") as f:
                data = pickle.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}

def save_sent_alerts(sent_alerts):
    with open(SENT_ALERTS_FILE, "wb") as f:
        pickle.dump(sent_alerts, f)

sent_alerts = load_sent_alerts()
if not isinstance(sent_alerts.get(ACTIVE_KEY), dict):
    sent_alerts[ACTIVE_KEY] = {}
active_alerts = sent_alerts[ACTIVE_KEY]

def signal_handler(sig, frame):
    log.info("\nExiting... Saving sent alerts.")
    save_sent_alerts(sent_alerts)
    sys.exit(0)

signal.signal(signal.SIGINT, signal_handler)

def acquire_lock():
    while os.path.exists(LOCK_FILE):
        lock_age = time.time() - os.path.getmtime(LOCK_FILE)
        if lock_age > MAX_LOCK_AGE:
            os.remove(LOCK_FILE)
            break
        else:
            time.sleep(2)
    with open(LOCK_FILE, "w") as f:
        f.write(str(os.getpid()))

def release_lock():
    if os.path.exists(LOCK_FILE):
        os.remove(LOCK_FILE)

def fetch_cap_alerts():
    try:
        alerts = []
        for state, url in CAP_API_URLS.items():
            response = requests.get(url, headers={"User-Agent": "MeshtasticCAPFetcher"})
            response.raise_for_status()
            data = response.json()
            if "features" in data and data["features"]:
                for feature in data["features"]:
                    alert = feature["properties"]
                    alerts.append({
                        "id": alert.get("id", ""),
                        "title": alert.get("event", "No Title"),
                        "expires": alert.get("expires", "Unknown Time"),
                        "ends": alert.get("ends"),
                        "status": alert.get("status", ""),
                        "message_type": alert.get("messageType", ""),
                        "references": alert.get("references", []),
                        "same_codes": set(alert.get("geocode", {}).get("SAME", [])),
                        "fetched": time.time()
                    })
        return alerts
    except Exception as e:
        log.error(f"Error fetching CAP-EAS alerts: {e}")
        return []

def prune_sent_alerts():
    cutoff = time.time() - (ALERT_EXPIRY_HOURS * 3600)
    to_delete = [aid for aid, entry in sent_alerts.items() if aid != ACTIVE_KEY and entry.get("timestamp", 0) < cutoff]
    for aid in to_delete:
        del sent_alerts[aid]

def get_alert_end(alert):
    end_times = []
    for key in ("expires", "ends"):
        value = alert.get(key)
        if not value:
            continue
        try:
            end_dt = isoparse(value)
            if end_dt.tzinfo is None:
                end_dt = end_dt.replace(tzinfo=timezone.utc)
            end_times.append(end_dt)
        except Exception:
            pass
    return max(end_times) if end_times else None


def get_alert_refs(alert):
    refs = set()
    for ref in alert.get("references") or []:
        if isinstance(ref, dict):
            ref = ref.get("identifier") or ref.get("@id") or ""
        if isinstance(ref, str) and ref:
            refs.add(ref)
            if "/alerts/" in ref:
                refs.add(ref.split("/alerts/", 1)[1])
    return refs


def get_record_alert_ids(rec):
    ids = set(rec.get("alert_ids") or [])
    if rec.get("alert_id"):
        ids.add(rec["alert_id"])
    return ids


def filter_alerts_for_channel(alerts, channel_index):
    messages = []
    allowed_same_codes = CHANNEL_SAME_CODES[channel_index]
    allowed_events = CHANNEL_EVENT_TYPES[channel_index]
    prefix = CHANNEL_PREFIXES.get(channel_index, "Alert:")
    now = datetime.now(timezone.utc)
    current_active = []
    for a in alerts:
        if a.get("status") != "Actual" or a.get("message_type") == "Cancel":
            continue
        a_end = get_alert_end(a)
        if a_end is not None and a_end <= now:
            continue
        current_active.append(a)

    # Expiry follow-up for previously sent event+county alerts on this channel
    for key, info in list(active_alerts.items()):
        if key[0] != channel_index:
            continue
        try:
            end_dt = isoparse(info["end"])
            if end_dt.tzinfo is None:
                end_dt = end_dt.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        if end_dt <= now:
            county = SAME_CODE_MAP.get(key[2], (info.get("county", key[2]), ""))[0]
            message = f"{prefix}{chr(10)}✅ {key[1]} for {county} has expired"
            messages.append(message[:200])
            del active_alerts[key]

    for alert in alerts:
        if alert.get("status") != "Actual":
            continue
        if alert["title"] not in allowed_events:
            continue

        matching_codes = alert["same_codes"] & allowed_same_codes

        if alert.get("message_type") == "Cancel":
            refs = get_alert_refs(alert)
            for code in matching_codes:
                key = (channel_index, alert["title"], code)
                rec = active_alerts.get(key)
                if rec is None or code not in SAME_CODE_MAP:
                    continue
                sent_ids = get_record_alert_ids(rec)
                newer_active = any(
                    a.get("id") not in (sent_ids | {alert["id"]})
                    and a.get("title") == alert["title"]
                    and code in a["same_codes"]
                    for a in current_active
                )
                if newer_active:
                    continue
                if alert["id"] in sent_ids:
                    matched = True
                elif refs:
                    matched = bool(sent_ids & refs)
                else:
                    matched = True
                if matched:
                    county, state = SAME_CODE_MAP[code]
                    message = f"{prefix}{chr(10)}✅ {alert['title']} for {county} CANCELED"
                    messages.append(message[:200])
                    del active_alerts[key]
            continue

        end_dt = get_alert_end(alert)
        if end_dt is not None and end_dt <= now:
            continue

        # We keep track of which specific alert ID has been sent to which channel
        sent_entry = sent_alerts.setdefault(alert["id"], {"channels": set(), "timestamp": time.time()})
        if channel_index in sent_entry["channels"]:
            continue

        if not matching_codes:
            continue

        if end_dt is not None:
            expires_str = end_dt.strftime("%b %d, %I:%M %p")
        else:
            expires_str = "Unknown Time"

        # Track if we actually generated a message for this alert
        alert_processed = False
        for code in matching_codes:
            if code in SAME_CODE_MAP:
                county, state = SAME_CODE_MAP[code]
                key = (channel_index, alert["title"], code)
                rec = active_alerts.get(key)
                if alert.get("message_type") == "Update" and rec is not None:
                    message = f"{prefix}{chr(10)}⚠️ {alert['title']} for {county} remains in effect until {expires_str}"
                else:
                    message = f"{prefix}{chr(10)}⚠️ {alert['title']} for {county} until {expires_str}"
                messages.append(message[:200])
                if end_dt is not None:
                    alert_ids = get_record_alert_ids(rec) if rec is not None else set()
                    alert_ids.add(alert["id"])
                    active_alerts[key] = {
                        "event": alert["title"],
                        "county": county,
                        "end": end_dt.isoformat(),
                        "alert_id": alert["id"],
                        "alert_ids": sorted(alert_ids),
                    }
                alert_processed = True

        if alert_processed:
            sent_entry["channels"].add(channel_index)
            sent_entry["timestamp"] = time.time()

    # Send order per cycle: CANCELED first, then expired, then normal warnings
    messages.sort(key=lambda m: 0 if m.endswith(" CANCELED") else 1 if m.endswith(" has expired") else 2)
    return messages

def send_meshtastic_message(messages, channel_index):
    if not messages:
        return
    acquire_lock()
    try:
        for idx, message in enumerate(messages):
            if DRY_RUN:
                log.info(f"[Dry Run] Channel {channel_index}: {message}")
            else:
                # FIX: Pre-encode message to UTF-8 bytes to bypass system 'latin-1' limits
                subprocess.run([
                    MESHTASTIC_PATH, "--sendtext", message.encode('utf-8'),
                    "--ch-index", str(channel_index),
                    "--dest", "^all"
                ], check=True)
                log.info(f"Sent on channel {channel_index}: {message}")

            if idx < len(messages) - 1:
                time.sleep(5)
        time.sleep(5)
    except Exception as e:
        log.error(f"Error sending message: {e}")
    finally:
        release_lock()

if __name__ == "__main__":
    log.info("Starting EAS Meshtastic Service...")
    while True:
        all_alerts = fetch_cap_alerts()

        for channel_index in CHANNEL_SAME_CODES.keys():
            messages = filter_alerts_for_channel(all_alerts, channel_index)
            send_meshtastic_message(messages, channel_index)

        prune_sent_alerts()
        save_sent_alerts(sent_alerts)

        log.info(f"Check complete - sleeping for {CHECK_INTERVAL} seconds.\n")
        time.sleep(CHECK_INTERVAL)

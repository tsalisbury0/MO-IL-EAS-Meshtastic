# MO/IL EAS Meshtastic Alerts

This script polls the National Weather Service for active alerts in Missouri and Illinois. It sends matching alerts to a Meshtastic radio over USB. Each alert goes to the Meshtastic channel for its county.

## What it does

- Fetches active NWS alerts for MO and IL every 60 seconds from `api.weather.gov`.
- Keeps only alerts with status `Actual` and an event name in the allowed event list.
- Matches each alert's SAME county codes against the SAME codes set for each channel.
- Sends each matching county's alert with the `meshtastic` command-line tool inside a Python virtual environment.
- Sends each alert once per channel for its NWS alert ID. Later polls do not repeat it.
- Tracks active alerts per channel, event, and county. It uses this to send `remains in effect` text for Updates, `CANCELED` follow-ups for Cancel messages, and `has expired` follow-ups when the end time passes.
- Waits 5 seconds between radio messages, and 5 seconds after each channel's message batch.

The script sends on channel indexes 0 through 3 by default. The channel names (for example `MeshSTL-EAS` on channel 0) are set on the radio itself. Each channel can cover a different set of counties and use its own text prefix.

## Requirements and setup

### 1. Python and packages

Make sure Python 3 and its `venv` module are already installed on your system. Then create a virtual environment. Install `requests` to fetch NWS data, `python-dateutil` to parse alert times, and `meshtastic` for the radio CLI.

```bash
mkdir -p /home/<your-username>/meshtastic
python3 -m venv /home/<your-username>/meshtastic/venv
/home/<your-username>/meshtastic/venv/bin/pip install --upgrade pip
/home/<your-username>/meshtastic/venv/bin/pip install requests python-dateutil meshtastic
```

Replace `<your-username>` with your own Linux username, and adjust `MESHTASTIC_PATH` and `SENT_ALERTS_FILE` in the script to match.

### 2. Script and radio

Copy the script to the path you will run it from. In this repo it is named `meshtastic.py`; on the Pi it can be named `eas_send.py`.

```bash
mkdir -p /home/<your-username>/meshtastic
cp meshtastic.py /home/<your-username>/meshtastic/eas_send.py
```

Plug the Meshtastic radio into a USB port. The script calls the `meshtastic` CLI, which finds the radio over USB. Make sure the CLI can connect to the radio, and that the radio has the channels you plan to use.

The script has two hard-coded paths near the top. Edit both if your username or paths are different:

```python
SENT_ALERTS_FILE = "/home/<your-username>/meshtastic/sent_alerts.pkl"
MESHTASTIC_PATH = "/home/<your-username>/meshtastic/venv/bin/meshtastic"
```

- `MESHTASTIC_PATH` must point to the `meshtastic` CLI inside your virtual environment.
- `SENT_ALERTS_FILE` is the state file. The service user must be able to create and write it.
- `LOCK_FILE` defaults to `/tmp/meshtastic_send.lock`. The script uses it to stop two sends at the same time. A lock older than 300 seconds is removed automatically.

## Configuration inside meshtastic.py

### `CHANNEL_SAME_CODES`

This dictionary sets which SAME county codes each channel covers. The keys are Meshtastic channel indexes (`0` to `3`). The value for each channel is a set of 6-digit SAME codes as strings.

```python
CHANNEL_SAME_CODES = {
    0: {"029163", "029139", "029113", "029219", "029183", "029189", "029510", "029073", "029071", "029099", "017013", "017061", "017083", "017117", "017119", "017133", "017163"},
    1: {"029187", "029186", "029221", "029179", "029157", "029123", "029093", "017157"},
    2: {"017135", "017005", "017027", "017189", "017051", "017121", "017081", "017049", "017025", "017191"},
    3: {"029125", "029169", "029161", "029055", "029065", "029215"},
}
```

- Channel `0` is the primary channel.
- The channel index is passed to the radio CLI as `--ch-index`.
- Add a code to every channel that should receive alerts for that county. Remove a code to stop sending that county on that channel.
- If an alert covers several counties, the script sends one message per matching county per channel.

### `SAME_CODE_MAP`

This dictionary maps each SAME code to the county name and state shown in messages. Add every code you use in `CHANNEL_SAME_CODES` here too. If a code is missing from this map, the script skips it.

```python
SAME_CODE_MAP = {
    "029189": ("St. Louis County, MO", "MO"),
    "029163": ("Pike County, MO", "MO"),
    "017163": ("St. Clair County, IL", "IL"),
    # Add other counties here, for example:
    # "040021": ("Cherokee, OK", "OK"),
}
```

The first item in each tuple is printed in the message. The second item is the state label kept in the script's data.

### `CHANNEL_PREFIXES`

This dictionary sets the first line of every message for each channel.

```python
CHANNEL_PREFIXES = {
    0: "MeshSTL Alert:",
    1: "MAC Alert:",
    2: "ILMesh Alert:",
    3: "Rolla Alert:",
}
```

If a channel index is not listed, the script uses `Alert:` as its prefix.

### `CHANNEL_EVENT_TYPES` and `COMMON_EVENT_TYPES`

`COMMON_EVENT_TYPES` lists the NWS event names that are sent. By default, every channel uses this list:

```python
CHANNEL_EVENT_TYPES = {ch: COMMON_EVENT_TYPES for ch in CHANNEL_SAME_CODES.keys()}
```

The current list is:

- `Severe Thunderstorm Warning`
- `Tornado Warning`
- `Flash Flood Warning`
- `Tornado Watch`
- `Severe Thunderstorm Watch`
- `Flood Advisory`
- `Air Quality Alert`
- `Extreme Heat Watch`
- `Extreme Heat Warning`
- `Dense Fog Advisory`
- `Snow Squall Warning`

Add or remove names in `COMMON_EVENT_TYPES` to change all channels. The text must match the NWS `event` value exactly. If one channel needs different event types, give that channel its own list in `CHANNEL_EVENT_TYPES` instead of using the shared list.

### `CAP_API_URLS`

This dictionary lists the NWS active alert feeds the script polls.

```python
CAP_API_URLS = {
    "MO": "https://api.weather.gov/alerts/active?area=MO",
    "IL": "https://api.weather.gov/alerts/active?area=IL"
}
```

The keys are only labels. To cover other states, add another line with that state's two-letter area code, for example `"KS": "https://api.weather.gov/alerts/active?area=KS"`. Then add the Kansas SAME codes to `CHANNEL_SAME_CODES` and their names to `SAME_CODE_MAP`.

## Message formats

Times use the alert's end time, which is the later of `expires` and `ends`. The format is like `Dec 22, 10:00 PM` (for example, `%b %d, %I:%M %p`). Each message is cut to 200 characters.

### Normal alert

Sent for a new alert, or for any county not yet active for that event on that channel.

```text
MeshSTL Alert:
⚠️ Tornado Warning for St. Louis County, MO until Dec 22, 10:00 PM
```

### Updated warning

When an NWS `Update` covers a county that is already in the active record for that channel and event, the script sends `remains in effect` instead of repeating the normal line. It uses the update's end time. A county not yet in the record still gets the normal `until` message.

```text
MeshSTL Alert:
⚠️ Tornado Warning for St. Louis County, MO remains in effect until Dec 22, 10:00 PM
```

### Canceled alert

When a Cancel references a stored alert ID for that county and no newer active alert covers it, the script sends:

```text
MeshSTL Alert:
✅ Tornado Warning for St. Louis County, MO CANCELED
```

### Expired alert

When an active record reaches its end time, the script sends:

```text
MeshSTL Alert:
✅ Tornado Warning for St. Louis County, MO has expired
```

### Send order in one cycle

For each channel, the script collects all messages for one check cycle and sends them in this order:

1. `CANCELED` messages.
2. `has expired` messages.
3. All other messages (normal and `remains in effect` warnings), in the order NWS returned them.

The relative order inside each group is kept. Messages are sent 5 seconds apart.

## State file: `sent_alerts.pkl`

The script saves its state in `SENT_ALERTS_FILE`, which is a Python pickle file named `sent_alerts.pkl` by default. It writes the file after each check cycle and when it exits on `Ctrl+C`.

The file is a dictionary with two kinds of entries:

- Normal entries keyed by NWS alert ID: `{"channels": set(...), "timestamp": ...}`. This records which channel indexes already received that alert, so later polls do not send it again.
- A reserved key `__active_alerts__`: a dictionary keyed by `(channel_index, event, SAME_code)`. Each value holds `event`, `county`, `end`, `alert_id`, and `alert_ids` (all IDs from the original alert and any updates). This supports `remains in effect` text, Cancel matching, and expiry messages.

### 24-hour prune

After each cycle, the script removes normal alert ID entries whose timestamp is older than 24 hours. This value is set by `ALERT_EXPIRY_HOURS = 24`. The `__active_alerts__` records are kept until the alert is canceled or expires. The script never prunes the `__active_alerts__` key itself.

### Reset the state

To start fresh, stop the service, back up the file, and replace it with an empty dict. You can also delete the file; the script starts with an empty dict if the file is missing. Keep the file owned by the user that runs the service.

```bash
sudo systemctl stop meshtastic-listener.service
cp -a /home/<your-username>/meshtastic/sent_alerts.pkl /home/<your-username>/meshtastic/sent_alerts.pkl.bak-$(date +%Y%m%d-%H%M%S)
/home/<your-username>/meshtastic/venv/bin/python3 -c 'import pickle; pickle.dump({}, open("/home/<your-username>/meshtastic/sent_alerts.pkl", "wb"))'
sudo chown <your-username>:<your-username> /home/<your-username>/meshtastic/sent_alerts.pkl
sudo systemctl start meshtastic-listener.service
```

A blank or deleted state means the next check treats every current matching alert as new. Only reset when there are no matching active alerts, or when you expect the script to send them again. After the next save, the file gets the `__active_alerts__` key and may get normal dedupe entries.

## How to run it

### As a systemd service

Create `/etc/systemd/system/meshtastic-listener.service` with a unit like this. Change the user, group, and paths to match your setup.

```ini
[Unit]
Description=Meshtastic EAS Alert Service
Wants=network-online.target
After=network-online.target

[Service]
Type=simple
User=<your-username>
Group=<your-username>
WorkingDirectory=/home/<your-username>/meshtastic
ExecStart=/home/<your-username>/meshtastic/venv/bin/python3 /home/<your-username>/meshtastic/eas_send.py
Environment=LC_ALL=C.utf8
Environment=PYTHONIOENCODING=utf-8
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

Start and enable it:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now meshtastic-listener.service
sudo systemctl status meshtastic-listener.service
journalctl -u meshtastic-listener.service -f
```

On a normal start, the log shows:

```text
Starting EAS Meshtastic Service...
Check complete - sleeping for 60 seconds.
```

**Radio timing note:** the listener should start when `/dev/meshtastic` appears, or after the radio is plugged in. If it starts before the radio is ready, a send in that cycle fails and is logged. The next check retries. At boot, you can wait for the device and then start the service, add a udev rule or systemd device unit that starts or restarts the listener when the radio appears, or simply plug in the radio and restart the service.

### By hand for a test (`--dry-run`)

Run the script from its folder with the same Python that has `requests` and `python-dateutil`:

```bash
cd /home/<your-username>/meshtastic
LC_ALL=C.utf8 PYTHONIOENCODING=utf-8 /home/<your-username>/meshtastic/venv/bin/python3 /home/<your-username>/meshtastic/eas_send.py --dry-run
```

With `--dry-run`, the script does not call the Meshtastic CLI and sends no radio messages. It logs each message to the normal log instead:

```text
[Dry Run] Channel 0: MeshSTL Alert:
⚠️ Tornado Warning for St. Louis County, MO until Dec 22, 10:00 PM
```

The script still loops until you stop it with `Ctrl+C`. **Note:** `--dry-run` still updates and saves `sent_alerts.pkl` as if the messages were sent. For a test that does not touch real state, copy the script to a temporary file and change `SENT_ALERTS_FILE` in that copy to a temporary path.

## Environment variables and UTF-8

- `CAP_CHECK_INTERVAL` sets the number of seconds between checks. The default is `60`. The script reads it once at start, so restart the service after changing it. In a systemd unit use `Environment=CAP_CHECK_INTERVAL=30`; when running by hand use `CAP_CHECK_INTERVAL=30 ...`.
- The script sets `PYTHONIOENCODING=utf-8` and `LC_ALL=C.utf8` at startup. This lets the `⚠️` and `✅` emoji pass from Python to the Meshtastic CLI without encoding errors. Keep a UTF-8 locale for manual runs too. Save the script file as UTF-8 so the emoji stay intact.

## A note on SAME codes

SAME codes are the 6-digit NWS county codes found in the CAP `geocode.SAME` field. A code starts with `0`, then has the 2-digit state FIPS code and the 3-digit county FIPS code. For example, `029189` is St. Louis County in Missouri (`0` + `29` + `189`), and `017163` is St. Clair County in Illinois. Keep the leading zero and use strings in `CHANNEL_SAME_CODES` and `SAME_CODE_MAP`.

import streamlit as st
import requests
import json
import time
from pathlib import Path
from typing import Dict, Any

STORAGE = Path(__file__).resolve().parent / "uploads.json"

DEFAULT_BASE = st.secrets.get("CSV_BASE_URL", "http://127.0.0.1:5001")

# Ensure storage present
if not STORAGE.exists():
    STORAGE.write_text(json.dumps([]))


def load_store():
    try:
        return json.loads(STORAGE.read_text())
    except Exception:
        return []


def save_store(items):
    STORAGE.write_text(json.dumps(items, indent=2))


def add_entry(entry: Dict[str, Any]):
    items = load_store()
    items.insert(0, entry)
    save_store(items)


def update_entry(idx: int, patch: Dict[str, Any]):
    items = load_store()
    items[idx].update(patch)
    save_store(items)


st.set_page_config(page_title="CSV Processor UI", layout="wide")
st.title("CSV Processor — Upload & Monitor")

col1, col2 = st.columns([2, 1])

with col2:
    base_url = st.text_input("CSVProcessor base URL", value=DEFAULT_BASE)
    poll_interval = st.number_input("Poll interval (seconds)", min_value=1, value=3)
    auto_poll = st.checkbox("Auto poll", value=False)

with col1:
    uploaded = st.file_uploader("Choose a CSV file to upload", type=["csv"], accept_multiple_files=False)
    if uploaded is not None:
        filename = uploaded.name
        st.info(f"Uploading {filename} to {base_url}/upload ...")
        try:
            files = {"file": (filename, uploaded.getvalue())}
            resp = requests.post(f"{base_url.rstrip('/')}/upload", files=files, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            md = data.get('Metadata') or data.get('metadata') or {}
            file_id = md.get('ID') or md.get('id')
            if not file_id:
                st.warning("Server didn't return an ID in Metadata. Trying metadata endpoint...")
                # Attempt to fetch object's metadata by the known path (my-bucket/folder/file.txt)
                mr = requests.get(f"{base_url.rstrip('/')}/bucket/my-bucket/folder/file.txt/metadata", timeout=5)
                if mr.status_code == 200:
                    j = mr.json()
                    file_id = j.get('id')
            if not file_id:
                st.error("Failed to determine file ID from upload response")
            else:
                entry = {"id": file_id, "filename": filename, "status": "queued", "last_checked": None, "metadata": {}}
                add_entry(entry)
                st.success(f"Uploaded. File ID: {file_id}")
        except Exception as e:
            st.error(f"Upload failed: {e}")

st.markdown("---")

items = load_store()

st.header("Uploads")
if not items:
    st.info("No uploads yet. Use the upload box above.")
else:
    # Display a simple table with status and actions
    for idx, it in enumerate(items):
        cols = st.columns([3, 1, 1, 1, 2])
        cols[0].markdown(f"**{it.get('filename')}**  
ID: `{it.get('id')}`")
        cols[1].write(it.get('status'))
        cols[2].write(it.get('last_checked') or "-")
        if cols[3].button("Poll now", key=f"poll-{idx}"):
            try:
                mr = requests.get(f"{base_url.rstrip('/')}/metadata/{it['id']}")
                if mr.status_code == 200:
                    j = mr.json()
                    newmeta = j.get('metadata', {})
                    update_entry(idx, {"status": newmeta.get('status', 'unknown'), "last_checked": time.time(), "metadata": newmeta})
                    st.experimental_rerun()
                else:
                    st.warning(f"Metadata endpoint returned {mr.status_code}")
            except Exception as e:
                st.error(f"Failed to poll: {e}")
        if cols[4].button("Show details", key=f"show-{idx}"):
            st.json(it.get('metadata') or {})

# Auto poll implementation (simple, blocking loop while checkbox is set)
if auto_poll:
    st.info("Auto-poll enabled. Polling uploads periodically. (This is a simple implementation that runs in the Streamlit session.)")
    try:
        while True:
            items = load_store()
            changed = False
            for idx, it in enumerate(items):
                try:
                    mr = requests.get(f"{base_url.rstrip('/')}/metadata/{it['id']}", timeout=5)
                    if mr.status_code == 200:
                        j = mr.json()
                        newmeta = j.get('metadata', {})
                        if newmeta and newmeta.get('status') != it.get('status'):
                            update_entry(idx, {"status": newmeta.get('status', 'unknown'), "last_checked": time.time(), "metadata": newmeta})
                            changed = True
                except Exception:
                    # ignore transient errors
                    pass
            if changed:
                st.experimental_rerun()
            time.sleep(poll_interval)
    except Exception as e:
        st.error(f"Auto-poll stopped: {e}")

st.markdown("---")
st.caption("This is a small demo UI. For production use, implement proper background jobs and non-blocking polling.")

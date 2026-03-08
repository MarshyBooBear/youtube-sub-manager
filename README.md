# YouTube Subscription Manager

A Python script that checks your YouTube subscriptions for new videos via RSS
feeds, filters out Shorts and short content, and downloads everything else to a
local OneDrive folder using **yt-dlp**. Set it up with Windows Task Scheduler
and never open the YouTube homepage again.

## How It Works

1. Reads your channel list from a Google Takeout `subscriptions.csv`.
2. Fetches each channel's public RSS feed (no API key needed).
3. Finds videos published in the last 24 hours (configurable).
4. Skips YouTube Shorts (by URL pattern) and videos under 3 minutes.
5. Downloads remaining videos with yt-dlp to `OneDrive/YouTubeSubscriptions/ChannelName/`.
6. Tracks downloads in a JSON history file so nothing is re-downloaded.

## Prerequisites

- **Windows 10/11**
- **Python 3.10+**
- **yt-dlp**

## Step-by-Step Setup

### 1. Install Python

1. Go to <https://www.python.org/downloads/> and download the latest Python 3
   installer for Windows.
2. Run the installer. **Check the box that says "Add python.exe to PATH"** — this
   is important.
3. Click "Install Now" and wait for it to finish.
4. Open a Command Prompt (`Win + R`, type `cmd`, press Enter) and verify:
   ```
   python --version
   ```
   You should see something like `Python 3.12.x`.

### 2. Install yt-dlp

In the same Command Prompt, run:

```
pip install yt-dlp
```

Verify it installed:

```
yt-dlp --version
```

> **Tip:** yt-dlp updates frequently. Run `pip install --upgrade yt-dlp` every
> few weeks to keep it working if YouTube changes things.

### 3. Download This Project

If you received this as a zip file, extract it to a folder like
`C:\Users\YourName\youtube-sub-manager`. If you're using Git:

```
git clone <repo-url> C:\Users\YourName\youtube-sub-manager
```

### 4. Install Python Dependencies

Open a Command Prompt, navigate to the project folder, and run:

```
cd C:\Users\YourName\youtube-sub-manager
pip install -r requirements.txt
```

### 5. Add Your Subscriptions

1. Go to <https://takeout.google.com/>.
2. Click "Deselect all", then scroll down and check **YouTube and YouTube Music**.
3. Click "All YouTube data included", uncheck everything except
   **Subscriptions**, and confirm.
4. Create the export and download the zip file.
5. Inside the zip, find `Takeout/YouTube and YouTube Music/subscriptions/subscriptions.csv`.
6. Copy that file into your project folder, replacing the example
   `subscriptions.csv`.

### 6. Configure the Script

Open `config.yaml` in any text editor (Notepad works fine) and update at least
the `onedrive_path`:

```yaml
onedrive_path: "C:/Users/YourName/OneDrive"
```

Use forward slashes (`/`) in the path — this works on Windows and avoids
escape-character issues.

See the comments in `config.yaml` for all available options, including:
- `days_back` — how many days of videos to look for (default 1)
- `max_resolution` — cap download quality (default 1080)
- `skip_channels` — temporarily mute channels by ID or title

### 7. Test It

Run the script manually first to make sure everything works:

```
cd C:\Users\YourName\youtube-sub-manager
python youtube_sub_manager.py
```

You should see status messages for each channel and a summary at the end.
Downloaded videos will appear in your OneDrive folder under
`YouTubeSubscriptions\ChannelName\`.

### 8. Schedule It with Windows Task Scheduler

This will make the script run automatically every morning at 6 AM.

1. Open **Task Scheduler** (press `Win`, type "Task Scheduler", press Enter).
2. In the right panel, click **Create Basic Task**.
3. Give it a name like `YouTube Subscription Download` and click Next.
4. Choose **Daily**, click Next.
5. Set the start time to **6:00:00 AM**, recur every **1** day, click Next.
6. Choose **Start a program**, click Next.
7. Fill in:
   - **Program/script:** `python`
   - **Add arguments:** `youtube_sub_manager.py`
   - **Start in:** `C:\Users\YourName\youtube-sub-manager`
8. Click Next, review, and click **Finish**.

#### Recommended Extra Settings

After creating the task, find it in the Task Scheduler Library, right-click it,
and choose **Properties**:

- **General tab:** Check "Run whether user is logged on or not" if you want it
  to run even when your PC is locked.
- **Conditions tab:** Check "Wake the computer to run this task" if your PC
  might be asleep at 6 AM.
- **Settings tab:** Check "If the task fails, restart every" and set it to
  5 minutes, up to 3 times — this handles temporary network issues.

## File Structure

```
youtube-sub-manager/
  config.yaml             # All settings (edit this)
  subscriptions.csv       # Your channels (from Google Takeout)
  youtube_sub_manager.py  # The main script
  requirements.txt        # Python dependencies
  download_history.json   # Auto-generated — tracks downloaded videos
  logs/                   # Auto-generated — one log file per run
```

## Updating yt-dlp

YouTube frequently changes its internals. If downloads start failing, update
yt-dlp:

```
pip install --upgrade yt-dlp
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `python` is not recognized | Re-install Python and check "Add to PATH" |
| `yt-dlp` is not recognized | Run `pip install yt-dlp` again |
| Feed fetch errors for some channels | The channel may have disabled its RSS feed or the ID may be wrong — the script will skip it and continue |
| Videos not appearing in OneDrive | Check your `onedrive_path` in `config.yaml` and make sure OneDrive is syncing that folder |
| Task Scheduler doesn't run | Make sure "Start in" is set to the project folder, and use the full path to `python.exe` if needed (e.g., `C:\Users\YourName\AppData\Local\Programs\Python\Python312\python.exe`) |

# Daily reports

One file per UTC day, written by `checker/history.py` once the day has ended and never changed afterwards.
The server commits each new file here within the hour.

To check a report:

1. `sha256sum reports/2026-12-04.json` must equal the fingerprint shown for that day on https://acruxeye.com/report.html.
2. The file's `previous_report_sha256` must equal the SHA-256 of the day before's file. Changing any old report breaks every link after it, and Git's history shows when each file was added.

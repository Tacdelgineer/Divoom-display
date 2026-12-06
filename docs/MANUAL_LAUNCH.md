# Manual-launch-only operation

The installed dashboard is started by opening `dist/AI Desk Dashboard.exe`.
Windows Startup Apps remains disabled. Retired `--minimized` login commands exit
without creating a window or workers; the app cannot turn startup back on.

Collectors run only for enabled cards in displayed desktop sections (including
the focused section), plus the current enabled page on a connected MiniToo.
Inactive physical pages are collected when selected. Hidden cards can still be
used independently on the physical display when their MiniToo toggle is enabled.
The stock ranking currently displayed is the only desktop stock collector.
Render callbacks read cached state and never issue provider requests.

Only the selected physical device discovers, connects, polls, or retries.
Auto selects the last successful device, or MiniToo if none is recorded.
Dual Preview renders both displays without Bluetooth connections; its visible
data collectors remain available. Ditoo fetches only enabled asset categories.

Closing the main window cancels UI refreshes, stops collectors and controllers,
disconnects devices, and cancels owned command-line helpers. A Windows job object
contains this dashboard and its descendants: Windows also reaps surviving helper
processes if the dashboard exits unexpectedly. A named mutex prevents duplicate
dashboard instances. No system service or unrelated application is controlled.

For isolated tests, `AI_DESK_DATA_DIR` overrides the settings directory. Optional
`AI_DESK_LIFECYCLE_REPORT` writes local lifecycle events for verification only;
it is not set for normal launches and does not record credentials or payloads.

# Release check – StudentFlow 1.0.0

What was tested on which system before sending the release. "–" means not tested.

| Check | macOS 27 arm64 (build Mac) | macOS 26 arm64 (GitHub runner) | Windows (GitHub runner) | Clean machine / VM |
|---|---|---|---|---|
| All backend tests | ✅ 258 passed | ✅ 251 passed, 9 skipped | ✅ 251 passed, 9 skipped (Unix-only and SDK tests) | – |
| E2E test: SAP connections page | ✅ | – | – | – |
| Bundle check: no .env, databases, logs, keys or password assignments | ✅ | ✅ | ✅ | – |
| Bundle check: SAP host and user of the developer's connection not in the bundle | ✅ | ✅ (downloaded zip, checked here) | ✅ (downloaded zip, checked here) | – |
| Starts without Python/Node on PATH, empty data folder | ✅ (`env -i`, PATH=/usr/bin:/bin) | ✅ on the runner, and the downloaded zip on the build Mac | ✅ starts with an empty data folder, health ok, /course served (runner has Python installed, the exe does not use it) | – |
| Browser opens on /course; second start only reopens it | ✅ start; reopen by code, not clicked | – | – | – |
| Load synthetic sample, course overview, student page with process map and documents | ✅ | – | – | – |
| Live SAP connection from the packaged app | – (tested in the dev app against client 101 only) | – | – | – |
| Quit button stops the server | ✅ | ✅ POST /api/quit, port closed | ✅ POST /api/quit, port closed | – |
| Restart keeps data | ✅ | – | – | – |
| Log has no student IDs or passwords | ✅ | – | – | – |
| Gatekeeper / SmartScreen steps in START_HERE.pdf | – (app was built locally, so no quarantine flag) | – | – | – |

Not done: a test on a clean machine or VM (no Python, Node or developer tools) and on Windows by hand. Before relying
on the Windows build, someone should double-click it once on a real Windows PC and go through START_HERE.pdf.

The shipped zips are the GitHub builds of commit 7a97dd0.

Sizes: StudentFlow-1.0.0-macOS-arm64.zip 160 MB · StudentFlow-1.0.0-Windows.zip 184 MB · START_HERE.pdf 0.3 MB

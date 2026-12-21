# Dart tests for the Flutter app (branch `frontend-power`)

These were written by the test agent but NOT run (no Flutter SDK in the sandbox).

Where they go: copy both files into the app's `test/` folder (next to `lib/`):

```powershell
copy flutter_tests\*.dart <app folder>\test\
cd <app folder>
flutter test
```

The imports assume the package name `cyberbully_guard` (from the Android package
`com.cyberbullyguard.cyberbully_guard`). If `pubspec.yaml` says another `name:`, replace
`package:cyberbully_guard/` in both files.

What they check:
- `alert_model_test.dart`: `Alert.fromJson` against real server responses (v2 rows without
  `status`, v3 rows with `new`/`seen`/`resolved`/`false_positive`, timestamps without `Z`).
- `api_contract_test.dart`: the status words and endpoint paths the app sends, against the
  server's contract (docs/API_CHANGES.md). Two tests FAIL on purpose today, they are the
  app/server mismatches listed in docs/TEST_REPORT.md (`open` status, `/alerts/help`).

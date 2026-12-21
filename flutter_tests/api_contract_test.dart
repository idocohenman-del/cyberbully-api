import 'package:flutter_test/flutter_test.dart';
import 'package:cyberbully_guard/models/alert.dart';
import 'package:cyberbully_guard/services/server_features.dart';

// From the server (api/schemas.py AlertStatusUpdate and docs/API_CHANGES.md).
const serverStatuses = {'new', 'seen', 'resolved', 'false_positive'};
const serverRoutes = {
  'PUT /alerts/{alert_id}/status',
  'POST /auth/refresh',
  'POST /checkins/help',
  'GET /family/child-config',
};

void main() {
  test('every status the app can send is accepted by the server', () {
    // FAILS today: AlertStatus.open.wire == 'open'; the server wants 'new' (or 'seen'),
    // so "Undo" / "Reopen" on the alert screen gets HTTP 422.
    for (final s in AlertStatus.values) {
      expect(serverStatuses, contains(s.wire), reason: '${s.name} sends "${s.wire}"');
    }
  });

  test('feature-flag routes match the server route table', () {
    expect(serverRoutes, contains(ServerFeatures.alertStatus));
    expect(serverRoutes, contains(ServerFeatures.refreshToken));
    // FAILS today: the app looks for POST /alerts/help, the server serves POST /checkins/help
    // with body {"kind": "help", "note": ...}.
    expect(serverRoutes, contains(ServerFeatures.helpRequest));
  });
}

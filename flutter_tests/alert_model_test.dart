import 'package:flutter_test/flutter_test.dart';
import 'package:cyberbully_guard/models/alert.dart';

Map<String, dynamic> serverAlert([Map<String, dynamic> extra = const {}]) => {
      'id': 'a1',
      'child_id': 'c1',
      'child_first_name': 'Noa',
      'message_text': 'u r dumb',
      'source_app': 'WhatsApp',
      'prob_bully': 0.93,
      'is_bullying': true,
      'categories': ['insult'],
      'severity': 2,
      'sender': 'Dana',
      'repeated': false,
      'timestamp': '2026-12-21T10:00:00.123456', // SQLite: no timezone suffix
      'is_read': false,
      ...extra,
    };

void main() {
  test('v3 alert parses', () {
    final a = Alert.fromJson(serverAlert({'status': 'new', 'guardian_note': null, 'scores': {'insult': 0.93}}));
    expect(a.id, 'a1');
    expect(a.childName, 'Noa');
    expect(a.categories, ['insult']);
    expect(a.status, AlertStatus.open);
    expect(a.timestamp.isUtc, isFalse); // converted to local
    expect(a.timestamp.toUtc(), DateTime.utc(2026, 12, 21, 10, 0, 0, 123, 456));
  });

  test('server statuses map onto the app enum', () {
    expect(Alert.fromJson(serverAlert({'status': 'seen'})).status, AlertStatus.open);
    expect(Alert.fromJson(serverAlert({'status': 'resolved'})).status, AlertStatus.resolved);
    expect(Alert.fromJson(serverAlert({'status': 'false_positive'})).status, AlertStatus.falsePositive);
  });

  test('pre-v2 row without categories/severity/sender', () {
    final j = serverAlert()
      ..remove('categories')
      ..remove('severity')
      ..remove('sender')
      ..['source_app'] = null;
    final a = Alert.fromJson(j);
    expect(a.categories, ['bullying']);
    expect(a.sender, isNull);
    expect(a.sourceApp, 'Unknown app');
  });

  test('timestamp with Z or offset is not shifted twice', () {
    final z = Alert.fromJson(serverAlert({'timestamp': '2026-12-21T10:00:00Z'}));
    final off = Alert.fromJson(serverAlert({'timestamp': '2026-12-21T12:00:00+02:00'}));
    expect(z.timestamp.toUtc(), off.timestamp.toUtc());
  });
}

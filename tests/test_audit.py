from aether.audit import AuditLog
def test_audit_records_are_persisted(tmp_path):
    log=AuditLog(tmp_path/"audit.sqlite3")
    event=log.record("assessment",{"safe":True})
    rows=log.list()
    assert rows[0]["id"]==event["id"]
    assert rows[0]["details"]=={"safe":True}

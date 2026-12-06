def test_row_reconciliation_rule():
    rows_read = 100
    rows_loaded = 95
    rows_quarantined = 5
    assert rows_read == rows_loaded + rows_quarantined
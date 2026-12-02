from flask_app.opportunities import _archive_blocks


def test_create_on_archived_blocked():
    assert _archive_blocks('RM', ('420', 'FR'), None, True) is True


def test_create_on_active_allowed():
    assert _archive_blocks('RM', ('410', 'RM'), None, False) is False


def test_update_in_place_on_archived_allowed():
    assert _archive_blocks('FR', ('420', 'FR'), ('420', 'FR'), True) is False


def test_update_moving_onto_archived_blocked():
    assert _archive_blocks('FR', ('420', 'FR'), ('410', 'RM'), True) is True


def test_exempt_category_never_blocked():
    assert _archive_blocks('AT', ('420', 'AT'), None, True) is False

"""成品 / 原材料出入库草稿：Web 与 JSON API。"""
from datetime import date

import pytest

from app import app
from extensions import db
from models import (
    User, Item, ItemInventory, ItemZoneInventory, Location,
    InOutDoc, StockMovement,
    RawItem, RawItemInventory, RawInOutDoc, RawStockMovement,
)


ADMIN_USER = 'draft-admin'
ADMIN_PASS = 'draft-admin-pass'


@pytest.fixture
def client():
    app.config['TESTING'] = True
    app.config['WTF_CSRF_ENABLED'] = False
    with app.app_context():
        user = User.query.filter_by(username=ADMIN_USER).first()
        if not user:
            user = User(username=ADMIN_USER, email='draft-admin@example.com', role='admin')
            user.set_password(ADMIN_PASS)
            db.session.add(user)
            db.session.commit()
    with app.test_client() as c:
        yield c


def _login_web(client):
    resp = client.post('/auth/login', data={'username': ADMIN_USER, 'password': ADMIN_PASS}, follow_redirects=True)
    assert resp.status_code == 200


def _login_api(client):
    resp = client.post('/api/v1/auth/login', json={'username': ADMIN_USER, 'password': ADMIN_PASS})
    assert resp.status_code == 200
    assert resp.is_json
    return resp


def _seed_fg():
    loc = Location.query.filter_by(name='HQ Freezer').first()
    item = Item.query.filter_by(item_code='FG-DRAFT-1').first()
    if not item:
        item = Item(item_code='FG-DRAFT-1', name='草稿成品', packs_per_case=10, is_active=True)
        db.session.add(item)
        db.session.flush()
        db.session.add(ItemInventory(item_id=item.id, book_qty_case=0, book_qty_inner=0))
        db.session.add(ItemZoneInventory(
            item_id=item.id, location_id=loc.id, book_qty_case=0, book_qty_inner=0,
        ))
        db.session.commit()
    return loc, item


def _seed_raw():
    item = RawItem.query.filter_by(item_code='RM-DRAFT-1').first()
    if not item:
        item = RawItem(item_code='RM-DRAFT-1', name='草稿原料', unit='kg', is_active=True)
        db.session.add(item)
        db.session.flush()
        db.session.add(RawItemInventory(item_id=item.id, quantity=0))
        db.session.commit()
    return item


def _fg_zone_qty(item_id, location_id):
    zi = ItemZoneInventory.query.filter_by(item_id=item_id, location_id=location_id).first()
    if not zi:
        return 0, 0
    return zi.book_qty_case, zi.book_qty_inner


def _raw_qty(item_id):
    inv = RawItemInventory.query.filter_by(item_id=item_id).first()
    return inv.quantity if inv else 0


def test_api_unauthenticated_returns_json_401(client):
    resp = client.get('/api/v1/in-out-docs')
    assert resp.status_code == 401
    assert resp.is_json
    assert resp.get_json()['error']['code'] == 'unauthorized'


def test_api_login_rejects_bad_password(client):
    resp = client.post('/api/v1/auth/login', json={'username': ADMIN_USER, 'password': 'wrong'})
    assert resp.status_code == 401
    assert resp.is_json


def test_web_fg_draft_does_not_change_stock_then_post_once(client):
    _login_web(client)
    with app.app_context():
        loc, item = _seed_fg()
        loc_id, item_id = loc.id, item.id
        before = _fg_zone_qty(item_id, loc_id)
        movement_before = StockMovement.query.filter_by(item_id=item_id).count()

    resp = client.post('/admin/in-out-docs/in/new', data={
        'submit_action': 'draft',
        'location_id': loc_id,
        'doc_date': date.today().isoformat(),
        'invoice_number': 'INV-DRAFT-WEB',
        'item_id_0': item_id,
        'qty_case_0': 4,
        'qty_inner_0': 2,
        'notes_0': 'web draft',
    }, follow_redirects=True)
    assert resp.status_code == 200
    assert '草稿'.encode('utf-8') in resp.data

    with app.app_context():
        doc = InOutDoc.query.filter_by(invoice_number='INV-DRAFT-WEB').first()
        assert doc is not None
        assert doc.status == 'draft'
        assert _fg_zone_qty(item_id, loc_id) == before
        assert StockMovement.query.filter_by(item_id=item_id).count() == movement_before
        doc_id = doc.id

    edit = client.post(f'/admin/in-out-docs/{doc_id}/edit', data={
        'submit_action': 'draft',
        'location_id': loc_id,
        'doc_date': date.today().isoformat(),
        'invoice_number': 'INV-DRAFT-WEB',
        'item_id_0': item_id,
        'qty_case_0': 5,
        'qty_inner_0': 1,
        'notes_0': 'edited',
    }, follow_redirects=True)
    assert edit.status_code == 200

    with app.app_context():
        doc = InOutDoc.query.get(doc_id)
        assert doc.lines[0].qty_case == 5
        assert _fg_zone_qty(item_id, loc_id) == before

    posted = client.post(f'/admin/in-out-docs/{doc_id}/post', follow_redirects=True)
    assert posted.status_code == 200

    with app.app_context():
        doc = InOutDoc.query.get(doc_id)
        assert doc.status == 'posted'
        case, inner = _fg_zone_qty(item_id, loc_id)
        assert (case, inner) == (before[0] + 5, before[1] + 1)
        movement_after = StockMovement.query.filter_by(in_out_doc_id=doc_id).count()
        assert movement_after == 1

    again = client.post(f'/admin/in-out-docs/{doc_id}/post', follow_redirects=True)
    assert again.status_code == 200
    with app.app_context():
        case, inner = _fg_zone_qty(item_id, loc_id)
        assert (case, inner) == (before[0] + 5, before[1] + 1)
        assert StockMovement.query.filter_by(in_out_doc_id=doc_id).count() == 1

    blocked_edit = client.get(f'/admin/in-out-docs/{doc_id}/edit', follow_redirects=True)
    assert '不可编辑'.encode('utf-8') in blocked_edit.data
    blocked_delete = client.post(f'/admin/in-out-docs/{doc_id}/delete', follow_redirects=True)
    assert '不可删除'.encode('utf-8') in blocked_delete.data


def test_web_fg_direct_submit_still_posts(client):
    _login_web(client)
    with app.app_context():
        loc, item = _seed_fg()
        loc_id, item_id = loc.id, item.id
        before = _fg_zone_qty(item_id, loc_id)

    resp = client.post('/admin/in-out-docs/in/new', data={
        'submit_action': 'post',
        'location_id': loc_id,
        'doc_date': date.today().isoformat(),
        'invoice_number': 'INV-DIRECT-WEB',
        'item_id_0': item_id,
        'qty_case_0': 1,
        'qty_inner_0': 0,
    }, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        doc = InOutDoc.query.filter_by(invoice_number='INV-DIRECT-WEB').first()
        assert doc.status == 'posted'
        case, inner = _fg_zone_qty(item_id, loc_id)
        assert case == before[0] + 1


def test_web_fg_delete_draft(client):
    _login_web(client)
    with app.app_context():
        loc, item = _seed_fg()
        loc_id, item_id = loc.id, item.id

    client.post('/admin/in-out-docs/in/new', data={
        'submit_action': 'draft',
        'location_id': loc_id,
        'doc_date': date.today().isoformat(),
        'invoice_number': 'INV-DELETE-WEB',
        'item_id_0': item_id,
        'qty_case_0': 1,
        'qty_inner_0': 0,
    }, follow_redirects=True)
    with app.app_context():
        doc = InOutDoc.query.filter_by(invoice_number='INV-DELETE-WEB').first()
        doc_id = doc.id
    resp = client.post(f'/admin/in-out-docs/{doc_id}/delete', follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        assert InOutDoc.query.get(doc_id) is None


def test_api_fg_draft_lifecycle_and_stock(client):
    _login_api(client)
    with app.app_context():
        loc, item = _seed_fg()
        loc_id, item_id = loc.id, item.id
        before = _fg_zone_qty(item_id, loc_id)

    created = client.post('/api/v1/in-out-docs', json={
        'doc_type': 'in',
        'status': 'draft',
        'location_id': loc_id,
        'doc_date': date.today().isoformat(),
        'invoice_number': 'INV-API-DRAFT',
        'lines': [{'item_id': item_id, 'qty_case': 3, 'qty_inner': 0}],
    })
    assert created.status_code == 201
    body = created.get_json()
    assert body['status'] == 'draft'
    doc_id = body['id']

    listed = client.get('/api/v1/in-out-docs?status=draft')
    assert listed.status_code == 200
    assert any(row['id'] == doc_id for row in listed.get_json()['items'])

    with app.app_context():
        assert _fg_zone_qty(item_id, loc_id) == before
        assert StockMovement.query.filter_by(in_out_doc_id=doc_id).count() == 0

    updated = client.put(f'/api/v1/in-out-docs/{doc_id}', json={
        'location_id': loc_id,
        'doc_date': date.today().isoformat(),
        'invoice_number': 'INV-API-DRAFT',
        'lines': [{'item_id': item_id, 'qty_case': 6, 'qty_inner': 2}],
    })
    assert updated.status_code == 200
    assert updated.get_json()['lines'][0]['qty_case'] == 6

    posted = client.post(f'/api/v1/in-out-docs/{doc_id}/post')
    assert posted.status_code == 200
    assert posted.get_json()['status'] == 'posted'

    with app.app_context():
        case, inner = _fg_zone_qty(item_id, loc_id)
        assert (case, inner) == (before[0] + 6, before[1] + 2)
        assert StockMovement.query.filter_by(in_out_doc_id=doc_id).count() == 1

    dup = client.post(f'/api/v1/in-out-docs/{doc_id}/post')
    assert dup.status_code == 409
    assert dup.get_json()['error']['code'] == 'already_posted'

    edit_posted = client.put(f'/api/v1/in-out-docs/{doc_id}', json={
        'location_id': loc_id,
        'doc_date': date.today().isoformat(),
        'lines': [{'item_id': item_id, 'qty_case': 1, 'qty_inner': 0}],
    })
    assert edit_posted.status_code == 409

    delete_posted = client.delete(f'/api/v1/in-out-docs/{doc_id}')
    assert delete_posted.status_code == 409

    with app.app_context():
        case, inner = _fg_zone_qty(item_id, loc_id)
        assert (case, inner) == (before[0] + 6, before[1] + 2)


def test_api_fg_outbound_insufficient_stock_on_post(client):
    _login_api(client)
    with app.app_context():
        loc, item = _seed_fg()
        loc_id, item_id = loc.id, item.id

    created = client.post('/api/v1/in-out-docs', json={
        'doc_type': 'out',
        'status': 'draft',
        'doc_no': 'OUT-DRAFT-NOSTOCK',
        'location_id': loc_id,
        'doc_date': date.today().isoformat(),
        'lines': [{'item_id': item_id, 'qty_case': 9999, 'qty_inner': 0}],
    })
    assert created.status_code == 201
    doc_id = created.get_json()['id']
    posted = client.post(f'/api/v1/in-out-docs/{doc_id}/post')
    assert posted.status_code == 400
    assert posted.get_json()['error']['code'] == 'insufficient_stock'
    with app.app_context():
        doc = InOutDoc.query.get(doc_id)
        assert doc.status == 'draft'


def test_api_raw_draft_lifecycle_and_stock(client):
    _login_api(client)
    with app.app_context():
        item = _seed_raw()
        item_id = item.id
        before = _raw_qty(item_id)

    created = client.post('/api/v1/raw-in-out-docs', json={
        'doc_type': 'in',
        'status': 'draft',
        'doc_no': 'RM-API-DRAFT',
        'doc_date': date.today().isoformat(),
        'notes': 'raw draft',
        'lines': [{'item_id': item_id, 'quantity': 8.5}],
    })
    assert created.status_code == 201
    doc_id = created.get_json()['id']
    with app.app_context():
        assert _raw_qty(item_id) == before
        assert RawStockMovement.query.filter_by(in_out_doc_id=doc_id).count() == 0

    updated = client.put(f'/api/v1/raw-in-out-docs/{doc_id}', json={
        'doc_no': 'RM-API-DRAFT',
        'doc_date': date.today().isoformat(),
        'notes': 'raw edited',
        'lines': [{'item_id': item_id, 'quantity': 10}],
    })
    assert updated.status_code == 200

    posted = client.post(f'/api/v1/raw-in-out-docs/{doc_id}/post')
    assert posted.status_code == 200
    with app.app_context():
        assert _raw_qty(item_id) == before + 10
        assert RawStockMovement.query.filter_by(in_out_doc_id=doc_id).count() == 1

    dup = client.post(f'/api/v1/raw-in-out-docs/{doc_id}/post')
    assert dup.status_code == 409
    delete_posted = client.delete(f'/api/v1/raw-in-out-docs/{doc_id}')
    assert delete_posted.status_code == 409


def test_web_raw_draft_and_direct_submit(client):
    _login_web(client)
    with app.app_context():
        item = _seed_raw()
        item_id = item.id
        before = _raw_qty(item_id)

    draft = client.post('/admin/raw-materials/in-out-docs/in/new', data={
        'submit_action': 'draft',
        'doc_no': 'RM-WEB-DRAFT',
        'doc_date': date.today().isoformat(),
        'notes': 'web raw',
        'item_id_0': item_id,
        'quantity_0': 2,
    }, follow_redirects=True)
    assert draft.status_code == 200
    with app.app_context():
        doc = RawInOutDoc.query.filter_by(doc_no='RM-WEB-DRAFT').first()
        assert doc.status == 'draft'
        assert _raw_qty(item_id) == before
        doc_id = doc.id

    client.post(f'/admin/raw-materials/in-out-docs/{doc_id}/edit', data={
        'submit_action': 'draft',
        'doc_no': 'RM-WEB-DRAFT',
        'doc_date': date.today().isoformat(),
        'notes': 'web raw edited',
        'item_id_0': item_id,
        'quantity_0': 3,
    }, follow_redirects=True)
    client.post(f'/admin/raw-materials/in-out-docs/{doc_id}/post', follow_redirects=True)
    with app.app_context():
        assert RawInOutDoc.query.get(doc_id).status == 'posted'
        assert _raw_qty(item_id) == before + 3

    direct = client.post('/admin/raw-materials/in-out-docs/in/new', data={
        'submit_action': 'post',
        'doc_no': 'RM-WEB-DIRECT',
        'doc_date': date.today().isoformat(),
        'item_id_0': item_id,
        'quantity_0': 1,
    }, follow_redirects=True)
    assert direct.status_code == 200
    with app.app_context():
        doc = RawInOutDoc.query.filter_by(doc_no='RM-WEB-DIRECT').first()
        assert doc.status == 'posted'
        assert _raw_qty(item_id) == before + 4


def test_api_missing_doc_returns_404_json(client):
    _login_api(client)
    resp = client.get('/api/v1/in-out-docs/999999')
    assert resp.status_code == 404
    assert resp.is_json
    missing = client.get('/api/v1/does-not-exist')
    assert missing.status_code == 404
    assert missing.is_json

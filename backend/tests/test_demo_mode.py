"""Режим презентации (DEMO_MODE): кнопки быстрого входа в засеянные демо-личности.

Граница: выключен по умолчанию; включённый — пускает только в засеянные личности
из services.demo.PERSONAS и выдаёт им рабочие токены даже в production.
"""
import pytest

from models import db, User, Gathering, University, UniversityMembership


def _seed_persona(device='demo-vol', **fields):
    user = User(device_id=device, full_name=fields.pop('full_name', 'Аружан Серікқызы'),
                role=fields.pop('role', 'vol'), user_type=fields.pop('user_type', 'user'),
                is_active=True, **fields)
    db.session.add(user)
    db.session.commit()
    return user


def test_demo_mode_is_off_by_default(client, app):
    app.config['DEMO_MODE'] = False
    _seed_persona()
    assert client.get('/api/auth/demo').get_json() == {'enabled': False, 'personas': []}
    assert client.post('/api/auth/demo', json={'persona': 'volunteer'}).status_code == 403


def test_demo_login_issues_working_tokens(client, app):
    app.config['DEMO_MODE'] = True
    _seed_persona()
    listed = client.get('/api/auth/demo').get_json()
    assert listed['enabled'] is True
    assert [p['key'] for p in listed['personas']] == ['volunteer', 'coordinator', 'org', 'admin']
    assert all('device' not in p for p in listed['personas'])   # device_id наружу не отдаём

    r = client.post('/api/auth/demo', json={'persona': 'volunteer'})
    assert r.status_code == 200
    body = r.get_json()
    assert body['user']['full_name'] == 'Аружан Серікқызы'
    me = client.get('/api/me', headers={'Authorization': f"Bearer {body['access_token']}"})
    assert me.status_code == 200


@pytest.mark.parametrize('persona', ['nobody', None, 42])
def test_unknown_persona_is_refused(client, app, persona):
    app.config['DEMO_MODE'] = True
    assert client.post('/api/auth/demo', json={'persona': persona}).status_code == 404


def test_unseeded_persona_is_refused_without_creating_users(client, app):
    app.config['DEMO_MODE'] = True
    before = User.query.count()
    r = client.post('/api/auth/demo', json={'persona': 'coordinator'})
    assert r.status_code == 404 and 'seed-demo' in r.get_json()['error']
    assert User.query.count() == before


def test_demo_mode_works_in_production(client, app, monkeypatch):
    monkeypatch.setenv('FLASK_ENV', 'production')
    app.config['DEMO_MODE'] = True
    _seed_persona('demo-admin', full_name='Администратор erik', user_type='admin')
    r = client.post('/api/auth/demo', json={'persona': 'admin'})
    assert r.status_code == 200
    token = r.get_json()['access_token']
    assert client.get('/api/me', headers={'Authorization': f'Bearer {token}'}).status_code == 200

    # Выключили режим — выданные демо-токены перестают работать.
    app.config['DEMO_MODE'] = False
    assert client.get('/api/me', headers={'Authorization': f'Bearer {token}'}).status_code == 401


def test_showcase_seed_fills_the_platform(app):
    """Полный демо-сид: витрина, вузы, персона — и повторный запуск ничего не дублирует."""
    from seed import seed_demo
    seed_demo()
    open_count = Gathering.query.filter_by(status='open').count()
    assert open_count >= 80
    assert Gathering.query.filter_by(status='done').count() >= 19
    assert Gathering.query.filter_by(status='pending').count() == 3

    persona = User.query.filter_by(device_id='demo-vol').one()
    assert persona.hours_total > 0 and persona.reliability > 0
    aitu = University.query.filter_by(name='Astana IT University').one()
    coord = User.query.filter_by(device_id='demo-coord').one()
    assert aitu.manager_id == coord.id and aitu.image_url
    statuses = {m.user_id: m.status for m in UniversityMembership.query.filter_by(university_id=aitu.id)}
    assert statuses[persona.id] == 'approved'
    assert list(statuses.values()).count('pending') == 3
    assert University.query.filter(University.image_url.isnot(None)).count() == 15
    assert University.query.filter(University.logo_url.isnot(None)).count() == 15

    seed_demo()
    assert Gathering.query.filter_by(status='open').count() == open_count


def test_reseed_syncs_texts_and_covers_of_an_already_seeded_showcase(app):
    """Прод засеян раньше: повторный seed-demo должен донести переименования и
    убрать ссылки на удалённые обложки, ничего не пересоздавая."""
    from pathlib import Path
    from seed import seed_demo
    from models import GatheringRole, Org
    seed_demo()
    total = Gathering.query.count()
    mod = Gathering.query.filter_by(code='MOD02').one()
    mod.title_ru = 'Корм для бездомных кошек'
    hml = Gathering.query.filter_by(code='HML22').one()
    hml.title_ru, hml.image_url = 'Сбор зимней одежды', '/assets/covers/homeless-6.jpg'
    role = GatheringRole.query.first()
    role.title_ru = 'Сортировка вещей'
    org = Org.query.first()
    org.photos = ['/assets/covers/disaster-5.jpg']
    from datetime import datetime
    stale = Gathering.query.filter_by(code='ELD19').one()
    stale.starts_at = datetime(2026, 7, 19, 11, 0)
    db.session.commit()

    seed_demo()
    db.session.expire_all()
    assert Gathering.query.count() == total
    assert Gathering.query.filter_by(code='MOD02').one().title_ru == 'Выгул собак из приюта'
    assert Gathering.query.filter_by(code='HML22').one().title_ru == 'Вечер в пункте обогрева'
    assert db.session.get(GatheringRole, role.id).title_ru == 'Помощь на кухне'
    moved = Gathering.query.filter_by(code='ELD19').one().starts_at
    assert moved.replace(tzinfo=None) > datetime.utcnow()
    public = Path(__file__).resolve().parents[2] / 'front' / 'public'
    paths = [g.image_url for g in Gathering.query if g.image_url]
    paths += [p for o in Org.query for p in (o.photos or [])]
    missing = {p for p in paths if p.startswith('/assets/') and not (public / p.lstrip('/')).exists()}
    assert not missing

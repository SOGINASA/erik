import sqlite3

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event
from sqlalchemy.engine import Engine
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timezone

db = SQLAlchemy()


@event.listens_for(Engine, 'connect')
def _sqlite_unicode_lower(dbapi_connection, _record):
    """Делает SQLite'овский lower() юникодным.

    Встроенный lower() в SQLite ASCII-only: 'Асхат' он не меняет. Из-за этого поиск
    в админке по русскому имени (db.func.lower(User.full_name).like('%асхат%'),
    routes/admin.py) не находил НИЧЕГО — при том что по email и нику работал, там
    ASCII. То же касается сравнения ников в routes/auth.py.

    Подменяем функцию питоновской: она знает Unicode. Правится ровно один слой,
    запросы остаются переносимыми — в Postgres lower() юникодный и сам, а слушатель
    там просто не сработает. deterministic=True — чтобы функция годилась и внутри
    индексов/CHECK, иначе SQLite её там запретит.
    """
    if isinstance(dbapi_connection, sqlite3.Connection):
        dbapi_connection.create_function(
            'lower', 1, lambda s: s.lower() if isinstance(s, str) else s,
            deterministic=True)


def _now():
    return datetime.now(timezone.utc)


def _utc_iso(dt):
    """Convert datetime to ISO string with Z suffix for UTC."""
    if dt is None:
        return None
    s = dt.isoformat()
    if not s.endswith('Z') and '+' not in s:
        s += 'Z'
    return s


# Разрешённые значения строковых «enum»-полей (валидируем в коде, не в БД —
# так проще с миграциями на SQLite).
ANSWERS = ('yes', 'maybe', 'no')
PRESENCES = ('came', 'missed')
GATHERING_STATUSES = ('pending', 'open', 'done', 'deleted', 'rejected')
GATHERING_FORMATS = ('one', 'reg')
USER_ROLES = ('vol', 'coord', 'org')
# Кто ВЕДЁТ сборы. Волонтёр сюда не входит намеренно: он на сборы записывается, а не
# создаёт их (routes/gatherings.py:create_gathering). Раньше границы не было вовсе —
# первый же созданный сбор молча повышал vol → coord, то есть выбранная в онбординге
# роль ничего не значила. Зеркалит ORGANIZER_ROLES на фронте (front/src/lib/nav.js).
ORGANIZER_ROLES = ('coord', 'org')
NOTIF_TYPES = ('answer', 'reminder', 'badge', 'event', 'system')
REMIND_AUDIENCES = ('maybe', 'all')

# Роли волонтёров на сборе («кто раздаёт мешки, кто фотографирует»).
# Слово «роль» в базе уже занято трижды — User.role (vol|coord|org), GatheringCoordinator.role
# (owner|cocoord), Conversation.role — и лежит в claim'е JWT. Поэтому наружу участник отдаёт
# roleId/roleTitleRu и НИКОГДА голое 'role': иначе в одном payload встретятся два разных смысла.
GATHERING_ROLE_MAX = 8      # больше 8 ролей на дворовом сборе — уже не координация, а расписание смен
ROLE_TITLE_MAX = 60         # как label_ru у Theme/City
ROLE_CAPACITY_MAX = 99      # 0 = без ограничения (роль никогда не «занята»)


# ─────────────────────────────────────────────────────────────────────────────
#  Личность (identity): User — универсальный актор.
#  device-участник = User с device_id и full_name, без email/пароля.
#  полный аккаунт (НКО/админ) = тот же User + email + password_hash.
# ─────────────────────────────────────────────────────────────────────────────
class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)

    # Аккаунт (все nullable — device-пользователь их не имеет)
    token_version = db.Column(db.Integer, nullable=False, default=0, server_default='0')
    email = db.Column(db.String(120), unique=True, nullable=True, index=True)
    nickname = db.Column(db.String(50), unique=True, nullable=True, index=True)
    password_hash = db.Column(db.String(255), nullable=True)
    oauth_identities = db.relationship('OAuthIdentity', back_populates='user',
                                      cascade='all, delete-orphan')

    full_name = db.Column(db.String(100))          # отображаемое имя / имя участника
    user_type = db.Column(db.String(20), default='user')   # user | admin (привилегия)
    is_active = db.Column(db.Boolean, default=True)
    is_verified = db.Column(db.Boolean, default=False)

    created_at = db.Column(db.DateTime, default=_now)
    last_login = db.Column(db.DateTime)

    # Токены восстановления/верификации
    reset_token = db.Column(db.String(100), unique=True)
    reset_token_expires = db.Column(db.DateTime)
    verification_token = db.Column(db.String(100), unique=True)

    # ── erik: device-личность и продуктовые поля ──
    device_id = db.Column(db.String(64), unique=True, nullable=True, index=True)
    phone = db.Column(db.String(32), nullable=True, index=True)
    role = db.Column(db.String(8), default='vol')          # vol | coord | org
    city_id = db.Column(db.String(3), db.ForeignKey('cities.id'), nullable=True)
    lang = db.Column(db.String(2), default='ru')
    skills = db.Column(db.JSON, nullable=True)             # ['Организация', ...]
    # Темы, которые волонтёру интересны — id из таблицы themes ('eco', 'edu', …).
    # Отдельно от skills намеренно: skills это навыки для заявок организатору, а
    # сюда смотрит признак interest_match модели прогноза (второй по важности).
    # Подстановка навыков вместо тем делала признак тождественно нулевым.
    interests = db.Column(db.JSON, nullable=True)
    user_agent = db.Column(db.String(255), nullable=True)
    last_seen_at = db.Column(db.DateTime)

    # ── Агрегаты явки (только сервер пишет, при финализации сбора) ──
    hours_total = db.Column(db.Integer, default=0)
    events_attended = db.Column(db.Integer, default=0)
    trust_came = db.Column(db.Integer, default=0)   # Σ пришёл по завершённым сборам
    trust_total = db.Column(db.Integer, default=0)  # Σ записался по завершённым сборам
    reliability = db.Column(db.Integer, default=0)  # round(100*came/total)
    rank = db.Column(db.Integer, nullable=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        if not self.password_hash:
            return False
        return check_password_hash(self.password_hash, password)

    @property
    def has_account(self):
        return bool(self.password_hash or self.oauth_identities)

    @property
    def has_profile(self):
        """Заполнена ли личность (имя) — минимум для «authed-user»-действий."""
        return bool((self.full_name or '').strip())

    def to_dict(self, include_sensitive=False, include_device=False):
        data = {
            'id': self.id,
            'email': self.email,
            'nickname': self.nickname,
            'full_name': self.full_name,
            'user_type': self.user_type,
            'role': self.role,
            'phone': self.phone,
            'city_id': self.city_id,
            'lang': self.lang,
            'skills': self.skills or [],
            'interests': self.interests or [],
            'hours_total': self.hours_total or 0,
            'events_attended': self.events_attended or 0,
            'reliability': self.reliability or 0,
            'rank': self.rank,
            'has_account': self.has_account,
            'created_at': _utc_iso(self.created_at),
            'last_login': _utc_iso(self.last_login),
        }
        if include_sensitive:
            data['is_active'] = self.is_active
            data['is_verified'] = self.is_verified
            # device_id — эквивалент пароля (по нему выдаётся токен без пароля):
            # отдаём ТОЛЬКО в собственном /me, никогда в админ-списках чужих юзеров.
            if include_device:
                data['device_id'] = self.device_id
        return data


class OAuthIdentity(db.Model):
    __tablename__ = 'oauth_identities'
    id = db.Column(db.Integer, primary_key=True)
    provider = db.Column(db.String(20), nullable=False)
    subject = db.Column(db.String(255), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    user = db.relationship('User', back_populates='oauth_identities')
    __table_args__ = (db.UniqueConstraint('provider', 'subject', name='uq_oauth_provider_subject'),
                      db.UniqueConstraint('user_id', 'provider', name='uq_oauth_user_provider'))


class OAuthLoginCode(db.Model):
    """Short-lived, browser-bound handoff. Provider tokens are never stored."""
    __tablename__ = 'oauth_login_codes'
    code_hash = db.Column(db.String(64), primary_key=True)
    challenge = db.Column(db.String(43), nullable=False)
    subject = db.Column(db.String(255), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    full_name = db.Column(db.String(100), nullable=False)
    expires_at = db.Column(db.BigInteger, nullable=False, index=True)


class UsedRefreshToken(db.Model):
    __tablename__ = 'used_refresh_tokens'
    jti = db.Column(db.String(36), primary_key=True)
    expires_at = db.Column(db.BigInteger, nullable=False, index=True)


class LegalConsent(db.Model):
    """Append-only registration evidence; no authentication secrets or IP addresses.

    user_id deliberately has no cascading foreign key: deleting an account must
    not silently erase evidence retained for the published legal purpose. The
    operator must apply the documented retention policy through maintenance.
    """
    __tablename__ = 'legal_consents'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=False, index=True)
    subject_name = db.Column(db.String(100), nullable=False)
    accepted_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_now)
    version = db.Column(db.String(64), nullable=False)
    source = db.Column(db.String(40), nullable=False)
    terms_accepted = db.Column(db.Boolean, nullable=False)
    privacy_accepted = db.Column(db.Boolean, nullable=False)
    consent_accepted = db.Column(db.Boolean, nullable=False)
    adult_confirmed = db.Column(db.Boolean, nullable=False)
    document_snapshot = db.Column(db.JSON, nullable=False)
    document_sha256 = db.Column(db.String(64), nullable=False)

    def to_dict(self):
        return {
            'id': self.id,
            'version': self.version,
            'acceptedAt': _utc_iso(self.accepted_at),
            'source': self.source,
            'documentSha256': self.document_sha256,
        }


@event.listens_for(LegalConsent, 'before_update')
@event.listens_for(LegalConsent, 'before_delete')
def _legal_consent_is_immutable(_mapper, _connection, _target):
    raise ValueError('Legal consent evidence is append-only; use the retention maintenance process')


# ─────────────────────────────────────────────────────────────────────────────
#  Каталоги (минимум для P0; полные соц-модели — в P2)
# ─────────────────────────────────────────────────────────────────────────────
class Theme(db.Model):
    __tablename__ = 'themes'
    id = db.Column(db.String(16), primary_key=True)   # eco | elderly | ...
    label_ru = db.Column(db.String(60))
    label_kz = db.Column(db.String(60))
    tint = db.Column(db.String(9))
    ink = db.Column(db.String(9))

    def to_dict(self):
        return {'id': self.id, 'ru': self.label_ru, 'kz': self.label_kz,
                'tint': self.tint, 'ink': self.ink}


class City(db.Model):
    __tablename__ = 'cities'
    id = db.Column(db.String(3), primary_key=True)    # ast | alm | ...
    name_ru = db.Column(db.String(60))
    name_kz = db.Column(db.String(60))
    map_x = db.Column(db.Float)
    map_y = db.Column(db.Float)

    def to_dict(self, active=None, vol=None):
        d = {'id': self.id, 'ru': self.name_ru, 'kz': self.name_kz,
             'x': self.map_x, 'y': self.map_y}
        if active is not None:
            d['active'] = active
        if vol is not None:
            d['vol'] = vol
        return d


# ─────────────────────────────────────────────────────────────────────────────
#  Ядро: Сбор + Явка
# ─────────────────────────────────────────────────────────────────────────────
class Gathering(db.Model):
    __tablename__ = 'gatherings'
    __table_args__ = (
        db.Index('ix_gatherings_status_starts_id', 'status', 'starts_at', 'id'),
        db.Index('ix_gatherings_city_status_starts', 'city_id', 'status', 'starts_at'),
    )
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(12), unique=True, index=True, nullable=False)
    owner_id = db.Column(db.Integer, db.ForeignKey('users.id'), index=True, nullable=False)
    org_id = db.Column(db.Integer, db.ForeignKey('orgs.id'), nullable=True)
    university_id = db.Column(db.Integer, db.ForeignKey('universities.id'), nullable=True, index=True)
    city_id = db.Column(db.String(3), db.ForeignKey('cities.id'), nullable=True)
    theme = db.Column(db.String(16), db.ForeignKey('themes.id'), nullable=True)

    title_ru = db.Column(db.String(200))
    title_kz = db.Column(db.String(200))
    place_ru = db.Column(db.String(200))
    place_kz = db.Column(db.String(200))
    starts_at = db.Column(db.DateTime(timezone=True))
    format = db.Column(db.String(4), default='one')       # one | reg
    needed = db.Column(db.Integer, default=20)
    status = db.Column(db.String(8), default='pending')   # pending (на модерации) | open | done | deleted | rejected
    reject_reason = db.Column(db.String(400), nullable=True)  # причина отклонения модерацией (status='rejected')
    ctx = db.Column(db.Float, default=1.0)
    revision = db.Column(db.Integer, default=0)           # для delta-поллинга
    going_cache = db.Column(db.Integer, nullable=True)    # демо-события ленты без реального ростера
    image_url = db.Column(db.String(300), nullable=True)  # обложка события (внешний URL); None → цветная плашка темы

    created_at = db.Column(db.DateTime, default=_now)
    finalized_at = db.Column(db.DateTime)

    owner = db.relationship('User', foreign_keys=[owner_id])
    participants = db.relationship('Participant', back_populates='gathering',
                                   cascade='all, delete-orphan', lazy='selectin')
    coordinators = db.relationship('GatheringCoordinator', back_populates='gathering',
                                   cascade='all, delete-orphan')
    roles = db.relationship('GatheringRole', back_populates='gathering',
                            cascade='all, delete-orphan', lazy='selectin',
                            order_by='GatheringRole.sort')

    def bump(self):
        self.revision = (self.revision or 0) + 1


class University(db.Model):
    __tablename__ = 'universities'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(300), nullable=False, unique=True)
    name_kz = db.Column(db.String(300), nullable=True)
    city = db.Column(db.String(100), nullable=False)
    about = db.Column(db.String(2000), nullable=True)
    website = db.Column(db.String(300), nullable=True)
    image_url = db.Column(db.String(300), nullable=True)   # обложка сообщества вуза
    logo_url = db.Column(db.String(300), nullable=True)    # логотип вуза (квадратная плитка)
    manager_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    microsoft_tenant_id = db.Column(db.String(36), nullable=True)
    email_domains = db.Column(db.JSON, nullable=True)


class UniversityMembership(db.Model):
    __tablename__ = 'university_memberships'
    __table_args__ = (db.UniqueConstraint('university_id', 'user_id', name='uq_university_member'),
                     db.UniqueConstraint('university_id', 'microsoft_oid', name='uq_university_microsoft_account'))
    id = db.Column(db.Integer, primary_key=True)
    university_id = db.Column(db.Integer, db.ForeignKey('universities.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    full_name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(32), nullable=False)
    status = db.Column(db.String(16), nullable=False, default='pending')
    student_card = db.Column(db.LargeBinary, nullable=True)
    student_card_mime = db.Column(db.String(40), nullable=True)
    verification_method = db.Column(db.String(16), nullable=False, default='student_card')
    microsoft_oid = db.Column(db.String(36), nullable=True)
    verified_email = db.Column(db.String(254), nullable=True)
    rejection_reason = db.Column(db.String(400), nullable=True)
    created_at = db.Column(db.DateTime, default=_now, nullable=False)
    decided_at = db.Column(db.DateTime, nullable=True)
    decided_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)


class UniversityMicrosoftState(db.Model):
    __tablename__ = 'university_microsoft_states'
    id = db.Column(db.String(64), primary_key=True)
    university_id = db.Column(db.Integer, db.ForeignKey('universities.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    nonce = db.Column(db.String(64), nullable=False)
    verifier = db.Column(db.String(128), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)


class ReviewSubmission(db.Model):
    """Immutable input version; independent of mutable domain rows and their deletion."""
    __tablename__ = 'review_submissions'
    __table_args__ = (db.UniqueConstraint('kind', 'source_id', 'revision', name='uq_review_submission_revision'),)
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(32), nullable=False, index=True)
    source_id = db.Column(db.Integer, nullable=False, index=True)
    revision = db.Column(db.Integer, nullable=False)
    applicant_id = db.Column(db.Integer, nullable=True, index=True)
    schema_version = db.Column(db.Integer, nullable=False, default=1)
    form_version = db.Column(db.Integer, nullable=False, default=1)
    origin = db.Column(db.String(24), nullable=False)
    input_digest = db.Column(db.String(64), nullable=False)
    snapshot = db.Column(db.JSON, nullable=False)
    details = db.Column(db.JSON, nullable=False)
    applicant_context = db.Column(db.JSON, nullable=False)
    submitted_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_now)
    captured_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_now)


class ReviewDecision(db.Model):
    """Append-only labeling evidence. Outcomes never become input features."""
    __tablename__ = 'review_decisions'
    id = db.Column(db.Integer, primary_key=True)
    submission_id = db.Column(db.Integer, db.ForeignKey('review_submissions.id'), nullable=False, index=True)
    submission = db.relationship('ReviewSubmission')
    outcome = db.Column(db.String(32), nullable=False)
    actor_type = db.Column(db.String(24), nullable=False)
    reviewer_id = db.Column(db.Integer, nullable=True)
    reason_code = db.Column(db.String(40), nullable=False)
    note = db.Column(db.String(2000), nullable=True)
    certainty = db.Column(db.String(24), nullable=False)
    checks = db.Column(db.JSON, nullable=False)
    taxonomy_version = db.Column(db.Integer, nullable=False, default=1)
    reviewed_revision = db.Column(db.Integer, nullable=True)
    decided_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_now)


@event.listens_for(ReviewSubmission, 'before_update')
@event.listens_for(ReviewSubmission, 'before_delete')
@event.listens_for(ReviewDecision, 'before_update')
@event.listens_for(ReviewDecision, 'before_delete')
def _review_evidence_is_immutable(_mapper, _connection, _target):
    raise ValueError('Review evidence is append-only')


class GatheringCoordinator(db.Model):
    __tablename__ = 'gathering_coordinators'
    id = db.Column(db.Integer, primary_key=True)
    gathering_id = db.Column(db.Integer, db.ForeignKey('gatherings.id', ondelete='CASCADE'), index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), index=True)
    role = db.Column(db.String(8), default='owner')       # owner | cocoord
    gathering = db.relationship('Gathering', back_populates='coordinators')
    __table_args__ = (db.UniqueConstraint('gathering_id', 'user_id', name='uq_gcoord'),)


class GatheringRole(db.Model):
    """Роль-слот на КОНКРЕТНОМ сборе: «Раздача еды — 5 мест».

    Отдельная таблица, а не строковая колонка у участника, по трём причинам: роль
    переименовывают («Фото» → «Фото и видео») — при строке пришлось бы делать UPDATE по
    тексту; у роли есть собственная вместимость и порядок; и занятость надо честно считать
    по ростеру («занято 3 из 5»), а не хранить рядом второй счётчик, который разъедется с
    ростером при первом же remove_participant (ровно как going_cache у демо-событий).

    Продуктовый смысл шире, чем «поле»: флаг newbie отвечает на страх новичка «а что я там
    буду делать, я же ничего не умею» — в списке волонтёра такие роли идут первыми, пока у
    человека нет ни одного посещённого сбора.
    """
    __tablename__ = 'gathering_roles'
    id = db.Column(db.Integer, primary_key=True)
    gathering_id = db.Column(db.Integer, db.ForeignKey('gatherings.id', ondelete='CASCADE'),
                             index=True, nullable=False)

    title_ru = db.Column(db.String(ROLE_TITLE_MAX), nullable=False)
    # Форма ролей одноязычная — KZ зеркалим из RU, как title_kz/place_kz у самого сбора.
    title_kz = db.Column(db.String(ROLE_TITLE_MAX), nullable=False)
    capacity = db.Column(db.Integer, default=1)           # 0 = без ограничения, роль никогда не «занята»
    newbie = db.Column(db.Boolean, default=False)         # «можно без опыта»
    preset = db.Column(db.String(24), nullable=True)      # 'eco:photo' из ROLE_PRESETS (lib/data.js); None у своей роли
    sort = db.Column(db.Integer, default=0)               # порядок в списке; пишется индексом входного массива
    created_at = db.Column(db.DateTime, default=_now)

    gathering = db.relationship('Gathering', back_populates='roles')

    __table_args__ = (
        # Два «Фотографа» в одном списке — это не фича, а двойной тап по чипу пресета.
        db.UniqueConstraint('gathering_id', 'title_ru', name='uq_grole_title'),
    )


class Participant(db.Model):
    __tablename__ = 'participants'
    id = db.Column(db.Integer, primary_key=True)
    gathering_id = db.Column(db.Integer, db.ForeignKey('gatherings.id', ondelete='CASCADE'),
                             index=True, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)

    name = db.Column(db.String(100))
    phone = db.Column(db.String(32), nullable=True)       # PII — только координатору
    answer = db.Column(db.String(5), nullable=True)       # yes | maybe | no
    presence = db.Column(db.String(6), nullable=True)     # came | missed
    is_guest = db.Column(db.Boolean, default=False)
    client_mark_id = db.Column(db.String(64), nullable=True, index=True)  # идемпотентность офлайн-синка

    # Роль на этом сборе. Nullable обязателен: walk-in гости, офлайн-очередь и все записи,
    # сделанные до появления фичи, роли не имеют — «без роли» это легальная строка ростера,
    # а не ошибка. Связь-relationship намеренно НЕ заводим: PRAGMA foreign_keys в проекте
    # нигде не включается, поэтому ondelete='SET NULL' на SQLite не срабатывает и осиротевший
    # role_id физически возможен — part.role падал бы AttributeError на каждом запросе
    # ростера. Роль резолвится по словарю из gathering.roles (см. utils/serializers.py).
    role_id = db.Column(db.Integer, db.ForeignKey('gathering_roles.id', ondelete='SET NULL'),
                        nullable=True, index=True)

    role_ids = db.Column(db.JSON, nullable=True)
    confirmed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    # snapshot истории на момент RSVP (для воспроизводимости и гостей без user)
    hist_total_at_rsvp = db.Column(db.Integer, default=0)
    hist_came_at_rsvp = db.Column(db.Integer, default=0)

    answered_at = db.Column(db.DateTime)
    checked_in_at = db.Column(db.DateTime)
    updated_at = db.Column(db.DateTime, default=_now, onupdate=_now)

    gathering = db.relationship('Gathering', back_populates='participants')
    user = db.relationship('User', foreign_keys=[user_id])

    __table_args__ = (
        db.UniqueConstraint('gathering_id', 'user_id', name='uq_participant_user'),
        db.Index('ix_participant_poll', 'gathering_id', 'updated_at'),
    )

    @property
    def history(self):
        """{total, came} — живое из User.trust_* если привязан, иначе snapshot."""
        if self.user_id and self.user is not None:
            return {'total': self.user.trust_total or 0, 'came': self.user.trust_came or 0}
        return {'total': self.hist_total_at_rsvp or 0, 'came': self.hist_came_at_rsvp or 0}


ROLE_REQUEST_STATUSES = ('pending', 'approved', 'declined')


class RoleRequest(db.Model):
    """Заявка волонтёра на роль организатора — единственный путь vol → coord.

    Появилась вместе с запретом волонтёру создавать сборы: раньше роль повышалась
    молча при создании первого сбора, теперь повышает АДМИН, осознанно и с историей.

    Отдельная таблица, а не поле у User, ровно по трём причинам: заявку можно отклонить
    и подать заново (нужна история, а не последнее состояние); у решения есть автор и
    время (decided_by/decided_at — как resolved_by у Report); и очередь модерации должна
    уметь показать заявки, которые уже разобрали.

    Уникальности по user_id НЕТ намеренно: отклонённая заявка остаётся в истории, а
    человек подаёт новую. «Не больше одной незакрытой» держит роут (platform.py):
    частичный уникальный индекс по status на SQLite непереносим.
    """
    __tablename__ = 'role_requests'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), index=True, nullable=False)
    # Куда просится: 'coord' | 'org' (подмножество USER_ROLES — ORGANIZER_ROLES).
    # Храним запрошенную роль, а не подразумеваем 'coord': апрув должен выдать ровно то,
    # что человек просил и что админ видел в очереди.
    requested_role = db.Column(db.String(8), default='coord', nullable=False)
    message = db.Column(db.Text, nullable=True)             # «зачем» — от заявителя
    status = db.Column(db.String(10), default='pending')    # pending | approved | declined
    reject_reason = db.Column(db.String(400), nullable=True)
    decided_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    decided_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=_now)

    user = db.relationship('User', foreign_keys=[user_id])

    __table_args__ = (db.Index('ix_role_request_status', 'status', 'created_at'),)


class AttendanceRecord(db.Model):
    """Неизменяемый журнал явки — источник истины для обучения trust."""
    __tablename__ = 'attendance_records'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), index=True, nullable=True)
    gathering_id = db.Column(db.Integer, db.ForeignKey('gatherings.id'), index=True)
    answer = db.Column(db.String(5))
    presence = db.Column(db.String(6))                    # came | missed
    hours_credited = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=_now)
    __table_args__ = (db.UniqueConstraint('user_id', 'gathering_id', name='uq_attendance'),)


class ForecastParams(db.Model):
    """Синглтон-конфиг модели прогноза (id=1). Чтобы BASE/ALPHA можно было
    пере-оценивать на реальных данных, а не хардкодить."""
    __tablename__ = 'forecast_params'
    id = db.Column(db.Integer, primary_key=True)
    alpha = db.Column(db.Float, default=3.0)
    base_yes = db.Column(db.Float, default=0.62)
    base_maybe = db.Column(db.Float, default=0.24)
    base_no = db.Column(db.Float, default=0.02)
    p_min = db.Column(db.Float, default=0.02)
    p_max = db.Column(db.Float, default=0.98)
    sigma_k = db.Column(db.Float, default=2.0)
    updated_at = db.Column(db.DateTime, default=_now, onupdate=_now)

    @classmethod
    def get(cls):
        row = db.session.get(cls, 1)
        if row is None:
            row = cls(id=1)
            db.session.add(row)
            db.session.commit()
        return row

    def base(self, answer):
        return {'yes': self.base_yes, 'maybe': self.base_maybe, 'no': self.base_no}.get(answer, self.base_no)


# ─────────────────────────────────────────────────────────────────────────────
#  P1: Уведомления, напоминания, бейджи
# ─────────────────────────────────────────────────────────────────────────────
class Notification(db.Model):
    __tablename__ = 'notifications'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), index=True, nullable=False)
    type = db.Column(db.String(10))                       # answer|reminder|badge|event|system
    text_ru = db.Column(db.String(300))
    text_kz = db.Column(db.String(300))
    read = db.Column(db.Boolean, default=False)
    read_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=_now)
    __table_args__ = (db.Index('ix_notif_user_read', 'user_id', 'read', 'created_at'),)

    def to_dict(self):
        return {
            'id': self.id, 'type': self.type,
            'ru': self.text_ru, 'kz': self.text_kz,
            'read': self.read, 'created_at': _utc_iso(self.created_at),
        }


class Reminder(db.Model):
    __tablename__ = 'reminders'
    id = db.Column(db.Integer, primary_key=True)
    gathering_id = db.Column(db.Integer, db.ForeignKey('gatherings.id', ondelete='CASCADE'), index=True)
    sent_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    audience = db.Column(db.String(5), default='maybe')   # maybe | all
    text_ru = db.Column(db.String(300))
    text_kz = db.Column(db.String(300))
    recipient_count = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=_now)


class PushSubscription(db.Model):
    """Web-push подписка устройства (P3). Доставку web-push подключаем позже (pywebpush);
    пока принимаем и храним подписки, чтобы слой существовал."""
    __tablename__ = 'push_subscriptions'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), index=True, nullable=False)
    endpoint = db.Column(db.Text, nullable=False)
    p256dh = db.Column(db.String(255))
    auth = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=_now)
    __table_args__ = (db.UniqueConstraint('user_id', 'endpoint', name='uq_push_sub'),)


class Badge(db.Model):
    __tablename__ = 'badges'
    id = db.Column(db.String(16), primary_key=True)       # first|ten|reliable|eco|night|lead
    label_ru = db.Column(db.String(60))
    label_kz = db.Column(db.String(60))
    glyph = db.Column(db.String(8))

    def to_dict(self):
        return {'id': self.id, 'ru': self.label_ru, 'kz': self.label_kz, 'glyph': self.glyph}


class BadgeAward(db.Model):
    __tablename__ = 'badge_awards'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), index=True)
    badge_id = db.Column(db.String(16), db.ForeignKey('badges.id'))
    awarded_at = db.Column(db.DateTime, default=_now)
    __table_args__ = (db.UniqueConstraint('user_id', 'badge_id', name='uq_badge_award'),)


# ─────────────────────────────────────────────────────────────────────────────
#  P2a: Соц-платформа — НКО и подписки
# ─────────────────────────────────────────────────────────────────────────────
CONVO_ROLES = ('nko', 'coordinator')


class Org(db.Model):
    __tablename__ = 'orgs'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200))
    bin = db.Column(db.String(12), unique=True, nullable=True)
    registration = db.Column(db.JSON, nullable=True)
    cat = db.Column(db.String(16), db.ForeignKey('themes.id'))
    city_id = db.Column(db.String(3), db.ForeignKey('cities.id'), nullable=True)
    verified = db.Column(db.Boolean, default=False)
    about_ru = db.Column(db.Text)
    about_kz = db.Column(db.Text)
    contacts = db.Column(db.JSON, nullable=True)
    office_address = db.Column(db.String(500), nullable=True)
    map_url = db.Column(db.String(500), nullable=True)
    photos = db.Column(db.JSON, nullable=True)
    coordinators_public = db.Column(db.JSON, nullable=True)
    owner_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=_now)


# Закрытый раздел «Помощь». Только описание исторической схемы: оно сохраняет
# совместимость миграций и позволяет отвязать архив от удаляемых НКО/демо-юзеров.
# Новые кампании/взносы не создаются; публичных и административных use-case нет.
class LegacyCharityRequest(db.Model):
    __tablename__ = 'charity_requests'
    id = db.Column(db.Integer, primary_key=True)
    title_ru = db.Column(db.String(200))
    title_kz = db.Column(db.String(200))
    org_id = db.Column(db.Integer, db.ForeignKey('orgs.id'), nullable=True)
    city_id = db.Column(db.String(3), db.ForeignKey('cities.id'), nullable=True)
    kind = db.Column(db.String(6), default='money')       # money | items
    unit = db.Column(db.String(16))                       # ₸ | вещей | книг
    goal = db.Column(db.Integer, default=0)
    raised = db.Column(db.Integer, default=0)             # сервер-авторитетно
    image_url = db.Column(db.String(300), nullable=True)  # картинка сбора (внешний URL)
    created_at = db.Column(db.DateTime, default=_now)


class LegacyDonation(db.Model):
    __tablename__ = 'donations'
    id = db.Column(db.Integer, primary_key=True)
    charity_id = db.Column(db.Integer, db.ForeignKey('charity_requests.id'), index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    amount = db.Column(db.Integer, default=0)             # ₸ для money, количество для items
    created_at = db.Column(db.DateTime, default=_now)


class Follow(db.Model):
    __tablename__ = 'follows'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), index=True)
    org_id = db.Column(db.Integer, db.ForeignKey('orgs.id'), index=True)
    created_at = db.Column(db.DateTime, default=_now)
    __table_args__ = (db.UniqueConstraint('user_id', 'org_id', name='uq_follow'),)


# ─────────────────────────────────────────────────────────────────────────────
#  P2b: Сообщения
# ─────────────────────────────────────────────────────────────────────────────
class Conversation(db.Model):
    __tablename__ = 'conversations'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120))
    role = db.Column(db.String(12), default='nko')        # nko | coordinator
    created_at = db.Column(db.DateTime, default=_now)
    messages = db.relationship('Message', backref='conversation',
                               cascade='all, delete-orphan', lazy='selectin',
                               order_by='Message.created_at')
    members = db.relationship('ConversationMember', backref='conversation',
                              cascade='all, delete-orphan', lazy='selectin')


class ConversationMember(db.Model):
    __tablename__ = 'conversation_members'
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey('conversations.id', ondelete='CASCADE'), index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), index=True)
    last_read_message_id = db.Column(db.Integer, nullable=True)
    __table_args__ = (db.UniqueConstraint('conversation_id', 'user_id', name='uq_convo_member'),)


class Message(db.Model):
    __tablename__ = 'messages'
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey('conversations.id', ondelete='CASCADE'), index=True)
    sender_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    body = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=_now)


# ─────────────────────────────────────────────────────────────────────────────
#  P2b: Модерация (жалобы)
# ─────────────────────────────────────────────────────────────────────────────
REPORT_STATUSES = ('open', 'reviewing', 'resolved', 'dismissed')


class Report(db.Model):
    __tablename__ = 'reports'
    id = db.Column(db.Integer, primary_key=True)
    target_type = db.Column(db.String(12))                # event | profile | message | org
    target_id = db.Column(db.Integer, nullable=True)
    text_ru = db.Column(db.String(300))
    text_kz = db.Column(db.String(300))
    count = db.Column(db.Integer, default=1)              # число жалоб
    status = db.Column(db.String(12), default='open')     # open | reviewing | resolved | dismissed
    reason = db.Column(db.String(200), nullable=True)     # причина от заявителя
    reporter_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)  # кто подал (последний)
    resolved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    resolved_at = db.Column(db.DateTime, nullable=True)   # когда закрыта (для ср. времени реакции)
    created_at = db.Column(db.DateTime, default=_now)

    def to_dict(self):
        return {'id': self.id, 'targetType': self.target_type, 'targetId': self.target_id,
                'ru': self.text_ru, 'kz': self.text_kz, 'reason': self.reason,
                'count': self.count, 'status': self.status}


# ─────────────────────────────────────────────────────────────────────────────
#  P3: Заявки на событие (Application) — запрос волонтёра с апрувом организатора.
#  Заявка ≠ RSVP: RSVP (Participant) — мгновенный самозапис; заявка несёт скиллы
#  и сообщение и ждёт решения. При accept сервер создаёт Participant(answer='yes').
# ─────────────────────────────────────────────────────────────────────────────
APPLICATION_STATUSES = ('pending', 'accepted', 'declined')
APPLICATION_SKILLS = ('org', 'firstAid', 'driver', 'photo', 'heavy', 'kids', 'cook', 'media')


class Application(db.Model):
    __tablename__ = 'applications'
    id = db.Column(db.Integer, primary_key=True)
    gathering_id = db.Column(db.Integer, db.ForeignKey('gatherings.id', ondelete='CASCADE'),
                             index=True, nullable=False)
    applicant_id = db.Column(db.Integer, db.ForeignKey('users.id'), index=True, nullable=False)
    org_id = db.Column(db.Integer, db.ForeignKey('orgs.id'), nullable=True)

    skills = db.Column(db.JSON, nullable=True)            # ['org','photo',...] (ключи APPLICATION_SKILLS)
    message = db.Column(db.Text, nullable=True)           # одно поле (bi-lang — демо-роскошь, отдаём в оба)
    status = db.Column(db.String(10), default='pending')  # pending | accepted | declined

    # snapshot PII на момент подачи (как в Participant) — сервер заполняет из User
    name = db.Column(db.String(100))
    phone = db.Column(db.String(32), nullable=True)
    city_id = db.Column(db.String(3), db.ForeignKey('cities.id'), nullable=True)

    created_at = db.Column(db.DateTime, default=_now)
    decided_at = db.Column(db.DateTime)

    gathering = db.relationship('Gathering', foreign_keys=[gathering_id])
    applicant = db.relationship('User', foreign_keys=[applicant_id])

    __table_args__ = (
        db.UniqueConstraint('gathering_id', 'applicant_id', name='uq_application'),
    )


class OrgReview(db.Model):
    __tablename__ = 'org_reviews'
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, db.ForeignKey('orgs.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    rating = db.Column(db.Integer, nullable=False)
    text = db.Column(db.String(2000), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=_now)
    __table_args__ = (db.UniqueConstraint('org_id', 'user_id', name='uq_org_review'),)


class UploadedImage(db.Model):
    __tablename__ = 'uploaded_images'
    id = db.Column(db.String(32), primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    mime = db.Column(db.String(30), nullable=False)
    data = db.Column(db.LargeBinary, nullable=False)


class OrgApplication(db.Model):
    """Private, immutable submission. A public Org exists only after approval."""
    __tablename__ = 'org_applications'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    # Nullable reservations enforce one pending application per person and BIN.
    pending_user_id = db.Column(db.Integer, unique=True, nullable=True)
    pending_bin = db.Column(db.String(12), unique=True, nullable=True)
    data = db.Column(db.JSON, nullable=False)
    status = db.Column(db.String(16), nullable=False, default='pending', index=True)
    org_id = db.Column(db.Integer, db.ForeignKey('orgs.id', ondelete='SET NULL'), nullable=True)
    review_note = db.Column(db.Text, nullable=True)
    decided_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=_now)
    decided_at = db.Column(db.DateTime, nullable=True)
    __table_args__ = (db.CheckConstraint("status IN ('pending', 'approved', 'rejected')", name='ck_org_application_status'),)

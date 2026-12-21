from flask import Blueprint, request, jsonify, current_app
from flask_jwt_extended import create_access_token, create_refresh_token, jwt_required, get_jwt_identity, get_jwt, verify_jwt_in_request
from models import db, User, City, Theme, USER_ROLES
from services.legal import validate_legal_acceptance, validate_subject_name, record_legal_consent
from utils.decorators import rate_limit
from datetime import datetime, timedelta, timezone
import re

auth_bp = Blueprint('auth', __name__)


def validate_email(email):
    """Валидация email"""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return bool(re.match(pattern, email))


def validate_nickname(nickname):
    """Валидация никнейма: 3-20 символов, буквы, цифры, точки, подчёркивания, дефисы"""
    pattern = r'^[a-zA-Z0-9._-]{3,20}$'
    return bool(re.match(pattern, nickname))


def is_email(identifier):
    """Проверяет, является ли identifier email-ом"""
    return '@' in identifier and '.' in identifier


def make_tokens(user):
    """Создать пару access/refresh токенов для пользователя"""
    access_token = create_access_token(
        identity=str(user.id),
        additional_claims={
            'user_type': user.user_type,
            'email': user.email,
            'nickname': user.nickname,
            'full_name': user.full_name,
        }
    )
    refresh_token = create_refresh_token(identity=str(user.id))
    return access_token, refresh_token


@auth_bp.route('/register', methods=['POST'])
@rate_limit(5, 60)
@jwt_required(optional=True)
def register():
    """Регистрация пользователя по email или nickname"""
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        return jsonify({'error': 'Данные не предоставлены'}), 400

    for key in ('email', 'nickname', 'password', 'full_name', 'identifier', 'phone'):
        if key in data and data[key] is not None and not isinstance(data[key], str):
            return jsonify({'error': f'Поле {key} должно быть строкой'}), 400

    # Поля (email или nickname - хотя бы одно обязательно)
    email = data.get('email', '').strip().lower() if data.get('email') else None
    nickname = data.get('nickname', '').strip() if data.get('nickname') else None
    password = data.get('password', '')
    full_name = data.get('full_name', '').strip() if data.get('full_name') else ''

    # Поддержка identifier (определяем email это или nickname)
    identifier = data.get('identifier', '').strip() if data.get('identifier') else None
    if identifier and not email and not nickname:
        if is_email(identifier):
            email = identifier.lower()
        else:
            nickname = identifier

    if not email and not nickname:
        return jsonify({'error': 'Укажите email или nickname'}), 400

    if not password:
        return jsonify({'error': 'Пароль обязателен'}), 400

    if email and not validate_email(email):
        return jsonify({'error': 'Неверный формат email'}), 400

    if nickname and not validate_nickname(nickname):
        return jsonify({'error': 'Nickname должен содержать 3-20 символов (буквы, цифры, точки, подчёркивания, дефисы)'}), 400

    if len(password) < 6:
        return jsonify({'error': 'Пароль должен содержать минимум 6 символов'}), 400

    if email and User.query.filter_by(email=email).first():
        return jsonify({'error': 'Пользователь с таким email уже существует'}), 400

    if nickname and User.query.filter(db.func.lower(User.nickname) == nickname.lower()).first():
        return jsonify({'error': 'Пользователь с таким nickname уже существует'}), 400

    snapshot, legal_error = validate_legal_acceptance(data)
    if legal_error:
        return legal_error
    name_error = validate_subject_name(full_name)
    if name_error:
        return name_error
    role = data.get('role')
    if role is not None and (not isinstance(role, str) or role not in USER_ROLES):
        return jsonify({'error': 'Недопустимая роль'}), 400
    city_id = data.get('cityId')
    if city_id is not None and not isinstance(city_id, str):
        return jsonify({'error': 'Город должен быть строковым идентификатором'}), 400
    if city_id and db.session.get(City, city_id) is None:
        return jsonify({'error': 'Город не найден'}), 400
    if len((data.get('phone') or '').strip()) > 32:
        return jsonify({'error': 'Телефон должен содержать не более 32 символов'}), 400
    interests = None
    if 'interests' in data:
        if not isinstance(data['interests'], list):
            return jsonify({'error': 'Интересы должны быть списком'}), 400
        valid_interests = {theme.id for theme in Theme.query.all()}
        interests = list(dict.fromkeys(x for x in data['interests'] if isinstance(x, str) and x in valid_interests))[:4]

    try:
        import secrets
        # Апгрейд device-личности до аккаунта: если запрос пришёл с известным X-Device-Id,
        # у которого ещё нет пароля — навешиваем email/пароль на ту же строку (сохраняем
        # trust/историю/часы), а не плодим второго пользователя.
        device_id = request.headers.get('X-Device-Id')
        user = None
        if device_id:
            existing = User.query.filter_by(device_id=device_id).first()
            if existing is not None and not existing.has_account:
                verify_jwt_in_request()
                if str(existing.id) != get_jwt_identity() or not existing.is_active:
                    return jsonify({'error': 'Требуется действующая сессия владельца'}), 403
                user = existing
                user.email = email
                user.nickname = nickname
                if full_name:
                    user.full_name = full_name
                elif not (user.full_name or '').strip():
                    user.full_name = nickname or (email.split('@')[0] if email else None)

        if user is None:
            user = User(
                email=email,
                nickname=nickname,
                full_name=full_name or nickname or (email.split('@')[0] if email else None),
                user_type='user',
                is_active=True,
            )
            db.session.add(user)

        from services.role_requests import request_organizer_role
        role_request = request_organizer_role(user, 'vol' if role == 'org' else role)
        if 'phone' in data:
            user.phone = (data.get('phone') or '').strip() or None
        if 'cityId' in data:
            user.city_id = city_id or None
        if interests is not None:
            user.interests = interests
        user.is_active = True
        user.is_verified = False
        user.verification_token = secrets.token_urlsafe(24) if email else None
        user.last_login = datetime.now(timezone.utc)
        from services.security import revoke_user
        if user.id is not None:
            revoke_user(user)
        user.set_password(password)
        consent = record_legal_consent(user, snapshot, 'auth.register')
        db.session.commit()

        # письмо-подтверждение (в dev без SMTP — только лог; флоу verify-email становится достижим)
        if email and user.verification_token:
            try:
                from flask import current_app
                from services.email import send_email
                link = f"{current_app.config['FRONTEND_URL']}/verify-email?token={user.verification_token}"
                send_email(email, 'Подтверждение email erik',
                           f'Подтвердите адрес, перейдя по ссылке:\n{link}')
            except Exception:
                pass  # почта не должна ломать регистрацию

        access_token, refresh_token = make_tokens(user)

        from utils.serializers import serialize_role_request
        return jsonify({
            'user': user.to_dict(include_sensitive=True),
            'access_token': access_token,
            'refresh_token': refresh_token,
            'legalConsent': consent.to_dict(),
            'roleRequest': serialize_role_request(role_request, user) if role_request else None,
        }), 201

    except Exception as e:
        db.session.rollback()
        from flask_jwt_extended.exceptions import JWTExtendedException
        if isinstance(e, JWTExtendedException):
            raise
        from flask import current_app
        current_app.logger.error('Registration transaction failed (%s)', type(e).__name__)
        return jsonify({'error': 'Ошибка при создании аккаунта'}), 500


@auth_bp.route('/login', methods=['POST'])
@rate_limit(10, 60)
@rate_limit(30, 900, by_account=True)
def login():
    """Вход пользователя по email, nickname или identifier"""
    data = request.get_json()

    if not data or not data.get('password'):
        return jsonify({'error': 'Заполните все поля'}), 400

    password = data.get('password', '')

    identifier = data.get('identifier', '').strip().lower() if data.get('identifier') else ''
    email = data.get('email', '').strip().lower() if data.get('email') else ''
    nickname = data.get('nickname', '').strip().lower() if data.get('nickname') else ''

    user = None

    if identifier:
        if is_email(identifier):
            user = User.query.filter_by(email=identifier, is_active=True).first()
        else:
            user = User.query.filter(
                db.func.lower(User.nickname) == identifier,
                User.is_active == True
            ).first()
    elif email:
        user = User.query.filter_by(email=email, is_active=True).first()
    elif nickname:
        user = User.query.filter(
            db.func.lower(User.nickname) == nickname,
            User.is_active == True
        ).first()
    else:
        return jsonify({'error': 'Укажите email, nickname или identifier'}), 400

    if not user or not user.check_password(password):
        return jsonify({'error': 'Неверные данные для входа'}), 401

    import os
    if (os.environ.get('FLASK_ENV') == 'production' and user.user_type == 'admin'
            and password == 'admin123'):
        return jsonify({'error': 'Неверные данные для входа'}), 401

    try:
        user.last_login = datetime.now(timezone.utc)
        db.session.commit()

        access_token, refresh_token = make_tokens(user)

        return jsonify({
            'user': user.to_dict(include_sensitive=True),
            'access_token': access_token,
            'refresh_token': refresh_token
        })
    except Exception as e:
        db.session.rollback()
        print(f'Ошибка входа: {e}')
        return jsonify({'error': 'Ошибка при входе'}), 500


@auth_bp.route('/demo', methods=['GET'])
def demo_personas():
    """Список демо-личностей для кнопок на странице входа. enabled=false — кнопок нет."""
    from services.demo import demo_enabled, public_personas
    if not demo_enabled():
        return jsonify({'enabled': False, 'personas': []})
    return jsonify({'enabled': True, 'personas': public_personas()})


@auth_bp.route('/demo', methods=['POST'])
@rate_limit(30, 60)
def demo_login():
    """Вход за засеянную демо-личность без пароля. Только при DEMO_MODE=1."""
    from services.demo import demo_enabled, persona_user
    if not demo_enabled():
        return jsonify({'error': 'Демо-вход отключён'}), 403
    data = request.get_json(silent=True)
    user = persona_user(data.get('persona') if isinstance(data, dict) else None)
    if user is None:
        return jsonify({'error': 'Демо-профиль не найден — запустите flask seed-demo',
                        'errorKz': 'Демо-профиль табылмады — flask seed-demo іске қосыңыз'}), 404
    user.last_login = datetime.now(timezone.utc)
    db.session.commit()
    access_token, refresh_token = make_tokens(user)
    return jsonify({'user': user.to_dict(include_sensitive=True),
                    'access_token': access_token, 'refresh_token': refresh_token})


@auth_bp.route('/refresh', methods=['POST'])
@jwt_required(refresh=True)
def refresh():
    """Обновление токена"""
    try:
        current_user_id = int(get_jwt_identity())
        user = User.query.filter_by(id=current_user_id).populate_existing().with_for_update().first()
        if user is not None and get_jwt().get('ver') != user.token_version:
            return jsonify({'error': 'Сессия завершена'}), 401

        if not user or not user.is_active:
            return jsonify({'error': 'Пользователь не найден'}), 404

        from models import UsedRefreshToken
        from sqlalchemy.exc import IntegrityError
        import time
        UsedRefreshToken.query.filter(UsedRefreshToken.expires_at < int(time.time())).delete()
        payload = get_jwt()
        db.session.add(UsedRefreshToken(jti=payload['jti'], expires_at=payload['exp']))
        new_access_token, new_refresh_token = make_tokens(user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return jsonify({'error': 'Refresh-токен уже использован'}), 401

        return jsonify({
            'access_token': new_access_token,
            'refresh_token': new_refresh_token,
            'message': 'Токен обновлен'
        })

    except Exception as e:
        print(f'Ошибка обновления токена: {e}')
        return jsonify({'error': 'Ошибка обновления токена'}), 500


@auth_bp.route('/me', methods=['GET'])
@jwt_required()
def get_current_user():
    """Получить данные текущего пользователя"""
    try:
        user_id = int(get_jwt_identity())
        user = db.session.get(User, user_id)

        if not user or not user.is_active:
            return jsonify({'error': 'Пользователь не найден'}), 404

        return jsonify({
            'data': {
                'user': user.to_dict(include_sensitive=True)
            }
        })

    except Exception as e:
        print(f'Ошибка получения пользователя: {e}')
        return jsonify({'error': 'Ошибка получения данных пользователя'}), 500


@auth_bp.route('/profile', methods=['PUT'])
@jwt_required()
def update_profile():
    """Обновление профиля пользователя"""
    try:
        user_id = int(get_jwt_identity())
        user = db.session.get(User, user_id)

        if not user or not user.is_active:
            return jsonify({'error': 'Пользователь не найден'}), 404

        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not data:
            return jsonify({'error': 'Данные не предоставлены'}), 400
        for key in ('full_name', 'nickname'):
            if data.get(key) is not None and not isinstance(data[key], str):
                return jsonify({'error': f'Поле {key} должно быть строкой'}), 400

        snapshot = None
        if not user.has_profile and not user.has_account and (data.get('full_name') or data.get('nickname')):
            snapshot, legal_error = validate_legal_acceptance(data)
            if legal_error:
                return legal_error
            name_error = validate_subject_name(data.get('full_name'))
            if name_error:
                return name_error

        # Validate all fields before mutating: a nickname lookup autoflushes the
        # session and must not leave a partially filled profile on validation errors.
        new_nickname = None
        if 'nickname' in data and data['nickname']:
            new_nickname = data['nickname'].strip()
            if not validate_nickname(new_nickname):
                return jsonify({'error': 'Nickname должен содержать 3-20 символов (буквы, цифры, точки, подчёркивания, дефисы)'}), 400
            existing = User.query.filter(
                db.func.lower(User.nickname) == new_nickname.lower(),
                User.id != user.id
            ).first()
            if existing:
                return jsonify({'error': 'Этот nickname уже занят'}), 400

        if data.get('full_name'):
            user.full_name = data['full_name'].strip()
        if new_nickname is not None:
            user.nickname = new_nickname
        if snapshot:
            record_legal_consent(user, snapshot, 'auth.profile')
        db.session.commit()

        return jsonify({
            'data': {
                'user': user.to_dict(include_sensitive=True)
            }
        })

    except Exception as e:
        db.session.rollback()
        print(f'Ошибка обновления профиля: {e}')
        return jsonify({'error': 'Ошибка при обновлении профиля'}), 500


@auth_bp.route('/change-password', methods=['POST'])
@jwt_required()
def change_password():
    """Смена пароля"""
    try:
        user_id = int(get_jwt_identity())
        user = db.session.get(User, user_id)

        if not user or not user.is_active:
            return jsonify({'error': 'Пользователь не найден'}), 404

        data = request.get_json()
        if not data or not data.get('current_password') or not data.get('new_password'):
            return jsonify({'error': 'Необходимы текущий и новый пароль'}), 400

        if not user.check_password(data['current_password']):
            return jsonify({'error': 'Неверный текущий пароль'}), 400

        if len(data['new_password']) < 6:
            return jsonify({'error': 'Новый пароль должен содержать минимум 6 символов'}), 400

        from services.security import revoke_user
        revoke_user(user)
        user.set_password(data['new_password'])
        db.session.commit()

        return jsonify({'message': 'Пароль успешно изменен'})

    except Exception as e:
        db.session.rollback()
        print(f'Ошибка смены пароля: {e}')
        return jsonify({'error': 'Ошибка при смене пароля'}), 500


@auth_bp.route('/forgot-password', methods=['POST'])
@rate_limit(5, 60)
@rate_limit(5, 3600, by_account=True)
def forgot_password():
    """Восстановление пароля"""
    import os
    from services.email import is_configured
    # Same response for every address; do not generate unusable reset tokens.
    if os.environ.get('FLASK_ENV') == 'production' and not is_configured():
        return jsonify({'error': 'Восстановление пароля недоступно: отправка писем ещё не настроена.',
                        'code': 'email_unavailable'}), 503
    data = request.get_json()

    if not data or not data.get('email'):
        return jsonify({'error': 'Email обязателен'}), 400

    user = User.query.filter_by(email=data['email'].lower(), is_active=True).first()

    if not user:
        # Не сообщаем о том, что пользователь не найден (безопасность)
        return jsonify({'message': 'Если пользователь с таким email существует, инструкции отправлены на почту'})

    try:
        import os
        import secrets
        from flask import current_app
        from services.email import send_email, is_configured

        reset_token = secrets.token_urlsafe(32)
        user.reset_token = reset_token
        user.reset_token_expires = datetime.now(timezone.utc) + timedelta(hours=1)
        db.session.commit()

        link = f"{current_app.config['FRONTEND_URL']}/reset-password?token={reset_token}"
        send_email(
            user.email,
            'Сброс пароля erik',
            f'Чтобы задать новый пароль, перейдите по ссылке (действует 1 час):\n{link}\n\n'
            f'Если вы не запрашивали сброс — просто игнорируйте это письмо.',
        )

        resp = {'message': 'Если пользователь с таким email существует, инструкции отправлены на почту'}
        # dev (без SMTP и не прод): отдаём токен/ссылку, чтобы флоу был проходим без почты
        if not is_configured() and os.environ.get('FLASK_ENV') != 'production':
            resp['dev_reset_token'] = reset_token
            resp['dev_reset_link'] = link
        return jsonify(resp)

    except Exception as e:
        db.session.rollback()
        print(f'Ошибка восстановления пароля: {e}')
        return jsonify({'error': 'Ошибка при отправке инструкций'}), 500


@auth_bp.route('/reset-password', methods=['POST'])
def reset_password():
    """Сброс пароля по токену"""
    data = request.get_json()

    if not data or not data.get('token') or not data.get('password'):
        return jsonify({'error': 'Токен и новый пароль обязательны'}), 400

    user = User.query.filter_by(reset_token=data['token']).first()

    if not user or not user.reset_token_expires or user.reset_token_expires.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        return jsonify({'error': 'Недействительный или истекший токен'}), 400

    if len(data['password']) < 6:
        return jsonify({'error': 'Пароль должен содержать минимум 6 символов'}), 400

    try:
        from services.security import revoke_user
        revoke_user(user)
        user.set_password(data['password'])
        user.reset_token = None
        user.reset_token_expires = None

        db.session.commit()

        return jsonify({'message': 'Пароль успешно изменен'})

    except Exception as e:
        db.session.rollback()
        print(f'Ошибка сброса пароля: {e}')
        return jsonify({'error': 'Ошибка при смене пароля'}), 500


@auth_bp.route('/verify-email', methods=['POST'])
def verify_email():
    """Верификация email"""
    data = request.get_json()

    if not data or not data.get('token'):
        return jsonify({'error': 'Токен верификации обязателен'}), 400

    user = User.query.filter_by(verification_token=data['token']).first()

    if not user:
        return jsonify({'error': 'Недействительный токен верификации'}), 400

    try:
        user.is_verified = True
        user.verification_token = None

        db.session.commit()

        return jsonify({'message': 'Email успешно подтвержден'})

    except Exception as e:
        db.session.rollback()
        print(f'Ошибка верификации email: {e}')
        return jsonify({'error': 'Ошибка при подтверждении email'}), 500


@auth_bp.route('/deactivate', methods=['POST'])
@jwt_required()
def deactivate_account():
    """Деактивация аккаунта"""
    try:
        user_id = int(get_jwt_identity())
        user = db.session.get(User, user_id)

        if not user:
            return jsonify({'error': 'Пользователь не найден'}), 404

        data = request.get_json(silent=True) or {}
        # Аккаунт (email/пароль) требует подтверждения паролем; device-личность без пароля
        # деактивируется по валидному JWT (подтверждать нечем).
        if user.password_hash:
            if not data.get('password'):
                return jsonify({'error': 'Подтверждение паролем обязательно'}), 400
            if not user.check_password(data['password']):
                return jsonify({'error': 'Неверный пароль'}), 400

        user.is_active = False
        db.session.commit()

        return jsonify({'message': 'Аккаунт деактивирован'})

    except Exception as e:
        db.session.rollback()
        print(f'Ошибка деактивации аккаунта: {e}')
        return jsonify({'error': 'Ошибка при деактивации аккаунта'}), 500


@auth_bp.route('/deactivate', methods=['DELETE'])
@jwt_required()
def delete_account():
    """Удаление аккаунта"""
    try:
        user_id = int(get_jwt_identity())
        user = db.session.get(User, user_id)

        if not user:
            return jsonify({'error': 'Пользователь не найден'}), 404

        db.session.delete(user)
        db.session.commit()

        return jsonify({'message': 'Аккаунт удален'})

    except Exception as e:
        db.session.rollback()
        print(f'Ошибка удаления аккаунта: {e}')
        return jsonify({'error': 'Ошибка при удалении аккаунта'}), 500

"""Демо-личности для презентации: быстрый вход без пароля.

Работает только при DEMO_MODE=1 (config.Config.DEMO_MODE). Личности заводит сид
(`flask seed-demo`), здесь их никто не создаёт: если сида не было, вход честно
отвечает 404, а не плодит пустых пользователей.
"""
from flask import current_app

from models import User

# Порядок = порядок кнопок на странице входа.
PERSONAS = {
    'volunteer': {
        'device': 'demo-vol', 'to': '/feed', 'icon': 'users',
        'label': 'Волонтёр', 'labelKz': 'Ерікті',
        'hint': 'Аружан · студентка AITU', 'hintKz': 'Аружан · AITU студенті',
    },
    'coordinator': {
        'device': 'demo-coord', 'to': '/manage', 'icon': 'calendar',
        'label': 'Координатор', 'labelKz': 'Үйлестіруші',
        'hint': 'Асхат · сборы и вуз AITU', 'hintKz': 'Асхат · жиындар және AITU',
    },
    'org': {
        'device': 'demo-org1', 'to': '/manage', 'icon': 'shield',
        'label': 'НКО', 'labelKz': 'ҮЕҰ',
        'hint': '«Чистый двор»', 'hintKz': '«Чистый двор»',
    },
    'admin': {
        'device': 'demo-admin', 'to': '/admin', 'icon': 'lock',
        'label': 'Администратор', 'labelKz': 'Әкімші',
        'hint': 'Модерация платформы', 'hintKz': 'Платформа модерациясы',
    },
}


def demo_enabled():
    return bool(current_app.config.get('DEMO_MODE'))


def public_personas():
    return [{'key': key, **{k: v for k, v in p.items() if k != 'device'}}
            for key, p in PERSONAS.items()]


def persona_user(key):
    """User засеянной личности или None (неизвестный ключ / сид не запускался)."""
    persona = PERSONAS.get(key) if isinstance(key, str) else None
    if persona is None:
        return None
    user = User.query.filter_by(device_id=persona['device']).first()
    if user is None or not user.is_active or not user.has_profile:
        return None
    return user

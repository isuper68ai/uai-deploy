import json
import os
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from flask import Flask, g, request, session, jsonify, redirect, url_for, render_template
from .db import get_db, close_db, init_db, public_settings
from .domain import ROLES, ORDER_STATUSES, BOOKING_STATUSES, QUESTION_STATUSES, ValidationError, restaurant_zone


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    secret_path = Path(app.instance_path) / 'session-secret'
    if not secret_path.exists():
        try:
            with secret_path.open('x', encoding='utf-8') as stream:
                stream.write(secrets.token_hex(32))
        except FileExistsError:
            pass
    app.config.update(SECRET_KEY=os.environ.get('SECRET_KEY') or secret_path.read_text(encoding='utf-8'),
        DATABASE=str(Path(app.instance_path) / 'restaurant.sqlite3'), MAX_CONTENT_LENGTH=1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', LLM_MODEL='gpt-6.1-terra')
    if test_config:
        app.config.update(test_config)
    app.teardown_appcontext(close_db)

    @app.before_request
    def load_user_and_csrf():
        g.user = None
        if 'user_id' in session:
            g.user = get_db().execute('SELECT id,name,login,role,phone,email FROM users WHERE id=? AND deleted_at IS NULL AND blocked=0', (session['user_id'],)).fetchone()
            if not g.user:
                session.pop('user_id',None)
                session.pop('conversation_id',None)
        if 'csrf' not in session:
            session['csrf'] = secrets.token_hex(24)
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and not app.config.get('DISABLE_CSRF'):
            supplied = request.headers.get('X-CSRF-Token') or request.form.get('_csrf', '')
            if not secrets.compare_digest(session['csrf'], supplied):
                if request.path.startswith('/api/') or request.is_json:
                    return jsonify(error='Сессия устарела. Обновите страницу и повторите действие.'), 400
                return render_template('error.html', message='Сессия устарела. Обновите страницу.'), 400

    @app.context_processor
    def context():
        config = public_settings()
        from .catalog import CATEGORIES
        return dict(config=config, roles=ROLES, order_statuses=ORDER_STATUSES,
                    booking_statuses=BOOKING_STATUSES, question_statuses=QUESTION_STATUSES, categories=CATEGORIES,
                    user=g.user, csrf_token=session.get('csrf', ''), is_staff=g.user and g.user['role'] in ('admin','manager'),
                    default_time=(datetime.now(restaurant_zone())+timedelta(days=1)).replace(hour=19,minute=0,second=0).strftime('%Y-%m-%dT%H:%M'))

    @app.template_filter('money')
    def money(value):
        return f'{int(value) / 100:,.2f}'.replace(',', ' ').replace('.', ',') + ' ₽'

    @app.template_filter('localdate')
    def localdate(value):
        if not value:
            return '—'
        return datetime.fromisoformat(value).astimezone(restaurant_zone()).strftime('%d.%m.%Y %H:%M')

    @app.template_filter('inputdate')
    def inputdate(value):
        return datetime.fromisoformat(value).astimezone(restaurant_zone()).strftime('%Y-%m-%dT%H:%M') if value else ''

    @app.template_filter('fromjson')
    def fromjson(value):
        return json.loads(value) if value else None

    @app.errorhandler(ValidationError)
    def validation_error(error):
        if request.path.startswith('/api/') or request.is_json:
            return jsonify(error=str(error)), 400
        return render_template('error.html', message=str(error)), 400

    @app.errorhandler(403)
    def forbidden(_):
        if request.path.startswith('/api/') or request.is_json:
            return jsonify(error='Недостаточно прав.'), 403
        return render_template('error.html', message='Этот раздел недоступен для вашей роли.'), 403

    @app.errorhandler(404)
    def not_found(_):
        if request.path.startswith('/api/') or request.is_json:
            return jsonify(error='Запись не найдена.'), 404
        return render_template('error.html', message='Страница не найдена.'), 404

    from .views import bp
    app.register_blueprint(bp)
    from .seed import register_commands
    register_commands(app)
    # Non-destructive initial schema creation also makes first launch straightforward.
    with app.app_context():
        init_db()
    return app

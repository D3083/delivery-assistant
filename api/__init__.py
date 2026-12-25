"""API 蓝图注册。"""
from api.assistant import bp as assistant_bp
from api.auth import bp as auth_bp
from api.config import bp as config_bp
from api.location import bp as location_bp
from api.meta import bp as meta_bp
from api.ops import bp as ops_bp
from api.route import bp as route_bp
from api.tasks import bp as tasks_bp


def register(app):
    for bp in (auth_bp, tasks_bp, location_bp, route_bp, ops_bp, config_bp,
               assistant_bp, meta_bp):
        app.register_blueprint(bp, url_prefix="/api/v1")

from flask import Flask
from flask_wtf.csrf import CSRFProtect

from config import Config
from event_app.database import init_app

csrf = CSRFProtect()


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    if not app.testing and not app.config.get("SECRET_KEY"):
        raise RuntimeError("Set SECRET_KEY before starting the event application.")

    app.config["EVENT_CONFIG"] = app.config.get("EVENT_CONFIG", Config.EVENT_CONFIG)
    app.config["EXCEL_COLUMN_MAPPING"] = app.config.get(
        "EXCEL_COLUMN_MAPPING", Config.EXCEL_COLUMN_MAPPING
    )
    app.config["ATTENDANCE_VALUES"] = app.config.get(
        "ATTENDANCE_VALUES", Config.ATTENDANCE_VALUES
    )
    app.config["DRINKING_VALUES"] = app.config.get(
        "DRINKING_VALUES", Config.DRINKING_VALUES
    )
    app.config["DATABASE"] = str(app.config["DATABASE"])
    app.config["QR_DIR"] = str(app.config["QR_DIR"])

    csrf.init_app(app)
    init_app(app)

    from event_app.routes import bp

    app.register_blueprint(bp)
    return app

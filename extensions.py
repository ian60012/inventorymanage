"""
Flask扩展对象 - 避免循环导入
"""
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager

# 创建扩展对象（不绑定app，稍后在app.py中初始化）
db = SQLAlchemy()
login_manager = LoginManager()


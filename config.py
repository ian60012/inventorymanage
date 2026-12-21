import os
from pathlib import Path

# 版本号：部署后若页面显示此版本，说明新代码已生效（含出入库、最低库存预警、仪表板等）
APP_VERSION = '3.4'

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'dev-secret-key-change-in-production'
    
    # 数据库配置 - Docker环境使用环境变量，否则使用默认路径
    DATABASE_PATH = os.environ.get('DATABASE_PATH', 'data')
    # 确保使用绝对路径，SQLite需要完整的路径
    if os.environ.get('DATABASE_URL'):
        SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL')
    else:
        # 转换为绝对路径
        db_path = Path(DATABASE_PATH) / 'inventory.db'
        db_path = db_path.resolve()
        # SQLite URI格式：sqlite:///绝对路径
        SQLALCHEMY_DATABASE_URI = f'sqlite:///{db_path}'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # Excel import settings
    UPLOAD_FOLDER = Path(os.environ.get('UPLOAD_FOLDER', 'data'))
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16MB max file size
    
    # Initial import file
    INITIAL_STOCKTAKE_FILE = UPLOAD_FOLDER / 'product_import_template.xlsx'


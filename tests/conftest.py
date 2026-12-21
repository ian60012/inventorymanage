"""测试启动：必须在导入 app 之前指定临时 SQLite。"""
import os
import tempfile

_fd, TEST_DB_PATH = tempfile.mkstemp(prefix='inventorymanage-test-', suffix='.db')
os.close(_fd)
os.environ['DATABASE_URL'] = 'sqlite:///' + TEST_DB_PATH
os.environ['UPLOAD_FOLDER'] = tempfile.mkdtemp(prefix='inventorymanage-upload-')
os.environ['FLASK_ENV'] = 'production'

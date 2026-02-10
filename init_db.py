"""
初始化数据库并创建默认管理员用户
"""
from app import app
from extensions import db
from models import User

with app.app_context():
    # 创建所有表
    db.create_all()
    
    # 创建或更新默认管理员用户
    admin = User.query.filter_by(username='admin').first()
    if not admin:
        admin = User(
            username='admin',
            email='admin@example.com',
            role='admin'
        )
        db.session.add(admin)
        print("✓ 已创建默认管理员用户: admin")
    else:
        print("管理员用户已存在")
    admin.set_password('FDCS0536inv')  # 统一设置管理员密码
    db.session.commit()
    print("✓ 管理员密码已设为: FDCS0536inv")
    
    # 可选：创建操作员用户
    operator = User.query.filter_by(username='manager').first()
    if not operator:
        operator = User(
            username='manager',
            email='manager@example.com',
            role='manager'
        )
        operator.set_password('manager123')
        db.session.add(operator)
        db.session.commit()
        print("✓ 已创建操作员用户: operator / operator123")
    else:
        # 如果已存在manager账号，更新为operator
        old_manager = User.query.filter_by(username='manager').first()
        if old_manager:
            old_manager.username = 'operator'
            old_manager.set_password('operator123')
            db.session.commit()
            print("✓ 已更新manager账号为operator")
    
    print("数据库初始化完成！")


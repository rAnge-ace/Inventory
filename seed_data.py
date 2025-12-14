# seed_db.py
from app import create_app
from models import db, User, Category, Product

# Create Flask app
app = create_app()

with app.app_context():
    # Create database tables
    db.create_all()

    # Create admin user if not exists
    if not User.query.filter_by(username='admin').first():
        admin = User(username='admin')
        admin.set_password('admin123')  # Change password later
        db.session.add(admin)

    # Create default categories if none exist
    if not Category.query.first():
        c1 = Category(name='Stationery', description='Paper, pens, markers')
        c2 = Category(name='Electronics', description='Cables, drives, batteries')
        db.session.add_all([c1, c2])
        db.session.commit()  # commit to get category IDs for products

        # Create initial products
        p1 = Product(
            sku='PEN-001',
            name='Ballpoint Pen',
            description='Blue ink pen',
            category_id=c1.id,
            quantity=100,
            cost_price=2.0,
            selling_price=5.0
        )
        p2 = Product(
            sku='NTB-01',
            name='Notebook A5',
            description='100-page notebook',
            category_id=c1.id,
            quantity=50,
            cost_price=10.0,
            selling_price=25.0
        )
        p3 = Product(
            sku='USB-16',
            name='USB Drive 16GB',
            description='USB 3.0',
            category_id=c2.id,
            quantity=30,
            cost_price=150.0,
            selling_price=300.0
        )
        db.session.add_all([p1, p2, p3])

    # Commit all changes
    db.session.commit()
    print("Seeded initial data (admin: admin/admin123).")

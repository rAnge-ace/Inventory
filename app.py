from flask import (
    Flask, render_template, redirect, url_for, request, flash,
    jsonify, send_from_directory, abort
)
from config import Config
from models import db, User, Category, Product, InventoryTransaction
from forms import ProductForm, CategoryForm, StockAdjustForm, LoginForm
from nlp_utils import SimpleNLP
from pathlib import Path
import pandas as pd
import os
from flask_login import (
    LoginManager, login_user, login_required, logout_user,
    current_user, UserMixin
)


class LoginUser(UserMixin):
    """Wrapper for User model for flask-login convenience"""
    def __init__(self, user):
        self.id = user.id
        self.username = user.username
        self._user = user

    def is_active(self):
        return True


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    Path(app.config['UPLOAD_FOLDER']).mkdir(parents=True, exist_ok=True)
    db.init_app(app)

    # LOGIN
    login_manager = LoginManager()
    login_manager.login_view = 'login'
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        u = User.query.get(int(user_id))
        return LoginUser(u) if u else None

    @app.context_processor
    def inject_user():
        return dict(current_user=current_user)

    # -------------------
    # AUTH ROUTES
    # -------------------
    @app.route('/login', methods=['GET', 'POST'])
    def login():
        form = LoginForm()
        if form.validate_on_submit():
            u = User.query.filter_by(username=form.username.data).first()
            if u and u.check_password(form.password.data):
                login_user(LoginUser(u))
                flash('Logged in', 'success')
                next_page = request.args.get('next') or url_for('dashboard')
                return redirect(next_page)
            flash('Invalid credentials', 'danger')
        return render_template('login.html', form=form)

    @app.route('/logout')
    @login_required
    def logout():
        logout_user()
        flash('Logged out', 'info')
        return redirect(url_for('login'))

    # -------------------
    # DASHBOARD
    # -------------------
    @app.route('/')
    @login_required
    def dashboard():
        total_products = Product.query.count()
        total_categories = Category.query.count()
        low_stock = Product.query.filter(Product.quantity <= Product.reorder_level).count()

        rows = db.session.query(
            db.func.strftime('%Y-%m', InventoryTransaction.created_at).label('month'),
            db.func.sum(InventoryTransaction.quantity).label('qty')
        ).filter(InventoryTransaction.transaction_type == 'out') \
         .group_by('month').order_by('month').all()

        months = [r[0] for r in rows]
        qtys = [int(r[1]) for r in rows]

        low_items = Product.query.order_by(Product.quantity.asc()).limit(5).all()

        return render_template(
            'dashboard.html',
            total_products=total_products,
            total_categories=total_categories,
            low_stock=low_stock,
            months=months,
            qtys=qtys,
            low_items=low_items
        )

    # -------------------
    # PRODUCTS
    # -------------------
    @app.route('/products')
    @login_required
    def products():
        page = request.args.get('page', 1, type=int)
        q = request.args.get('q', '').strip()
        query = Product.query

        if q:
            like = f"%{q}%"
            query = query.filter(
                db.or_(
                    Product.name.ilike(like),
                    Product.sku.ilike(like),
                    Product.description.ilike(like)
                )
            )
            pagination = query.order_by(Product.id.desc()).paginate(
                page=page, per_page=Config.ITEMS_PER_PAGE
            )
            if pagination.total == 0:
                # NLP fallback
                prods = Product.query.all()
                docs = [f"{p.name} {p.description or ''}" for p in prods]
                nlp = SimpleNLP(docs)
                matches = nlp.query(q, top_k=30)
                ids = [prods[i].id for (_, _, i) in matches]
                query = Product.query.filter(Product.id.in_(ids))
                pagination = query.order_by(Product.id.desc()).paginate(
                    page=page, per_page=Config.ITEMS_PER_PAGE
                )
        else:
            pagination = query.order_by(Product.id.desc()).paginate(
                page=page, per_page=Config.ITEMS_PER_PAGE
            )

        return render_template('products.html', pagination=pagination, q=q)

    @app.route('/products/new', methods=['GET', 'POST'])
    @login_required
    def product_new():
        form = ProductForm()
        cats = Category.query.order_by(Category.name).all()
        form.category_id.choices = [(0, '---')] + [(c.id, c.name) for c in cats]

        if form.validate_on_submit():
            cat_id = None if form.category_id.data == 0 else form.category_id.data
            p = Product(
                sku=form.sku.data,
                name=form.name.data,
                description=form.description.data,
                category_id=cat_id,
                cost_price=form.cost_price.data or 0,
                selling_price=form.selling_price.data or 0,
                quantity=form.quantity.data or 0,
                reorder_level=form.reorder_level.data or 5
            )
            db.session.add(p)
            db.session.commit()

            # NLP category suggestion
            cats_map = {c.id: c.name for c in Category.query.all()}
            nlp = SimpleNLP()
            cid, score = nlp.suggest_category(p.name + ' ' + (p.description or ''), cats_map)
            if cid and score > 0.15 and not p.category_id:
                flash(
                    f"NLP suggests category: {cats_map[cid]} (score {score:.2f}) — you can edit product to assign it.",
                    'info'
                )

            flash('Product created', 'success')
            return redirect(url_for('products'))

        return render_template('product_form.html', form=form, action='Create')

    @app.route('/products/<int:pid>/edit', methods=['GET', 'POST'])
    @login_required
    def product_edit(pid):
        p = Product.query.get_or_404(pid)
        form = ProductForm(obj=p)
        cats = Category.query.order_by(Category.name).all()
        form.category_id.choices = [(0, '---')] + [(c.id, c.name) for c in cats]
        form.category_id.data = p.category_id or 0

        if form.validate_on_submit():
            p.sku = form.sku.data
            p.name = form.name.data
            p.description = form.description.data
            p.category_id = None if form.category_id.data == 0 else form.category_id.data
            p.cost_price = form.cost_price.data or 0
            p.selling_price = form.selling_price.data or 0
            p.quantity = form.quantity.data or 0
            p.reorder_level = form.reorder_level.data or 5
            db.session.commit()
            flash('Product updated', 'success')
            return redirect(url_for('products'))

        return render_template('product_form.html', form=form, action='Edit', product=p)

    @app.route('/products/<int:pid>/adjust', methods=['GET', 'POST'])
    @login_required
    def product_adjust(pid):
        p = Product.query.get_or_404(pid)
        form = StockAdjustForm()
        if form.validate_on_submit():
            delta = form.delta.data
            p.adjust_stock(delta, reference=form.reference.data, remarks=form.remarks.data)
            flash('Stock adjusted', 'success')
            return redirect(url_for('products'))
        return render_template('product_adjust.html', product=p, form=form)

    @app.route('/products/<int:pid>/delete', methods=['POST'])
    @login_required
    def product_delete(pid):
        p = Product.query.get_or_404(pid)
        db.session.delete(p)
        db.session.commit()
        flash('Deleted', 'warning')
        return redirect(url_for('products'))

    # -------------------
    # CATEGORIES
    # -------------------
    @app.route('/categories')
    @login_required
    def categories():
        items = Category.query.order_by(Category.name).all()
        return render_template('categories.html', categories=items)

    @app.route('/categories/new', methods=['GET', 'POST'])
    @login_required
    def category_new():
        form = CategoryForm()
        if form.validate_on_submit():
            c = Category(name=form.name.data, description=form.description.data)
            db.session.add(c)
            db.session.commit()
            flash('Category created', 'success')
            return redirect(url_for('categories'))
        return render_template('category_form.html', form=form)

    @app.route('/categories/<int:cid>/delete', methods=['POST'])
    @login_required
    def category_delete(cid):
        c = Category.query.get_or_404(cid)
        if c.products:
            flash('Category has products. Remove or reassign them first.', 'danger')
            return redirect(url_for('categories'))
        db.session.delete(c)
        db.session.commit()
        flash('Category deleted', 'warning')
        return redirect(url_for('categories'))

    # -------------------
    # EXPORT
    # -------------------
    @app.route('/export/excel')
    @login_required
    def export_excel():
        products = Product.query.order_by(Product.name).all()
        df = pd.DataFrame([{
            'SKU': p.sku,
            'Name': p.name,
            'Category': p.category.name if p.category else '',
            'Quantity': p.quantity,
            'Cost': float(p.cost_price or 0),
            'Price': float(p.selling_price or 0)
        } for p in products])
        filename = 'products_export.xlsx'
        path = Path(app.config['UPLOAD_FOLDER']) / filename
        df.to_excel(path, index=False)
        return send_from_directory(app.config['UPLOAD_FOLDER'], filename, as_attachment=True)

    # -------------------
    # API & SEARCH
    # -------------------
    @app.route('/api/stock-history')
    @login_required
    def api_stock_history():
        rows = db.session.query(
            db.func.strftime('%Y-%m', InventoryTransaction.created_at).label('month'),
            db.func.sum(InventoryTransaction.quantity).label('qty')
        ).group_by('month').order_by('month').all()
        months = [r[0] for r in rows]
        qtys = [int(r[1]) for r in rows]
        return jsonify({'months': months, 'qtys': qtys})

    @app.route('/search')
    @login_required
    def search():
        q = request.args.get('q', '').strip()
        results = []
        if q:
            prods = Product.query.all()
            docs = [f"{p.name} {p.description or ''}" for p in prods]
            nlp = SimpleNLP(docs)
            matches = nlp.query(q, top_k=20)
            for text, score, idx in matches:
                p = prods[idx]
                results.append({'id': p.id, 'sku': p.sku, 'name': p.name, 'score': round(score, 3)})
        return render_template('search_results.html', q=q, results=results)

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(debug=True)

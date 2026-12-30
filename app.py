import os
import io
import json
import sqlite3
import uuid
import secrets
import hashlib

from pathlib import Path
from functools import wraps

from flask import (
    Flask,
    request,
    jsonify,
    send_from_directory,
    redirect,
    session,
    abort
)

from dotenv import load_dotenv
from PIL import Image, UnidentifiedImageError
from werkzeug.security import check_password_hash
from werkzeug.utils import secure_filename

from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from flask_wtf.csrf import CSRFProtect, CSRFError, generate_csrf

app = Flask(__name__)


# ==========================================
# 기본 설정
# ==========================================

BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")

# ==========================================
# Flask 기본 설정
# ==========================================

app = Flask(__name__)

app.secret_key = os.getenv("FLASK_SECRET_KEY")

if not app.secret_key:
    raise RuntimeError("FLASK_SECRET_KEY를 .env에 설정하세요.")


# ==========================================
# Flask 보안 설정
# ==========================================

app.config.update(
    MAX_CONTENT_LENGTH=20 * 1024 * 1024,

    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",

    SESSION_COOKIE_SECURE=os.getenv(
        "COOKIE_SECURE", "false"
    ).lower() == "true",

    WTF_CSRF_TIME_LIMIT=3600
)


# ==========================================
# CSRF 보호
# ==========================================

csrf = CSRFProtect(app)


# ==========================================
# 요청 횟수 제한
# ==========================================

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://"
)


# ==========================================
# CSRF 오류 처리
# ==========================================

@app.errorhandler(CSRFError)
def handle_csrf_error(error):
    return jsonify({
        "error": "보안 토큰이 만료되었거나 올바르지 않습니다."
    }), 400

DATABASE_DIR = BASE_DIR / "instance"
DATABASE_DIR.mkdir(exist_ok=True)

DATABASE = DATABASE_DIR / "shop.db"

UPLOAD_DIR = BASE_DIR / "images" / "products" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}


# ==========================================
# 데이터베이스
# ==========================================

def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    with get_db() as conn:
        # 주문 기본 정보
        conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_name TEXT NOT NULL,
                customer_phone TEXT NOT NULL,
                address TEXT NOT NULL,
                address_detail TEXT NOT NULL,
                delivery_message TEXT DEFAULT '',
                total_amount INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT '접수',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 주문별 상품 정보
        conn.execute("""
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                product_name TEXT NOT NULL,
                price INTEGER NOT NULL,
                quantity INTEGER NOT NULL,
                FOREIGN KEY (order_id)
                    REFERENCES orders(id)
                    ON DELETE CASCADE
            )
        """)

        # 기존 주문 테이블에 배송 정보 컬럼 추가
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(orders)")
        }

        if "shipping_company" not in columns:
            conn.execute("""
                ALTER TABLE orders
                ADD COLUMN shipping_company TEXT DEFAULT ''
            """)

        if "tracking_number" not in columns:
            conn.execute("""
                ALTER TABLE orders
                ADD COLUMN tracking_number TEXT DEFAULT ''
            """)

        # 주문 조회키 해시 저장 컬럼
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(orders)")
        }

        if "lookup_token_hash" not in columns:
            conn.execute("""
                ALTER TABLE orders
                ADD COLUMN lookup_token_hash TEXT DEFAULT NULL
            """)


# ==========================================
# 관리자 인증
# ==========================================

def admin_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not session.get("admin_logged_in"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "관리자 로그인이 필요합니다."}), 401

            return redirect("/admin/login")

        return func(*args, **kwargs)

    return wrapper


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():

    if request.method == "GET":
        return send_from_directory(BASE_DIR / "admin", "login.html")

    data = request.get_json(silent=True) or request.form

    username = data.get("username", "")
    password = data.get("password", "")

    admin_username = os.getenv("ADMIN_USERNAME", "admin")
    password_hash = os.getenv("ADMIN_PASSWORD_HASH", "")

    if (
        username == admin_username
        and password_hash
        and check_password_hash(password_hash, password)
    ):
        session.clear()
        session["admin_logged_in"] = True

        return jsonify({"success": True})

    return jsonify({"error": "아이디 또는 비밀번호가 올바르지 않습니다."}), 401


@app.route("/admin/logout", methods=["POST"])
@admin_required
def admin_logout():
    session.clear()
    return jsonify({"success": True})


@app.route("/admin")
@admin_required
def admin_dashboard():
    return send_from_directory(BASE_DIR / "admin", "dashboard.html")


# ==========================================
# 이미지 업로드
# ==========================================

def save_image(file):

    if not file or not file.filename:
        raise ValueError("이미지 파일을 선택하세요.")

    extension = file.filename.rsplit(".", 1)[-1].lower()

    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError("JPG, PNG, WEBP 이미지만 업로드할 수 있습니다.")

    try:
        raw = file.read()

        if len(raw) > 10 * 1024 * 1024:
            raise ValueError("이미지는 한 장당 10MB 이하로 등록하세요.")

        image = Image.open(io.BytesIO(raw))
        image.verify()

        image = Image.open(io.BytesIO(raw))
        image.load()

        if image.width * image.height > 25_000_000:
            raise ValueError("이미지 해상도가 너무 큽니다.")

        image = image.convert("RGB")

    except (UnidentifiedImageError, OSError):
        raise ValueError("올바른 이미지 파일이 아닙니다.")

    filename = f"{uuid.uuid4().hex}.webp"
    filepath = UPLOAD_DIR / filename

    image.save(filepath, "WEBP", quality=85)

    return f"/images/products/uploads/{filename}"


@app.route("/api/admin/upload", methods=["POST"])
@admin_required
def upload_image():

    files = request.files.getlist("images")

    if not files:
        return jsonify({"error": "이미지를 선택하세요."}), 400

    if len(files) > 15:
        return jsonify({"error": "한 번에 최대 15장까지 업로드할 수 있습니다."}), 400

    urls = []

    try:
        for file in files:
            urls.append(save_image(file))

    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    return jsonify({"urls": urls})


# ==========================================
# 상품 데이터 조회
# ==========================================

def serialize_product(conn, row):

    images = conn.execute("""
        SELECT image_url
        FROM product_images
        WHERE product_id = ?
        ORDER BY sort_order, id
    """, (row["id"],)).fetchall()

    product = dict(row)

    product["detailImages"] = [
        image["image_url"] for image in images
    ]

    return product


@app.route("/api/products", methods=["GET"])
def get_products():

    with get_db() as conn:
        rows = conn.execute("""
            SELECT *
            FROM products
            WHERE status IN ('판매중', '품절')
            ORDER BY id DESC
        """).fetchall()

        products = [
            serialize_product(conn, row)
            for row in rows
        ]

    return jsonify(products)


@app.route("/api/products/<int:product_id>", methods=["GET"])
def get_product(product_id):

    with get_db() as conn:
        row = conn.execute("""
            SELECT *
            FROM products
            WHERE id = ?
              AND status IN ('판매중', '품절')
        """, (product_id,)).fetchone()

        if not row:
            return jsonify({"error": "상품을 찾을 수 없습니다."}), 404

        product = serialize_product(conn, row)

    return jsonify(product)


# ==========================================
# 관리자 상품 조회
# ==========================================

@app.route("/api/admin/products", methods=["GET"])
@admin_required
def admin_get_products():

    with get_db() as conn:
        rows = conn.execute("""
            SELECT *
            FROM products
            ORDER BY id DESC
        """).fetchall()

        products = [
            serialize_product(conn, row)
            for row in rows
        ]

    return jsonify(products)


# ==========================================
# 상품 입력 검증
# ==========================================

def validate_product(data):

    name = str(data.get("name", "")).strip()
    category = str(data.get("category", "")).strip()
    description = str(data.get("description", "")).strip()
    image = str(data.get("image", "")).strip()
    status = str(data.get("status", "판매중")).strip()

    try:
        price = int(data.get("price", 0))
        stock = int(data.get("stock", 0))
    except (ValueError, TypeError):
        raise ValueError("가격과 재고는 정수로 입력하세요.")

    if not name or len(name) > 150:
        raise ValueError("상품명은 1~150자로 입력하세요.")

    if category not in ["뜨개", "도자기", "그림", "기타"]:
        raise ValueError("올바른 카테고리를 선택하세요.")

    if price < 0 or stock < 0:
        raise ValueError("가격과 재고는 0 이상이어야 합니다.")

    if status not in ["판매중", "품절", "숨김"]:
        raise ValueError("올바른 판매 상태를 선택하세요.")

    detail_images = data.get("detailImages", [])

    if not isinstance(detail_images, list):
        raise ValueError("상세 이미지 형식이 올바르지 않습니다.")

    if len(detail_images) > 30:
        raise ValueError("상세 이미지는 최대 30장까지 등록할 수 있습니다.")

    allowed_prefix = "/images/products/uploads/"

    for url in [image, *detail_images]:
        if url and (
            not isinstance(url, str)
            or not url.startswith(allowed_prefix)
            or "/" in url[len(allowed_prefix):]
        ):
            raise ValueError("관리자 업로드 이미지 주소만 사용할 수 있습니다.")

    return {
        "name": name,
        "category": category,
        "price": price,
        "stock": stock,
        "description": description,
        "image": image,
        "status": status,
        "detailImages": detail_images
    }


# ==========================================
# 상품 등록
# ==========================================

@app.route("/api/admin/products", methods=["POST"])
@admin_required
def create_product():

    try:
        data = validate_product(request.get_json(silent=True) or {})
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    with get_db() as conn:

        cursor = conn.execute("""
            INSERT INTO products
            (name, category, price, stock, description, image, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            data["name"],
            data["category"],
            data["price"],
            data["stock"],
            data["description"],
            data["image"],
            data["status"]
        ))

        product_id = cursor.lastrowid

        for index, url in enumerate(data["detailImages"]):
            conn.execute("""
                INSERT INTO product_images
                (product_id, image_url, sort_order)
                VALUES (?, ?, ?)
            """, (product_id, url, index))

    return jsonify({
        "success": True,
        "id": product_id
    }), 201


# ==========================================
# 상품 수정
# ==========================================

@app.route("/api/admin/products/<int:product_id>", methods=["PUT"])
@admin_required
def update_product(product_id):

    try:
        data = validate_product(request.get_json(silent=True) or {})
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    with get_db() as conn:

        existing = conn.execute(
            "SELECT id FROM products WHERE id = ?",
            (product_id,)
        ).fetchone()

        if not existing:
            return jsonify({"error": "상품을 찾을 수 없습니다."}), 404

        conn.execute("""
            UPDATE products
            SET name = ?, category = ?, price = ?,
                stock = ?, description = ?, image = ?, status = ?
            WHERE id = ?
        """, (
            data["name"],
            data["category"],
            data["price"],
            data["stock"],
            data["description"],
            data["image"],
            data["status"],
            product_id
        ))

        conn.execute(
            "DELETE FROM product_images WHERE product_id = ?",
            (product_id,)
        )

        for index, url in enumerate(data["detailImages"]):
            conn.execute("""
                INSERT INTO product_images
                (product_id, image_url, sort_order)
                VALUES (?, ?, ?)
            """, (product_id, url, index))

    return jsonify({"success": True})


# ==========================================
# 상품 삭제
# ==========================================

@app.route("/api/admin/products/<int:product_id>", methods=["DELETE"])
@admin_required
def delete_product(product_id):

    with get_db() as conn:
        cursor = conn.execute(
            "DELETE FROM products WHERE id = ?",
            (product_id,)
        )

        if cursor.rowcount == 0:
            return jsonify({"error": "상품을 찾을 수 없습니다."}), 404

    return jsonify({"success": True})


# ==========================================
# 기존 쇼핑몰 파일 제공
# ==========================================

@app.route("/")
def home():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/images/products/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(UPLOAD_DIR, filename)


@app.route("/<path:filename>")
def static_files(filename):

    # 비공개 파일 접근 차단
    blocked = {
        ".env", ".git", ".venv", "instance",
        "app.py", "requirements.txt", ".gitignore"
    }

    parts = Path(filename).parts

    if any(part in blocked or part.startswith(".") for part in parts):
        abort(404)

    if parts and parts[0] == "admin":
        abort(404)

    allowed = {".html", ".css", ".js", ".jpg", ".jpeg", ".png", ".webp", ".svg"}

    if Path(filename).suffix.lower() not in allowed:
        abort(404)

    return send_from_directory(BASE_DIR, filename)


# ==========================================
# 서버 실행
# ==========================================

init_db()

# ==========================================
# 주문 관리 API
# ==========================================

ORDER_STATUSES = [
    "접수",
    "제작중",
    "배송준비",
    "배송중",
    "배송완료",
    "취소"
]


@app.route("/api/orders", methods=["POST"])
def create_order():

    data = request.get_json(silent=True) or {}

    customer_name = str(data.get("customer_name", "")).strip()
    customer_phone = str(data.get("customer_phone", "")).strip()
    address = str(data.get("address", "")).strip()
    address_detail = str(data.get("address_detail", "")).strip()
    delivery_message = str(data.get("delivery_message", "")).strip()

    items = data.get("items", [])

    if not customer_name or not customer_phone or not address:
        return jsonify({
            "error": "주문자 이름, 연락처, 주소를 입력하세요."
        }), 400

    if not isinstance(items, list) or not items:
        return jsonify({
            "error": "주문할 상품이 없습니다."
        }), 400

    # 상품별 수량 합산
    quantities = {}

    for item in items:
        try:
            product_id = int(item["id"])
            quantity = int(item["quantity"])
        except (KeyError, ValueError, TypeError):
            return jsonify({
                "error": "주문 상품 정보가 올바르지 않습니다."
            }), 400

        if quantity <= 0:
            return jsonify({
                "error": "상품 수량은 1개 이상이어야 합니다."
            }), 400

        quantities[product_id] = quantities.get(product_id, 0) + quantity

    conn = get_db()

    try:
        # 주문 생성과 재고 차감을 하나의 트랜잭션으로 처리
        conn.execute("BEGIN IMMEDIATE")

        order_products = []
        subtotal = 0

        for product_id, quantity in quantities.items():

            product = conn.execute("""
                SELECT *
                FROM products
                WHERE id = ?
            """, (product_id,)).fetchone()

            if not product:
                raise ValueError("존재하지 않는 상품이 포함되어 있습니다.")

            if product["status"] != "판매중":
                raise ValueError(f"{product['name']} 상품은 현재 판매하지 않습니다.")

            if product["stock"] < quantity:
                raise ValueError(
                    f"{product['name']} 재고가 부족합니다. "
                    f"현재 재고: {product['stock']}개"
                )

            subtotal += product["price"] * quantity

            order_products.append({
                "id": product_id,
                "name": product["name"],
                "price": product["price"],
                "quantity": quantity
            })

        # 예시 배송 정책
        shipping = 0 if subtotal >= 50000 else 3000
        total_amount = subtotal + shipping

        lookup_token = secrets.token_urlsafe(32)

        lookup_token_hash = hashlib.sha256(
            lookup_token.encode("utf-8")
        ).hexdigest()

        cursor = conn.execute("""
            INSERT INTO orders (
                customer_name,
                customer_phone,
                address,
                address_detail,
                delivery_message,
                total_amount,
                status,
                lookup_token_hash
            )
            VALUES (?, ?, ?, ?, ?, ?, '접수', ?)
        """, (
            customer_name,
            customer_phone,
            address,
            address_detail,
            delivery_message,
            total_amount,
            lookup_token_hash
        ))


        order_id = cursor.lastrowid

        for product in order_products:

            conn.execute("""
                INSERT INTO order_items (
                    order_id,
                    product_id,
                    product_name,
                    price,
                    quantity
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                order_id,
                product["id"],
                product["name"],
                product["price"],
                product["quantity"]
            ))

            conn.execute("""
                UPDATE products
                SET stock = stock - ?
                WHERE id = ?
            """, (
                product["quantity"],
                product["id"]
            ))

        conn.commit()

        return jsonify({
            "success": True,
            "order_id": order_id,
            "lookup_token": lookup_token,
            "total_amount": total_amount,
            "message": "테스트 주문이 접수되었습니다."
        }), 201

    except ValueError as error:
        conn.rollback()
        return jsonify({"error": str(error)}), 400

    except Exception:
        conn.rollback()
        app.logger.exception("주문 생성 오류")
        return jsonify({
            "error": "주문 처리 중 오류가 발생했습니다."
        }), 500

    finally:
        conn.close()


# ==========================================
# 관리자 주문 목록
# ==========================================

@app.route("/api/admin/orders", methods=["GET"])
@admin_required
def admin_get_orders():

    with get_db() as conn:

        orders = conn.execute("""
            SELECT *
            FROM orders
            ORDER BY id DESC
        """).fetchall()

        result = []

        for order in orders:

            items = conn.execute("""
                SELECT *
                FROM order_items
                WHERE order_id = ?
            """, (order["id"],)).fetchall()

            order_data = dict(order)
            order_data["items"] = [dict(item) for item in items]

            result.append(order_data)

    return jsonify(result)


# ==========================================
# 관리자 주문 상태 변경
# ==========================================

@app.route("/api/admin/orders/<int:order_id>/status", methods=["PATCH"])
@admin_required
def update_order_status(order_id):

    data = request.get_json(silent=True) or {}
    new_status = data.get("status")

    if new_status not in ORDER_STATUSES:
        return jsonify({
            "error": "올바른 주문 상태를 선택하세요."
        }), 400

    conn = get_db()

    try:
        conn.execute("BEGIN IMMEDIATE")

        order = conn.execute("""
            SELECT *
            FROM orders
            WHERE id = ?
        """, (order_id,)).fetchone()

        if not order:
            conn.rollback()
            return jsonify({"error": "주문을 찾을 수 없습니다."}), 404

        old_status = order["status"]

        if old_status == "취소" and new_status != "취소":
            conn.rollback()
            return jsonify({
                "error": "취소된 주문은 다시 활성화할 수 없습니다."
            }), 400

        # 주문 취소 시 재고 복구
        if new_status == "취소" and old_status != "취소":

            items = conn.execute("""
                SELECT *
                FROM order_items
                WHERE order_id = ?
            """, (order_id,)).fetchall()

            for item in items:
                conn.execute("""
                    UPDATE products
                    SET stock = stock + ?
                    WHERE id = ?
                """, (
                    item["quantity"],
                    item["product_id"]
                ))

        conn.execute("""
            UPDATE orders
            SET status = ?
            WHERE id = ?
        """, (new_status, order_id))

        conn.commit()

        return jsonify({"success": True})

    except Exception:
        conn.rollback()
        app.logger.exception("주문 상태 변경 오류")
        return jsonify({
            "error": "주문 상태 변경에 실패했습니다."
        }), 500

    finally:
        conn.close()

# ==========================================
# 관리자 배송 정보 등록
# ==========================================

@app.route(
    "/api/admin/orders/<int:order_id>/shipping",
    methods=["PATCH"]
)
@admin_required
def update_order_shipping(order_id):

    data = request.get_json(silent=True) or {}

    shipping_company = str(
        data.get("shipping_company", "")
    ).strip()

    tracking_number = str(
        data.get("tracking_number", "")
    ).strip()

    if len(shipping_company) > 50:
        return jsonify({
            "error": "택배사 이름은 50자 이하로 입력하세요."
        }), 400

    if len(tracking_number) > 100:
        return jsonify({
            "error": "송장번호는 100자 이하로 입력하세요."
        }), 400

    with get_db() as conn:

        order = conn.execute("""
            SELECT id, status
            FROM orders
            WHERE id = ?
        """, (order_id,)).fetchone()

        if not order:
            return jsonify({
                "error": "주문을 찾을 수 없습니다."
            }), 404

        if order["status"] == "취소":
            return jsonify({
                "error": "취소된 주문의 배송 정보는 수정할 수 없습니다."
            }), 400

        conn.execute("""
            UPDATE orders
            SET shipping_company = ?,
                tracking_number = ?
            WHERE id = ?
        """, (
            shipping_company,
            tracking_number,
            order_id
        ))

    return jsonify({
        "success": True,
        "message": "배송 정보가 저장되었습니다."
    })

# ==========================================
# 고객 주문 조회
# ==========================================

@app.route("/api/orders/lookup", methods=["POST"])
def lookup_order():

    data = request.get_json(silent=True) or {}

    try:
        order_id = int(data.get("order_id", 0))
    except (ValueError, TypeError):
        return jsonify({
            "error": "올바른 주문번호를 입력하세요."
        }), 400

    lookup_token = str(
        data.get("lookup_token", "")
    ).strip()

    if not lookup_token:
        return jsonify({
            "error": "주문 조회키를 입력하세요."
        }), 400

    token_hash = hashlib.sha256(
        lookup_token.encode("utf-8")
    ).hexdigest()

    with get_db() as conn:

        order = conn.execute("""
            SELECT *
            FROM orders
            WHERE id = ?
              AND lookup_token_hash = ?
        """, (
            order_id,
            token_hash
        )).fetchone()

        if not order:
            return jsonify({
                "error": "주문번호 또는 조회키가 올바르지 않습니다."
            }), 404

        items = conn.execute("""
            SELECT
                product_name,
                price,
                quantity
            FROM order_items
            WHERE order_id = ?
        """, (order_id,)).fetchall()

        return jsonify({
            "id": order["id"],
            "status": order["status"],
            "created_at": order["created_at"],
            "total_amount": order["total_amount"],
            "shipping_company": order["shipping_company"],
            "tracking_number": order["tracking_number"],
            "items": [dict(item) for item in items]
        })

if __name__ == "__main__":
    app.run(debug=True, port=5000)
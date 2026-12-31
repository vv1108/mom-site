import os
import io
import json
import sqlite3
import uuid
import secrets
import hashlib
from datetime import datetime, timedelta, timezone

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
from werkzeug.middleware.proxy_fix import ProxyFix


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
    PERMANENT_SESSION_LIFETIME=timedelta(
        hours=int(os.getenv("ADMIN_SESSION_HOURS", "8"))
    ),

    SESSION_COOKIE_SECURE=os.getenv(
        "COOKIE_SECURE", "false"
    ).lower() == "true",

    WTF_CSRF_TIME_LIMIT=3600
)

if os.getenv("TRUST_PROXY_HEADERS", "false").lower() == "true":
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=1,
        x_proto=1,
        x_host=1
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
# CSRF 토큰 발급 API
# ==========================================

@app.route("/api/csrf-token", methods=["GET"])
def get_csrf_token():
    return jsonify({
        "csrf_token": generate_csrf()
    })

# ==========================================
# CSRF 오류 처리
# ==========================================



@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"

    if os.getenv("FORCE_HTTPS", "false").lower() == "true":
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )

    return response

DATABASE_DIR = BASE_DIR / "instance"
DATABASE_DIR.mkdir(exist_ok=True)

DATABASE = DATABASE_DIR / "shop.db"

UPLOAD_DIR = BASE_DIR / "images" / "products" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}

@app.errorhandler(CSRFError)
def handle_csrf_error(error):

    app.logger.warning(
        "CSRF 실패 사유: %s | 경로: %s | 메서드: %s",
        error.description,
        request.path,
        request.method
    )

    return jsonify({
        "error": "보안 토큰이 만료되었거나 올바르지 않습니다.",
        "reason": error.description
    }), 400

# ==========================================
# 데이터베이스
# ==========================================

def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                price INTEGER NOT NULL,
                stock INTEGER NOT NULL DEFAULT 0,
                description TEXT DEFAULT '',
                image TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT '판매중',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS product_images (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                image_url TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (product_id)
                    REFERENCES products(id)
                    ON DELETE CASCADE
            )
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_products_status
            ON products(status)
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_product_images_product
            ON product_images(product_id)
        """)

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
            
                # 기존 orders 테이블 컬럼 확인
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(orders)")
        }

        # 결제 방법
        if "payment_method" not in columns:
            conn.execute("""
                ALTER TABLE orders
                ADD COLUMN payment_method TEXT DEFAULT 'bank_transfer'
            """)

        # 결제 상태
        if "payment_status" not in columns:
            conn.execute("""
                ALTER TABLE orders
                ADD COLUMN payment_status TEXT DEFAULT '입금대기'
            """)

        # 입금자명
        if "depositor_name" not in columns:
            conn.execute("""
                ALTER TABLE orders
                ADD COLUMN depositor_name TEXT DEFAULT ''
            """)

        # 입금 확인 시각
        if "paid_at" not in columns:
            conn.execute("""
                ALTER TABLE orders
                ADD COLUMN paid_at TEXT DEFAULT NULL
            """)

        # 입금 기한
        if "payment_due_at" not in columns:
            conn.execute("""
                ALTER TABLE orders
                ADD COLUMN payment_due_at TEXT DEFAULT NULL
            """)
        
        # =====================================
        # 환불 관리 테이블
        # =====================================

        conn.execute("""
            CREATE TABLE IF NOT EXISTS refunds (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL UNIQUE,
                refund_amount INTEGER NOT NULL,
                refund_reason TEXT NOT NULL,
                refund_bank TEXT NOT NULL,
                refund_account TEXT NOT NULL,
                refund_holder TEXT NOT NULL,
                refund_status TEXT NOT NULL DEFAULT '환불대기',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                completed_at TEXT DEFAULT NULL,
                FOREIGN KEY (order_id)
                    REFERENCES orders(id)
                    ON DELETE CASCADE
            )
        """)
        
        # 환불 재고 복구 여부
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(refunds)")
        }

        if "stock_restored" not in columns:
            conn.execute("""
                ALTER TABLE refunds
                ADD COLUMN stock_restored INTEGER NOT NULL DEFAULT 0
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
@limiter.limit("5 per minute")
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
        session.permanent = True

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

PAYMENT_STATUSES = [
    "입금대기",
    "입금완료",
    "환불대기",
    "환불완료"
]


@app.route("/api/orders", methods=["POST"])
def create_order():

    data = request.get_json(silent=True) or {}

    customer_name = str(data.get("customer_name", "")).strip()
    depositor_name = str(data.get("depositor_name", "")).strip()
    customer_phone = str(data.get("customer_phone", "")).strip()
    address = str(data.get("address", "")).strip()
    address_detail = str(data.get("address_detail", "")).strip()
    delivery_message = str(data.get("delivery_message", "")).strip()

    items = data.get("items", [])

    if not customer_name or not customer_phone or not address or not depositor_name:
        return jsonify({
            "error": "주문자 이름, 연락처, 주소, 입금자명을 입력하세요."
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

        # 입금 기한 설정
        try:
            deadline_hours = int(
                os.getenv("BANK_PAYMENT_DEADLINE_HOURS", "24")
            )
        except ValueError:
            deadline_hours = 24

        if deadline_hours < 1 or deadline_hours > 168:
            deadline_hours = 24

        payment_due_at = (
            datetime.now(timezone.utc) + timedelta(hours=deadline_hours)
        ).isoformat()

        cursor = conn.execute("""
            INSERT INTO orders (
                customer_name,
                customer_phone,
                address,
                address_detail,
                delivery_message,
                total_amount,
                status,
                depositor_name,
                payment_status,
                payment_due_at,
                lookup_token_hash
            )
            VALUES (?, ?, ?, ?, ?, ?, '접수', ?, '입금대기', ?, ?)
        """, (
            customer_name,
            customer_phone,
            address,
            address_detail,
            delivery_message,
            total_amount,
            depositor_name,
            payment_due_at,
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

    # 올바른 주문 상태인지 확인
    if new_status not in ORDER_STATUSES:
        return jsonify({
            "error": "올바른 주문 상태를 선택하세요."
        }), 400

    conn = get_db()

    try:
        conn.execute("BEGIN IMMEDIATE")

        # 기존 주문 조회
        order = conn.execute("""
            SELECT *
            FROM orders
            WHERE id = ?
        """, (order_id,)).fetchone()

        if not order:
            conn.rollback()
            return jsonify({
                "error": "주문을 찾을 수 없습니다."
            }), 404

        old_status = order["status"]
        payment_status = order["payment_status"]

        # =====================================
        # 1. 이미 취소된 주문 재활성화 금지
        # =====================================

        if old_status == "취소" and new_status != "취소":
            conn.rollback()
            return jsonify({
                "error": "취소된 주문은 다시 활성화할 수 없습니다."
            }), 400

        # =====================================
        # 2. 입금된 주문은 일반 취소 금지
        # =====================================

        if (
            new_status == "취소"
            and payment_status in [
                "입금완료",
                "환불대기",
                "환불완료"
            ]
        ):
            conn.rollback()
            return jsonify({
                "error": "입금된 주문은 환불 관리에서 처리해 주세요."
            }), 400

        # =====================================
        # 3. 제작 및 배송 상태 변경 제한
        # =====================================

        requires_payment = [
            "제작중",
            "배송준비",
            "배송중",
            "배송완료"
        ]

        if new_status in requires_payment:

            if payment_status == "입금대기":
                conn.rollback()
                return jsonify({
                    "error": "입금확인 후 제작 및 배송을 진행할 수 있습니다."
                }), 400

            if payment_status == "환불대기":
                conn.rollback()
                return jsonify({
                    "error": "환불대기 주문은 제작 및 배송할 수 없습니다."
                }), 400

            if payment_status == "환불완료":
                conn.rollback()
                return jsonify({
                    "error": "환불완료 주문은 제작 및 배송할 수 없습니다."
                }), 400

            if payment_status != "입금완료":
                conn.rollback()
                return jsonify({
                    "error": "결제 상태를 확인해 주세요."
                }), 400

        # =====================================
        # 4. 미입금 주문 취소 시 재고 복구
        # =====================================

        if new_status == "취소" and old_status != "취소":

            items = conn.execute("""
                SELECT product_id, quantity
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

        # =====================================
        # 5. 주문 상태 변경
        # =====================================

        conn.execute("""
            UPDATE orders
            SET status = ?
            WHERE id = ?
        """, (new_status, order_id))

        conn.commit()

        return jsonify({
            "success": True,
            "message": "주문 상태가 변경되었습니다."
        })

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
@csrf.exempt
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
            "payment_status": order["payment_status"],
            "paid_at": order["paid_at"],
            "created_at": order["created_at"],
            "total_amount": order["total_amount"],
            "shipping_company": order["shipping_company"],
            "tracking_number": order["tracking_number"],
            "items": [dict(item) for item in items]
        })

@app.route("/api/payment/bank-info", methods=["GET"])
def get_bank_info():
    return jsonify({
        "bank_name": os.getenv("BANK_NAME", ""),
        "bank_account": os.getenv("BANK_ACCOUNT", ""),
        "bank_holder": os.getenv("BANK_HOLDER", "")
    })
    
# ==========================================
# 관리자 입금확인
# ==========================================

@app.route(
    "/api/admin/orders/<int:order_id>/confirm-payment",
    methods=["POST"]
)
@admin_required
def confirm_bank_payment(order_id):

    conn = get_db()

    try:
        conn.execute("BEGIN IMMEDIATE")

        order = conn.execute("""
            SELECT id, status, payment_status
            FROM orders
            WHERE id = ?
        """, (order_id,)).fetchone()

        if not order:
            conn.rollback()
            return jsonify({
                "error": "주문을 찾을 수 없습니다."
            }), 404

        if order["status"] == "취소":
            conn.rollback()
            return jsonify({
                "error": "취소된 주문은 입금확인할 수 없습니다."
            }), 400

        if order["payment_status"] == "입금완료":
            conn.rollback()
            return jsonify({
                "error": "이미 입금확인된 주문입니다."
            }), 400

        conn.execute("""
            UPDATE orders
            SET payment_status = '입금완료',
                paid_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (order_id,))

        conn.commit()

        return jsonify({
            "success": True,
            "message": "입금확인이 완료되었습니다."
        })

    except Exception:
        conn.rollback()
        app.logger.exception("입금확인 오류")
        return jsonify({
            "error": "입금확인 처리 중 오류가 발생했습니다."
        }), 500

    finally:
        conn.close()

# ==========================================
# 미입금 주문 자동 취소
# ==========================================

def cancel_expired_orders():

    now = datetime.now(timezone.utc).isoformat()

    conn = get_db()

    cancelled_count = 0

    try:
        conn.execute("BEGIN IMMEDIATE")

        expired_orders = conn.execute("""
            SELECT id
            FROM orders
            WHERE payment_status = '입금대기'
              AND status != '취소'
              AND payment_due_at IS NOT NULL
              AND payment_due_at <= ?
        """, (now,)).fetchall()

        for order in expired_orders:

            order_id = order["id"]

            items = conn.execute("""
                SELECT product_id, quantity
                FROM order_items
                WHERE order_id = ?
            """, (order_id,)).fetchall()

            # 예약된 재고 복구
            for item in items:
                conn.execute("""
                    UPDATE products
                    SET stock = stock + ?
                    WHERE id = ?
                """, (
                    item["quantity"],
                    item["product_id"]
                ))

            # 주문 취소 처리
            conn.execute("""
                UPDATE orders
                SET status = '취소'
                WHERE id = ?
            """, (order_id,))

            cancelled_count += 1

        conn.commit()

        return cancelled_count

    except Exception:
        conn.rollback()
        app.logger.exception("미입금 주문 자동 취소 오류")
        raise

    finally:
        conn.close()
        
# ==========================================
# 관리자 자동 취소 실행
# ==========================================

@app.route("/api/admin/orders/cancel-expired", methods=["POST"])
@admin_required
def run_cancel_expired_orders():

    count = cancel_expired_orders()

    return jsonify({
        "success": True,
        "cancelled_count": count,
        "message": f"{count}건의 미입금 주문이 취소되었습니다."
    })

# ==========================================
# 관리자 환불 요청
# ==========================================

@app.route("/api/admin/refunds", methods=["POST"])
@admin_required
def create_refund():

    data = request.get_json(silent=True) or {}

    try:
        order_id = int(data.get("order_id", 0))
    except (ValueError, TypeError):
        return jsonify({
            "error": "올바른 주문번호를 입력하세요."
        }), 400

    reason = str(data.get("refund_reason", "")).strip()
    bank = str(data.get("refund_bank", "")).strip()
    account = str(data.get("refund_account", "")).strip()
    holder = str(data.get("refund_holder", "")).strip()

    if not all([reason, bank, account, holder]):
        return jsonify({
            "error": "환불 정보를 모두 입력하세요."
        }), 400

    if (
        len(reason) > 500 or
        len(bank) > 50 or
        len(account) > 100 or
        len(holder) > 50
    ):
        return jsonify({
            "error": "환불 입력 정보가 너무 깁니다."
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
            return jsonify({
                "error": "주문을 찾을 수 없습니다."
            }), 404

        if order["payment_status"] != "입금완료":
            conn.rollback()
            return jsonify({
                "error": "입금완료 주문만 환불할 수 있습니다."
            }), 400

        existing = conn.execute("""
            SELECT id
            FROM refunds
            WHERE order_id = ?
        """, (order_id,)).fetchone()

        if existing:
            conn.rollback()
            return jsonify({
                "error": "이미 환불 요청이 등록된 주문입니다."
            }), 400

        conn.execute("""
            INSERT INTO refunds (
                order_id,
                refund_amount,
                refund_reason,
                refund_bank,
                refund_account,
                refund_holder,
                refund_status
            )
            VALUES (?, ?, ?, ?, ?, ?, '환불대기')
        """, (
            order_id,
            order["total_amount"],
            reason,
            bank,
            account,
            holder
        ))

        conn.execute("""
            UPDATE orders
            SET payment_status = '환불대기'
            WHERE id = ?
        """, (order_id,))

        conn.commit()

        return jsonify({
            "success": True,
            "message": "환불 요청이 등록되었습니다."
        }), 201

    except sqlite3.IntegrityError:
        conn.rollback()
        return jsonify({
            "error": "이미 환불 요청이 등록된 주문입니다."
        }), 409

    except Exception:
        conn.rollback()
        app.logger.exception("환불 요청 오류")
        return jsonify({
            "error": "환불 요청 처리 중 오류가 발생했습니다."
        }), 500

    finally:
        conn.close()
        
# ==========================================
# 관리자 환불완료
# ==========================================

@app.route(
    "/api/admin/refunds/<int:refund_id>/complete",
    methods=["POST"]
)
@admin_required
def complete_refund(refund_id):

    conn = get_db()

    try:
        conn.execute("BEGIN IMMEDIATE")

        refund = conn.execute("""
            SELECT *
            FROM refunds
            WHERE id = ?
        """, (refund_id,)).fetchone()

        if not refund:
            conn.rollback()
            return jsonify({
                "error": "환불 내역을 찾을 수 없습니다."
            }), 404

        if refund["refund_status"] == "환불완료":
            conn.rollback()
            return jsonify({
                "error": "이미 환불완료 처리된 주문입니다."
            }), 400

        # 환불완료 처리
        conn.execute("""
            UPDATE refunds
            SET refund_status = '환불완료',
                completed_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (refund_id,))

        conn.execute("""
            UPDATE orders
            SET payment_status = '환불완료',
                status = '취소'
            WHERE id = ?
        """, (refund["order_id"],))

        conn.commit()

        return jsonify({
            "success": True,
            "message": "환불완료 처리되었습니다."
        })

    except Exception:
        conn.rollback()
        app.logger.exception("환불완료 오류")
        return jsonify({
            "error": "환불완료 처리 중 오류가 발생했습니다."
        }), 500

    finally:
        conn.close()

# ==========================================
# 관리자 환불 목록
# ==========================================

@app.route("/api/admin/refunds", methods=["GET"])
@admin_required
def admin_get_refunds():

    with get_db() as conn:

        rows = conn.execute("""
            SELECT
                r.*,
                o.customer_name,
                o.created_at AS order_created_at
            FROM refunds r
            JOIN orders o ON r.order_id = o.id
            ORDER BY r.id DESC
        """).fetchall()

        refunds = [dict(row) for row in rows]

    return jsonify(refunds)

# ==========================================
# 환불 상품 재고 복구
# ==========================================

@app.route(
    "/api/admin/refunds/<int:refund_id>/restore-stock",
    methods=["POST"]
)
@admin_required
def restore_refund_stock(refund_id):

    conn = get_db()

    try:
        conn.execute("BEGIN IMMEDIATE")

        refund = conn.execute("""
            SELECT *
            FROM refunds
            WHERE id = ?
        """, (refund_id,)).fetchone()

        if not refund:
            conn.rollback()
            return jsonify({
                "error": "환불 내역을 찾을 수 없습니다."
            }), 404

        if refund["refund_status"] != "환불완료":
            conn.rollback()
            return jsonify({
                "error": "환불완료된 주문만 재고를 복구할 수 있습니다."
            }), 400

        if refund["stock_restored"] == 1:
            conn.rollback()
            return jsonify({
                "error": "이미 재고가 복구된 주문입니다."
            }), 400

        order = conn.execute("""
            SELECT status
            FROM orders
            WHERE id = ?
        """, (refund["order_id"],)).fetchone()

        if not order:
            conn.rollback()
            return jsonify({
                "error": "주문을 찾을 수 없습니다."
            }), 404

        items = conn.execute("""
            SELECT product_id, quantity
            FROM order_items
            WHERE order_id = ?
        """, (refund["order_id"],)).fetchall()

        if not items:
            conn.rollback()
            return jsonify({
                "error": "복구할 주문 상품이 없습니다."
            }), 400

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
            UPDATE refunds
            SET stock_restored = 1
            WHERE id = ?
        """, (refund_id,))

        conn.commit()

        return jsonify({
            "success": True,
            "message": "반품 상품 재고가 복구되었습니다."
        })

    except Exception:
        conn.rollback()
        app.logger.exception("환불 재고 복구 오류")
        return jsonify({
            "error": "재고 복구 중 오류가 발생했습니다."
        }), 500

    finally:
        conn.close()


_last_expired_cleanup = None

@app.before_request
def cleanup_expired_orders():
    global _last_expired_cleanup

    now = datetime.now(timezone.utc)

    if (
        _last_expired_cleanup is not None
        and now - _last_expired_cleanup < timedelta(minutes=1)
    ):
        return None

    _last_expired_cleanup = now

    try:
        cancel_expired_orders()
    except Exception:
        app.logger.exception("주문 만료 정리 배치 오류")

    return None

if __name__ == "__main__":
    app.run(
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "5000")),
        debug=os.getenv("FLASK_DEBUG", "false").lower() == "true"
    )

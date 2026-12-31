const CART_KEY = "kkotbap_cart";
const WISH_KEY = "kkotbap_wishlist";

const money = value => Number(value).toLocaleString("ko-KR") + "원";

function readStorage(key, fallback) {
  try {
    const value = JSON.parse(localStorage.getItem(key));
    return value ?? fallback;
  } catch {
    return fallback;
  }
}

function getCart() {
  const stored = readStorage(CART_KEY, []);

  if (!Array.isArray(stored)) return [];

  return stored.filter(item =>
    PRODUCTS.some(p => p.id === item.id) &&
    Number.isInteger(item.quantity) &&
    item.quantity > 0
  );
}

function syncCartWithStock() {
  const cart = getCart();

  const updatedCart = cart
    .map(item => {
      const product = PRODUCTS.find(p => p.id === item.id);

      if (!product || product.status === "품절") {
        return null;
      }

      const stock = Math.max(0, Number(product.stock) || 0);

      if (stock <= 0) {
        return null;
      }

      return {
        id: item.id,
        quantity: Math.min(item.quantity, stock)
      };
    })
    .filter(Boolean);

  saveCart(updatedCart);
}

function saveCart(cart) {
  localStorage.setItem(CART_KEY, JSON.stringify(cart));
  updateCartCount();
}

function getWishlist() {
  const stored = readStorage(WISH_KEY, []);
  return Array.isArray(stored) ? stored : [];
}

function updateCartCount() {
  const count = getCart().reduce((sum, item) => sum + item.quantity, 0);

  document.querySelectorAll(".cart-count").forEach(element => {
    element.textContent = count;
  });
}

function showToast(message) {
  document.querySelector(".toast")?.remove();

  const toast = document.createElement("div");
  toast.className = "toast";
  toast.textContent = message;
  toast.setAttribute("role", "status");

  document.body.appendChild(toast);

  setTimeout(() => toast.remove(), 2300);
}

function addToCart(id, quantity = 1) {
  const product = PRODUCTS.find(p => p.id === id);

  if (!product) {
    showToast("상품을 찾을 수 없습니다.");
    return;
  }

  const stock = Math.max(0, Number(product.stock) || 0);

  // 품절 상품 확인
  if (stock <= 0 || product.status === "품절") {
    showToast("품절된 상품입니다.");
    return;
  }

  const cart = getCart();
  const existing = cart.find(item => item.id === id);

  const currentQuantity = existing ? existing.quantity : 0;
  const requestedQuantity = currentQuantity + quantity;

  // 재고 초과 방지
  if (requestedQuantity > stock) {
    showToast(`재고가 ${stock}개 남아 있어요. 최대 ${stock}개까지 담을 수 있습니다.`);
    return;
  }

  if (existing) {
    existing.quantity = requestedQuantity;
  } else {
    cart.push({
      id: id,
      quantity: quantity
    });
  }

  saveCart(cart);
  showToast("장바구니에 담았어요 ♡");
}

function toggleWishlist(id) {
  let wishlist = getWishlist();

  if (wishlist.includes(id)) {
    wishlist = wishlist.filter(item => item !== id);
    showToast("찜 목록에서 삭제했어요.");
  } else {
    wishlist.push(id);
    showToast("관심 상품에 담았어요 ♡");
  }

  localStorage.setItem(WISH_KEY, JSON.stringify(wishlist));

  document.querySelectorAll(`[data-wish="${id}"]`).forEach(button => {
    const liked = wishlist.includes(id);
    button.textContent = liked ? "♥" : "♡";
    button.setAttribute("aria-pressed", String(liked));
  });
}

function productVisual(product, className = "product-image") {
  const tone = "tone-" + ((product.id - 1) % 4 + 1);

  if (product.image) {
    return `
      <div class="${className} ${tone}">
        <img
          src="${product.image}"
          alt="${product.name}"
          style="width:100%;height:100%;object-fit:cover"
          loading="lazy"
        >
      </div>
    `;
  }

  return `
    <div class="${className} ${tone}">
      <span class="product-emoji" aria-hidden="true">${product.emoji}</span>
    </div>
  `;
}

function productCard(product) {

  // 찜하기 상태 확인
  const liked = getWishlist().includes(product.id);

  // 상품 상세페이지 주소
  const detailUrl = `detail.html?id=${product.id}`;

  // 품절 여부 확인
  const isSoldOut =
    product.stock <= 0 || product.status === "품절";

  // 대표 이미지가 있으면 사진 표시
  // 없으면 기본 이모지 표시
  const imageHTML = product.image
    ? `
      <img
        src="${product.image}"
        alt="${product.name}"
        loading="lazy"
        class="product-photo"
      >
    `
    : `
      <span class="product-emoji">
        ${product.emoji || "🌷"}
      </span>
    `;

  return `
    <article class="product-card">

      <!-- 상품 이미지 -->
      <div class="product-image tone-${(product.id - 1) % 4 + 1}">

        <!-- 상품 상세페이지 이동 -->
        <a
          href="${detailUrl}"
          class="product-image-link"
          aria-label="${product.name} 상세페이지 이동"
        >
          ${imageHTML}
        </a>

        <!-- 상품 배지 -->
        <span class="product-badge">
          ${isSoldOut ? "SOLD OUT" : (product.badge || "HANDMADE")}
        </span>

        <!-- 찜하기 -->
        <button
          type="button"
          class="wish-btn"
          data-wish="${product.id}"
          aria-label="${product.name} 찜하기"
          aria-pressed="${liked}"
        >
          ${liked ? "♥" : "♡"}
        </button>

      </div>

      <!-- 상품 정보 -->
      <div class="product-info">

        <span class="product-category">
          HANDMADE · ${product.category}
        </span>

        <a href="${detailUrl}" class="product-name">
          ${product.name}
        </a>

        <div class="product-price">
          ${money(product.price)}
        </div>

        <!-- 장바구니 버튼 -->
        <button
          type="button"
          class="add-cart-btn"
          data-add="${product.id}"
          ${isSoldOut ? "disabled" : ""}
        >
          ${isSoldOut ? "품절" : "장바구니 담기 +"}
        </button>

      </div>

    </article>
  `;
}

/* 메인 페이지 */

function renderFeatured() {
  const container = document.getElementById("featured-products");
  if (!container) return;

  container.innerHTML = PRODUCTS.slice(0, 4).map(productCard).join("");
}

/* 상품 목록 */

function initShop() {
  const container = document.getElementById("all-products");
  if (!container) return;

  const searchInput = document.getElementById("product-search");
  const sortSelect = document.getElementById("sort-products");
  const countElement = document.getElementById("result-count");

  const params = new URLSearchParams(location.search);
  const requestedCategory = params.get("category");
  // 헤더 검색창에서 전달된 검색어 적용
  const requestedSearch = params.get("search") || "";

  searchInput.value = requestedSearch;
  const categories = ["전체", "뜨개", "도자기", "그림"];

  let category = categories.includes(requestedCategory)
    ? requestedCategory
    : "전체";

  function render() {
    const keyword = searchInput.value.trim().toLowerCase();

    let list = PRODUCTS.filter(product => {
      const matchesCategory =
        category === "전체" || product.category === category;

      const matchesSearch =
        product.name.toLowerCase().includes(keyword) ||
        product.description.toLowerCase().includes(keyword);

      return matchesCategory && matchesSearch;
    });

    switch (sortSelect.value) {
      case "low":
        list.sort((a, b) => a.price - b.price);
        break;
      case "high":
        list.sort((a, b) => b.price - a.price);
        break;
      case "name":
        list.sort((a, b) => a.name.localeCompare(b.name, "ko"));
        break;
    }

    container.innerHTML = list.length
      ? list.map(productCard).join("")
      : `<div class="empty-state" style="grid-column:1/-1">
           <h2>검색 결과가 없어요.</h2>
           <p>다른 검색어나 카테고리를 선택해 주세요.</p>
         </div>`;

    countElement.textContent = `총 ${list.length}개의 작품`;

    document.querySelectorAll(".filter-btn").forEach(button => {
      button.classList.toggle(
        "active",
        button.dataset.category === category
      );
    });
  }

  document.querySelectorAll(".filter-btn").forEach(button => {
    button.addEventListener("click", () => {
      category = button.dataset.category;

      const url = new URL(location.href);

      if (category === "전체") {
        url.searchParams.delete("category");
      } else {
        url.searchParams.set("category", category);
      }

      history.replaceState(null, "", url);
      render();
    });
  });

  searchInput.addEventListener("input", render);
  sortSelect.addEventListener("change", render);

  render();
}

/* 상세 페이지 */

function initDetail() {
  const container = document.getElementById("product-detail");
  if (!container) return;

  const params = new URLSearchParams(location.search);
  const id = Number(params.get("id"));
  const product = PRODUCTS.find(p => p.id === id);

  if (!product) {
    container.innerHTML = `
      <div class="empty-state">
        <h2>상품을 찾을 수 없어요.</h2>
        <a href="products.html" class="btn btn-primary">
          상품 둘러보기
        </a>
      </div>
    `;
    return;
  }

  let quantity = 1;

  // 대표 이미지
  const mainImage = product.image ||
    (Array.isArray(product.images) ? product.images[0] : "");

  // 상세 이미지
  // detailImages가 있으면 우선 사용
  const detailImages = Array.isArray(product.detailImages)
    ? product.detailImages.filter(Boolean)
    : Array.isArray(product.images)
      ? product.images.filter(Boolean).filter(src => src !== mainImage)
      : [];

  const mainVisual = mainImage
    ? `<img
         src="${mainImage}"
         alt="${product.name}"
         class="detail-main-photo"
       >`
    : `<span class="gallery-emoji">${product.emoji}</span>`;

  const detailVisuals = detailImages.length
    ? detailImages.map((src, index) => `
        <img
          src="${src}"
          alt="${product.name} 상세 이미지 ${index + 1}"
          class="detail-content-image"
          loading="lazy"
        >
      `).join("")
    : `<p class="detail-empty-message">
         등록된 상세 이미지가 없습니다.
       </p>`;

  container.innerHTML = `
    <!-- 상단: 대표 이미지 + 상품 정보 -->
    <section class="detail-layout">

      <div class="detail-main-visual">
        ${mainVisual}
      </div>

      <div class="detail-info">
        <p class="eyebrow">
          HANDMADE · ${product.category}
        </p>

        <h1>${product.name}</h1>

        <div class="detail-price">
          ${money(product.price)}
        </div>

        <div class="detail-description">
          ${product.description}
          <br>
          꽃밥순자의 정성을 담아 준비한 작은 작품입니다.
        </div>

        <div class="quantity-control">
          <button type="button" id="qty-minus" aria-label="수량 줄이기">
            −
          </button>

          <span id="detail-quantity">1</span>

          <button type="button" id="qty-plus" aria-label="수량 늘리기">
            +
          </button>
        </div>

        <p>
          총 상품 금액:
          <strong id="detail-total">
            ${money(product.price)}
          </strong>
        </p>

        <div class="detail-actions">
          <button
            type="button"
            id="detail-add"
            class="btn btn-primary"
          >
            장바구니 담기
          </button>

          <button
            type="button"
            id="detail-buy"
            class="btn btn-outline"
          >
            바로 구매하기
          </button>
        </div>

        <div class="detail-note">
          ♡ 핸드메이드 특성상 작품마다 미세한 차이가 있을 수 있습니다.
          <br>
          ♡ 배송 및 교환 정책은 실제 운영 전에 확정해 주세요.
        </div>
      </div>

    </section>

    <!-- 하단: 상품 상세 이미지 -->
    <section class="detail-content-section">

      <div class="detail-content-heading">
        <p class="eyebrow">PRODUCT DETAIL</p>
        <h2>작품 자세히 보기</h2>
        <p>꽃밥순자의 작은 정성을 자세히 만나보세요.</p>
      </div>

      <div class="detail-content-images">
        ${detailVisuals}
      </div>

    </section>
  `;

  // 수량 변경
  function updateQuantity() {
    container.querySelector("#detail-quantity").textContent = quantity;
    container.querySelector("#detail-total").textContent =
      money(product.price * quantity);
  }

  container.querySelector("#qty-minus").addEventListener("click", () => {
    quantity = Math.max(1, quantity - 1);
    updateQuantity();
  });

  container.querySelector("#qty-plus").addEventListener("click", () => {

    const stock = Math.max(0, Number(product.stock) || 0);

    if (product.status === "품절" || quantity >= stock) {
      showToast(`현재 구매 가능한 수량은 최대 ${stock}개입니다.`);
      return;
    }

    quantity = Math.min(stock, quantity + 1);

    updateQuantity();
  });

  // 장바구니
  container.querySelector("#detail-add").addEventListener("click", () => {
    addToCart(product.id, quantity);
  });

  // 바로 구매
  container.querySelector("#detail-buy").addEventListener("click", () => {
    addToCart(product.id, quantity);
    location.href = "cart.html";
  });
}

/* 장바구니 */

function getCartDetails() {
  return getCart().map(item => ({
    ...item,
    product: PRODUCTS.find(p => p.id === item.id)
  })).filter(item => item.product);
}

function getCartTotal() {
  return getCartDetails().reduce(
    (sum, item) => sum + item.product.price * item.quantity,
    0
  );
}

function changeCartQuantity(id, change) {
  const product = PRODUCTS.find(p => p.id === id);

  if (!product) {
    showToast("상품 정보를 찾을 수 없습니다.");
    return;
  }

  const cart = getCart();
  const item = cart.find(i => i.id === id);

  if (!item) return;

  const stock = Math.max(0, Number(product.stock) || 0);

  const newQuantity = item.quantity + change;

  // 재고 초과 방지
  if (change > 0 && (
    newQuantity > stock ||
    product.status === "품절"
  )) {
    showToast(`현재 구매 가능한 수량은 최대 ${stock}개입니다.`);
    return;
  }

  // 수량이 0 이하이면 장바구니에서 삭제
  if (newQuantity <= 0) {
    removeFromCart(id);
    return;
  }

  item.quantity = newQuantity;

  saveCart(cart);
  renderCart();
}

function removeFromCart(id) {
  saveCart(getCart().filter(item => item.id !== id));
  renderCart();
}

function renderCart() {
  const container = document.getElementById("cart-content");
  if (!container) return;

  const items = getCartDetails();

  if (!items.length) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">🛍️</div>
        <h2>장바구니가 비어 있어요.</h2>
        <p>마음에 드는 작품을 담아보세요 ♡</p>
        <a href="products.html" class="btn btn-primary">쇼핑 계속하기</a>
      </div>
    `;
    return;
  }

  const subtotal = getCartTotal();

  // 예시 배송 정책: 5만원 이상 무료, 미만 3천원
  const shipping = subtotal >= 50000 ? 0 : 3000;

  container.innerHTML = `
    <div class="cart-layout">
      <div>
        ${items.map(({ product, quantity }) => `
          <div class="cart-item">
            <div class="cart-item-image">
             ${product.image
              ? `<img src="${product.image}" alt="${product.name}">`
              : product.emoji || "������"}
            </div>

            <div class="cart-item-info">
              <h3>${product.name}</h3>
              <p>${money(product.price)}</p>

              <div class="cart-item-actions">
                <button type="button" data-minus="${product.id}">−</button>
                <span>${quantity}</span>
                <button
                  type="button"
                  data-plus="${product.id}"
                  ${quantity >= Number(product.stock) || product.status === "품절"
                    ? "disabled"
                    : ""}
                >
                  +
                </button>
                <button type="button" data-remove="${product.id}">삭제</button>
              </div>
            </div>

            <strong>${money(product.price * quantity)}</strong>
          </div>
        `).join("")}
      </div>

      <div class="summary-box">
        <h2>주문 요약</h2>

        <div class="summary-row">
          <span>상품 금액</span>
          <span>${money(subtotal)}</span>
        </div>

        <div class="summary-row">
          <span>배송비</span>
          <span>${shipping === 0 ? "무료" : money(shipping)}</span>
        </div>

        <div class="summary-row summary-total">
          <span>총 결제 금액</span>
          <span>${money(subtotal + shipping)}</span>
        </div>

        <p style="font-size:12px;color:var(--muted)">
          50,000원 이상 무료배송 (예시 정책)
        </p>

        <a href="checkout.html" class="btn btn-primary">주문하기</a>
      </div>
    </div>
  `;
}

/* 주문 페이지 */

function initCheckout() {

  const container = document.getElementById("checkout-content");
  if (!container) return;

  const items = getCartDetails();

  if (!items.length) {
    container.innerHTML = `
      <div class="empty-state">
        <h2>주문할 상품이 없어요.</h2>
        <a href="products.html" class="btn btn-primary">
          상품 둘러보기
        </a>
      </div>
    `;
    return;
  }

  const subtotal = getCartTotal();
  const shipping = subtotal >= 50000 ? 0 : 3000;

  container.innerHTML = `
    <div class="checkout-layout">

      <form class="checkout-form" id="checkout-form">

        <h2>배송 정보</h2>

        <div class="form-group">
          <label for="buyer-name">받는 분</label>
          <input
            id="buyer-name"
            required
            maxlength="50"
            autocomplete="name"
          >
        </div>

        <div class="form-group">
          <label for="buyer-phone">연락처</label>
          <input
            id="buyer-phone"
            type="tel"
            required
            autocomplete="tel"
            placeholder="010-0000-0000"
          >
        </div>

        <div class="form-group">
          <label for="buyer-address">배송 주소</label>
          <input
            id="buyer-address"
            required
            autocomplete="street-address"
          >
        </div>

        <div class="form-group">
          <label for="buyer-detail">상세 주소</label>
          <input
            id="buyer-detail"
            required
            placeholder="동, 호수 등"
          >
        </div>

        <div class="form-group">
          <label for="buyer-message">배송 요청사항</label>
          <textarea id="buyer-message"></textarea>
        </div>

        <!-- 무통장입금 -->

        <section class="bank-payment-box">

          <h3>🌷 결제 방법</h3>

          <label class="payment-option">
            <input
              type="radio"
              name="payment_method"
              value="bank_transfer"
              checked
            >
            무통장입금
          </label>

          <div class="form-group">
            <label for="depositor-name">입금자명</label>

            <input
              type="text"
              id="depositor-name"
              required
              maxlength="50"
              placeholder="실제 입금하실 분의 이름"
            >
          </div>

          <div class="bank-info">

            <p>주문 접수 후 아래 계좌로 입금해 주세요.</p>

            <div class="bank-info-row">
              <span>은행</span>
              <strong id="bankName">계좌 확인 중</strong>
            </div>

            <div class="bank-info-row">
              <span>계좌번호</span>
              <strong id="bankAccount">계좌 확인 중</strong>
            </div>

            <div class="bank-info-row">
              <span>예금주</span>
              <strong id="bankHolder">계좌 확인 중</strong>
            </div>

            <p class="bank-notice">
              입금 확인 후 상품 제작 및 배송이 진행됩니다.
            </p>

          </div>

        </section>

        <div class="checkout-notice">
          현재는 개발용 테스트 주문입니다.
          실제 결제는 진행되지 않습니다.
          테스트 주문 시 데이터베이스의 재고가 차감됩니다.
          실제 개인정보를 입력하지 마세요.
        </div>

        <button
          type="submit"
          class="btn btn-primary"
          id="order-submit"
          style="width:100%;margin-top:20px"
        >
          테스트 주문 접수
        </button>

        <p id="order-message" role="status"></p>

      </form>

      <div class="summary-box">
        <h2>주문 상품</h2>

        ${items.map(({ product, quantity }) => `
          <div class="summary-row">
            <span>${product.name} × ${quantity}</span>
            <span>${money(product.price * quantity)}</span>
          </div>
        `).join("")}

        <div class="summary-row">
          <span>배송비</span>
          <span>${money(shipping)}</span>
        </div>

        <div class="summary-row summary-total">
          <span>총 금액</span>
          <span>${money(subtotal + shipping)}</span>
        </div>
      </div>

    </div>
  `;

  // =====================================
  // 무통장입금 계좌 정보 가져오기
  // =====================================

  fetch("/api/payment/bank-info")
    .then(response => {
      if (!response.ok) {
        throw new Error("계좌 정보를 불러오지 못했습니다.");
      }

      return response.json();
    })
    .then(data => {
      document.getElementById("bankName").textContent =
        data.bank_name || "미설정";

      document.getElementById("bankAccount").textContent =
        data.bank_account || "미설정";

      document.getElementById("bankHolder").textContent =
        data.bank_holder || "미설정";
    })
    .catch(error => {
      console.error("계좌 정보 조회 오류:", error);

      document.getElementById("bankName").textContent = "확인 필요";
      document.getElementById("bankAccount").textContent = "확인 필요";
      document.getElementById("bankHolder").textContent = "확인 필요";
    });

  // =====================================
  // 기존 주문 폼 이벤트
  // =====================================
  const form = document.getElementById("checkout-form");
  const submitButton = document.getElementById("order-submit");
  const message = document.getElementById("order-message");

  form.addEventListener("submit", async event => {

    event.preventDefault();

    if (!form.reportValidity()) return;

    submitButton.disabled = true;
    message.textContent = "주문을 처리하고 있습니다...";

    const orderData = {
      customer_name: document.getElementById("buyer-name").value.trim(),

      // 무통장입금 입금자명
      depositor_name: document.getElementById("depositor-name").value.trim(),

      payment_method: "bank_transfer",

      customer_phone: document.getElementById("buyer-phone").value.trim(),
      address: document.getElementById("buyer-address").value.trim(),
      address_detail: document.getElementById("buyer-detail").value.trim(),
      delivery_message: document.getElementById("buyer-message").value.trim(),

      items: getCartDetails().map(item => ({
        id: item.product.id,
        quantity: item.quantity
      }))
    };

    try {

      // CSRF 보안 토큰 가져오기
      const tokenResponse = await fetch("/api/csrf-token", {
        credentials: "same-origin"
      });

      if (!tokenResponse.ok) {
        throw new Error("보안 토큰을 가져오지 못했습니다.");
      }

      const tokenData = await tokenResponse.json();
      const csrfToken = tokenData.csrf_token;

      // 주문 요청
      const response = await fetch("/api/orders", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken
        },
        body: JSON.stringify(orderData)
      });

      const result = await response.json();

      if (!response.ok) {
        throw new Error(result.error || "주문 접수에 실패했습니다.");
      }

      // 주문 성공 시 장바구니 비우기
      saveCart([]);

      container.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">🌷</div>

          <h2>테스트 주문이 접수되었습니다!</h2>

          <p>주문번호: <strong>${result.order_id}</strong></p>

          <p>주문 금액: ${money(result.total_amount)}</p>

          <div class="checkout-notice">
            <strong>주문 조회키</strong>
            <p id="issuedLookupToken" style="overflow-wrap:anywhere"></p>
            <p>
              조회키는 다시 표시되지 않습니다.
              주문번호와 함께 안전한 곳에 보관하세요.
            </p>
          </div>

          <button type="button" id="copyLookupToken" class="btn btn-outline">
            조회키 복사
          </button>

          <a href="order.html" class="btn btn-primary">
            주문 조회하기
          </a>

          <p>실제 결제는 진행되지 않았습니다.</p>
        </div>
      `;

      document.getElementById("issuedLookupToken").textContent =
        result.lookup_token;

      document.getElementById("copyLookupToken")
        .addEventListener("click", async () => {
          try {
            await navigator.clipboard.writeText(result.lookup_token);
            showToast("조회키를 복사했어요.");
          } catch {
            showToast("복사할 수 없습니다. 조회키를 직접 선택해 복사해 주세요.");
          }
        });

    } catch (error) {
      message.textContent = error.message;
      submitButton.disabled = false;
    }
  });
}

/* 공통 이벤트 */

function initGlobalEvents() {
  document.addEventListener("click", event => {
    const addButton = event.target.closest("[data-add]");
    const wishButton = event.target.closest("[data-wish]");
    const plusButton = event.target.closest("[data-plus]");
    const minusButton = event.target.closest("[data-minus]");
    const removeButton = event.target.closest("[data-remove]");

    if (addButton) {
      addToCart(Number(addButton.dataset.add));
    }

    if (wishButton) {
      toggleWishlist(Number(wishButton.dataset.wish));
    }

    if (plusButton) {
      changeCartQuantity(Number(plusButton.dataset.plus), 1);
    }

    if (minusButton) {
      changeCartQuantity(Number(minusButton.dataset.minus), -1);
    }

    if (removeButton) {
      removeFromCart(Number(removeButton.dataset.remove));
    }
  });

  const menuButton = document.querySelector(".menu-toggle");
  const mobileNav = document.querySelector(".mobile-nav");

  if (menuButton && mobileNav) {
    menuButton.addEventListener("click", () => {
      const isOpen = !mobileNav.hidden;
      mobileNav.hidden = isOpen;
      menuButton.setAttribute("aria-expanded", String(!isOpen));
    });
  }
}

// ==========================================
// 헤더 검색창
// ==========================================

function initHeaderSearch() {

  const toggle = document.querySelector(".search-toggle");
  const panel = document.getElementById("headerSearchPanel");
  const form = document.getElementById("headerSearchForm");
  const input = document.getElementById("headerSearchInput");
  const closeButton = document.querySelector(".header-search-close");

  if (!toggle || !panel || !form || !input || !closeButton) {
    return;
  }

  // 검색창 열기
  function openSearch() {
    panel.hidden = false;
    toggle.setAttribute("aria-expanded", "true");
    toggle.setAttribute("aria-label", "검색창 닫기");
    input.focus();
  }

  // 검색창 닫기
  function closeSearch() {
    panel.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-label", "검색창 열기");
    toggle.focus();
  }

  // 검색 아이콘 클릭
  toggle.addEventListener("click", () => {
    if (panel.hidden) {
      openSearch();
    } else {
      closeSearch();
    }
  });

  // 닫기 버튼
  closeButton.addEventListener("click", closeSearch);

  // ESC 키
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !panel.hidden) {
      closeSearch();
    }
  });

  // 검색 실행
  form.addEventListener("submit", event => {
    event.preventDefault();

    const keyword = input.value.trim();

    if (!keyword) {
      input.focus();
      return;
    }

    location.href =
      `products.html?search=${encodeURIComponent(keyword)}`;
  });
}

/* 실행 */

document.addEventListener("DOMContentLoaded", async () => {

  initGlobalEvents();
  initHeaderSearch();

  try {
    // Flask API에서 상품 데이터 가져오기
    await loadProducts();

    syncCartWithStock();

    // 상품 데이터를 가져온 후 화면 생성
    updateCartCount();
    renderFeatured();
    initShop();
    initDetail();
    renderCart();
    initCheckout();

    console.log("꽃밥순자 상품 데이터 연결 완료");

  } catch (error) {
    console.error("상품 데이터 로딩 오류:", error);

    const targets = [
      "featured-products",
      "all-products",
      "product-detail",
      "cart-content",
      "checkout-content"
    ];

    targets.forEach(id => {
      const element = document.getElementById(id);

      if (element) {
        element.innerHTML = `
          <div class="empty-state">
            <h2>상품 정보를 불러오지 못했어요.</h2>
            <p>잠시 후 다시 시도해 주세요.</p>
          </div>
        `;
      }
    });
  }
});
